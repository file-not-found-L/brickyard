"""R14783 (R14508-3): the owner's executor -- the working half of the daemon on the owner's machine, the same code
as a member's (`daemon executor`, core_executor, boardport.RemoteBoard), reaching the board through the board
service (brickyard.boardsvc) with the family's owner token (members.owner_token).

    python -m brickyard.daemon --family-dir <family> executor --owner

Who runs which half: while an owner executor of the family is running (its record, below, names a live process),
the daemon's tick leaves the working half to it (core.Tick.run: clocks.EXECUTOR_STEPS, observe, and the start /
scale proposals); when none runs, the daemon runs that half itself, as before. Both processes keep the same
registry (<family>/_runtime/instances.json); R15612: they no longer share a lock over a whole tick -- the
executor's tick holds the working half's lock (registry.work_lock), the daemon's holds it only while it does that
half itself, and each save merges only what its tick changed into the file (Registry.save), so a tick of one never
overwrites the other's registry changes nor waits for the other's tick, and the switch is one restart: the
instances live on (their records and processes do not change hands; whichever process runs the working half next tick looks after them),
and a card can never be started by both.

Record: _runtime/ownerexec.json {pid, ctime, exe, started_t, argv, cwd, launcher?, head, modules} written when the
executor starts, removed when it exits normally. `head` / `modules` (as daemon.json's, R397) say which code it
loaded: R14811 `restart:daemon` on the owner's machine is met only once the daemon and this executor both run the
commit (headclock.plan_restart_waits, loaded.check_now): a card that changed the starting / waking code (the
executor's) is live only when the executor restarted, and the autorestart of both comes with the same merge.

Start and stop (R14811, as the board service's, boardsvc.ensure): `executor --owner` without --once is a launcher
(launcher.supervise, lock _runtime/ownerexec.launcher.lock) and its child the executor proper, which exits
launcher.RESTART when a file it loaded changed (code_newer) so the launcher starts it on the new code. The daemon's
tick (core_console.board_service) and `daemon start` / the watchdog (watchdog.ensure) start it (ensure) while the
board service runs, the family is not terminated and policy `owner_executor` is on. It stops itself (should_stop)
when the family is terminated (power's shutdown marker; power.terminate also stops it), the policy turns it off, or
no daemon has held run.lock for DAEMON_GONE_S (the owner's machine stopped: the whole family stops; a self-restart
or a watchdog restart of the daemon takes seconds, far below it).

Owner settings (owner_config): the board service's recorded port (boardsvc.read_record; it is new after every
service restart, so RemoteBoard reads it again when the service cannot be reached) and the owner token; `member` =
members.OWNER (RemoteBoard: whole board, instances keep their own names, `assignee` None = the owner's unassigned
cards)."""
import json
import os
import sys
import time

from .registry import runtime_dir


DAEMON_GONE_S = 600.0       # no daemon for this long: the owner executor stops too (should_stop)


def ring(fdir):
    """R15621: wake the family's owner executor now (the daemon's proposer after new start / scale proposals; its
    wake socket is R15611's wakeup.EXECUTOR_PORT_FILE). -> True when a datagram was sent."""
    from .. import wakeup
    return wakeup.ring_executor(runtime_dir(fdir))


def record_path(fdir):
    return os.path.join(runtime_dir(fdir), 'ownerexec.json')


def log_path(fdir):
    return os.path.join(runtime_dir(fdir), 'ownerexec.log')


def launcher_lock(fdir):
    return os.path.join(runtime_dir(fdir), 'ownerexec.launcher.lock')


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
    from .loaded import current_head, loaded_files       # R14811: the code it runs (restart:daemon, code_newer)
    try:
        rec['head'] = current_head()
    except Exception:
        pass
    rec['modules'] = loaded_files()
    save_record(fdir, rec)
    return rec


def save_record(fdir, rec):
    from ..control.common import atomic_write
    os.makedirs(runtime_dir(fdir), exist_ok=True)
    atomic_write(record_path(fdir), json.dumps(rec, ensure_ascii=False, indent=1) + '\n')


