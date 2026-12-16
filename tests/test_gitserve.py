"""R11547-1: the host's git service for members (brickyard.gitserve): the code and knowledge repositories as git
remotes under the console's address, member token in a header, a namespace per member, push only held cards."""
import http.client
import os
import select
import subprocess
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'src'))
sys.path.insert(0, HERE)

from brickyard import gitserve, members, memberwork  # noqa: E402
from brickyard.board_base import Worker  # noqa: E402
from brickyard.ui.server import make_server  # noqa: E402
from test_ui import ServerBase  # noqa: E402


def git(cwd, *args, env=None, check=True):
    p = subprocess.run(['git', *args], cwd=cwd, capture_output=True, text=True, env=env)
    if check and p.returncode:
        raise AssertionError(f'git {args}: {p.stderr}')
    return p if not check else p.stdout.strip()


def commit_file(cwd, rel, text, msg):
    p = os.path.join(cwd, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w', encoding='utf-8') as fh:
        fh.write(text)
    git(cwd, 'add', rel)
    git(cwd, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m', msg)
    return git(cwd, 'rev-parse', 'HEAD')


class GitServeTest(ServerBase):
    runtime = False

    def setUp(self):
        super().setUp()
        members.add(self.fdir, 'alice')
        got = members.add_machine(self.fdir, 'alice', 'box')       # R16747: the executor's own token
        self.tok, self.mid = got['token'], got['id']
        self.bob = members.add(self.fdir, 'bob.b')
        members.enable(self.fdir)
        members.set_setting(self.fdir, 'alice', 'can_code', True)      # R16744: bob's code is not taken (the default)
        root = self.tmp.name
        # the owner's code repository: master, an instance branch, an old history on refs/dev/master
        self.host = os.path.join(root, 'host-repo')
        git(root, 'init', '-q', '-b', 'master', self.host)
        self.master = commit_file(self.host, 'a.txt', 'a\n', 'init')
        git(self.host, 'checkout', '-q', '-b', 'scripts/abc12345')
        commit_file(self.host, 'b.txt', 'b\n', 'instance work')
        git(self.host, 'checkout', '-q', '--orphan', 'dev')
        self.dev = commit_file(self.host, 'secret.txt', 'old\n', 'old history')
        git(self.host, 'update-ref', 'refs/dev/master', self.dev)
        git(self.host, 'checkout', '-q', 'master')
        git(self.host, 'branch', '-q', '-D', 'dev')
        from brickyard.daemon.policy import read_policy_raw
        from polfile import write_policy
        write_policy(self.fdir, dict(read_policy_raw(self.fdir), worktrees={'scripts': {'repo': self.host}}))
        # the family's knowledge repository (<plan folder>/.brickyard), a card branch beside its master
        self.krepo = os.path.join(self.fdir, '.brickyard')
        git(root, 'init', '-q', '-b', 'master', self.krepo)
        commit_file(self.krepo, 'knowledge/k.md', 'k\n', 'k')
        git(self.krepo, 'branch', 'card/R1')
        self.url = self.c.base
        self.env = gitserve.auth_env(self.url, self.tok)
        self.code = gitserve.remote_url(self.url, 'fam', 'code')

    def tearDown(self):
        # R13789: the server's handler threads are daemon threads (server_close does not join them). A client that
        # has its answer (test_refusals reads 300 bytes and closes) can still have the transfer's git http-backend
        # child running in host-repo; on Windows removing the temp folder then fails (WinError 32 on .git). Each
        # transfer holds a slot until its child has exited: take them all before removing the repositories.
        for _ in range(gitserve.MAX_PROCS):
            self.srv.git_slots.acquire()
        super().tearDown()

    def held_card(self):
        cid = self.board.post('request', 'scripts', 'user', 'a task', 'do it')['id']
        self.board.assign(cid, 'alice', 'ui')
        memberwork.claim(self.fdir, Worker('alice', self.mid), cid, 'pc')
        return cid

    def ls(self, url, env=None):
        return sorted(l.split('\t')[1] for l in git(self.tmp.name, 'ls-remote', url, env=env or self.env).splitlines())

    def test_the_hook_on_disk(self):
        """R17287: its words come from gitserve.prompts.md; the rest of the script is this, byte for byte."""
        with open(os.path.join(gitserve.hooks_dir(self.fdir), 'pre-receive'), 'rb') as fh:
            got = fh.read().decode('utf-8')
        said = {k: gitserve.shell_words(gitserve.TEXT(k), 'ref') for k in ('hook.not-held', 'hook.delete')}
        self.assertEqual(got, """#!/bin/sh
# brickyard gitserve (R11547-1): a member pushes only refs/heads/ab/<id> of a card their runner holds now
while read old new ref; do
  short=${ref#refs/namespaces/*/refs/}
  [ "$short" = "$ref" ] || ref="refs/$short"
  case " $AB_GIT_ALLOW " in
    *" $ref "*) ;;
    *) echo "<not-held>" >&2; exit 1;;
  esac
  case "$new" in
    0000000000000000000000000000000000000000) echo "<delete>" >&2; exit 1;;
  esac
done
exit 0
""".replace('<not-held>', said['hook.not-held']).replace('<delete>', said['hook.delete']))
        # nothing in today's words needed escaping: the script is the one from before the move
        self.assertIn('echo "brickyard: you may push only refs/heads/ab/<id>', got)
        self.assertIn('not $ref" >&2', got)

    def test_member_sees_only_the_base_branch(self):
        self.assertEqual(self.ls(self.code), ['HEAD', 'refs/heads/master'])
        dst = os.path.join(self.tmp.name, 'clone')
        git(self.tmp.name, 'clone', '-q', self.code, dst, env=self.env)
        self.assertEqual(git(dst, 'rev-parse', 'HEAD'), self.master)
        self.assertEqual(git(dst, 'rev-parse', '--abbrev-ref', 'HEAD'), 'master')
        # the old history is not reachable from what the member sees: asking for it by sha is refused
        p = git(dst, 'fetch', 'origin', self.dev, env=self.env, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertNotIn(self.dev, git(dst, 'rev-list', '--all'))
        # the base copy follows the host's master at each fetch
        new = commit_file(self.host, 'c.txt', 'c\n', 'more')
        git(dst, 'pull', '-q', '--ff-only', env=self.env)
        self.assertEqual(git(dst, 'rev-parse', 'HEAD'), new)

    def test_knowledge_repository_is_served_the_same_way(self):
        url = gitserve.remote_url(self.url, 'fam', 'knowledge')
        self.assertEqual(self.ls(url), ['HEAD', 'refs/heads/master'])
        dst = os.path.join(self.tmp.name, 'kclone')
        git(self.tmp.name, 'clone', '-q', url, dst, env=self.env)
        self.assertTrue(os.path.isfile(os.path.join(dst, 'knowledge', 'k.md')))

    def test_push_only_a_held_card_into_the_members_own_place(self):
        cid = self.held_card()
        other = self.board.post('request', 'scripts', 'user', 'not held', '')['id']
        dst = os.path.join(self.tmp.name, 'clone')
        git(self.tmp.name, 'clone', '-q', self.code, dst, env=self.env)
        sha = commit_file(dst, 'x.txt', 'x\n', f'{cid}: x')
        # R13105: every check names its step and carries git's stderr: the full run keeps only the end of the
        # output, so a failure there has to say by itself which step failed and why
        p = git(dst, 'push', 'origin', f'HEAD:refs/heads/ab/{cid}', env=self.env, check=False)
        self.assertEqual(p.returncode, 0, f'push of the held card: {p.stderr[-500:]!r}')
        self.assertEqual(git(self.host, 'rev-parse', f'refs/namespaces/m-alice/refs/heads/ab/{cid}'), sha,
                         'the pushed card branch is in the member\'s namespace')
        self.assertEqual(git(self.host, 'branch', '--list', 'ab/*'), '',
                         'the card branch is not among the host\'s own branches')
        self.assertEqual(git(self.host, 'rev-parse', 'master'), self.master, 'host master after the push')
        for ref in ('refs/heads/master', f'refs/heads/ab/{other}', 'refs/tags/v1'):
            p = git(dst, 'push', 'origin', f'HEAD:{ref}', env=self.env, check=False)
            self.assertNotEqual(p.returncode, 0, f'push to {ref} succeeded: {p.stderr[-500:]!r}')
            self.assertIn('you may push only refs/heads/ab/<id>', p.stderr,
                          f'push to {ref}: refused for another reason: {p.stderr[-500:]!r}')
        p = git(dst, 'push', 'origin', f':refs/heads/ab/{cid}', env=self.env, check=False)
        self.assertNotEqual(p.returncode, 0, f'deleting the card branch succeeded: {p.stderr[-500:]!r}')
        self.assertEqual(git(self.host, 'rev-parse', 'master'), self.master, 'host master after the refusals')
        refs = self.ls(self.code)
        self.assertIn(f'refs/heads/ab/{cid}', refs, f'alice\'s refs after the refusals: {refs}')
        # another member sees none of it
        refs = self.ls(self.code, gitserve.auth_env(self.url, self.bob))
        self.assertEqual(refs, ['HEAD', 'refs/heads/master'], 'bob sees only the base branch')

    def test_a_plans_branch_is_shown_to_a_member_with_an_unfinished_card_of_it(self):
        """R16255 (policy plan_branches): claiming a plan's card makes plan/<P>; the member's fetches show it while
        they have a card of that plan, and nobody else's; with the policy off nothing is made or shown."""
        from brickyard.daemon.policy import read_policy_raw
        from polfile import write_policy
        r1 = self.board.post('request', 'elsewhere', 'user', 'plan it', modify=False)['id']
        pid = self.board.post('request', 'elsewhere', 'user', 'Authorized: make it', refs=[r1], modify=True)['id']

        def part():
            cid = self.board.post('request', 'scripts', 'user', 'a part', parent=pid, modify=True)['id']
            self.board.assign(cid, 'alice', 'ui')
            memberwork.claim(self.fdir, Worker('alice', self.mid), cid, 'pc')
            return cid
        write_policy(self.fdir, dict(read_policy_raw(self.fdir), plan_branches=False))
        off = part()
        self.assertEqual(self.ls(self.code), ['HEAD', 'refs/heads/master'])
        self.assertEqual(git(self.host, 'branch', '--list', 'plan/*'), '')
        row = {r['id']: r for r in memberwork.items_view(self.fdir, 'alice', {})['items']}[off]
        self.assertNotIn('plan', row)
        self.board.cancel(off, 'user', 'x')

        write_policy(self.fdir, dict(read_policy_raw(self.fdir), plan_branches=True))
        cid = part()
        row = {r['id']: r for r in memberwork.items_view(self.fdir, 'alice', {})['items']}[cid]
        self.assertEqual(row['plan'], pid)
        self.assertEqual(self.ls(self.code), ['HEAD', 'refs/heads/master', f'refs/heads/plan/{pid}'])
        self.assertEqual(self.ls(self.code, gitserve.auth_env(self.url, self.bob)), ['HEAD', 'refs/heads/master'])
        dst = os.path.join(self.tmp.name, 'clone')
        git(self.tmp.name, 'clone', '-q', self.code, dst, env=self.env)
        new = git(self.host, 'commit-tree', '-p', 'master', '-m', 'a part landed', 'master^{tree}',
                  env=dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t',
                           GIT_COMMITTER_EMAIL='t@t'))
        git(self.host, 'update-ref', f'refs/heads/plan/{pid}', new)
        git(dst, 'fetch', '-q', 'origin', env=self.env)
        self.assertEqual(git(dst, 'rev-parse', f'origin/plan/{pid}'), new)     # follows the host's
        p = git(dst, 'push', '-f', 'origin', f'HEAD:refs/heads/plan/{pid}', env=self.env, check=False)
        self.assertIn('you may push only', p.stderr)
        self.assertEqual(git(self.host, 'rev-parse', f'plan/{pid}'), new)
        self.board.cancel(cid, 'user', 'x')
        self.assertEqual(self.ls(self.code), ['HEAD', 'refs/heads/master'])    # no card of the plan left

    def test_a_members_repair_of_a_plans_landing_works_on_base(self):
        """R16510: the card that repairs a plan's landing (`carries`, core_plans) starts from base and lands
        there when a member has it too, as a host worker's does."""
        from brickyard.daemon.policy import read_policy_raw
        from polfile import write_policy
        write_policy(self.fdir, dict(read_policy_raw(self.fdir), plan_branches=True))
        r1 = self.board.post('request', 'elsewhere', 'user', 'plan it', modify=False)['id']
        pid = self.board.post('request', 'elsewhere', 'user', 'Authorized: make it', refs=[r1], modify=True)['id']
        fix = self.board.post('request', 'scripts', 'daemon', '[merge] the plan', parent=pid, modify=True,
                              carries=pid)['id']
        self.board.assign(fix, 'alice', 'ui')
        memberwork.claim(self.fdir, Worker('alice', self.mid), fix, 'pc')
        row = {r['id']: r for r in memberwork.items_view(self.fdir, 'alice', {})['items']}[fix]
        self.assertNotIn('plan', row)
        self.assertEqual(self.ls(self.code), ['HEAD', 'refs/heads/master'])
        items = self.board.fold()
        self.assertEqual(memberwork.card_base(self.fdir, items, items[fix])[1], 'master')

    def test_code_is_refused_and_knowledge_taken_without_the_switch(self):
        """R16744 (R16155-1): a member who may not contribute code: no code push, their knowledge push as before."""
        cid = self.board.post('request', 'scripts', 'user', 'a task', 'do it')['id']
        self.board.assign(cid, 'bob.b', 'ui')
        env = gitserve.auth_env(self.url, members.add(self.fdir, 'bob.b', device='box', role='executor'))
        bid = next(r['id'] for r in members.listing(self.fdir) if (r['name'], r['role']) == ('bob.b', 'executor'))
        memberwork.claim(self.fdir, Worker('bob.b', bid), cid, 'pc')
        for which in ('code', 'knowledge'):
            dst = os.path.join(self.tmp.name, 'bob-' + which)
            git(self.tmp.name, 'clone', '-q', gitserve.remote_url(self.url, 'fam', which), dst, env=env)
            commit_file(dst, 'b.md', 'b\n', f'{cid}: b')
            p = git(dst, 'push', 'origin', f'HEAD:refs/heads/ab/{cid}', env=env, check=False)
            self.assertEqual(p.returncode == 0, which == 'knowledge', f'{which}: {p.stderr[-500:]!r}')

    def test_only_the_machine_that_holds_the_card_pushes_it(self):
        """R16747: the device's token fetches (an executor from before machine tokens gets the new code with it) but
        pushes nothing, nor does the member's other executor; both repositories."""
        cid = self.held_card()
        device = gitserve.auth_env(self.url, members.add(self.fdir, 'alice', device='pc'))
        two = gitserve.auth_env(self.url, members.add_machine(self.fdir, 'alice', 'two')['token'])
        for which in ('code', 'knowledge'):
            dst = os.path.join(self.tmp.name, 'a-' + which)
            git(self.tmp.name, 'clone', '-q', gitserve.remote_url(self.url, 'fam', which), dst, env=device)
            commit_file(dst, 'x.md', 'x\n', f'{cid}: x')
            for name, env, why in (('device', device, 'machine token'), ('two', two, 'holds no card'),
                                   ('box', self.env, None)):
                p = git(dst, 'push', 'origin', f'HEAD:refs/heads/ab/{cid}', env=env, check=False)
                self.assertEqual(p.returncode == 0, why is None, f'{which} {name}: {p.stderr[-500:]!r}')
                if why:
                    self.assertIn(why, p.stderr, f'{which} {name}')

    def test_no_held_card_no_push(self):
        dst = os.path.join(self.tmp.name, 'clone')
        git(self.tmp.name, 'clone', '-q', self.code, dst, env=self.env)
        commit_file(dst, 'x.txt', 'x\n', 'x')
        p = git(dst, 'push', 'origin', 'HEAD:refs/heads/ab/R1', env=self.env, check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn('holds no card', p.stderr)

    def test_refusals(self):
        # R12659: every check names its step and carries git's stderr / the HTTP body, so a failure in the full
        # run (where only the last 1000 characters of output are kept) says which step and why
        env = dict(self.env, GIT_CONFIG_COUNT='0')          # no token
        p = git(self.tmp.name, 'ls-remote', self.code, env=env, check=False)
        self.assertNotEqual(p.returncode, 0, f'no token: ls-remote succeeded: {p.stdout!r}')
        members.revoke(self.fdir, 'alice')
        p = git(self.tmp.name, 'ls-remote', self.code, env=self.env, check=False)
        self.assertNotEqual(p.returncode, 0, f'revoked token: ls-remote succeeded: {p.stdout!r}')

        def check(step, path, headers, want):
            req = urllib.request.Request(self.url + path, headers=headers)
            try:
                with urllib.request.urlopen(req) as r:    # R13206: no time limit (a loaded full run is slow)
                    code, body = r.status, r.read(300)
            except urllib.error.HTTPError as e:
                code, body = e.code, e.read(300)
                e.close()
            self.assertEqual(code, want, f'{step}: {body!r}')
        auth = {'Authorization': 'Bearer ' + self.bob, 'X-AB-Member': '1'}
        refs = '/git/fam/code/info/refs?service=git-upload-pack'
        check('no token', refs, {}, 403)
        check('the owner', refs, {'Authorization': 'Bearer ' + members.owner_token(self.fdir)}, 403)
        box = members.add(self.fdir, members.OWNER, device='box', role='executor')
        check('an executor', refs, {'Authorization': 'Bearer ' + box}, 403)
        check('member bob at the computer itself', refs, {'Authorization': auth['Authorization']}, 200)
        check('the dumb protocol', '/git/fam/code/info/refs', auth, 403)
        check('a dumb file path', '/git/fam/code/objects/info/packs', auth, 404)
        check('member bob', refs, auth, 200)
        members.disable(self.fdir)
        check('cooperate off', refs, auth, 403)

    def test_transfer_slots_are_per_server(self):
        """R13206: a console server counts only its own git transfers. Another server in the same process (the full
        run starts many) with all its slots taken does not make this one answer 503."""
        other = make_server(self.fdir, port=0)
        threading.Thread(target=other.serve_forever, daemon=True).start()
        host, port = other.server_address[:2]
        auth = {'Authorization': 'Bearer ' + self.bob, 'X-AB-Member': '1'}
        conns = []
        try:
            # MAX_PROCS fetches on the other server that send their headers and never their body: each holds a slot
            for _ in range(gitserve.MAX_PROCS):
                c = http.client.HTTPConnection(host, port)
                c.putrequest('POST', '/git/fam/code/git-upload-pack')
                for k, v in dict(auth, **{'Content-Type': 'application/x-git-upload-pack-request',
                                          'Content-Length': '100'}).items():
                    c.putheader(k, v)
                c.endheaders()
                conns.append(c)
            # R13362: wait until the held fetches hold every slot, and only then ask for the 503. A request sent
            # before that can take the last slot first (the held fetches take theirs in server threads, later
            # under load): that held fetch is answered 503 and the slots never fill. A held fetch answered at all
            # fails the test here instead of waiting for a full server that never comes.
            while other.git_slots._value:
                for c in conns:
                    if select.select([c.sock], [], [], 0)[0]:
                        r = c.getresponse()
                        self.fail(f'a held fetch was answered {r.status}: {r.read(300)!r}')
                time.sleep(0.05)
            req = urllib.request.Request(
                f'http://{host}:{port}/git/fam/code/info/refs?service=git-upload-pack', headers=auth)
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(req).close()
            cm.exception.close()
            self.assertEqual(cm.exception.code, 503, 'the other server with every slot held')
            p = git(self.tmp.name, 'ls-remote', self.code, env=self.env, check=False)
            self.assertEqual(p.returncode, 0, f'this server while the other is full: {p.stderr[-500:]!r}')
        finally:
            for c in conns:     # the held fetches get their (bad) body: git answers an error and exits
                try:
                    c.send(b'0' * 100)
                except OSError:
                    pass
                c.close()
            # the held transfers end (their git children exit) before tearDown removes the repositories
            for _ in range(gitserve.MAX_PROCS):
                other.git_slots.acquire()
            other.shutdown()
            other.server_close()

    def test_namespace_names(self):
        self.assertEqual(gitserve.namespace('alice'), 'm-alice')
        self.assertEqual(gitserve.namespace('a.b_c'), 'm-a_2eb_5fc')
        self.assertNotEqual(gitserve.namespace('a.b'), gitserve.namespace('a_b'))


if __name__ == '__main__':
    unittest.main()
