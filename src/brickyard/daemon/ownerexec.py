"""R14783 (R14508-3): the owner's executor -- the working half of the daemon on the owner's machine, the same code
as a member's (`daemon executor`, core_executor, boardport.RemoteBoard), reaching the board through the board
service (brickyard.boardsvc) with the family's owner token (members.owner_token).

    python -m brickyard.daemon --family-dir <family> executor --owner

Who runs which half: while an owner executor of the family is running (its record, below, names a live process),
the daemon's tick leaves the working half to it (core.Tick.run: clocks.EXECUTOR_STEPS, observe, and the start /
scale proposals); when none runs, the daemon runs that half itself, as before. Both processes keep the same
registry (<family>/_runtime/instances.json) and every tick of either holds the family's daemon.lock (core.tick),
so a tick of one never overwrites the other's registry and the switch is one restart: the instances live on (their
records and processes do not change hands; whichever process runs the working half next tick looks after them),
and a card can never be started by both.

Record: _runtime/ownerexec.json {pid, ctime, exe, started_t, argv, cwd, launcher?} written when the executor
starts, removed when it exits normally.

Owner settings (owner_config): the board service's recorded port (boardsvc.read_record; it is new after every
service restart, so RemoteBoard reads it again when the service cannot be reached) and the owner token; `member` =
members.OWNER (RemoteBoard: whole board, instances keep their own names, `assignee` None = the owner's unassigned
cards)."""
import json
import os
import sys
import time

from .registry import runtime_dir


def record_path(fdir):
    return os.path.join(runtime_dir(fdir), 'ownerexec.json')


def read_record(fdir):
    from ..control.common import read_json
    rec = read_json(record_path(fdir), None)
    return rec if isinstance(rec, dict) and rec.get('pid') else None


def write_record(fdir, argv=None, launcher_pid=None):
    from ..control.common import atomic_write
    from ..procs import proc_ctime, proc_exe
    pid = os.getpid()
    rec = {'pid': pid, 'ctime': proc_ctime(pid), 'exe': proc_exe(pid), 'started_t': time.time(),
           'argv': list(argv or sys.argv), 'cwd': os.getcwd()}
    if launcher_pid:
        from .. import launcher
        rec['launcher'] = launcher.info(launcher_pid)
    os.makedirs(runtime_dir(fdir), exist_ok=True)
    atomic_write(record_path(fdir), json.dumps(rec, ensure_ascii=False, indent=1) + '\n')
    return rec


def drop_record(fdir, pid=None):
    """Remove the record when it is this process's (`pid`, default ours): a successor's is left alone."""
    rec = read_record(fdir)
    if rec and rec.get('pid') == (pid or os.getpid()):
        try:
            os.remove(record_path(fdir))
        except OSError:
            pass


def running(fdir):
    """-> True while the family's owner executor runs (its recorded process, or its launcher restarting it): the
    daemon then leaves the working half to it."""
    rec = read_record(fdir)
    if not rec:
        return False
    from ..procs import same_process
    if same_process(rec.get('pid'), rec.get('ctime'), rec.get('exe')):
        return True
    from .. import launcher
    return bool(rec.get('launcher')) and bool(launcher.running(rec))


def owner_config(fdir):
    """-> the owner executor's RemoteBoard settings {url, family, token, member, fdir}; ValueError when the board
    service is not recorded (not started yet)."""
    from .. import boardsvc, members
    from ..control.common import paths
    fdir = os.path.abspath(fdir)
    rec = boardsvc.read_record(fdir)
    if not rec:
        raise ValueError(f'no board service recorded for {fdir} (python -m brickyard.boardsvc --family-dir ...)')
    return {'url': f'http://127.0.0.1:{int(rec["port"])}', 'family': paths(fdir)['name'],
            'token': members.owner_token(fdir), 'member': members.OWNER, 'fdir': fdir}
