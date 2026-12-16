"""The console's board connection (R14993, R14510-1): one per family the console shows; nothing in the console
opens a family's `_board` to read it.

  Conn.view(what, etag=None, token=None, remote=False, **args) -> (etag, value or None (304), now)
      a board view of the board service (brickyard.boardview, POST /api/member/view): Tasks, Alerts, a card, titles,
      route, workloads, power, the picker's number. Own family: this machine's board service (boardclient.find_service:
      its record, else a sibling family's) with the family's owner token (members.owner_token). `token` = a member's
      token the console got from outside (the host console answering a member): the service cuts the view to the
      memberview whitelist for them.
  Conn.mirror() -> Mirror: the cards (and recent events) of the board as the service sends them to the owner's
      executor (/api/member/items {since}, only what changed), for what only this machine knows -- Sessions, attach,
      steps, the overview of its instances (ui/views_snapshot.Snapshot(board=mirror)). The owner token only.

  Conn.board() -> the write handle (R14994, R14510-2): every board write of the console (ui/actions: a task, a
      Quote, an answer, Cancel, Mark read, Route, Assign, a Playbook card, the done items of Goal / preferences /
      memory edits) goes to the same service with the owner token as one owner call (boardclient.SvcBoard,
      memberwork.board_call), its refusals the board's own (409 Conflict). A member's write through the host
      console is still the host console's (it named the member from the token: trigger.member, reader member:<name>).
  for_family(fdir) -> the connection the console App of `fdir` registered (App.conn), else one made for the
      family alone (ui.actions called with no console, tests): ui/actions takes its cards from its mirror.

  Conn.watch(since, hold_s) -> the board's change stamp (R14997, /api/member/watch, held while unchanged): the
      console's change subscription (ui/push.py).
  Conn.peek() -> {stamp, last_used} (R15248): the unheld watch, what the family picker stamps and sorts with.

R15248 (R14993-C) closed the rest: the family list is control.common.is_family (one stat), Rename's open-task count
is /api/member/list, the daily mark sweep's alive/ half is the owner call retire_alive, the git service's cards come
from the mirror, /api/state's cache is keyed by the service's state ETag. Only ui/demo.py makes a Board (it builds a
new demo board, as `ab init` does).

The shared board a member's console joined: HostConn(fdir), the same watch() / view() sent to the host's address
with the member token (R14997: the subscription and the shared summary; R15247: every read of the shared board,
ui/server Families.shared_state / shared_view). Its network trouble is a ConnError 502 whose reason is a
sharedproxy.MESSAGES key, its message that key's plain sentence and `detail` the raw error.

No service recorded, or it does not answer: ConnError (http 503, reason 'service_off') with a plain sentence; never a
fall back to reading the board files (the page shows the board cannot be reached).

AB_BOARD_TRANSPORT=inproc (tests, tests/conftest.py): the same calls answered in this process by the service's code
(boardview.FamilyViews with the console App's clock, runtime and process table; memberwork.handle for the mirror),
values put through JSON as over the wire.
"""
import http.client
import json
import os
import threading

from .. import boardclient, boardview, members, memberwork

TIMEOUT_S = 60
EVENTS_KEEP_S = 2 * 86400     # the mirror keeps this much of the newest events (Sessions' 24 h counts, last activity)
MESSAGES = {
    'service_off': "This machine's board service is not running (or not answering), so the console cannot read "
                   "the board. The daemon starts it on its next tick; or start it: "
                   "`python -m brickyard.boardsvc --family-dir <the console's family>`.",
}


class ConnError(members.MemberError):
    """The board cannot be read through the connection: `http` the status for the page, `reason` a MESSAGES key
    (None: the service's own refusal, its message as is), `detail` the raw error behind the plain sentence."""

    def __init__(self, msg, http=503, reason=None, detail=None):
        super().__init__(msg, http)
        self.reason = reason
        self.detail = detail

    def reply(self):
        """-> the page's JSON body: {error, reason?, detail?} (R10564-4: one plain sentence, the raw error apart)."""
        out = {'error': str(self)}
        if self.reason:
            out['reason'] = self.reason
        if self.detail:
            out['detail'] = self.detail
        return out


def _wire(v):
    return json.loads(json.dumps(boardview_jsonable(v), ensure_ascii=False))


def boardview_jsonable(v):
    from ..boardsvc import jsonable
    return jsonable(v)


