"""R14987 (R14509-3): the owner's daemon learns that its board changed from the board service, not from a file.

Before, the run loop read `_board/poke` (the seq of the last post / done / wait ...) before and after each tick and
between ticks, and wrote its wake port into `_board/wake.port` so Board.append could ring it. Now the board files are
the board service's alone: one thread per family (`start`) holds /api/member/watch {since, hold_s} on the service
(memberwork.held_watch, the same call the console's push holds since R14997: answered when the board's change stamp
-- board.jsonl's and snapshot.json's mtime and size -- is not `since`, else after hold_s) and, each time the stamp
moved, counts the change (`token`, a whole number that only grows) and rings the run loop (wakeup.notify). The run
loop compares `token` before and after a tick as it compared the poke token (cli._between_ticks); the tick itself
still reads the seq through its own port (clocks BOARD). Every write counts now, notes and compactions included (the
poke only moved for POKE_OPS).

No service (or a call that fails): the thread asks again after RETRY_S; the tick meanwhile waits for the service
anyway (core.Tick.service_down). The first answer after such a gap rings the run loop, so a daemon whose service came
back ticks at once. The watchdog wake's self-check (core.Tick.selfcheck -> `check`) starts a thread that died."""
import os
import threading

from .. import wakeup

HOLD_S = 25          # one held call (memberwork.HOLD_MAX_S, under the transport's 30 s timeout)
RETRY_S = 10.0       # the service did not answer: ask again after this

_LOCK = threading.Lock()
_WATCHERS = {}       # normcase family dir -> Watcher
_SUBS = {}           # normcase family dir -> callables run on every board change besides the run loop's ring (R15621)


def _key(fdir):
    return os.path.normcase(os.path.abspath(fdir))


class Watcher:
    def __init__(self, fdir, port=None, hold_s=HOLD_S, retry_s=RETRY_S, notify=None):
        from .boardport import watch_port
        self.fdir = os.path.abspath(fdir)
        self.port = port or watch_port(self.fdir)
        self.hold_s, self.retry_s = hold_s, retry_s
        self.notify = notify or wakeup.notify
        self.stamp = None         # the board's change stamp as last answered (None: not yet)
        self.changes = 0          # how many times the stamp moved (or the service came back): the run loop's token
        self.ok = None            # the last call answered (None: none made yet)
        self.error = None
        self.stopped = threading.Event()
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self.run, name='board-watch', daemon=True)
        self.thread.start()
        return self

    def alive(self):
        return bool(self.thread and self.thread.is_alive())

    def once(self):
        """One held call. -> True when the stamp moved (or the service answered again after a gap): rung."""
        try:
            stamp = self.port.watch(self.stamp, self.hold_s if self.ok else 0)   # the first look answers at once
        except Exception as e:      # no service, a restart in between: the tick waits for it too
            self.ok, self.error = False, repr(e)[:200]
            self.stopped.wait(self.retry_s)
            return False
        back = self.ok is False
        self.ok, self.error = True, None
        if stamp != self.stamp or back:
            self.stamp = stamp
            self.changes += 1
            self.notify()
            for fn in list(_SUBS.get(_key(self.fdir)) or ()):    # R15621: the proposer thread
                try:
                    fn()
                except Exception:
                    pass
            return True
        return False

    def run(self):
        while not self.stopped.is_set():
            self.once()

    def stop(self):
        self.stopped.set()


def start(fdir, **kw):
    """The run loop's: start the family's watch thread (once per process). -> the Watcher."""
    with _LOCK:
        w = _WATCHERS.get(_key(fdir))
        if w is None or not w.alive():
            w = _WATCHERS[_key(fdir)] = Watcher(fdir, **kw).start()
        return w


def subscribe(fdir, fn):
    """R15621: also call `fn()` (no arguments, must not block) on each board change the watch hears: the proposer
    thread's wake (daemon/proposer.py), so a new card's proposal does not wait for the run loop's tick."""
    with _LOCK:
        subs = _SUBS.setdefault(_key(fdir), [])
        if fn not in subs:
            subs.append(fn)


def unsubscribe(fdir, fn):
    with _LOCK:
        subs = _SUBS.get(_key(fdir)) or []
        if fn in subs:
            subs.remove(fn)


def token(fdir):
    """-> how many board changes the watch thread heard (0: no watch, or no answer yet); only grows."""
    w = _WATCHERS.get(_key(fdir))
    return w.changes if w is not None else 0


def reader(fdir):
    """-> a callable for cli._between_ticks' board token (the watch's seq)."""
    return lambda: token(fdir)


def check(fdir):
    """The watchdog wake's self-check (core.Tick.selfcheck). -> what was wrong ('' when nothing): a watch thread
    that died is started again; a service that does not answer is reported (the tick waits for it already)."""
    w = _WATCHERS.get(_key(fdir))
    if w is None:
        return ''           # no run loop in this process (`daemon tick`, tests)
    if not w.alive() and not w.stopped.is_set():
        with _LOCK:
            nw = _WATCHERS[_key(fdir)] = Watcher(w.fdir, port=w.port, hold_s=w.hold_s, retry_s=w.retry_s,
                                                 notify=w.notify)
            nw.stamp, nw.changes = w.stamp, w.changes
            nw.start()
        return 'board watch thread was not running: started again'
    if w.ok is False:
        return f'board watch: the board service does not answer ({w.error})'
    return ''


def stop(fdir):
    with _LOCK:
        w = _WATCHERS.pop(_key(fdir), None)
    if w is not None:
        w.stop()
