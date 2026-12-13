"""The board service's views (R14993, R14510-1; plan R14488 step three part two): what the console shows that comes
from the board -- Tasks, Alerts (Waiting), one card, titles, route preview, workloads, power, the family picker's
number -- built in the board service's process (boardsvc), which is the one that opens the board files.

    POST /api/member/view {family, what, etag?, ...args} -> 200 {ok, etag, now, value} | 304 (no body: `etag` still
    names what the caller has)

`what` (WHATS):
  state      the board part of the console's /api/state: {family, tasks, waiting, workloads, power}; a member:
             memberview.state's cut (their own Tasks and unread notices, R10192)
  tasks      {page?, offset?, limit?} -> views.tasks (a member's: their reads, memberview.tasks)
  waiting    views.waiting (a member's: questions + their own unread notices)
  card       {id} -> views.card_view (a member's: memberview.card); 404 when there is none
  titles     {ids: [...]} -> {titles}
  route      {text} -> router.route
  workloads  the New task picker's targets (a member's: names only)
  summary    {needs_you, alerts, power}: the picker's number for this reader (Families.picker_count) and power

Who: the caller's token, as every board call (boardsvc.who): the owner's -> everything, a member's -> the memberview
whitelist. The service is on the owner's machine, so a view may read the plan, _status and _runtime as the console
did; only the board files are its alone.

Cache: `state` is kept per family (and per member) while the family's files do not change (state_sig), for at most
STATE_MAX_AGE (what no file shows: the process table, a flag that turns with the clock); a call without `etag` always
builds. ETag = a hash of the value without `now` (R1236: nothing in it moves with the clock), so an unchanged board
answers 304.

The console (ui/boardconn) calls this for its own families with the owner token (members.owner_token) and for a
shared board with the member token through the host's console (which forwards /api/member/* here); in tests
(AB_BOARD_TRANSPORT=inproc) the same code answers in the console's process (boardconn.local_views).
"""
import hashlib
import json
import os
import threading
import time

from . import members

VIEW_PATH = '/api/member/view'
WHATS = ('state', 'tasks', 'waiting', 'card', 'titles', 'route', 'workloads', 'summary')
STATE_MAX_AGE = 5.0


class ViewError(members.MemberError):
    """A view call the service refuses (bad argument 400, no such card 404)."""


def open_board(fdir):
    """The board files of family `fdir`, for the service's own Snapshot (the console never calls this)."""
    from .board import Board
    from .control.common import paths
    return Board(paths(fdir)['board'])


def read_proposals(fdir):
    """R15289: reconcile's recorded proposals (_board/proposals.json) for the service's own Snapshot: the Alerts
    view's approve / reject rows. Read here, in the service's process; the console only gets the built views."""
    from .control.common import paths, read_json
    return read_json(paths(fdir)['proposals'], {}) or {}


def etag_of(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True).encode('utf-8')
    return '"' + hashlib.sha1(raw).hexdigest() + '"'


def state_sig(fdir):
    """R1220: a cheap signature of the files a state is built from: name, mtime and size of what sits directly in
    the family dir, _board/, _board/alive/, _runtime/, _status/ and each _status/<workload>/. Unchanged = a cached
    state may answer (see STATE_MAX_AGE for what it cannot see)."""
    from .control.common import paths
    p = paths(fdir)
    dirs = [fdir, p['board'], os.path.join(p['board'], 'alive'), os.path.join(fdir, '_runtime'), p['status']]
    try:
        dirs += sorted(e.path for e in os.scandir(p['status']) if e.is_dir() and e.name != '_old')
    except OSError:
        pass
    out = []
    for i, d in enumerate(dirs):
        try:
            ents = sorted(os.scandir(d), key=lambda e: e.name)
        except OSError:
            out.append(None)
            continue
        for e in ents:
            try:   # a fresh stat for the few top-level files (a Windows dir entry lags behind an open file); the
                # per-instance mark dirs (hundreds of files) use the listing's own stat
                s = os.stat(e.path) if i in (0, 1, 3) else e.stat()
            except OSError:
                continue
            out.append((e.name, s.st_mtime_ns, s.st_size))
    return tuple(out)