class Conn:
    """The board connection of `app` (ui.server.App: fdir, now, runtime, proc_table)."""

    def __init__(self, app):
        self.app = app
        self.fdir = app.fdir
        self._views = None            # inproc: this process's FamilyViews
        self._mirror = None
        self.lock = threading.Lock()
        self.took = {}                # R15779: the parts of the service's last state build it sent (boardview.Laps)

    # ---------------------------------------------------------------- transport
    def _local_views(self):
        if self._views is None:
            app = self.app
            self._views = boardview.FamilyViews(
                self.fdir, app.now, runtime=app.runtime,
                proc_table=lambda: app.proc_table() if app.proc_table else None)
        return self._views

    def _post(self, path, body, token=None, remote=False):
        """-> (status, reply dict or {}) of one call to this machine's board service."""
        from ..control.common import paths
        found = boardclient.find_service(self.fdir)
        if not found:
            raise ConnError(MESSAGES['service_off'] + ' (no _runtime/boardsvc.json in this family or beside it)',
                            503, 'service_off')
        rec = found[0]
        data = json.dumps(dict(body, api=memberwork.API_VERSION, family=paths(self.fdir)['name']),
                          ensure_ascii=False).encode('utf-8')
        headers = {'Content-Type': 'application/json', 'X-AB-UI': '1',
                   'Authorization': 'Bearer ' + (token or members.owner_token(self.fdir)),
                   'X-AB-Forwarded': 'other' if remote else 'local'}      # reqroute.ROUTES; only an owner's token cares
        conn = http.client.HTTPConnection('127.0.0.1', int(rec['port']), timeout=TIMEOUT_S)
        try:
            conn.request('POST', path, body=data, headers=headers)
            r = conn.getresponse()
            status, raw, took = r.status, r.read(), r.getheader(boardview.TOOK_HEADER)
        except (OSError, http.client.HTTPException) as e:
            raise ConnError(f"{MESSAGES['service_off']} (port {rec['port']}: {e})", 503, 'service_off') from None
        finally:
            conn.close()
        if status == 304:     # R15779: the state build's parts ride in a header (no body)
            try:
                return 304, {'took': json.loads(took)} if took else {}
            except ValueError:
                return 304, {}
        try:
            reply = json.loads(raw or b'{}')
        except ValueError:
            reply = {'error': raw[:300].decode('utf-8', 'replace')}
        if status != 200:
            raise ConnError(reply.get('error') or f'http {status} from the board service', status)
        return 200, reply

    # ---------------------------------------------------------------- views
    def view(self, what, etag=None, token=None, remote=False, **args):
        body = dict(args, what=what)
        if etag:
            body['etag'] = etag
        if boardclient.inproc():
            from ..boardsvc import who
            member = who(self.fdir, token, 'other' if remote else 'local') if token else members.OWNER
            got = self._local_views().view(member, _wire(body))
            tag, value, now = got
            if what == 'state':
                self.took = dict(self._local_views().took)
            return tag, (None if value is None else _wire(value)), now
        status, reply = self._post(boardview.VIEW_PATH, body, token, remote)
        if what == 'state':
            self.took = reply.get('took') or {}
        if status == 304:
            return etag, None, None
        return reply.get('etag'), reply.get('value'), reply.get('now')

    def call(self, path, body):
        """One owner call (/api/member/items, /api/member/call) -> its reply dict."""
        if boardclient.inproc():
            return _wire(memberwork.handle(path, self.fdir, members.OWNER,
                                           _wire(dict(body, api=memberwork.API_VERSION))))
        return self._post(path, body)[1]

    def watch(self, since=None, hold_s=0):
        """R14997 (R14510-3): /api/member/watch -> the board's change stamp; held up to hold_s while it is still
        `since` (ui/push.py's subscription). Raises ConnError when the service is not there."""
        return self._watch({'since': since, 'hold_s': hold_s} if hold_s else {}).get('stamp')

    def peek(self):
        """R15248 (R14993-C): the unheld /api/member/watch reply, {stamp, last_used}: has the board moved, and when
        was it last used (Families: the picker's order and its counts' signature). Raises ConnError as watch()."""
        return self._watch({})

    def _watch(self, body):
        if boardclient.inproc():
            from ..boardsvc import answer
            return _wire(answer('/api/member/watch', self.fdir, members.OWNER,
                                _wire(dict(body, api=memberwork.API_VERSION)), self.lock))
        return self._post('/api/member/watch', body)[1]

    def owner_call(self, method, *args):
        return self.call('/api/member/call', {'method': method, 'args': list(args), 'kwargs': {}}).get('value')

    def mirror(self):
        with self.lock:
            if self._mirror is None:
                self._mirror = Mirror(self)
            return self._mirror

    def board(self):
        """R14994: the write handle (module doc): the Board methods the console writes with, each one owner call."""
        from ..control.common import paths
        return boardclient.SvcBoard(paths(self.fdir)['board'])


