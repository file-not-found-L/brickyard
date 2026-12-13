"""R14782 (R14508-1): the board service, its own process: /api/member/* for members and the owner's token, the
console forwarding to it (and answering itself while it is down)."""
import json
import os
import subprocess
import sys
import time
import unittest
import unittest.mock
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), 'src')
sys.path.insert(0, SRC)
sys.path.insert(0, HERE)

from brickyard import boardsvc, launcher, members, memberwork  # noqa: E402
from test_ui import ServerBase  # noqa: E402

API = memberwork.API_VERSION
FWD = {'X-Forwarded-For': '203.0.113.9'}


def post(base, path, body, headers):
    h = {'Content-Type': 'application/json', 'X-AB-UI': '1'}
    h.update(headers)
    req = urllib.request.Request(base + path, data=json.dumps(dict({'api': API}, **body)).encode('utf-8'),
                                 headers=h, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        with e:
            return e.code, json.loads(e.read() or b'{}')


class BoardServiceTest(ServerBase):
    """The acceptance: a real `python -m brickyard.boardsvc` process; a member's token (through the console's
    address, as an old runner calls) and the owner's token (straight to the service) each go through items, claim,
    post, done, wait, show and list."""
    runtime = False

    def setUp(self):
        super().setUp()
        self.alice = dict(FWD, Authorization='Bearer ' + members.add(self.fdir, 'alice'))
        members.enable(self.fdir)
        self.owner = {'Authorization': 'Bearer ' + members.owner_token(self.fdir)}
        env = dict(os.environ, PYTHONPATH=SRC, **{launcher.ENV: '0'})   # serve in this child, no launcher
        self.proc = subprocess.Popen([sys.executable, '-m', 'brickyard.boardsvc', '--family-dir', self.fdir],
                                     env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.time() + 30
        while time.time() < end:
            rec = boardsvc.read_record(self.fdir)
            if rec and rec['pid'] == self.proc.pid:
                break
            time.sleep(0.1)
        self.assertIsNotNone(rec, 'the board service wrote no record')
        self.svc = f'http://127.0.0.1:{rec["port"]}'

    def tearDown(self):
        self.proc.kill()
        self.proc.wait(10)
        super().tearDown()

    def console(self, path, body, headers):
        return post(self.c.base, path, body, headers)

    def flow(self, call, inst, owner):
        """items / claim / post / show / list / done on one card, wait on a second; -> the two card ids."""
        cards = []
        for title in ('first', 'second'):
            cid = self.board.post('request', 'scripts', 'user', title)['id']
            if not owner:
                self.assertEqual(self.c.post('/api/assign', {'id': cid, 'member': 'alice'})[0], 200)
            cards.append(cid)
        a, b = cards
        code, res = call('/api/member/items', {})
        self.assertEqual(code, 200, res)
        self.assertTrue({a, b} <= {it['id'] for it in res['items']}, res)
        for cid in cards:
            code, res = call('/api/member/claim', {'id': cid, 'instance': inst})
            self.assertEqual(code, 200, res)
        holder = self.items()[a]['instance']
        code, res = call('/api/member/post', {'instance': inst, 'kind': 'request', 'to': 'scripts', 'from': 'scripts',
                                              'title': 'a child', 'parent': a})
        self.assertEqual(code, 200, res)
        child = res['id']
        code, res = call('/api/member/show', {'id': a})
        self.assertEqual(code, 200, res)
        self.assertIn('first', res['text'])
        code, res = call('/api/member/list', {'states': ['open', 'claimed']})
        self.assertEqual(code, 200, res)
        self.assertTrue({a, b, child} <= {it['id'] for it in res['items']}, res)
        self.board.cancel(child, 'user', 'not needed')
        code, res = call('/api/member/done', {'id': a, 'instance': inst, 'conclusion': 'did it',
                                              'basis': 'none (test)', 'result': 'fine'})
        self.assertEqual(code, 200, res)
        later = self.board.post('request', 'female', 'user', 'still open')['id']
        code, res = call('/api/member/wait', {'id': b, 'instance': inst, 'on': [f'after:{later}']})
        self.assertEqual(code, 200, res)
        self.assertEqual([x.split()[0] for x in res['pending']], [f'after:{later}'])
        return a, b, holder

    def test_member_token_through_the_console(self):
        a, b, holder = self.flow(lambda p, body: self.console(p, body, self.alice), 'run1', owner=False)
        self.assertEqual(holder, 'm.alice.run1')
        self.assertEqual(self.items()[a]['state'], 'done')
        self.assertEqual(self.items()[b]['assignee'], 'alice')
        # a member may not make owner calls, nor use the owner token from outside
        self.assertEqual(self.console('/api/member/call', {'method': 'fold'}, self.alice)[0], 403)
        self.assertEqual(self.console('/api/member/items', {}, dict(FWD, **self.owner))[0], 403)

    def test_owner_token_straight_to_the_service(self):
        call = (lambda p, body: post(self.svc, p, body, self.owner))
        a, b, holder = self.flow(call, 'scripts-1', owner=True)
        self.assertEqual(holder, 'scripts-1')               # its own instance name, no m.<member>.
        self.assertEqual(self.items()[a]['state'], 'done')
        code, res = call('/api/member/show', {'id': a})
        self.assertEqual(res['item']['id'], a)              # the whole card, not the member's cut
        code, res = call('/api/member/call', {'method': 'cancel', 'args': [b, 'scripts-1', 'no longer']})
        self.assertEqual(code, 200, res)
        self.assertEqual(self.items()[b]['state'], 'cancelled')
        code, res = call('/api/member/call', {'method': 'fold'})
        self.assertEqual(res['value'][b]['state'], 'cancelled')
        self.assertEqual(call('/api/member/call', {'method': 'compact'})[0], 400)   # not one of cli's calls
        # the owner token at loopback through the console works too (today's 403 was for a call with no token)
        self.assertEqual(self.console('/api/member/list', {}, self.owner)[0], 200)
        self.assertEqual(self.console('/api/member/list', {}, {})[0], 403)
        # a wrong token, and the service refuses a call without X-AB-UI
        self.assertEqual(post(self.svc, '/api/member/list', {}, {'Authorization': 'Bearer abo_x'})[0], 401)
        self.assertEqual(post(self.svc, '/api/member/list', {}, dict(self.owner, **{'X-AB-UI': '0'}))[0], 403)

    def test_console_answers_itself_while_the_service_is_down(self):
        self.proc.kill()
        self.proc.wait(10)
        cid = self.board.post('request', 'scripts', 'user', 'x')['id']
        self.assertEqual(self.c.post('/api/assign', {'id': cid, 'member': 'alice'})[0], 200)
        code, res = self.console('/api/member/claim', {'id': cid, 'instance': 'r'}, self.alice)
        self.assertEqual(code, 200, res)
        self.assertEqual(self.items()[cid]['instance'], 'm.alice.r')


NOBOARD = os.path.join(HERE, 'noboard_ab.py')


class OwnerAbTest(ServerBase):
    """R14784 (R14508-4): the owner's `ab` goes through the board service: with its board folder unreadable
    (tests/noboard_ab.py refuses every open / listdir under it) the everyday commands still work against a real
    service process, print what the in-process path prints, and with no service they fail clearly (exit 5)."""
    runtime = False

    def setUp(self):
        super().setUp()
        self.bdir = os.path.join(self.fdir, '_board')
        self.env = {k: v for k, v in os.environ.items() if k != 'AB_BOARD_TRANSPORT'}   # the real path
        env = dict(self.env, PYTHONPATH=SRC, **{launcher.ENV: '0'})
        self.proc = subprocess.Popen([sys.executable, '-m', 'brickyard.boardsvc', '--family-dir', self.fdir],
                                     env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end, rec = time.time() + 30, None
        while time.time() < end:
            rec = boardsvc.read_record(self.fdir)
            if rec and rec['pid'] == self.proc.pid:
                break
            time.sleep(0.1)
        self.assertTrue(rec and rec['pid'] == self.proc.pid, 'the board service wrote no record')

    def tearDown(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(10)
        super().tearDown()

    def ab(self, *argv, inst='scripts-1', inproc=False):
        """-> (exit code, stdout, stderr) of `ab --board <board> --as scripts --instance <inst> ...`, the board
        folder unreadable unless `inproc` (then the files are read in that process, as before R14784)."""
        env = dict(self.env, PYTHONPATH=SRC, PYTHONIOENCODING='utf-8')
        base = ['--board', self.bdir, '--as', 'scripts', '--instance', inst] + list(argv)
        cmd = [sys.executable, '-m', 'brickyard'] + base if inproc else [sys.executable, NOBOARD, self.bdir] + base
        if inproc:
            env['AB_BOARD_TRANSPORT'] = 'inproc'
        r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', env=env, stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout.strip(), r.stderr

    def fields(self, name, conclusion):
        path = os.path.join(self.tmp.name, name)
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump({'conclusion': conclusion, 'explain': '做完了。', 'basis': [
                {'fact': 'none (a test)', 'from': 'none'}], 'knowledge': 'none'}, fh, ensure_ascii=False)
        return path

    def ok(self, *argv, **kw):
        code, out, err = self.ab(*argv, **kw)
        self.assertEqual(code, 0, out + err)
        self.assertNotIn('NOBOARD', err)
        return out

    def test_everyday_commands_with_the_board_folder_unreadable(self):
        a = self.ok('post', '--to', 'scripts', '--title', 'first card', '--touches', '-').split()[0]
        b = self.ok('post', '--to', 'scripts', '--title', 'second card', '--touches', '-').split()[0]
        self.assertIn('first card', self.ok('claim', a))
        self.ok('claim', b)
        self.assertEqual(self.ok('show', a), self.ok('show', a, inproc=True))    # the same lines as before
        self.assertEqual(json.loads(self.ok('--json', 'show', a))['id'], a)
        listed = self.ok('list', '--state', 'claimed')
        self.assertIn(a, listed)
        self.assertEqual(listed, self.ok('list', '--state', 'claimed', inproc=True))
        self.ok('note', a, '--text', 'a fact')
        self.ok('renew', a)
        self.ok('inbox', '--peek')
        later = self.board.post('request', 'female', 'user', 'still open')['id']
        out = self.ok('wait', b, '--on', f'after:{later}', '--fields-file', self.fields('w.json', '等它'))
        self.assertIn(f'waits on after:{later}', out)
        self.assertIn(f'done {a}', self.ok('done', a, '--no-autocommit', '--fields-file',
                                           self.fields('d.json', '完成')))
        c = self.ok('post', '--to', 'scripts', '--title', 'third', '--touches', '-').split()[0]
        self.ok('cancel', c, '--reason', 'not needed')
        items = self.items()
        self.assertEqual((items[a]['state'], items[b]['state'], items[c]['state']), ('done', 'claimed', 'cancelled'))
        self.assertEqual(items[a]['instance'], 'scripts-1')
        # a refusal keeps the board's own message and exit code
        code, out, err = self.ab('claim', a)
        self.assertEqual(code, 3, err)
        code, out, err = self.ab('show', 'R99999')
        self.assertEqual((code, err.strip()), (4, 'ab: no item R99999'))

    def test_guards_ask_the_service(self):
        from brickyard import boardclient, causegate, modifyguard
        a = self.board.post('request', 'scripts', 'user', 'no modify')['id']
        self.board.claim(a, 'scripts', 'scripts-1')
        with unittest.mock.patch.dict(os.environ, {'AB_BOARD_TRANSPORT': ''}):
            boardclient._GUARD_MEMO.clear()
            self.assertEqual(modifyguard.unauthorized_items(self.bdir, 'scripts-1'),
                             modifyguard.board_unauthorized(self.bdir, 'scripts-1'))
            self.assertEqual(causegate.held_facts(self.bdir, 'scripts-1'),
                             causegate.board_held_facts(self.bdir, 'scripts-1'))
            self.assertEqual([h['id'] for h in causegate.held_facts(self.bdir, 'scripts-1')], [a])

    def test_no_service_is_a_clear_error_not_a_local_read(self):
        self.board.post('request', 'scripts', 'user', 'x')
        self.proc.kill()
        self.proc.wait(10)
        code, out, err = self.ab('list')
        self.assertEqual(code, 5, out + err)
        self.assertIn('board service', err)
        self.assertNotIn('NOBOARD', err)          # it did not try the files
        os.remove(boardsvc.record_path(self.fdir))
        code, out, err = self.ab('show', 'R1')
        self.assertEqual(code, 5, out + err)
        self.assertIn('no board service recorded', err)


class EnsureTest(unittest.TestCase):
    def test_ensure_starts_once_and_then_sees_it_running(self):
        import tempfile
        from test_ui import make_family
        with tempfile.TemporaryDirectory() as tmp:
            fdir = make_family(tmp)
            spawned = []

            def spawn(argv, log, cwd=None, env=None):
                spawned.append(argv)
                return 4242, 'test'
            action, msg = boardsvc.ensure(fdir, spawn=spawn)
            self.assertEqual(action, 'start', msg)
            self.assertEqual(spawned[0][-3:], ['brickyard.boardsvc', '--family-dir', os.path.abspath(fdir)][-3:])
            boardsvc.write_record(fdir, '127.0.0.1', 1)        # this process stands in for a running service
            self.assertEqual(boardsvc.ensure(fdir, spawn=spawn)[0], 'ok')
            self.assertEqual(len(spawned), 1)


class OwnerTokenTest(unittest.TestCase):
    def test_owner_token_made_once_and_checked(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(members.owner_token(tmp, create=False))
            tok = members.owner_token(tmp)
            self.assertTrue(tok.startswith(members.OWNER_PREFIX))
            self.assertEqual(members.owner_token(tmp), tok)
            self.assertTrue(members.is_owner_token(tmp, tok))
            self.assertFalse(members.is_owner_token(tmp, tok + 'x'))
            self.assertEqual(boardsvc.who(tmp, tok, False), members.OWNER)
            with self.assertRaises(members.MemberError):
                boardsvc.who(tmp, tok, True)                    # forwarded from outside


if __name__ == '__main__':
    unittest.main()
