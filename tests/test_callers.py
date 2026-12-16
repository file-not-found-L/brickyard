"""R16741 (R16611-14): the console and the board service go by the token only; the way a request came in gives nobody
anything, it only bounds an owner's token and says whether this computer's token may be handed to a page."""
import json
import os
import re
import socket
import sys
import unittest
import urllib.error
import urllib.request
from email.message import Message

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'src'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from brickyard import boardsvc, members, memberwork, reqroute  # noqa: E402
from brickyard.board import Board  # noqa: E402
from brickyard.ui import server  # noqa: E402
from test_ui import SPEC, ServerBase  # noqa: E402

HOST = 'host.tailnet.ts.net'
WAYS = {
    'local': {},
    'tailnet': {'Host': HOST, 'X-Forwarded-For': '100.101.102.103', 'X-Forwarded-Host': HOST,
                'X-Forwarded-Proto': 'https', 'Tailscale-User-Login': 'me@example.com',
                'Tailscale-User-Name': 'Me', 'Tailscale-Headers-Info': 'https://tailscale.com/s/serve-headers'},
    'public': {'Host': HOST, 'X-Forwarded-For': '203.0.113.9', 'X-Forwarded-Host': HOST,
               'X-Forwarded-Proto': 'https', 'Tailscale-Funnel-Request': '?1'},
    'other': {'Host': HOST, 'X-Forwarded-For': '203.0.113.9'},
}


def way(headers, peer='127.0.0.1'):
    m = Message()
    for k, v in headers.items():
        m[k] = v
    return reqroute.way_in(m, peer)


class RouteTest(unittest.TestCase):
    def test_the_four_ways(self):
        for name, h in WAYS.items():
            self.assertEqual(way(dict({'Host': '127.0.0.1:8765'}, **h)), name)
        tagged = {k: v for k, v in WAYS['tailnet'].items() if not k.startswith('Tailscale')}
        self.assertEqual(way(tagged), 'tailnet')              # no user of its own: the address tells

    def test_what_cannot_be_told_is_other(self):
        lan = WAYS['tailnet']
        for name, h in {
            'a made-up login through another proxy': dict(lan, **{'X-Forwarded-For': '203.0.113.9'}),
            'a chain of proxies': dict(lan, **{'X-Forwarded-For': '100.101.102.103, 10.0.0.1'}),
            'cloudflared': dict(lan, **{'CF-Connecting-IP': '203.0.113.9'}),
            'a Forwarded header': dict(lan, Forwarded='for=1.2.3.4'),
            'a proxy that adds a port': dict(lan, **{'X-Forwarded-Port': '443'}),
            'no address': {k: v for k, v in lan.items() if k != 'X-Forwarded-For'},
            'DNS rebinding': {'Host': 'evil.example:8765'},
            '127 as a name': {'Host': '127.0.0.1.evil.example'},
            'no Host': {},
            'a member runner at this computer': {'Host': '127.0.0.1:8765', 'X-AB-Member': '1'},
        }.items():
            self.assertEqual(way(h), 'other', name)
        self.assertEqual(way({'Host': '127.0.0.1:8765'}, '192.168.1.7'), 'other')    # another machine
        self.assertEqual(way(lan, '192.168.1.7'), 'other')
        self.assertEqual(way(dict(lan, **{'Tailscale-Funnel-Request': '?1'})), 'public')
        for host in ('localhost:1', '127.0.0.1', '[::1]:8765', '[::1]'):
            self.assertEqual(way({'Host': host}, '::1'), 'local', host)

    def test_the_services_reading_of_the_consoles_mark(self):
        self.assertEqual([reqroute.forwarded(v) for v in (None, 'local', 'tailnet', 'remote', '')],
                         ['local', 'local', 'tailnet', 'other', 'other'])


