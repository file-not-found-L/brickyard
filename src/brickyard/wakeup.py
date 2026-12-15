"""R14207 (R14137-3): wake a sleeping daemon directly instead of having it re-read token files every poke_poll.

The daemon's run loop (`daemon/cli.py`) opens a UDP socket on 127.0.0.1 (a free port) and writes the port into
`wake.port` in the directories whose token files it used to poll: the board root (the `poke` token) and the family
runtime dir (`turn_poke`, the console's control files). Whoever advances one of those tokens then calls
`ring(<that dir>)`: one datagram to the port, nothing else. The daemon sleeps in `select` until a datagram comes or
its own deadline (the next due moment, else the hourly safety net) and only then reads the tokens to see what
changed, so the token files stay the truth and a ring is only "look now". A stray datagram only makes the loop
read the tokens and sleep again; a lost one waits for the next ring, due moment or the safety net.

Threads inside the daemon process (a merge train ended, a head plan finished, the cloud push thread, an instance
process exited) call `notify()`: the same datagram to every listener of this process.

Best effort everywhere: `ring` / `notify` never raise and never block (UDP to loopback). A `wake.port` left by a
daemon that died points at a closed port; a datagram there is dropped.

R16111-1 (R16140): "rung and not woken" is judged from two records, not from how long a sleeper slept. Beside each
port file the ringer writes `<base>.rung` = {t, pid} (its last ring, written before the datagram goes, also when
nobody gets it) and the listener writes `<base>.woke` = {t, pid, rung} each time its wait returns (rung or timed
out) and once when it starts listening; `<base>` is the port file's name without `.port` (wake, console.wake,
ownerexec.wake). `unanswered()` compares them; read them with `last_rung` / `last_woke`.
"""
import json
import os
import select
import socket
import threading
import time

PORT_FILE = 'wake.port'
# R14211 (R14137-1): the console listens too, under its own file in the same dirs (and in the member runner's
# home), so one ring reaches both and the open pages learn of a change without asking on a timer
CONSOLE_PORT_FILE = 'console.wake.port'
# R15611 (R15527-1): the owner executor (daemon/ownerexec.py) listens under its own file in the family runtime dir:
# a turn end / instance stop (resident.write_turn_poke) and a console action reach it as they reach the daemon, and
# the daemon rings it alone after each of its ticks (its start / scale proposals, the board events it saw)
EXECUTOR_PORT_FILE = 'ownerexec.wake.port'
EVERYONE = (PORT_FILE, CONSOLE_PORT_FILE, EXECUTOR_PORT_FILE)
HOST = '127.0.0.1'
MSG = b'brickyard-wake'

_LOCK = threading.Lock()
_LISTENERS = []      # this process's open listeners (notify() rings each)


def port_path(d, name=PORT_FILE):
    return os.path.join(os.path.abspath(d), name)


def read_port(d, name=PORT_FILE):
    """-> the port written in `d`/`name` (wake.port), None when none / unreadable."""
    try:
        with open(port_path(d, name), encoding='utf-8') as fh:
            port = int((fh.read().split() or ['0'])[0])
    except (OSError, ValueError):
        return None
    return port if 0 < port < 65536 else None


def _send(port):
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.sendto(MSG, (HOST, port))
        finally:
            s.close()
        return True
    except OSError:
        return False


def ring(d, names=EVERYONE):
    """Wake the listeners whose ports are in `d` (a board root or a family runtime dir): the daemon (wake.port)
    and the console (console.wake.port, R14211). -> True when a datagram was sent (not that anyone got it).
    R16140: each ring of a port file there is recorded first (`<base>.rung`), sent or not."""
    if not d:
        return False
    sent = False
    for name in names:
        port = read_port(d, name)
        if port:
            _record(d, name, RUNG, {})
        sent = (_send(port) if port else False) or sent
    return sent


def ring_console(d):
    """R14211: wake only the console listening in `d` (the daemon after a tick: ringing itself would loop)."""
    return ring(d, (CONSOLE_PORT_FILE,))


def ring_executor(d):
    """R15611: wake only the owner executor listening in `d` (the daemon after its tick)."""
    return ring(d, (EXECUTOR_PORT_FILE,))


def notify():
    """Wake every listener of this process (threads of the daemon itself). -> how many were rung."""
    with _LOCK:
        ports = [x.port for x in _LISTENERS]
    return sum(1 for p in ports if _send(p))


