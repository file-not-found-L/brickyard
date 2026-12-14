"""R14211 (R14137-1): the open pages learn of a change from the console instead of asking on a timer.

GET /api/events (?family=, a member's token like /api/state) is one long chunked text/event-stream reply. It starts
with `data: {"hello": <console boot>}`, then carries `data: {"changed": true}` when what that page shows may have
changed, `{"runner": true}` when this machine's member runner wrote a different status, `{"output": true}` when a
running turn of an instance on this machine wrote more output (R14997: the attach drawer reads again), and
`{"restart": true}` just before the console stops to restart on new code. R14225 (R14170): right after `hello`, and
after a change only when it moved, `{"summary": {"needs_you": n, "power": state}}` for this reader (what the VS
Code extension's badge and status bar show). On each line the page reads /api/state (conditional: a 304 when
nothing moved) and what it has open (the card, the attach log, the runner card).

R14997 (R14510-3, R14493, R14496): the board's changes come from the board service. For each family a page has
open -- this console's own or a shared board it joined, the same code -- one thread holds a change subscription
(/api/member/watch, held while the board's stamp is unchanged) on that family's board connection: the own family's
is this machine's service with the owner token (boardconn.Conn), a shared board's the host with the member token
(boardconn.HostConn). Every write the service makes (a post, a claim, a done, the console's own actions, which go
through the service since R14994) moves the stamp and the pages get `changed`. The page's `hello` is written only
after that subscription's first call came back: when the service (or the host) cannot be reached the stream
writes `{"down": {"reason", "error"}}` instead (reason: boardconn.MESSAGES / sharedproxy.MESSAGES keys) and ends;
the same line ends the open streams when a held subscription fails later. The page then shows the sentence and
connects again with a growing pause (app.js pushConnect), so a console that cannot reach its service is asked at
most once per pause, not every half second.

What only this machine knows still rings (wakeup.Listener under wakeup.CONSOLE_PORT_FILE, whose port the console
writes into every family's runtime dir, the member runner's home and the executor's folder): a turn end
(resident.py), a console action (server.py), the daemon going idle after a tick, the owner
executor after its tick (it starts / stops the instances, R15719), the runner rewriting status.json,
a join decision stored (members), a running turn's output growing (daemon/outwatch.py), the picker's background
count finishing. On a ring it runs the hooks (a restart request, the module list in console.json) and compares,
for each family a page has open, the cheap signature (boardview.local_sig: this machine's files of the family,
R15248; + Families.picker_sig) with the one it last told; only pages whose family changed get a line. Board
folders are no longer listened in nor looked at: the board's changes are the subscription's.
"""
import json
import os
import sys
import threading
import time

from .. import memberhome, members, wakeup
from ..daemon import outwatch
from ..daemon.registry import runtime_dir
from . import sharedproxy

SETTLE_S = 0.1    # a burst of rings (a post writes the board, its poke, the action's own ring) is looked at once
CLOSE_WAIT_S = 1.0   # close(): how long the open streams get to write their `restart` line
CONNECT_WAIT_S = 35.0   # how long a new page stream waits for its subscription's first answer (connect timeouts: 30 s)


class _Watch:
    """One family's subscription: state connecting | up | down, `why` = {reason, error} once down."""

    def __init__(self):
        self.state = 'connecting'
        self.why = None


