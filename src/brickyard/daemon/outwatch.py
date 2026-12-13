"""R14997 (R14510-3, R14493 point 1): the executor tells this machine's console when a running turn wrote more
output, so an open attach drawer follows the turn instead of standing where it was when it was opened.

An instance's turn writes its output straight into the files its runtime adapter named in the instance's handle
(`out`, and `log` for the ACP adapter: the child's stdout, the transcript the steps view reads); no process of
brickyard sees those writes. So one thread of the executor (`daemon run`, `daemon executor`) looks, while a turn is
running, at the size and time of those files every POLL_S, and when one moved it writes the instances' stamps to
_runtime/STAMP_DIR/STAMP_FILE and rings the console (wakeup.ring_console). The file sits in a folder of its own and
is rewritten in place: the console's state signature (boardview.state_sig) stats only the top of _runtime, so an
output change wakes the attach drawer alone, not a rebuild of the page's whole state. The console compares the files' stamps
(read_stamp, ui/push.py) and tells the open pages `{"output": true}`; the page reads its attach drawer again.

With no turn running it reads only the registry (instances.json), every IDLE_S, for a turn that started. Nothing of the
output goes anywhere: the console reads the files of this machine (R14454: an instance's live output stays on the
machine that runs it).
"""
import json
import os
import threading

from .registry import Registry, runtime_dir

STAMP_DIR, STAMP_FILE = 'outwatch', 'stamp.json'
POLL_S = 1.0      # a turn's files are looked at this often while it runs
IDLE_S = 5.0      # with no turn running: how often the registry is looked at for a new one


def stamp_path(fdir):
    return os.path.join(runtime_dir(fdir), STAMP_DIR, STAMP_FILE)


def read_stamp(fdir):
    """-> (mtime_ns, size) of the family's output stamp file, None when there is none (the console's signature)."""
    try:
        st = os.stat(stamp_path(fdir))
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None


def _stat(path):
    try:
        st = os.stat(path)
        return [st.st_mtime_ns, st.st_size]
    except (OSError, TypeError, ValueError):
        return None


def running_outputs(fdir):
    """-> {instance: {turn n, file: [mtime_ns, size]}} of the instances whose turn is running now."""
    out = {}
    for rec in Registry(fdir).active():
        turn = rec.get('turn') or {}
        if not turn.get('running'):
            continue
        h = rec.get('handle') or {}
        files = {k: _stat(h.get(k)) for k in ('out', 'log') if h.get(k)}
        out[rec['id']] = {'n': turn.get('n'), 'files': files}
    return out


class Watcher:
    """look() once per step; start() runs it on a thread until stop()."""

    def __init__(self, fdir, ring=None):
        self.fdir = os.path.abspath(fdir)
        self.last = None
        self.ring = ring
        self.stopped = threading.Event()

    def look(self):
        """-> True when the running turns' output moved since the last look (the stamp written, the console rung)."""
        now = running_outputs(self.fdir)
        if self.last is None or now == self.last:     # the first look only learns where the turns stand
            self.last = now
            return False
        self.last = now
        path = stamp_path(self.fdir)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as fh:     # in place: no new entry in the folder (module doc)
            fh.write(json.dumps(now, sort_keys=True) + '\n')
        if self.ring is not None:
            self.ring()
        else:
            from .. import wakeup
            wakeup.ring_console(runtime_dir(self.fdir))
        return True

    def _run(self):
        while not self.stopped.is_set():
            try:
                self.look()
            except Exception:     # a registry being rewritten: the next look
                pass
            self.stopped.wait(POLL_S if self.last else IDLE_S)

    def start(self):
        threading.Thread(target=self._run, name='outwatch', daemon=True).start()
        return self

    def stop(self):
        self.stopped.set()