def alive(rec):
    """-> True when the recorded executor process itself runs (not only its launcher)."""
    from ..procs import same_process
    return bool(rec) and bool(same_process(rec.get('pid'), rec.get('ctime'), rec.get('exe')))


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
    rec = boardsvc.read_record(service_home(fdir))
    if not rec:
        raise ValueError(f'no board service recorded for {fdir} (python -m brickyard.boardsvc --family-dir ...)')
    return {'url': f'http://127.0.0.1:{int(rec["port"])}', 'family': paths(fdir)['name'],
            'token': members.owner_token(fdir), 'member': members.OWNER, 'fdir': fdir}


# ---------------------------------------------------------------- R14811: start, keep, stop

def service_home(fdir):
    """-> the family dir whose board service serves `fdir`: the home of the console that serves it (one console and
    one board service serve a home family and its siblings, console.find_record), else `fdir` itself."""
    from . import console
    fdir = os.path.abspath(fdir)
    return console.home_of(fdir, console.find_record(fdir))


def service_running(fdir):
    from .. import boardsvc
    rec = boardsvc.read_record(service_home(fdir))
    return bool(rec) and (boardsvc.is_running(rec) or _launcher_running(rec))


def _launcher_running(rec):
    from .. import launcher
    return bool(launcher.running(rec))


def enabled(fdir, pol=None):
    """policy `owner_executor` (default on); $AB_OWNEREXEC=off (tests) never."""
    if os.environ.get('AB_OWNEREXEC') == 'off':
        return False
    if pol is None:
        from .policy import load_policy
        pol = load_policy(fdir)
    return bool(pol.get('owner_executor', True))


def command_args(fdir, daemon_rec=None):
    """-> the arguments of `python -m brickyard.daemon ... executor --owner`: the daemon's own global options (its
    daemon.json argv up to the subcommand: --family-dir, --runtime, --runtime-opt; the instances it starts need the
    same runtime), else just --family-dir."""
    if daemon_rec is None:
        from . import selfrestart
        daemon_rec = selfrestart.read_record(fdir)
    argv = list((daemon_rec or {}).get('argv') or [])
    pre = []
    if 'brickyard.daemon' in argv:
        rest = argv[argv.index('brickyard.daemon') + 1:]
        cut = rest.index('run') if 'run' in rest else len(rest)
        pre = rest[:cut]
    if '--family-dir' not in pre:
        pre = ['--family-dir', os.path.abspath(fdir)] + pre
    return pre + ['executor', '--owner']