class TokenOnlyTest(ServerBase):
    runtime = False

    def setUp(self):
        super().setUp()
        self.tokens = {
            'none': None,
            'this computer': members.owner_token(self.fdir),
            'owner device': members.add(self.fdir, members.OWNER, device='phone', role='owner'),
            'member': members.add(self.fdir, 'alice', device='pc'),
            'executor': members.add(self.fdir, 'alice', device='box', role='executor'),
        }

    def h(self, way, who):
        tok = self.tokens[who]
        return dict(WAYS[way], Authorization='Bearer ' + tok if tok else None)

    def test_matrix(self):
        """Four ways in x five tokens: what /api/state and /api/settings answer."""
        self.assertEqual(self.c.post('/api/submit', {'text': '@scripts owner words'})[0], 200)
        for way in WAYS:
            near = way in ('local', 'tailnet')
            for who, state, settings in (('none', 401, 401), ('this computer', 200 if near else 403, 200 if near else 403),
                                         ('owner device', 200 if near else 403, 200 if near else 403),
                                         ('member', 200, 403), ('executor', 403, 403)):
                h = self.h(way, who)
                code, st, _ = self.c.get('/api/state', headers=h)
                self.assertEqual((code, self.c.get('/api/settings', headers=h)[0]), (state, settings), (way, who))
                self.assertEqual(self.c.get('/api/events', headers=h)[0], state) if state != 200 else None
                if code == 200:
                    self.assertEqual(st.get('member'), 'alice' if who == 'member' else None, (way, who))
                    self.assertEqual(bool(st.get('family_dir')), who != 'member', (way, who))
                else:
                    self.assertEqual(set(st), {'error'})
                self.assertEqual(self.c.get('/app.js', headers=h)[0], 200)     # the page files: anyone
                want = {'none': 401, 'member': 200, 'executor': 403}.get(who, state)
                self.assertEqual(self.c.post('/api/submit', {'text': '@scripts x'}, headers=h)[0], want, (way, who))

    def test_an_owner_device_is_the_owner(self):
        """R16611-3: it sees, posts (Allow changes too), answers; its card is the owner's: no member, no assignee."""
        h = self.h('tailnet', 'owner device')
        mine, its = self.c.get('/api/state')[1], self.c.get('/api/state', headers=h)[1]
        self.assertEqual(set(mine), set(its))
        code, res, _ = self.c.post('/api/submit', {'text': '@scripts go', 'modify': True,
                                                   'trigger': {'how': 'enter', 'member': 'bob'}}, headers=h)
        self.assertEqual(code, 200, res)
        it = self.items()[res['id']]
        self.assertEqual((it['from'], it['modify'], it.get('assignee')), ('user', True, None))
        ev = [e for e in self.board.events() if e.get('id') == res['id']][0]
        self.assertEqual(ev['trigger'], {'how': 'enter'})
        self.board.claim(res['id'], 'scripts', 's1')
        q = self.board.post('request', 'user', 'scripts', 'A or B?', parent=res['id'])['id']
        code, out, _ = self.c.post('/api/answer', {'id': q, 'text': 'A', 'modify': True}, headers=h)
        self.assertEqual(code, 200, out)
        self.assertEqual(self.items()[q]['state'], 'done')

    def test_says_who_it_answers(self):
        for who, way, want in (('this computer', 'local', 'local'), ('owner device', 'tailnet', 'owner'),
                               ('owner device', 'local', 'owner'), ('member', 'public', 'member')):
            h = {k: v for k, v in self.h(way, who).items() if k != 'Host'}
            with urllib.request.urlopen(urllib.request.Request(self.c.base + '/api/state', headers=h)) as r:
                self.assertEqual(r.headers['X-AB-Me'], want)

    def posts(self):
        """Every POST route do_POST knows, read from its source (so a new one is looked at here too)."""
        with open(server.__file__, encoding='utf-8') as fh:
            src = fh.read()
        body = src[src.index('        def do_POST(self):'):]
        return set(re.findall(r"'(/api/[a-z_]+)': lambda", body)) | set(re.findall(r"u\.path == '(/api/[a-z_]+)'", body))

    def test_computer_only_routes(self):
        """R16611-10: each POST is either listed for another device of the owner or refused to it with 403."""
        routes = self.posts()
        self.assertGreater(len(routes), 25)
        self.assertLessEqual(server.DEVICE_POST, routes)
        only = routes - server.DEVICE_POST
        for p in ('cooperate', 'joining', 'family', 'policy', 'account', 'adapter', 'worktrees', 'code_repos', 'goal',
                  'userprefs', 'memory', 'pause', 'terminate', 'start', 'decide', 'reconcile', 'reveal', 'assign',
                  'cleanup_worktree'):
            self.assertIn('/api/' + p, only)
        for way in ('local', 'tailnet'):                    # the token decides, also at the computer itself
            for p in sorted(only):
                code, res, _ = self.c.post(p, {'op': 'enable'}, headers=self.h(way, 'owner device'))
                self.assertEqual((code, res['error']), (403, server.LOCAL_ONLY), p)
        for p in server.LOCAL_GET:
            self.assertEqual(self.c.get(p, headers=self.h('tailnet', 'owner device'))[0], 403)
        self.assertFalse(members._coop(self.fdir)['enabled'])
        for p in server.DEVICE_POST:                        # let through: the route itself answers
            self.assertNotIn(self.c.post(p, {}, headers=self.h('tailnet', 'owner device'))[0], (401, 403), p)

    def test_owner_tokens_are_good_for_every_family_here(self):
        d = os.path.join(os.path.dirname(self.fdir), 'sib')
        os.makedirs(d)
        with open(os.path.join(d, 'task_plan.md'), 'w', encoding='utf-8') as fh:
            fh.write(SPEC.replace('# fam', '# sib'))
        Board(os.path.join(d, '_board')).ensure()
        tv = members.add(d, members.OWNER, device='tv', role='owner')          # let into the sibling only
        for tok in (self.tokens['this computer'], members.owner_token(d), self.tokens['owner device'], tv):
            for fam in ('fam', 'sib'):
                code, st, _ = self.c.get('/api/state?family=' + fam, headers={'Authorization': 'Bearer ' + tok})
                self.assertEqual((code, st.get('family')), (200, fam))
        self.assertEqual(self.c.get('/api/state?family=sib', headers=self.h('local', 'member'))[0], 401)
        members.revoke(d, id=members.identify(d, tv)['id'])
        self.assertEqual(self.c.get('/api/state?family=fam', headers={'Authorization': 'Bearer ' + tv})[0], 401)

    def test_a_revoked_devices_open_stream_ends(self):
        import http.client
        conn = http.client.HTTPConnection('127.0.0.1', self.srv.server_address[1])
        self.addCleanup(conn.close)
        conn.request('GET', '/api/events', headers={'Authorization': 'Bearer ' + self.tokens['owner device']})
        r = conn.getresponse()
        while b'hello' not in r.readline():
            pass
        members.revoke(self.fdir, id=members.identify(self.fdir, self.tokens['owner device'])['id'])
        self.board.post('request', 'scripts', 'user', 'after the revoke')
        rest = r.read()
        self.assertNotIn(b'changed', rest)

    def test_board_service_judges_the_same(self):
        def who(way, name, path=boardsvc.VIEW_PATH):
            try:
                return boardsvc.who(self.fdir, self.tokens[name], way, path)
            except members.MemberError as e:
                return e.http
        for way in WAYS:
            owner = members.OWNER if way in ('local', 'tailnet') else 403
            self.assertEqual([who(way, n) for n in self.tokens], [401, owner, owner, 'alice', 403], way)
        self.assertEqual(who('local', 'this computer', '/api/member/call'), members.OWNER)
        self.assertEqual(who('tailnet', 'owner device', '/api/member/call'), 403)
        api = {'api': memberwork.API_VERSION}
        for way, want in (('local', 200), ('tailnet', 200), ('public', 403), ('other', 403)):
            self.assertEqual(self.c.post('/api/member/list', api, headers=self.h(way, 'this computer'))[0], want, way)

    # ---------------------------------------------------------------- the hand-over
    def ask(self, **h):
        base = {'Origin': self.c.base, 'Sec-Fetch-Site': 'same-origin', 'Authorization': None}
        return self.c.post(server.HAND_OVER, None, headers=dict(base, **{k.replace('_', '-'): v for k, v in h.items()}))

    def test_hand_over(self):
        code, res, _ = self.ask()
        self.assertEqual((code, res.get('token')), (200, self.tokens['this computer']))
        port = self.srv.server_address[1]
        evil = f'evil.example:{port}'
        for name, h in {
            'public': WAYS['public'], 'tailnet': WAYS['tailnet'], 'another proxy': WAYS['other'],
            'another site': {'Origin': 'https://evil.example'}, 'a page of another port': {'Origin': 'http://127.0.0.1:1'},
            'cross-site': {'Sec-Fetch-Site': 'cross-site'}, 'same-site': {'Sec-Fetch-Site': 'same-site'},
            'no Origin': {'Origin': None}, 'a frame with no origin': {'Origin': 'null'},
            'DNS rebinding': {'Host': evil, 'Origin': 'http://' + evil}, 'no X-AB-UI': {'X-AB-UI': None},
        }.items():
            code, res, _ = self.ask(**h)
            self.assertEqual((code, 'token' in res), (403, False), name)

    def test_hand_over_reads_off_a_body(self):
        """R17078: it replied and closed without waiting for the body: one that came in after that cost the client the
        reply (WinError 10053), now and then. So at the close nothing of the request may be left unread."""
        left, close = [], self.srv.shutdown_request

        def shutdown_request(request):
            left.append(request.recv(1))        # b'': all was read, up to the client's end of sending
            close(request)
        self.srv.shutdown_request = shutdown_request
        body = b'{"x": "' + b'x' * (1 << 18) + b'"}'      # more than the server's read buffer takes in with the head
        head = (f'POST {server.HAND_OVER} HTTP/1.1\r\nHost: {self.c.base[7:]}\r\nOrigin: {self.c.base}\r\n'
                f'Sec-Fetch-Site: same-origin\r\nX-AB-UI: 1\r\nContent-Length: {len(body)}\r\n\r\n')
        with socket.create_connection(self.srv.server_address) as s:
            s.sendall(head.encode('ascii') + body)
            s.shutdown(socket.SHUT_WR)
            with s.makefile('rb') as f:
                reply = f.read()
        self.assertEqual(left, [b''])
        self.assertEqual(json.loads(reply.split(b'\r\n\r\n')[1])['token'], self.tokens['this computer'])

    # ---------------------------------------------------------------- a page from before this rule
    def test_an_old_page_is_made_to_reload(self):
        page = {'Authorization': None, 'Sec-Fetch-Site': 'same-origin'}

        def state(**h):
            req = urllib.request.Request(self.c.base + '/api/state', headers={
                k: v for k, v in dict(page, **h).items() if v is not None})
            try:
                with urllib.request.urlopen(req) as r:
                    return r.status, r.headers['ETag'], json.loads(r.read())
            except urllib.error.HTTPError as e:
                with e:
                    return e.code, e.headers.get('ETag'), None
        code, tag, st = state()
        self.assertEqual((code, set(st)), (200, {'family', 'now', 'families', 'console'}))    # nothing of the board
        self.assertEqual(st['console']['ui'], server.ui_version())
        self.assertEqual(state(**{'If-None-Match': tag})[0], 304)
        for h in ({'X-AB-Page': '1'}, {'Sec-Fetch-Site': None}, {'Sec-Fetch-Site': 'cross-site'}, WAYS['tailnet'],
                  {'Host': 'evil.example'}):
            self.assertEqual(state(**h)[0], 401, h)


if __name__ == '__main__':
    unittest.main()
