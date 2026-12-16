"""The owner's `ab` and file-write guards reach the board through the board service (R14784, R14508-4; Q17 a, R14464).

On the owner's machine `ab` (cli.py, handoff.py, publish.py, `ab plan knowledge near|hints`) and the instances'
file-write guards (modifyguard, causegate) no longer open `<family>/_board`: they hold an SvcBoard, which has the
Board methods they call and sends each one to the family's board service (boardsvc, R14782) with the family's owner
token (members.owner_token): POST /api/member/call {family, method, args, kwargs} -> {value}. The service runs the
same method on its Board (memberwork.board_call), so what `ab` checks before a call, prints after it and the exit
codes stay as they were (a refusal comes back with the board's own message: 409 -> exit 3, 404 -> 4, 400 -> 2).

Which service: the record `_runtime/boardsvc.json` of the board's family, else of a sibling family in the same
folder (one console, and its service, serves every family beside it: ui.server.board_families). No record, or the
service does not answer: ServiceError (exit 5) saying so and how to start it; never a silent fall back to reading the
board files (a guard alone lets the write through then, as it does when a board cannot be read).

AB_BOARD_TRANSPORT=inproc (tests only, tests/conftest.py): the same calls, the arguments and values put through
JSON as over the wire, answered in this process by memberwork.board_call on Board(root); a test board need not be a
family's `_board` and AB_NOW (the test clock) still holds.

R14986 (step three, R14509): the global modules go through it too -- `ab compact`, reconcile (its analysis reads
the whole board each round: SvcBoard.scan sends only the events after the ones this process already holds, plus the
fold), plan upkeep and knowstale's cards, spechook, `ab plan show|run|reflect|knowledge stale|audit` and knowaudit.
A caller with its own clock (reconcile's `now`) passes it: every call carries `at`, the time the service's Board
writes and folds with. No service: ServiceError (exit 5); the daemon's tick skips reconcile that round and logs it.

Still opening the board files themselves, and why:
  `ab init`, planinit (`ab plan init|adopt`)   make a board before any service can serve it
  the board service process (boardsvc, memberwork._board, boardview's views)
                                                the one that serves them; a card's result reaching its
                                                origin family's board (Board._deliver_result -> peer_board) is
                                                written there directly when this process is that family's service
  the console's demo builder (ui/demo.py)       makes a new demo board (R15248: the rest of ui/ goes through
                                                the service, ui/boardconn)

R14985 (R14509's first child): the daemon's tick, its head thread, loaded, selfrestart, cli notices and the
watchdog go through the service too (daemon/boardport.owner_port, the owner token).

R15349: the cross-family counts (famcount.Families: count: gates, recheck figures, guardrails) read every family's
board through that family's service (famcount.served_board_records: find_service, the owner call board_records); a
family whose service is not there is named in the count's errors, its files are not read instead. The daemon's tick
starts the service with no console too (core_console.board_service / service_home).
Not the board itself, so still read and written in place: the files reconcile and plan upkeep keep in the _board
folder for themselves (proposals, locks, upkeep state); `cli.py` and `board.py` only check that a family's
board.jsonl exists (is it a family), as famcount.family_dirs does.
"""
import json
import os
import time

from .board import Board
from .board_base import BoardError, Conflict

TRANSPORT_ENV = 'AB_BOARD_TRANSPORT'
TIMEOUT_S = 120
READS = frozenset(('fold', 'view', 'select', 'last_seq', 'exists', 'guard', 'scan'))   # the rest may write: drop the memo
GUARD_TTL_S = 3.0      # one Edit asks twice (modify guard, cause gate): one call serves both (as remote.GUARD_TTL_S)


class ServiceError(BoardError):
    """The board service is not recorded or does not answer (exit 5, as remote mode's unreachable host)."""
    code = 5


def inproc():
    return (os.environ.get(TRANSPORT_ENV) or '').strip().lower() == 'inproc'


def family_dir(root):
    return os.path.dirname(os.path.abspath(root))


def find_service(fdir):
    """-> (record, the family dir whose record it is) of the board service that serves family `fdir`: its own
    record, else a sibling family's (the console of that folder serves them all). None when none is recorded."""
    from . import boardsvc
    rec = boardsvc.read_record(fdir)
    if rec:
        return rec, fdir
    parent = os.path.dirname(os.path.abspath(fdir))
    try:
        names = sorted(os.listdir(parent))
    except OSError:
        return None
    for n in names:
        d = os.path.join(parent, n)
        if os.path.normcase(d) == os.path.normcase(os.path.abspath(fdir)) or '--' in n:
            continue
        if os.path.isfile(boardsvc.record_path(d)):
            rec = boardsvc.read_record(d)
            if rec:
                return rec, d
    return None