def picker_count(tasks, waiting):
    """R13527: the picker's number for a family = its Tasks' Needs you cards + its Alerts count (waiting.count). The
    two do not overlap (views_waiting lists only unhosted, routed questions). -> (sum, alerts part)."""
    ny = ((tasks or {}).get('counts') or {}).get('needs_you', 0) or 0
    al = (waiting or {}).get('count', 0) or 0
    return ny + al, al


_AUTO = object()


class FamilyViews:
    """The views of one family. `runtime`: the instances' runtime adapter (task cards' last output time); default:
    loaded once from the family's policy as the console does (ui.__main__.load_runtime_for)."""

    def __init__(self, fdir, now=None, runtime=_AUTO, proc_table=None):
        self.fdir = os.path.abspath(fdir)
        self.now = now
        self._runtime = runtime
        self.proc_table = proc_table          # a callable -> ProcTable (tests)
        self.lock = threading.Lock()
        self.cache = {}                       # member or None -> (sig, built at, etag, value, now, build start)

    @property
    def runtime(self):
        if self._runtime is _AUTO:
            try:
                from .ui.__main__ import load_runtime_for
                self._runtime = load_runtime_for(self.fdir)[0]
            except Exception:
                self._runtime = None
        return self._runtime

    def snap(self):
        from .ui import views
        return views.Snapshot(self.fdir, self.now, runtime=self.runtime,
                              proc_table=self.proc_table() if self.proc_table else None)

    def reader(self, member):
        """R10192: (readers entry, joined time) of who is looking: the owner or a member."""
        from .board import reader_of
        if not member or member == members.OWNER:
            return reader_of(None), None
        return reader_of(member), members.joined(self.fdir, member)

    @staticmethod
    def workloads(snap):
        from .ui import router
        return {'targets': [{'name': w['name'], 'kind': w['kind'], 'executor': w['executor'], 'owns': w['owns'],
                             'notes': w['notes']} for w in router.targets(snap.spec)],
                'known': snap.known, 'spec_found': snap.spec['found']}

    # ---------------------------------------------------------------- the views
    def build_state(self, member):
        from .control.common import paths
        from .ui import memberview, views
        snap = self.snap()
        st = {'family': paths(self.fdir)['name'], 'now': snap.now, 'tasks': views.tasks(snap),
              'waiting': views.waiting(snap), 'workloads': self.workloads(snap), 'power': views.power_state(snap)}
        if _owner(member):
            return st
        reader, joined = self.reader(member)
        own = {'tasks': views.tasks(snap, reader=reader, joined=joined),
               'notices': views.orphan_notices(snap, reader, joined)}
        # R15247: the Model / Effort pickers' lists (memberview.PICKER_KEYS) from adapter.json, not views.sessions
        from .ui.views_sessions import picker_lists
        st['sessions'] = {'daemon': picker_lists(snap.dpol)}
        return memberview.state(st, member, own)

    def state(self, member, etag=None):
        """-> (etag, value without `now`, now): built, or the cached one (module doc, Cache)."""
        def build(sig):
            t0 = time.monotonic()
            st = self.build_state(member)
            now = st.pop('now', None)
            tag = etag_of(st)
            end = time.monotonic()
            with self.lock:
                self.cache[member] = (sig, end, tag, st, now, t0)
            return tag, st, now

        sig = state_sig(self.fdir)
        if etag:
            with self.lock:
                c = self.cache.get(member)
            if c and c[0] == sig and time.monotonic() - c[1] < STATE_MAX_AGE:
                return c[2], c[3], (c[4] or 0) + (time.monotonic() - c[5])
        return build(sig)

    def tasks(self, member, body):
        from .ui import memberview, views
        page = body.get('page') or None
        page = views.OLD_PAGES.get(page, page)
        if page is not None and page not in views.FINISHED_READ:
            raise ViewError(f'page must be one of {", ".join(views.FINISHED_READ)}', 400)
        nums = {}
        for k in ('offset', 'limit'):
            v = body.get(k)
            if v is not None:
                if isinstance(v, str) and v.isdigit():
                    v = int(v)
                if not isinstance(v, int) or isinstance(v, bool) or v < 0:
                    raise ViewError(f'{k} must be a whole number', 400)
                nums[k] = v
        reader, joined = self.reader(member)
        got = views.tasks(self.snap(), page=page, reader=reader, joined=joined, **nums)
        return got if _owner(member) else memberview.tasks(got)

    def waiting(self, member):
        from .ui import memberview, views
        snap = self.snap()
        if _owner(member):
            return views.waiting(snap)
        return memberview.waiting(views.waiting(snap), views.orphan_notices(snap, *self.reader(member)))

    def card(self, member, body):
        from .board import ITEM_ID_RE
        from .ui import memberview, views
        cid = str(body.get('id') or '').upper()
        if not ITEM_ID_RE.fullmatch(cid):
            raise ViewError('id must be a card id like R123 or N45', 400)
        v = views.card_view(self.snap(), cid, *self.reader(member))   # R13079: unread is the looker's own
        if v is None:
            raise ViewError(f'no card {cid} on this board', 404)
        return v if _owner(member) else memberview.card(v)

    def titles(self, body):
        from .board import ITEM_ID_RE
        from .ui import views
        ids = body.get('ids') or []
        if isinstance(ids, str):
            ids = ids.split(',')
        ids = [str(i).upper() for i in ids if ITEM_ID_RE.fullmatch(str(i).upper())]
        return views.card_titles(self.snap(), ids) if ids else {'titles': {}}

    def route(self, body):
        from .ui import router
        snap = self.snap()
        return router.route(str(body.get('text') or ''), snap.spec, snap.known, fallback=snap.family)

    def summary(self, member):
        from .ui import memberview, views
        snap = self.snap()
        reader, joined = self.reader(member)
        tasks = views.tasks(snap, reader=reader, joined=joined, counts_only=True)
        waiting = views.waiting(snap)
        if not _owner(member):
            waiting = memberview.waiting(waiting, views.orphan_notices(snap, reader, joined))
        n, al = picker_count(tasks, waiting)
        return {'needs_you': n, 'alerts': al, 'power': views.power_state(snap).get('state')}

    def view(self, member, body):
        """One view call -> (etag, value or None when `etag` still names it, now)."""
        what = body.get('what')
        if what not in WHATS:
            raise ViewError(f'what: one of {", ".join(WHATS)}', 400)
        etag = body.get('etag') or None
        if what == 'state':
            tag, value, now = self.state(member, etag)
        else:
            from .ui import memberview
            if what == 'tasks':
                value = self.tasks(member, body)
            elif what == 'waiting':
                value = self.waiting(member)
            elif what == 'card':
                value = self.card(member, body)
            elif what == 'titles':
                value = self.titles(body)
            elif what == 'route':
                value = self.route(body)
            elif what == 'workloads':
                value = self.workloads(self.snap())
                if not _owner(member):
                    value = memberview.workloads(value)
            else:
                value = self.summary(member)
            tag, now = etag_of(value), _clock(self.now)
        return tag, (None if etag and etag == tag else value), now


def _owner(member):
    return not member or member == members.OWNER


def _clock(now):
    from .control.common import now as real_now
    return real_now() if now is None else float(now)


class Views:
    """The views of every family one service (or one test process) answers: one FamilyViews per family dir,
    built by `factory(fdir)`."""

    def __init__(self, factory=None):
        self.factory = factory or FamilyViews
        self.fams = {}
        self.lock = threading.Lock()

    def family(self, fdir):
        key = os.path.normcase(os.path.abspath(fdir))
        with self.lock:
            if key not in self.fams:
                self.fams[key] = self.factory(fdir)
            return self.fams[key]

    def answer(self, fdir, member, body):
        """-> the reply dict of POST /api/member/view: {etag, now, value} or {etag, unchanged: True} (304)."""
        tag, value, now = self.family(fdir).view(member, body)
        if value is None:
            return {'etag': tag, 'unchanged': True}
        return {'etag': tag, 'now': now, 'value': value}