class Push:
    HOLD_S = 25       # each held /api/member/watch (memberwork.HOLD_MAX_S)

    def __init__(self, fams, runner_home=None):
        self.fams = fams
        self.cond = threading.Condition()
        self.subs = {}          # family key -> open streams
        self.seen = {}          # family key -> the signature last told
        self.ver = {}           # family key -> changes told so far
        self.watches = {}       # family key -> its running _Watch
        self.sums = {}          # shared key -> the {needs_you, power} the host's summary view last gave (R14225)
        self.runner_ver = 0
        self.runner_sig = None
        self.out_ver = 0        # R14997: running turns' output changes seen so far
        self.out_sig = None
        self.closed = False
        self.listener = None
        self.hooks = []         # called on every ring before looking (restart request, module list)
        self.runner_home = runner_home
        fams.on_counted = self.ring

    # ------------------------------------------------------------ listening
    def executor_dir(self):
        """This machine's member executor folder (its turns' output rings here too), or None."""
        if not self.runner_home:
            return None
        try:
            return memberhome.console_family_dir(memberhome.console_status())
        except Exception:
            return None

    def dirs(self):
        out = [runtime_dir(d) for _, d in self.fams.listing()]
        if self.runner_home and os.path.isdir(self.runner_home):
            out.append(self.runner_home)
        ex = self.executor_dir()
        if ex and os.path.isdir(runtime_dir(ex)):
            out.append(runtime_dir(ex))
        return out

    def start(self):
        """Open the socket and the thread that waits on it (the console's main does this; tests call look())."""
        self.listener = wakeup.Listener(self.dirs(), wakeup.CONSOLE_PORT_FILE)
        threading.Thread(target=self._loop, name='console-push', daemon=True).start()
        return self.listener.port

    def ring(self):
        """Wake this console's own loop (a change this process made outside a request, e.g. a count finished)."""
        if self.listener is not None:
            wakeup._send(self.listener.port)

    def _loop(self):
        while not self.closed:
            if not self.listener.wait(None):
                if not self.closed and self.listener.sock.fileno() != -1:   # not closed on purpose
                    print('ui: the wake socket failed; open pages update after their own actions only',
                          file=sys.stderr, flush=True)
                return
            time.sleep(SETTLE_S)
            self.listener.drain()
            if self.closed:
                return
            for h in list(self.hooks):
                try:
                    h()
                except Exception as e:
                    print(f'ui: wake hook {h!r}: {e!r}', file=sys.stderr, flush=True)
            try:
                self.look()
            except Exception as e:   # one bad look must not end the listening
                print(f'ui: push look: {e!r}', file=sys.stderr, flush=True)

    # ------------------------------------------------------------ what changed
    def sig(self, key):
        """What a page of family `key` shows depends on, of what rings here: its family's files (not a shared
        board's: its subscription tells), the picker (every family's count and power) and the page files (R1816:
        a new version reloads it)."""
        from .server import ui_version
        from ..boardview import local_sig
        own = None
        if not sharedproxy.local_of(key):   # R15248: this machine's files only; the board is the subscription's
            own = local_sig(self.fams.get(key).fdir)
        return own, self.fams.picker_sig(), ui_version()

    def runner_status(self):
        """This machine's member runner status without its clock fields (rewritten at every runner call)."""
        if not self.runner_home:
            return None
        r = memberhome.console_status()
        st = dict(r.get('status') or {})
        st.pop('t', None)
        if isinstance(st.get('contact'), dict):
            st['contact'] = {k: v for k, v in st['contact'].items() if k != 't'}
        return json.dumps([r.get('running'), st], sort_keys=True, default=str)

    def output_sig(self):
        """R14997 (R14493): the output stamps the executors of this machine wrote (daemon/outwatch.py)."""
        dirs = [d for _, d in self.fams.listing()]
        ex = self.executor_dir()
        if ex:
            dirs.append(ex)
        return tuple(outwatch.read_stamp(d) for d in dirs)

    def look(self):
        """Compare each open family's signature with the last one told; wake the streams of those that moved."""
        if self.listener is not None:
            try:
                self.listener.add(self.dirs())   # a family added since (the picker's New)
            except OSError:
                pass
        with self.cond:
            keys = [k for k, n in self.subs.items() if n > 0]
        moved = False
        for key in keys:
            try:
                sig = self.sig(key)
            except Exception:
                continue
            with self.cond:
                if sig != self.seen.get(key):
                    self.seen[key] = sig
                    self.ver[key] = self.ver.get(key, 0) + 1
                    moved = True
        try:
            rs = self.runner_status()
        except Exception:
            rs = self.runner_sig
        try:
            osig = self.output_sig()
        except Exception:
            osig = self.out_sig
        with self.cond:
            if rs != self.runner_sig:
                self.runner_sig = rs
                self.runner_ver += 1
                moved = True
            if osig != self.out_sig:
                first = self.out_sig is None
                self.out_sig = osig
                if not first:
                    self.out_ver += 1
                    moved = True
            if moved:
                self.cond.notify_all()
        return moved

    def bump(self, key):
        with self.cond:
            self.ver[key] = self.ver.get(key, 0) + 1
            self.cond.notify_all()

    # ------------------------------------------------------------ the board service's subscription
    def conn_of(self, key, family_dir):
        """The board connection of family `key`: a shared board's host (HostConn), else the family's own."""
        from . import boardconn
        if sharedproxy.local_of(key):
            return boardconn.HostConn(family_dir)
        return self.fams.get(key).conn()

    def _shared_summary(self, key, conn, family_dir):
        """R14225: a shared board's {needs_you, power} for this member, from the host's summary view."""
        try:
            got = conn.view('summary')[1] or {}
        except Exception as e:      # a summary it cannot give must not end the subscription
            print(f'ui: shared board summary {key}: {e!r}', file=sys.stderr, flush=True)
            return
        pair = {'needs_you': got.get('needs_you'), 'power': got.get('power')}
        with self.cond:
            self.sums[key] = pair
        self.fams.shared_summary(key, members.shared_board(family_dir), (pair['needs_you'], pair['power']))

    def _watch(self, key, w, family_dir):
        """Hold the board's change subscription for `key` while a page has it open (module doc)."""
        try:
            conn = self.conn_of(key, family_dir)
            since = conn.watch()                       # the first, unheld call: is the service there
            shared = bool(sharedproxy.local_of(key))
            if shared:
                self._shared_summary(key, conn, family_dir)
            with self.cond:
                w.state = 'up'
                self.cond.notify_all()
            while True:
                with self.cond:
                    if self.closed or not self.subs.get(key):
                        return
                stamp = conn.watch(since, self.HOLD_S)
                if stamp != since:
                    since = stamp
                    if shared:
                        self._shared_summary(key, conn, family_dir)
                    self.bump(key)
        except Exception as e:
            why = {'reason': getattr(e, 'reason', None) or 'other', 'error': str(e)}
            with self.cond:
                w.state, w.why = 'down', why
                self.cond.notify_all()
            if not isinstance(e, members.MemberError):
                print(f'ui: board subscription {key}: {e!r}', file=sys.stderr, flush=True)
        finally:
            with self.cond:
                if self.watches.get(key) is w:
                    del self.watches[key]
                self.cond.notify_all()

    # ------------------------------------------------------------ one page's stream
    def stream(self, key, write, family_dir=None, query='', summary=None):
        """Serve one page's stream until the page goes, the console closes or the board's subscription fails.
        `write` (dict) raises OSError once the page is gone. A shared key needs `family_dir` (the local family
        that joined). R14225 (R14170): `summary()` -> this reader's {needs_you, power}; it is sent after `hello`
        and again only when it differs from the last one sent (a shared board's is the host's summary view)."""
        if summary is None and sharedproxy.local_of(key):
            summary = lambda: self.sums.get(key)   # noqa: E731
        told = [None]

        def tell_summary():
            if summary is None:
                return
            try:
                s = summary()
            except Exception as e:   # a broken count must not end the stream
                print(f'ui: summary for {key}: {e!r}', file=sys.stderr, flush=True)
                return
            if s is not None and s != told[0]:
                told[0] = s
                write({'summary': s})
        try:
            first = self.sig(key)
        except Exception:
            first = None
        with self.cond:
            self.subs[key] = self.subs.get(key, 0) + 1
            self.seen.setdefault(key, first)
            mine, rmine, omine = self.ver.get(key, 0), self.runner_ver, self.out_ver
            w = self.watches.get(key)
            if w is None:
                w = self.watches[key] = _Watch()
                threading.Thread(target=self._watch, args=(key, w, family_dir), name='console-watch',
                                 daemon=True).start()
        from .server import BOOT
        try:
            with self.cond:   # R14496: hello only once the board can be reached
                self.cond.wait_for(lambda: self.closed or w.state != 'connecting', CONNECT_WAIT_S)
                closed, state, why = self.closed, w.state, w.why
            if closed:
                write({'restart': True})
                return
            if state != 'up':
                write({'down': why or {'reason': 'timeout', 'error': sharedproxy.MESSAGES['timeout']}})
                return
            write({'hello': BOOT})
            tell_summary()
            while True:
                with self.cond:
                    while (not self.closed and self.ver.get(key, 0) == mine and self.runner_ver == rmine
                           and self.out_ver == omine and w.state == 'up'):
                        self.cond.wait()
                    closed, v, rv, ov = self.closed, self.ver.get(key, 0), self.runner_ver, self.out_ver
                    state, why = w.state, w.why
                if closed:
                    write({'restart': True})
                    return
                if v != mine:
                    mine = v
                    write({'changed': True})
                    tell_summary()
                if rv != rmine:
                    rmine = rv
                    write({'runner': True})
                if ov != omine:
                    omine = ov
                    write({'output': True})
                if state != 'up':
                    write({'down': why})
                    return
        except OSError:
            return
        finally:
            with self.cond:
                self.subs[key] = max(0, self.subs.get(key, 1) - 1)
                self.cond.notify_all()

    def close(self):
        """Before a restart: every open stream writes `restart` (the page then connects again to the new console)."""
        with self.cond:
            self.closed = True
            self.cond.notify_all()
            self.cond.wait_for(lambda: not any(self.subs.values()), timeout=CLOSE_WAIT_S)
        if self.listener is not None:
            wakeup._send(self.listener.port)   # the loop's select returns and sees `closed`