class HostConn:
    """R14997: the connection of a shared board this console's family `fdir` joined (sharedproxy.target: the host's
    address, the member token, the host's family): the same calls as Conn (watch, view) sent to the host console,
    which forwards /api/member/* to its board service. Network trouble -> ConnError 502 with reason = a
    sharedproxy.MESSAGES key; the host's own refusal (its service down: 503) keeps the host's status. R15247: the
    shared board's reads use it (sharedproxy.forward keeps the writes)."""

    def __init__(self, fdir, opener=None):
        self.fdir = os.path.abspath(fdir)
        self.opener = opener          # tests: urllib.request.urlopen's stand-in

    def _post(self, path, body, timeout=None):
        import urllib.error
        import urllib.request
        from . import sharedproxy
        url, token, host_family = sharedproxy.target(self.fdir)
        body = dict(body, api=memberwork.API_VERSION)
        if host_family:
            body['family'] = host_family
        req = urllib.request.Request(url + path, data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
                                     method='POST', headers={'Authorization': 'Bearer ' + token, 'X-AB-Member': '1',
                                                             'X-AB-UI': '1', 'Content-Type': 'application/json'})
        try:
            with (self.opener or urllib.request.urlopen)(req, timeout=timeout or sharedproxy.TIMEOUT) as r:
                status, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            with e:
                status, raw = e.code, e.read()
        except (OSError, ValueError) as e:      # URLError, timeout, refused, DNS (Funnel off)
            why = getattr(e, 'reason', None) or e
            key = sharedproxy.cause(why)
            raise ConnError(sharedproxy.MESSAGES[key], 502, key, str(why)) from None
        if status == 304:
            return 304, {}
        try:   # an empty body is no answer of the host console (it always sends {"error": ...} with a refusal)
            reply = json.loads(raw) if raw else ({} if status == 200 else None)
        except ValueError:
            reply = None
        if status != 200:
            if not isinstance(reply, dict):     # not the host console's answer: Funnel found nothing behind it
                raise ConnError(sharedproxy.MESSAGES['console_off'], 502, 'console_off', f'HTTP {status} from Funnel')
            # the host console's bare 404 ('not found': it has no such route) = an older host; a 404 a view itself
            # sends (no card R12 on this board) is the view's own answer
            reason = 'service_off' if status == 503 else (
                'old_host' if status == 404 and reply.get('error') == 'not found' else None)
            msg = sharedproxy.MESSAGES[reason] if reason else (reply.get('error') or f'HTTP {status} from the host')
            raise ConnError(msg, status, reason, reply.get('error') if reason else None)
        return 200, reply if isinstance(reply, dict) else {}

    def watch(self, since=None, hold_s=0):
        body = {'since': since, 'hold_s': hold_s} if hold_s else {}
        from . import sharedproxy
        return self._post('/api/member/watch', body, timeout=hold_s + sharedproxy.TIMEOUT)[1].get('stamp')

    def view(self, what, etag=None, **args):
        body = dict(args, what=what)
        if etag:
            body['etag'] = etag
        status, reply = self._post(boardview.VIEW_PATH, body)
        if status == 304:
            return etag, None, None
        return reply.get('etag'), reply.get('value'), reply.get('now')


class _Alone:
    """What Conn needs of an App when there is none (for_family): the family dir and no clock of its own."""

    def __init__(self, fdir):
        self.fdir = os.path.abspath(fdir)
        self.now = None
        self.runtime = None
        self.proc_table = None


_CONNS = {}
_CONNS_LOCK = threading.Lock()


def _key(fdir):
    return os.path.normcase(os.path.abspath(fdir))


def register(conn):
    """App.conn: the console's connection of its family is the one ui/actions uses (one mirror per family)."""
    with _CONNS_LOCK:
        _CONNS[_key(conn.fdir)] = conn
    return conn


def for_family(fdir):
    with _CONNS_LOCK:
        c = _CONNS.get(_key(fdir))
        if c is None:
            c = _CONNS[_key(fdir)] = Conn(_Alone(fdir))
        return c


class Mirror:
    """The owner's cards of one board as the service last sent them (module doc). load() asks only for what changed
    after the last reply's seq. A claim whose lease ran out with no event stays as last sent until its card moves
    (the service's Tasks show the board's own fold)."""

    def __init__(self, conn):
        self.conn = conn
        self.seq = 0
        self.items = {}
        self.events = []
        self.lock = threading.Lock()

    def load(self, now=None):
        with self.lock:
            got = self.conn.call('/api/member/items', {'since': self.seq})
            seq = int(got.get('seq') or 0)
            if seq < self.seq:            # a new board under the same name: start over
                self.seq, self.items, self.events = 0, {}, []
                got = self.conn.call('/api/member/items', {'since': 0})
                seq = int(got.get('seq') or 0)
            rows = got.get('items') or []
            rows = rows.values() if isinstance(rows, dict) else rows
            self.items.update({r['id']: r for r in rows})
            new = sorted((e for e in got.get('events') or () if (e.get('seq') or 0) > self.seq),
                         key=lambda e: e.get('seq') or 0)
            evs = self.events + new
            if evs:
                floor = (evs[-1].get('t') or 0) - EVENTS_KEEP_S
                evs = [e for e in evs if (e.get('t') or 0) >= floor]
            self.events = evs
            self.seq = max(self.seq, seq)
            # each request gets its own copies: the views may add fields to a card
            return list(self.events), {k: dict(v) for k, v in self.items.items()}

    def alive(self):
        return dict(self.conn.owner_call('alive') or {})

    def archived_events(self, item_id):
        return list(self.conn.owner_call('archived_events', item_id) or [])