def ensure(fdir, spawn=None, pol=None):
    """Start the family's owner executor when it should run and does not. -> (action, message): 'ok' (runs, or
    restarts under its launcher, or started less than watchdog.START_GRACE_S ago), 'start', 'off' (policy / env /
    family terminated: not started), 'wait' (no board service yet: the next tick or watchdog round starts it),
    'gave_up' (R14498: it crashed again after watchdog.CRASH_LIMIT restarts: not started until the console's Start).
    A second launcher exits at once (its lock), so two callers racing start only one."""
    from .. import detach, launcher
    from . import power
    fdir = os.path.abspath(fdir)
    if not enabled(fdir, pol):
        return 'off', 'owner executor off (policy owner_executor)'
    if power.is_shutdown(fdir):
        return 'off', 'family terminated: owner executor not started'
    from . import watchdog
    now = time.time()
    rec = read_record(fdir)
    if rec and alive(rec):
        g = read_gate(fdir)
        if g.get('crashes'):
            watchdog.gate_up(g, now)
            save_gate(fdir, g)
        return 'ok', f'owner executor pid {rec["pid"]}'
    if rec and _launcher_running(rec):
        return 'ok', f'owner executor restarting under its launcher (pid {rec["launcher"]["pid"]})'
    if watchdog.launcher_held(launcher_lock(fdir)):
        return 'ok', 'owner executor starting under its launcher'
    if not service_running(fdir):
        return 'wait', 'owner executor waits for the board service'
    # R14498: a record left behind = it crashed (a normal exit removes it); CRASH_LIMIT restarts in a row, then none
    # until the console's Start (reset_gate). watchdog.ensure posts the reason to the owner once (gate `notified`).
    g = read_gate(fdir)
    step = watchdog.gate_down(g, now, f'pid {rec["pid"]} ended without removing its record' if rec
                              else 'not running')
    if step == 'starting':
        return 'ok', 'owner executor starting'
    if rec is None and step == 'start':
        g['crashes'] = 0          # not running after a normal exit (or never started): a start, not a crash
    save_gate(fdir, g)
    if step in ('give_up', 'gave_up'):
        return 'gave_up', f'owner executor: {watchdog.gave_up_message(g, log_path(fdir))}; Start the family again'
    argv, env, cwd = launcher.module_command('brickyard.daemon', command_args(fdir))
    os.makedirs(runtime_dir(fdir), exist_ok=True)
    pid, how = (spawn or detach.spawn)(argv, log_path(fdir), cwd=cwd, env=env)
    return 'start', (f'owner executor started: pid {pid} ({how})' +
                     (f'; restart {g["crashes"]} of {watchdog.CRASH_LIMIT} after a crash' if rec else ''))


def gate_path(fdir):
    return os.path.join(runtime_dir(fdir), 'ownerexec.gate.json')


def read_gate(fdir):
    from ..control.common import read_json
    g = read_json(gate_path(fdir), None)
    return g if isinstance(g, dict) else {}


def save_gate(fdir, g):
    from ..control.common import write_json
    write_json(gate_path(fdir), g)


def reset_gate(fdir):
    """The console's Start (power.start): a crash streak and a given-up owner executor start over."""
    try:
        os.remove(gate_path(fdir))
    except OSError:
        pass


def stop(fdir, kill=None):
    """Stop the owner executor and its launcher (power.terminate). Its instances' supervisors are spared (they run
    on; the next daemon or executor looks after them). -> (ok, message)."""
    from . import watchdog
    rec = read_record(fdir)
    if not rec or not (alive(rec) or _launcher_running(rec)):
        return True, 'no owner executor running'
    if kill is None:
        def kill(r):
            return watchdog._kill(r, spare=watchdog.resident_pids(fdir))
    if kill(rec):
        drop_record(fdir, rec.get('pid'))
        return True, f'owner executor pid {rec["pid"]} stopped'
    return False, f'owner executor pid {rec["pid"]} could not be stopped'


class Keeper:
    """In the owner executor, between ticks: should it stop (should_stop) or restart on new code (restart_due)?"""

    def __init__(self, fdir, rec, clock=time.time, daemon_held=None):
        self.fdir, self.rec, self.clock = os.path.abspath(fdir), rec, clock
        self.gone_since = None
        self.restarting = False
        if daemon_held is None:
            from .watchdog import lock_held
            daemon_held = lock_held
        self.daemon_held = daemon_held

    def should_stop(self):
        """-> why it should stop now, or None."""
        from . import power
        if power.is_shutdown(self.fdir):
            return 'the family was terminated'
        if not enabled(self.fdir):
            return 'policy owner_executor is off'
        now = self.clock()
        if self.daemon_held(self.fdir):
            self.gone_since = None
        elif self.gone_since is None:
            self.gone_since = now
        elif now - self.gone_since >= DAEMON_GONE_S:
            return f'no daemon for {int(now - self.gone_since)}s'
        return None

    def restart_due(self):
        """-> True when a file this process loaded changed after it started (as the daemon's, selfrestart)."""
        if not self.rec:
            return False
        from .loaded import refresh_modules
        from .selfrestart import code_newer
        try:
            refresh_modules(self.rec, lambda r: save_record(self.fdir, r))
        except OSError:
            pass
        return bool(code_newer(self.rec))
