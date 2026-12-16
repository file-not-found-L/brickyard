"""R16253 (R16179-1): daemon/core_plans.py -- a finished plan's branch goes into base as a whole. Real git on temp
repos, the merge queue's fake suite (test_mergequeue).

Run: python -m pytest tests/test_core_plans.py
"""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'src'))

from brickyard import gittrack  # noqa: E402
import test_mergequeue  # noqa: E402
from test_daemon import Base  # noqa: E402
from test_mergequeue import commit, git  # noqa: E402


class PlanLandingTest(Base):
    """`plan_branches` is not set here: it is on by default."""
    rows = ('| scripts | long | ai | running | 3 | | |',)
    policy = dict(Base.policy, merge_queue=True, max_concurrent_turns=3, scale_by_backlog=True)
    acts = test_mergequeue.DaemonMergeQueueTest.acts
    inst = test_mergequeue.DaemonMergeQueueTest.inst

    def setUp(self):
        super().setUp()
        self.repo = test_mergequeue.make_repo(os.path.join(self.tmp.name, 'repo'))
        self.write_policy(**self.policy, repos={'scripts': [self.repo]},
                          worktrees={'scripts': {'repo': self.repo, 'test': test_mergequeue.suite_cmd(self.tmp.name)}})
        self._runner = test_mergequeue.mergequeue.RUNNER
        test_mergequeue.mergequeue.RUNNER = test_mergequeue.mergequeue.SyncRunner()
        self.master0 = self.sha('master')

    def tearDown(self):
        test_mergequeue.mergequeue.RUNNER = self._runner
        super().tearDown()

    def sha(self, ref):
        return git('-C', self.repo, 'rev-parse', ref)

    def has(self, br):
        return bool(git('-C', self.repo, 'branch', '--list', br).strip())

    def item(self, iid):
        return self.board.fold()[iid]

    def plan(self, parts=2):
        """-> (plan card, its part cards); the plan card is held by a session outside the family's workloads."""
        r1 = self.board.post('request', 'elsewhere', 'user', 'plan it', modify=False)['id']
        pid = self.board.post('request', 'elsewhere', 'user', 'Authorized: make it', refs=[r1], modify=True)['id']
        self.board.claim(pid, 'elsewhere', 'me')
        return pid, [self.board.post('request', 'scripts', 'brickyard', f'part {n}', parent=pid, modify=True)['id']
                     for n in range(parts)]

    def worker(self, iid):
        """-> (instance, worktree info) of the started instance that holds card `iid`."""
        a = self.item(iid)['instance']
        self.assertTrue(a, f'{iid} was not started')
        return a, self.inst(a)['worktree']

    def hand_in(self, iid, name, text, wait=None, **extra):
        """The worker of `iid` commits file `name` and hands the card in (`wait`: waits on that instead of done)."""
        a, wt = self.worker(iid)
        msg = f'{iid}: {name}'
        sha = commit(wt['path'], name, text, msg=msg)
        env = {'AB_WORKTREE': wt['path'], 'AB_WORKTREE_REPO': wt['repo'], 'AB_WORKTREE_BASE': wt['base'],
               'AB_WORKTREE_BRANCH': wt['branch']}
        extra = dict(extra, merge=gittrack.merge_record({wt['path']: [[sha, msg]]}, env))
        if wait:
            self.board.wait(iid, a, [wait], 'made it', sha, extra=extra)
        else:
            self.board.done(iid, a, 'made it', extra=extra)
        self.rt.finish(a)
        return sha

    def in_plan(self, pid, parts, text=None):
        """Every part handed in and merged into the plan's branch."""
        self.tick()
        for n, p in enumerate(parts):
            self.hand_in(p, f'p{n}.txt', text or f'{n}\n')
        self.acts(6)
        for p in parts:
            self.assertEqual((self.item(p)['merge']['state'], self.item(p)['merge']['base']), ('merged', f'plan/{pid}'))

    def test_the_parts_land_in_the_plan_branch_and_the_whole_plan_in_master(self):
        pid, (a, b) = self.plan()
        self.tick()
        self.hand_in(a, 'p0.txt', '0\n', after_merge='rebuild the exe')
        self.acts(4)
        self.assertEqual(self.item(a)['merge']['state'], 'merged')
        self.assertIsNone(self.item(a)['merge']['followup'])            # its step waits for the plan to go live
        self.hand_in(b, 'p1.txt', '1\n')
        self.acts(4)
        self.assertEqual(self.sha('master'), self.master0)
        self.assertEqual(sorted(git('-C', self.repo, 'diff', '--name-only', f'master..plan/{pid}').split()),
                         ['p0.txt', 'p1.txt'])
        commit(self.repo, 'other.txt', 'x\n')                           # master moved meanwhile: the train rebases
        self.board.done(pid, 'me', 'all parts done')
        acts = self.acts(4)
        landed = [e for e in acts if e['action'] == 'plan_landed']
        self.assertEqual([(e['plan'], sorted(e['items'])) for e in landed], [(pid, sorted([a, b]))])
        self.assertTrue(all(os.path.exists(os.path.join(self.repo, f)) for f in ('p0.txt', 'p1.txt', 'other.txt')))
        for i in (a, b):
            m = self.item(i)['merge']
            self.assertEqual((m['state'], m['base'], m['landed'], m['plan']), ('merged', 'master', self.sha('master'), pid))
        step = self.item(self.item(a)['merge']['followup'])
        self.assertIn('rebuild the exe', step['body'])
        self.assertEqual(self.reg().data.get('plans'), {})
        self.assertFalse(os.path.isdir(os.path.join(self.tmp.name, f'repo-plan-{pid}')))

    def test_a_part_waiting_for_the_user_holds_the_plan(self):
        pid, parts = self.plan()
        self.in_plan(pid, parts)
        q = self.board.post('request', 'user', 'scripts', 'which one?', parent=parts[0])['id']
        self.board.done(pid, 'me', 'done', force=True)
        self.assertNotIn('merge_start', self.kinds(self.acts(3)))
        self.assertEqual(self.sha('master'), self.master0)
        self.board.done(q, 'user', 'this one', force=True)
        self.assertIn('plan_landed', self.kinds(self.acts(3)))
        self.assertNotEqual(self.sha('master'), self.master0)
        self.assertFalse(self.has(f'plan/{pid}'))

    def test_a_part_waiting_on_a_restart_is_live_with_the_plan(self):
        """Neither it nor the plan card (waiting for its children) can finish before the plan lands."""
        pid, (a,) = self.plan(1)
        self.board.wait(pid, 'me', ['children'], 'waiting for the parts')
        self.tick()
        self.hand_in(a, 'p0.txt', '0\n', wait='restart:daemon')
        acts = self.acts(6)
        self.assertIn('plan_landed', self.kinds(acts))
        m = self.item(a)['merge']
        self.assertEqual((m['base'], m['landed']), ('master', self.sha('master')))

    def test_a_conflict_goes_to_one_card_that_lands_the_plan_from_master(self):
        pid, (a,) = self.plan(1)
        self.in_plan(pid, [a])
        commit(self.repo, 'p0.txt', 'master\n')
        master = self.sha('master')
        self.board.done(pid, 'me', 'done')
        self.acts(3)
        fixes = [i for i in self.board.fold().values() if i['title'].startswith('[merge]')]
        self.assertEqual([(i['parent'], i['to']) for i in fixes], [(pid, 'scripts')])
        fix = fixes[0]['id']
        self.assertIn(f'cherry-pick master..plan/{pid}', fixes[0]['body'])
        self.assertEqual(self.sha('master'), master)
        self.acts(2)
        inst, wt = self.worker(fix)
        self.assertEqual((wt['base'], wt.get('plan')), ('master', None))
        # the plan's commit over again on master, with its own subject (it names the part): the repair hands it in (R16536)
        sha = commit(wt['path'], 'p0.txt', 'both\n', msg=f'{a}: p0.txt')
        env = {'AB_WORKTREE': wt['path'], 'AB_WORKTREE_REPO': wt['repo'], 'AB_WORKTREE_BASE': wt['base'],
               'AB_WORKTREE_BRANCH': wt['branch']}
        with mock.patch.dict(os.environ, env):
            extra = gittrack.at_done(dict(self.item(fix), git_base={wt['path']: master}))
            extra['merge'] = gittrack.merge_record(extra['commits'])
        self.assertEqual(extra['merge']['shas'], [sha])
        self.board.done(fix, inst, 'repaired', extra=extra)
        self.rt.finish(inst)
        acts = self.acts(5)
        self.assertIn('plan_landed', self.kinds(acts))
        self.assertEqual(git('-C', self.repo, 'show', 'master:p0.txt'), 'both')
        self.assertEqual(self.item(a)['merge']['landed'], self.sha('master'))
        self.assertFalse(self.has(f'plan/{pid}'))
        self.assertEqual(len([i for i in self.board.fold().values() if i['title'].startswith('[merge]')]), 1)

    def test_a_repair_that_left_a_commit_out_does_not_count_as_the_plan(self):
        pid, (a,) = self.plan(1)
        self.in_plan(pid, [a])
        commit(self.repo, 'p0.txt', 'master\n')
        self.board.done(pid, 'me', 'done')
        self.acts(5)
        fix = next(i['id'] for i in self.board.fold().values() if i['title'].startswith('[merge]'))
        self.hand_in(fix, 'unrelated.txt', 'x\n')
        acts = self.acts(5)
        self.assertNotIn('plan_landed', self.kinds(acts))
        self.assertTrue(self.has(f'plan/{pid}'))
        self.assertEqual(self.item(a)['merge']['base'], f'plan/{pid}')

    def cancelled(self):
        pid, (a,) = self.plan(1)
        self.in_plan(pid, [a])
        self.board.cancel(pid, 'user', 'not wanted')
        self.acts(3)
        asks = [i for i in self.board.fold().values() if i.get('type') == 'cancelled_plan']
        self.assertEqual([i['to'] for i in asks], ['user'])             # once
        self.assertIn(a, asks[0]['body'])
        self.assertEqual(self.sha('master'), self.master0)
        return pid, a, asks[0]['id']

    def test_a_cancelled_plan_is_thrown_away_when_the_user_says_so(self):
        pid, a, q = self.cancelled()
        self.board.done(q, 'user', 'discard', force=True)
        self.assertIn('plan_discarded', self.kinds(self.acts(2)))
        self.assertFalse(self.has(f'plan/{pid}'))
        self.assertEqual(self.item(a)['merge']['state'], 'dropped')
        self.assertEqual(self.sha('master'), self.master0)

    def test_a_cancelled_plan_still_lands_when_the_user_says_so(self):
        pid, a, q = self.cancelled()
        self.board.done(q, 'user', 'merge', force=True)
        self.assertIn('plan_landed', self.kinds(self.acts(3)))
        self.assertEqual(self.item(a)['merge']['landed'], self.sha('master'))

    def test_a_landing_the_daemon_lost_is_finished_from_git(self):
        """A restart after the fast-forward, before its result was applied."""
        pid, (a,) = self.plan(1)
        self.in_plan(pid, [a])
        git('-C', self.repo, 'merge', '-q', '--ff-only', f'plan/{pid}')
        self.board.done(pid, 'me', 'done')
        acts = self.acts(2)
        self.assertIn('plan_landed', self.kinds(acts))
        self.assertNotIn('merge_start', self.kinds(acts))
        self.assertEqual(self.item(a)['merge']['landed'], self.sha('master'))


if __name__ == '__main__':
    unittest.main()
