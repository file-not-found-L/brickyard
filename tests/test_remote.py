"""R9045-4: `ab` on a member's machine (AB_REMOTE): show / post / done over the host's /api/member/*, knowledge
read from the member's clone, no local board folder."""
import contextlib
import io
import json
import os
import subprocess
import sys
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'src'))
sys.path.insert(0, HERE)

from brickyard import cli, members, memberwork, remote  # noqa: E402
from brickyard.board_base import Worker  # noqa: E402
from test_ui import ServerBase  # noqa: E402

FWD = {'X-Forwarded-For': '203.0.113.9'}
ENTRY = """---
title: Widget calibration drift on the frobnicator
keywords: [widget, calibration, frobnicator, drift]
---
The frobnicator's widget calibration drifts after a restart.
"""


def git(cwd, *args):
    subprocess.run(['git', '-C', cwd, *args], check=True, capture_output=True, text=True)
    return subprocess.run(['git', '-C', cwd, 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()


class RemoteAbTest(ServerBase):
    runtime = False

    def setUp(self):
        super().setUp()
        members.add(self.fdir, 'alice')
        got = members.add_machine(self.fdir, 'alice', 'box')       # R16747: the executor's own token
        self.tok, self.mid = got['token'], got['id']
        members.enable(self.fdir)
        members.set_setting(self.fdir, 'alice', 'can_code', True)      # R16744
        self.member = os.path.join(self.tmp.name, 'member')       # the member's machine: no board folder
        self.clone = os.path.join(self.member, 'clone')
        # R11202: knowledge comes from the clone of the knowledge repository, never the code clone's .brickyard
        self.kclone = os.path.join(self.member, 'knowledge-repo')
        os.makedirs(os.path.join(self.kclone, 'knowledge'))
        with open(os.path.join(self.kclone, 'knowledge', 'widget-drift.md'), 'w', encoding='utf-8') as fh:
            fh.write(ENTRY)
        os.makedirs(os.path.join(self.clone, '.brickyard', 'knowledge'))
        with open(os.path.join(self.clone, '.brickyard', 'knowledge', 'stale-copy.md'), 'w', encoding='utf-8') as fh:
            fh.write(ENTRY.replace('widget', 'gadget'))
        self.cfg = {'url': self.c.base, 'family': os.path.basename(self.fdir), 'token': self.tok,
                    'instance': 'run1', 'clone': self.clone, 'knowledge': self.kclone, 'headers': FWD}
        self.write_cfg()
        env = mock.patch.dict(os.environ, {remote.ENV: self.cfg_path})
        env.start()
        self.addCleanup(env.stop)

    def write_cfg(self, **more):
        self.cfg.update(more)
        self.cfg_path = os.path.join(self.member, 'remote.json')
        with open(self.cfg_path, 'w', encoding='utf-8') as fh:
            json.dump(self.cfg, fh)
        remote._CFG_MEMO.clear()

    def ab(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(['--board', os.path.join(self.member, 'nowhere', '_board'), '--as', 'scripts', *argv])
        return rc, out.getvalue(), err.getvalue()

    def claimed_card(self, title='calibrate the frobnicator widget', body='', modify=None):
        cid = self.board.post('request', 'scripts', 'user', title, body, modify=modify)['id']
        memberwork.assign(self.fdir, cid, 'alice')
        memberwork.claim(self.fdir, Worker('alice', self.mid), cid, 'run1')
        return cid

    def fields(self, **f):
        data = dict({'conclusion': 'did it', 'explain': 'all fine', 'basis': [{'fact': 'none (test)', 'from': 'none'}],
                     'knowledge': 'none'}, **f)
        p = os.path.join(self.member, 'fields.json')
        with open(p, 'w', encoding='utf-8') as fh:
            json.dump(data, fh)
        return p

    def test_show_reads_the_card_over_the_api_without_host_paths(self):
        cid = self.claimed_card(body='see C:\\Users\\owner\\secret\\plan.md and /home/owner/x.txt')
        rc, out, err = self.ab('show', cid)
        self.assertEqual(rc, 0, err)
        self.assertIn('calibrate the frobnicator widget', out)
        self.assertNotIn('owner', out)
        self.assertIn(memberwork.HOST_PATH, out)
        self.assertFalse(os.path.exists(os.path.join(self.member, 'nowhere')))     # no local board made

    def test_post_goes_to_the_host_assigned_to_the_member(self):
        cid = self.claimed_card()
        rc, out, err = self.ab('post', '--to', 'scripts', '--parent', cid, '--title', 'a part', '--body', 'x')
        self.assertEqual(rc, 0, err)
        it = self.items()[out.strip()]
        self.assertEqual((it['parent'], it['assignee'], it['from']), (cid, 'alice', 'scripts'))

    def code_worktree(self):
        """-> (origin, wt): a bare origin with master and the member's worktree cloned from it; the host's
        workload has a code repo (R9181: a hand-in with a branch needs one, memberwork.merge_record)."""
        origin = os.path.join(self.tmp.name, 'origin.git')
        subprocess.run(['git', 'init', '--bare', '-b', 'master', origin], check=True, capture_output=True)
        wt = os.path.join(self.member, 'wt')
        subprocess.run(['git', 'clone', origin, wt], check=True, capture_output=True)
        git(wt, 'config', 'user.email', 't@example.com')
        git(wt, 'config', 'user.name', 't')
        with open(os.path.join(wt, 'a.txt'), 'w') as fh:
            fh.write('a\n')
        git(wt, 'add', 'a.txt')
        git(wt, 'commit', '-m', 'base')
        git(wt, 'push', 'origin', 'HEAD:master')
        git(wt, 'fetch', 'origin')
        from brickyard.daemon.policy import read_policy_raw
        from polfile import write_policy
        repo = os.path.join(self.tmp.name, 'repo').replace('\\', '/')
        write_policy(self.fdir, dict(read_policy_raw(self.fdir), worktrees={'scripts': {'repo': repo}}))
        self.write_cfg(worktree=wt)
        return origin, wt

    def commit_card(self, wt, cid):
        with open(os.path.join(wt, 'a.txt'), 'w') as fh:
            fh.write('b\n')
        git(wt, 'add', 'a.txt')
        return git(wt, 'commit', '-m', f'{cid}: change a')

    def test_done_hands_in_fields_and_pushes_the_card_branch(self):
        origin, wt = self.code_worktree()
        cid = self.claimed_card()
        sha = self.commit_card(wt, cid)
        rc, out, err = self.ab('done', cid, '--fields-file', self.fields())
        self.assertEqual(rc, 0, err)
        it = self.items()[cid]
        self.assertEqual(it['state'], 'done')
        self.assertEqual(it['fields']['conclusion'], 'did it')
        self.assertEqual(it['delivery'], {'member': 'alice', 'branch': f'ab/{cid}', 'commit': sha})
        self.assertIn('merge', it, it)
        self.assertEqual((it['merge']['state'], it['merge']['branch'], it['merge']['shas']),
                         ('pending', f'ab/{cid}', [sha]))      # a fields hand-in also awaits the merge queue
        heads = subprocess.run(['git', '-C', origin, 'for-each-ref', '--format=%(refname) %(objectname)'],
                               capture_output=True, text=True).stdout
        self.assertIn(f'refs/heads/ab/{cid} {sha}', heads)
        self.assertNotIn(sha, [ln.split()[1] for ln in heads.splitlines() if ln.startswith('refs/heads/master')])

    def test_done_checks_knowledge_against_the_clone(self):
        cid = self.claimed_card()
        rc, out, err = self.ab('done', cid, '--fields-file', self.fields(knowledge='no-such-entry'))
        self.assertEqual(rc, 2)
        self.assertIn('knowledge names no entry', err)
        self.assertEqual(self.items()[cid]['state'], 'claimed')
        rc, out, err = self.ab('done', cid, '--fields-file', self.fields(knowledge='stale-copy'))
        self.assertEqual(rc, 2)                       # R11202: an entry only in the code clone does not count
        rc, out, err = self.ab('done', cid, '--fields-file', self.fields(knowledge='widget-drift'))
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.items()[cid]['fields']['knowledge'], 'widget-drift')

    def test_done_refuses_code_names_in_explain(self):
        cid = self.claimed_card()
        rc, out, err = self.ab('done', cid, '--fields-file', self.fields(explain='changed remote_home() in remote.py'))
        self.assertEqual(rc, 2)
        self.assertIn('basis[].from or changes', err)

    def test_knowledge_reads_the_clone(self):
        rc, out, err = self.ab('plan', 'knowledge', 'list', os.path.join(self.member, 'owner-plan-not-here'))
        self.assertEqual(rc, 0, err)
        self.assertIn('widget-drift.md', out)
        self.assertNotIn('stale-copy.md', out)       # R11202: not from the code clone
        cid = self.claimed_card()
        rc, out, err = self.ab('plan', 'knowledge', 'near', 'x', cid, '--text', 'widget calibration drift')
        self.assertEqual(rc, 0, err)
        self.assertIn('widget-drift.md', out)

    def test_brief_hints_are_matched_on_the_member_machine(self):
        cid = self.claimed_card(title='widget calibration drift on the frobnicator after restart')
        pre = remote.preclaim(remote.config(), cid)
        self.assertEqual(pre['id'], cid)
        self.assertIn('widget-drift.md', [n for n, _t in pre['hints'] + pre['more']])
        self.assertTrue(any('frobnicator' in ln for ln in pre['lines']))

    def test_other_board_commands_are_refused(self):
        for argv in (('list',), ('claim', 'R1'), ('inbox',)):
            rc, out, err = self.ab(*argv)
            self.assertEqual(rc, 2, argv)
            self.assertIn("not available on a member's machine", err)

    # ------------------------------------------------------------ R14520: wait / note / read / cause, the guards
    def test_wait_on_a_child_goes_to_the_host_and_is_settled_there(self):
        cid = self.claimed_card()
        rc, out, err = self.ab('post', '--to', 'scripts', '--parent', cid, '--title', 'a part')
        self.assertEqual(rc, 0, err)
        child = out.strip()
        rc, out, err = self.ab('wait', cid, '--on', 'children', '--fields-file', self.fields())
        self.assertEqual(rc, 0, err)
        self.assertIn(f'child:{child}', out)
        it = self.items()[cid]
        self.assertEqual((it['state'], it['waiting']['pending'], it['waiting']['resume']),
                         ('claimed', [f'child:{child} (open)'], True))      # R601: a children wait resumes
        ev = [e for e in self.board.events() if e.get('op') == 'wait' and e.get('id') == cid][-1]
        self.assertEqual(ev['fields']['conclusion'], 'did it')      # the round handed in with the wait

    def test_wait_checks_the_fields_and_relays_the_hosts_refusal(self):
        cid = self.claimed_card()
        rc, out, err = self.ab('wait', cid, '--on', 'children', '--fields-file',
                               self.fields(explain='changed remote_home() in remote.py'))
        self.assertEqual(rc, 2)
        self.assertIn('basis[].from or changes', err)
        rc, out, err = self.ab('wait', cid, '--on', 'restart:daemon', '--fields-file', self.fields())
        self.assertEqual(rc, 2)                   # R14600: no worktree commit, so no change a restart could load
        self.assertIn('no commit past master', err)
        self.assertEqual(self.items()[cid]['state'], 'claimed')
        self.assertFalse(self.items()[cid].get('waiting'))

    def test_restart_wait_pushes_the_card_branch_and_hands_it_in(self):
        """R14600: as `ab done`: the worktree goes to ab/<id> and the host records it to merge while the card waits."""
        origin, wt = self.code_worktree()
        cid = self.claimed_card()
        sha = self.commit_card(wt, cid)
        rc, out, err = self.ab('wait', cid, '--on', 'restart:daemon', '--fields-file', self.fields())
        self.assertEqual(rc, 0, err)
        self.assertIn('restart:daemon', out)
        it = self.items()[cid]
        self.assertEqual((it['state'], it['delivery'], it['merge']['state'], it['waiting']['commit']),
                         ('claimed', {'member': 'alice', 'branch': f'ab/{cid}', 'commit': sha}, 'pending', sha))
        heads = subprocess.run(['git', '-C', origin, 'for-each-ref', '--format=%(refname) %(objectname)'],
                               capture_output=True, text=True).stdout
        self.assertIn(f'refs/heads/ab/{cid} {sha}', heads)

    def test_note_read_and_cause_go_to_the_host(self):
        cid = self.claimed_card()
        rc, out, err = self.ab('note', cid, '--text', 'a fact found later')
        self.assertEqual(rc, 0, err)
        self.assertIn('a fact found later', [n['text'] for n in self.items()[cid]['notes']])
        rc, out, err = self.ab('read', cid)
        self.assertEqual(rc, 0, err)
        rc, out, err = self.ab('cause', cid, '--wrong', 'only')
        self.assertEqual(rc, 4)                   # the board checks the form (Board.record_cause)
        self.assertIn('not recorded', err)
        rc, out, err = self.ab('cause', cid, '--not-a-fix', 'a new feature')
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.items()[cid]['cause'].get('not_a_fix'), 'a new feature')
        other = self.board.post('request', 'scripts', 'user', 'not alice\'s')['id']
        rc, out, err = self.ab('note', other, '--text', 'x')
        self.assertEqual(rc, 4)                   # outside the member's scope (403)

    def test_proc_runs_on_this_machine(self):
        """R14595: registered in the executor's own folder; the card this instance holds waits on proc:<pid> on
        the host (the executor meets it, /api/member/resolve_proc)."""
        cid = self.claimed_card()
        local = os.path.join(self.member, 'exec', '_board')
        os.makedirs(local)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(['--board', local, '--as', 'scripts', '--instance', 'loc1', 'proc', 'add', '--pid',
                           str(os.getpid()), '--label', 'a test process', '--keep'])
        self.assertEqual(rc, 0, err.getvalue())
        from brickyard import procs
        self.assertEqual([e['pid'] for e in procs.read_procs(os.path.dirname(local), 'scripts', 'loc1')],
                         [os.getpid()])
        self.assertIn(f'{cid} now waits on it', out.getvalue())
        self.assertEqual(self.items()[cid]['waiting']['on'], [f'proc:{os.getpid()}'])
        self.assertEqual(self.board.proc_gates(), {})        # not the host's process to watch

    def test_handoff_posts_on_the_host_and_keeps_the_card(self):
        """R14733 (was refused, R14555): the record goes to the host's board; the card stays this instance's (its
        executor moves it to the successor); show with no hand-off named in the file finds none."""
        from brickyard import handoff
        cid = self.claimed_card()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = handoff.main(['--as', 'scripts', 'write', '--doing', 'x', '--next', 'y'])
        self.assertEqual(rc, 0, err.getvalue())
        self.assertIn(cid, out.getvalue())
        (ho,) = [i for i in self.items().values() if i.get('type') == 'handoff']
        self.assertEqual((ho['poster'], ho['to']), (f'm.alice.{self.mid}-run1', 'scripts'))
        self.assertEqual(json.loads(ho['body'])['kept'], [{'id': cid}])
        self.assertEqual((self.items()[cid]['state'], self.items()[cid]['instance']), ('claimed', f'm.alice.{self.mid}-run1'))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            self.assertEqual(handoff.main(['--as', 'scripts', 'show', '--latest']), 4)

    def guarded_repo(self):
        from brickyard.daemon.policy import read_policy_raw
        from polfile import write_policy
        repo = os.path.join(self.tmp.name, 'repo')
        os.makedirs(repo)
        write_policy(self.fdir, dict(read_policy_raw(self.fdir), worktrees={'scripts': {'repo': repo.replace('\\', '/')}}))
        return repo

    def test_modify_guard_reads_the_host_board(self):
        from brickyard import modifyguard
        repo = self.guarded_repo()
        cid = self.claimed_card(modify=False)
        path = os.path.join(repo, 'x.py')
        # the member's machine has no board folder: the guard asks the host for the file's instance
        why = modifyguard.refusal(path, None, 'local-uuid', self.fdir, None, None, self.cfg_path)
        self.assertIn(f'{cid} is not authorized', why)
        self.assertEqual(modifyguard.refusal(path, None, 'local-uuid', self.fdir), '')   # no remote: nothing known
        self.write_cfg(instance='run2')
        remote._GUARD_MEMO.clear()
        self.assertEqual(modifyguard.refusal(path, None, 'local-uuid', self.fdir, None, None, self.cfg_path), '')

    def test_cause_gate_and_hook_entry_read_the_host_board(self):
        sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'adapters', 'claude_code'))
        import hook_entry
        repo = self.guarded_repo()
        cid = self.claimed_card(modify=True)
        data = {'hook_event_name': 'PreToolUse', 'tool_name': 'Edit',
                'tool_input': {'file_path': os.path.join(repo, 'x.py')}}
        g = hook_entry.guard_from_env({'AB_REMOTE': self.cfg_path, 'AB_INSTANCE': 'local-uuid',
                                       'AB_FAMILY_DIR': self.fdir})
        out = hook_entry.dispatch(data, env={}, guard=g)
        self.assertEqual(out['hookSpecificOutput']['permissionDecision'], 'deny')
        self.assertIn(f'{cid} has no cause on record', out['hookSpecificOutput']['permissionDecisionReason'])
        self.assertEqual(self.ab('cause', cid, '--not-a-fix', 'new')[0], 0)
        remote._GUARD_MEMO.clear()
        out = hook_entry.dispatch(data, env={}, guard=g) or {}
        self.assertNotIn('permissionDecision', out.get('hookSpecificOutput') or {})

    def test_guard_lets_the_write_through_when_the_host_is_unreachable(self):
        from brickyard import modifyguard
        repo = self.guarded_repo()
        self.claimed_card(modify=False)
        self.write_cfg(url='http://127.0.0.1:9')
        remote._GUARD_MEMO.clear()
        self.assertEqual(modifyguard.refusal(os.path.join(repo, 'x.py'), None, 'i', self.fdir, None, None,
                                             self.cfg_path), '')

    def test_host_unreachable_is_said(self):
        self.write_cfg(url='http://127.0.0.1:9')
        rc, out, err = self.ab('show', 'R1')
        self.assertEqual(rc, 5)
        self.assertIn('cannot reach the host board', err)

    def test_api_version_mismatch_is_refused(self):
        # a runner of api 1 (before show / fields) is told both numbers instead of misreading a reply
        code, res = self.c.post('/api/member/show', {'api': 1, 'id': 'R1'},
                                headers=dict(FWD, Authorization='Bearer ' + self.tok))[:2]
        self.assertEqual(code, 409, res)
        self.assertIn(f'api {memberwork.API_VERSION}', res['error'])