def _start_hint(fdir):
    return ('start it: `python -m brickyard.boardsvc --family-dir <the family whose console serves this one>` '
            '(the daemon\'s tick and watchdog start it while the console runs)')


def post(fdir, path, body, timeout=TIMEOUT_S):
    """POST one board-service call for family `fdir` with its owner token -> the reply dict. A refusal raises the
    board's error (Conflict on 409, BoardError with the matching exit code otherwise); no service: ServiceError."""
    import http.client
    from . import hostrun, members
    from .control.common import paths
    from .memberwork import API_VERSION
    cred = hostrun.current(fdir)       # R16744: an instance working a member's card: its own token, never the owner's
    found = find_service(fdir)
    name = paths(fdir)['name']
    if not found:
        raise ServiceError(f'no board service recorded for family {name} (no _runtime/boardsvc.json in it or '
                             f'beside it): `ab` on this machine goes through it and does not read the board '
                             f'files itself (R14784); {_start_hint(fdir)}')
    rec, home = found
    data = json.dumps(dict(body, api=API_VERSION, family=name), ensure_ascii=False).encode('utf-8')
    headers = {'Content-Type': 'application/json', 'X-AB-UI': '1',
               'Authorization': 'Bearer ' + (cred['token'] if cred else members.owner_token(fdir))}
    conn = http.client.HTTPConnection('127.0.0.1', int(rec['port']), timeout=timeout)
    try:
        conn.request('POST', path, body=data, headers=headers)
        r = conn.getresponse()
        status, raw = r.status, r.read()
    except (OSError, http.client.HTTPException) as e:
        raise ServiceError(f'the board service of {os.path.basename(home)} (port {rec["port"]}, pid {rec.get("pid")}) '
                             f'does not answer ({e}): `ab` on this machine goes through it and does not read the '
                             f'board files itself (R14784); {_start_hint(fdir)}') from None
    finally:
        conn.close()
    try:
        reply = json.loads(raw or b'{}')
    except ValueError:
        reply = {'error': raw[:300].decode('utf-8', 'replace')}
    if status == 200:
        return reply
    msg = reply.get('error') or f'http {status}'
    if status == 400 and msg.startswith('method: one of'):
        # R14986: a service still on older code (its launcher restarts it on the new code by itself): not answered
        raise ServiceError(f'the board service of {os.path.basename(home)} (pid {rec.get("pid")}) does not know '
                           f'{body.get("method")!r} yet (older code; it restarts on new code by itself): {msg}')
    if status == 409:
        raise Conflict(msg)
    e = BoardError(msg)
    e.code = {400: 2}.get(status, 4)
    raise e


def _wire(v):
    """A value as it comes out of JSON (what the HTTP transport gives)."""
    from .boardsvc import jsonable
    return json.loads(json.dumps(jsonable(v), ensure_ascii=False))


def call(root, method, *args, **kwargs):
    """One owner call on the board at `root` -> its value (memberwork.board_call on the service's Board)."""
    return call_at(root, None, method, args, kwargs)


def call_at(root, at, method, args=(), kwargs=None):
    """call() with the time the service's Board takes as its clock for this call (None: its own)."""
    kwargs = kwargs or {}
    if inproc():
        from . import memberwork
        from . import hostrun
        from .board import Board
        cred = hostrun.current(family_dir(root))
        b = Board(root, shared=True)
        if cred:
            return _wire(hostrun.call(b, cred, method, _wire(list(args)), _wire(kwargs)))
        return _wire(memberwork.board_call(b, method, _wire(list(args)), _wire(kwargs), at=at))
    body = {'method': method, 'args': _wire(list(args)), 'kwargs': _wire(kwargs)}
    if at is not None:
        body['at'] = float(at)
    return post(family_dir(root), '/api/member/call', body).get('value')


_EVENTS = {}     # R14986: normcase(root) -> the board's events this process holds (SvcBoard.scan sends the rest)
_SNAPS = {}      # R14986: normcase(root) -> (snapshot last_seq, its items) this process holds


class _HeldBoard(Board):
    """Board.fold on what the service sent (SvcBoard.scan): its snapshot and alive/ marks. Nothing else of a Board
    is set up, so nothing here can reach the board files."""

    def __init__(self, root, clock, snap, alive):      # not Board.__init__: no file paths
        self.root, self.clock = root, clock
        self._snap, self._alive = snap, alive

    def snapshot(self):
        return self._snap

    def alive(self):
        return dict(self._alive)

    def events(self):
        raise BoardError('a held board folds only the events it is given (SvcBoard.scan)')


