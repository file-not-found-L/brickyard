"""R15621 (R15565-1): a new card's start / scale proposal is written the moment the board changes, not after the
steps of the daemon's tick that is running then.

While the owner executor runs (ownerexec.running), the daemon's only part in dispatch is reconcile writing the start /
scale proposals into proposals.json; the executor starts the instances. The run loop's tick writes them at its start,
so a card posted while a tick ran its slow steps (orphan_replies, gate_waits: 8-17 s per tick seen on 2026-12-13)
waited for that tick to end and the next to begin. Now one thread per family (`start`, beside the board watch) is
woken by every board change the watch thread hears (boardwatch.subscribe) and runs reconcile alone -- the proposals
only, no dashboard / plan upkeep (reconcile chores=False; the tick still submits those) -- under reconcile's own lock
(control/reconcile._lock), not the tick's. Without an owner executor it does nothing: the tick both proposes and
starts, and a proposal written early would wait for that tick anyway.

Hand-over (`hand_over`): after any reconcile of the daemon process (this thread's, the tick's at its start and end),
when the open start / scale proposals differ from those the executor was last rung for, the owner executor is rung
(ownerexec.ring: its wake socket) so its next tick acts on them at once instead of after its pause. Unchanged
proposals ring nobody: one the executor could not act on (no slot, budget) waits for what frees it, not for board
traffic.

The reconcile policy is the one the last tick of this process built (`note_policy`: the daemon policy's max_total /
scale_by_backlog and the runtime's plan_archive_cmd over the control policy); before the first tick there is none and
the thread does nothing (the startup tick reconciles anyway). A board service that does not answer is skipped
silently (the tick logs board_service_wait); any other error is printed to daemon.out.txt and the thread goes on."""
import os
import sys
import threading

from . import boardwatch

_LOCK = threading.Lock()
_PROPOSERS = {}      # normcase family dir -> Proposer
_POLICY = {}         # normcase family dir -> the control-policy overrides of the last tick (note_policy)
_RUNG = {}           # normcase family dir -> the open start / scale proposals the executor was last rung for


def _key(fdir):
    return os.path.normcase(os.path.abspath(fdir))


def note_policy(fdir, overrides):
    """The tick's: the overrides it passed to reconcile, for this thread's reconciles."""
    _POLICY[_key(fdir)] = dict(overrides)


def _starts(doc):
    from .core_executor import START_KINDS
    return sorted((p.get('id'), p.get('state')) for p in (doc or {}).get('proposals') or []
                  if p.get('kind') in START_KINDS and p.get('state') in ('open', 'approved'))


def hand_over(fdir, doc, ring=None):
    """After a reconcile in the daemon process: ring the owner executor when the open start / scale proposals are not
    the ones it was last rung for. -> True when rung."""
    starts = _starts(doc)
    k = _key(fdir)
    with _LOCK:
        if _RUNG.get(k) == starts:
            return False
        _RUNG[k] = starts
    if not starts:
        return False
    if ring is None:
        from .ownerexec import ring
    ring(fdir)
    _note_handed(fdir, doc)
    return True


HANDED_FILE = 'proposer.json'   # R15724: the last hand-over to the owner executor, for the console's Daemon card


def _note_handed(fdir, doc):
    """R15724: record the hand-over just rung (when, and per start / scale proposal its workload and ready cards) in
    _runtime/proposer.json; the console's "proposals" line reads it (read_handed). Never raises."""
    import json
    import time
    from .core_executor import START_KINDS
    from .registry import runtime_dir
    props = [{'kind': p.get('kind'), 'workload': p.get('workload'), 'ready': (p.get('detail') or {}).get('ready')}
             for p in (doc or {}).get('proposals') or []
             if p.get('kind') in START_KINDS and p.get('state') in ('open', 'approved')]
    p = os.path.join(runtime_dir(fdir), HANDED_FILE)
    tmp = f'{p}.{os.getpid()}.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump({'t': time.time(), 'proposals': props}, fh)
        os.replace(tmp, p)
    except OSError:
        pass


def read_handed(fdir):
    """-> {t, proposals: [{kind, workload, ready}]} of the last hand-over, or None."""
    import json
    from .registry import runtime_dir
    try:
        with open(os.path.join(runtime_dir(fdir), HANDED_FILE), encoding='utf-8') as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and isinstance(d.get('t'), (int, float)) else None


def _reconcile(fdir, overrides):
    from ..control.reconcile import load_policy, reconcile
    doc, _view, _md = reconcile(fdir, None, load_policy(fdir, overrides), write=True, background=True, chores=False)
    return doc


class Proposer:
    def __init__(self, fdir, running=None, propose=None, ring=None, out=None):
        self.fdir = os.path.abspath(fdir)
        if running is None:
            from .ownerexec import running
        self.running = running
        self.propose = propose or _reconcile
        self.ring = ring
        self.out = out or (lambda m: print(m, flush=True))
        self.event = threading.Event()
        self.stopped = threading.Event()
        self.runs = 0             # reconciles done
        self.error = None
        self.thread = None

    def wake(self):
        self.event.set()

    def start(self):
        self.thread = threading.Thread(target=self.run, name='proposer', daemon=True)
        self.thread.start()
        return self

    def alive(self):
        return bool(self.thread and self.thread.is_alive())

    def once(self):
        """One board change: reconcile and hand over, when the owner executor runs. -> True when it reconciled."""
        overrides = _POLICY.get(_key(self.fdir))
        if overrides is None or not self.running(self.fdir):
            return False
        from ..boardclient import ServiceError
        try:
            doc = self.propose(self.fdir, overrides)
        except ServiceError:
            return False
        self.runs += 1
        if hand_over(self.fdir, doc, self.ring):
            from ..control.common import iso, now as _now
            self.out(f'{iso(_now())} proposer: {", ".join(i for i, _ in _starts(doc))} handed to the owner executor')
        return True

    def run(self):
        while not self.stopped.is_set():
            self.event.wait()
            if self.stopped.is_set():
                return
            self.event.clear()
            try:
                self.once()
                self.error = None
            except Exception as e:      # never kills the thread; the tick's reconcile still writes them
                self.error = repr(e)[:300]
                self.out(f'proposer: {self.error}')

    def stop(self):
        self.stopped.set()
        self.event.set()


def start(fdir, **kw):
    """The run loop's: start the family's proposer thread (once per process), woken by the board watch."""
    with _LOCK:
        p = _PROPOSERS.get(_key(fdir))
        if p is None or not p.alive():
            p = _PROPOSERS[_key(fdir)] = Proposer(fdir, **kw).start()
    boardwatch.subscribe(fdir, p.wake)
    return p


def stop(fdir):
    with _LOCK:
        p = _PROPOSERS.pop(_key(fdir), None)
    if p is not None:
        boardwatch.unsubscribe(fdir, p.wake)
        p.stop()
