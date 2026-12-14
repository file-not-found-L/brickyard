"""R10370-1: what the daemon's main loop is doing right now, for the watchdog and the console.

`_runtime/daemon_step.json` = {pid, step, since, until}: the run loop writes it at the start of every step of a
tick (Tick.timed's names, plus 'tick' before the tick and 'self_restart' after it) and, between ticks, 'idle' with
`until` = when it means to wake. No separate heartbeat thread (R10610): the record only moves when the loop does.

How it is read (R10596):
  - down = no process holds _runtime/run.lock (watchdog.lock_held). Only then is the daemon restarted at once.
  - stuck = the lock is held and the current step has run longer than policy `watchdog_stale` (30m): only then
    does the watchdog stop and restart it. A step running long but under that only shows in the console.
Only the run loop records (enable()): a one-off `tick` from the command line leaves the file alone.

R15724: the owner executor's run loop records the same way into its own file, `_runtime/executor_step.json`
(enable(fdir, EXECUTOR_FILE)), so the console's Daemon card can say what the executor is doing; the watchdog does
not read that one.
"""
import json
import os
import time

from .registry import runtime_dir

FILE = 'daemon_step.json'
EXECUTOR_FILE = 'executor_step.json'
_ON = {}      # family dir -> the file this process's run loop records into (FILE or EXECUTOR_FILE)


def path(fdir, file=FILE):
    return os.path.join(runtime_dir(fdir), file)


def enable(fdir, file=FILE):
    _ON[os.path.abspath(fdir)] = file


def disable(fdir):
    _ON.pop(os.path.abspath(fdir), None)


def mark(fdir, step, until=None, now=None):
    """Record that `step` starts now. No-op unless this process's run loop enabled it; never raises."""
    file = _ON.get(os.path.abspath(fdir))
    if not file:
        return
    t = time.time() if now is None else now
    rec = {'pid': os.getpid(), 'step': step, 'since': t, 'until': until}
    p = path(fdir, file)
    tmp = f'{p}.{os.getpid()}.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(rec, fh)
        os.replace(tmp, p)
    except OSError:
        pass


def read(fdir, file=FILE):
    """-> {pid, step, since, until} or None (never written / unreadable)."""
    try:
        with open(path(fdir, file), encoding='utf-8') as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and isinstance(d.get('since'), (int, float)) and d.get('step') else None