class SvcBoard:
    """The Board of `root` as the owner's `ab` uses it, every call answered by the board service. fold() is kept
    until this object writes (one `ab` command reads the board several times between its writes). `clock`
    (R14986): the caller's time (reconcile's `now`), sent with every call as the service Board's clock."""

    def __init__(self, root, clock=None):
        from .board_base import _clock
        self.root = os.path.abspath(root)
        self.clock = clock or _clock
        self._at = clock
        self._items = None

    def _call(self, method, *args, **kwargs):
        if method not in READS:
            self._items = None
        return call_at(self.root, self._at() if self._at else None, method, args, kwargs)

    def scan(self, now=None, items=True):
        """-> (events, folded items at `now`, or None without items): Board.events + Board.fold in one call. What
        this process already holds of this board is not sent again (memberwork._owner_scan: the events after those
        it holds, all of them again when the log no longer starts with them, e.g. after a compaction; the snapshot
        only when it changed); the fold runs here, on what came (Board.fold, _HeldBoard)."""
        key = os.path.normcase(self.root)
        have = _EVENTS.get(key) or []
        snap = _SNAPS.get(key)
        got = self._call('scan', n=len(have), seq=have[-1].get('seq') if have else 0,
                         snap_seq=snap[0] if snap else None, fold=items)
        evs = list(got['events']) if got['reset'] else have + got['events']
        _EVENTS[key] = evs
        if not items:
            return list(evs), None
        if got.get('snap') is not None or not snap:
            snap = _SNAPS[key] = (got.get('snap_seq') or 0, got.get('snap') or {})
        held = _HeldBoard(self.root, self.clock, {'last_seq': snap[0], 'items': snap[1]}, got.get('alive') or {})
        return list(evs), held.fold(evs, now)

    def events(self):
        return self.scan(items=False)[0]

    # ---- reads
    def fold(self, events=None, now=None):
        if events is not None:
            raise TypeError('SvcBoard.fold reads the board on the service (no events here)')
        if now is not None:
            return self._call('fold', now=now)
        if self._items is None:
            self._items = self._call('fold')
        return self._items

    def exists(self):
        return bool(self._call('exists'))

    def last_seq(self):
        return self._call('last_seq')

    def view(self, item_id):
        """-> {'id', 'text' (`ab show` lines), 'item'} of one card, or None when there is none."""
        return self._call('view', item_id)

    def select(self, **filters):
        """-> the cards `ab list` prints, oldest first (memberwork.select_items)."""
        return self._call('select', **filters)

    def inbox(self, workload, instance, advance=True, max_lines=12, max_chars=1500):
        got = self._call('inbox', workload, instance, advance=advance, max_lines=max_lines, max_chars=max_chars)
        return got['lines'], got['stats']

    def check_restarts(self):
        """loaded.check_now on the service (board R331: a restart wait already met at `ab wait`)."""
        return self._call('check_restarts')

    # ---- writes (Board's signatures)
    def touch(self, instance):
        """Renew this instance's leases; never makes a board (memberwork: touch only where one exists)."""
        if instance:
            self._call('touch', instance)

    def drop_alive(self, instance):
        """A handed-off instance is no longer live: its mark under alive/ goes (handoff._retire_alive)."""
        self._call('drop_alive', instance)

    def __getattr__(self, name):
        from .memberwork import OWNER_CALLS
        if name in OWNER_CALLS:
            return lambda *args, **kwargs: self._call(name, *args, **kwargs)
        raise AttributeError(name)


def open_board(root, clock=None):
    """The owner's board handle for `ab` (R14784) and the global modules (R14986): always the service's."""
    return SvcBoard(root, clock=clock)


def _serves(root):
    """True in the board service process that serves the board at `root` (its record names this process)."""
    from . import boardsvc
    if not boardsvc.SERVING:
        return False
    found = find_service(family_dir(root))
    return bool(found) and int(found[0].get('pid') or 0) == os.getpid()


def peer_board(root, clock=None):
    """R14986: another family's board as a Board method reaches it (Board._deliver_result: a card's result to its
    origin card): that family's board service, or the files themselves where this process is that service (or the
    tests' in-process transport)."""
    if inproc() or _serves(root):
        from .board import Board
        return Board(root, clock=clock)
    return SvcBoard(root, clock=clock)


_GUARD_MEMO = {}


def guard(board_dir, instance, clock=time.monotonic):
    """-> {'unauthorized': [ids], 'held': [rows]} of `instance` on the board at `board_dir` (memberwork.guard_rows on
    the service), kept GUARD_TTL_S. Raises BoardError (ServiceError: no service) when it cannot be answered."""
    if inproc():
        return call(board_dir, 'guard', instance)
    key = (os.path.normcase(os.path.abspath(board_dir)), instance)
    hit = _GUARD_MEMO.get(key)
    if hit and clock() - hit[0] < GUARD_TTL_S:
        return hit[1]
    got = call(board_dir, 'guard', instance)
    _GUARD_MEMO[key] = (clock(), got)
    return got