class Listener:
    """The daemon's end (the console's with name=CONSOLE_PORT_FILE, R14211): bound at construction, its port
    written into each of `dirs` (more with `add`). `wait(timeout)` -> True when rung (every queued datagram is
    drained), False when the timeout ran out (None: no timeout). `close()` removes the port files that still hold
    its port."""

    def __init__(self, dirs, name=PORT_FILE):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.name = name
        self.dirs = []
        self.closed = False
        self._rec_lock = threading.Lock()
        try:
            self.sock.bind((HOST, 0))
            self.sock.setblocking(False)
            self.port = self.sock.getsockname()[1]
            self.add(dirs)
        except Exception:
            self.sock.close()
            raise
        with _LOCK:
            _LISTENERS.append(self)

    def add(self, dirs):
        """Write this listener's port into each of `dirs` it has not written yet (or that lost it). R16140: and a
        wake record there (it is awake now), so a ring after it is judged against this process's own wake. Nothing
        once closed: a thread adding while its owner closes it must not write back the port file close removed."""
        with self._rec_lock:
            for d in dirs:
                if self.closed:
                    return
                if not d:
                    continue
                d = os.path.abspath(d)
                if d in self.dirs and read_port(d, self.name) == self.port:
                    continue
                os.makedirs(d, exist_ok=True)
                _record(d, self.name, WOKE, {'rung': False})
                _write(port_path(d, self.name), f'{self.port} {os.getpid()}\n')
                if d not in self.dirs:
                    self.dirs.append(d)

    def wait(self, timeout):
        """R16140: every return (rung or timed out) is a wake, recorded in each of its dirs (`<base>.woke`); none
        once closed (a thread still in wait when its owner closes it writes nothing after)."""
        try:
            r, _, _ = select.select([self.sock], [], [], None if timeout is None else max(0.0, timeout))
        except (OSError, ValueError):
            return False
        if r:
            self.drain()
        with self._rec_lock:
            if not self.closed:
                for d in self.dirs:
                    _record(d, self.name, WOKE, {'rung': bool(r)})
        return bool(r)

    def drain(self):
        n = 0
        while True:
            try:
                self.sock.recvfrom(64)
                n += 1
            except (BlockingIOError, InterruptedError):
                return n
            except OSError:      # Windows: WSAECONNRESET from an ICMP reply; nothing to read
                return n

    def close(self):
        with self._rec_lock:
            self.closed = True
        with _LOCK:
            if self in _LISTENERS:
                _LISTENERS.remove(self)
        for d in self.dirs:
            if read_port(d, self.name) == self.port:
                try:
                    os.remove(port_path(d, self.name))
                except OSError:
                    pass
        try:
            self.sock.close()
        except OSError:
            pass


def _write(path, text):
    tmp = f'{path}.{os.getpid()}.{threading.get_ident()}.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write(text)
    os.replace(tmp, path)


# R16111-1 (R16140): the ring / wake records beside each port file
RUNG = 'rung'
WOKE = 'woke'
WAKE_GRACE_S = 60.0   # rung (or due) this long ago and no later wake = not woken; a woken listener answers in < 1 s


def record_path(d, name=PORT_FILE, kind=RUNG):
    """-> `d`/<base>.<kind>, <base> = the port file name without `.port` (wake.rung, console.wake.woke, ...)."""
    base = name[:-len('.port')] if name.endswith('.port') else name
    return os.path.join(os.path.abspath(d), f'{base}.{kind}')


def _record(d, name, kind, extra, now=None):
    """Write {t, pid, **extra} into record_path; never raises (a record that cannot be written is no ring lost)."""
    rec = dict(extra, t=time.time() if now is None else now, pid=os.getpid())
    try:
        _write(record_path(d, name, kind), json.dumps(rec) + '\n')
    except OSError:
        pass


def _read_record(d, name, kind):
    try:
        with open(record_path(d, name, kind), encoding='utf-8') as fh:
            rec = json.load(fh)
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) and isinstance(rec.get('t'), (int, float)) else None


def last_rung(d, name=PORT_FILE):
    """-> {t, pid} of the last ring of `name` in `d` (pid = the ringer), None when never rung since R16140."""
    return _read_record(d, name, RUNG)


def last_woke(d, name=PORT_FILE):
    """-> {t, pid, rung} of the listener's last wake in `d` (pid = the listener), None when none recorded."""
    return _read_record(d, name, WOKE)


def unanswered(d, now, pid, since=None, until=None, name=PORT_FILE, grace=WAKE_GRACE_S):
    """R16111-1 (R16140): is the listener `pid` (asleep since `since`, meaning to wake by `until`) rung and not
    woken? -> None (no: or it cannot be told) or {'why': 'rung'|'due', 'at': the moment it should have woken}.
    Due = the earlier of: the last ring (not before `since`: a ring during its work wakes it as soon as it sleeps)
    when that is later than its last wake, and `until`. Past due + `grace` with no wake by `pid` after due = not
    woken. Only the records count, never how long it slept; no wake record of `pid` (a listener from before these
    records) -> None."""
    woke = last_woke(d, name)
    if not woke or woke.get('pid') != pid:
        return None
    wt = woke['t']
    due = []
    rung = last_rung(d, name)
    if rung and rung['t'] > wt:
        due.append(('rung', max(rung['t'], since or 0)))
    if isinstance(until, (int, float)) and until > wt:
        due.append(('due', until))
    if not due:
        return None
    why, at = min(due, key=lambda x: x[1])
    return {'why': why, 'at': at} if now - at > grace else None
