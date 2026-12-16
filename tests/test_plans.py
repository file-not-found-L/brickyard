"""R16244 (R16179-1): plans.py -- which plan a card belongs to, and when a plan may go live as a whole.

Run: python -m pytest tests/test_plans.py
"""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'src'))

from brickyard import board_waits, plans  # noqa: E402


def card(iid, seq, state='open', parent=None, refs=(), modify=True, **kw):
    return dict(id=iid, seq=seq, kind=kw.pop('kind', 'request'), to=kw.pop('to', 'w'), state=state, parent=parent,
                refs=list(refs), modify=modify, **kw)


def board(*cards):
    return {c['id']: c for c in cards}


class PlansTest(unittest.TestCase):
    def setUp(self):
        # R1 a Plan round (not authorized), R2 the authorized round that Quotes it = the plan card, R3/R4 its
        # parts, R5 a part of R3, R6 a card under no plan, R7 a FYI notice under the plan
        self.items = board(card('R1', 1, 'done', modify=False, discuss=True),
                           card('R2', 2, 'claimed', refs=['R1'], waiting={'on': ['children']}),
                           card('R3', 3, 'claimed', parent='R2'),
                           card('R4', 4, parent='R2'),
                           card('R5', 5, parent='R3'),
                           card('R6', 6),
                           card('R7', 7, kind='notice', to='user', parent='R2'))

    def test_plan_of_is_the_topmost_plan_card(self):
        self.assertTrue(plans.is_plan(self.items['R2'], self.items))
        self.assertFalse(plans.is_plan(self.items['R1'], self.items))
        for i in ('R2', 'R3', 'R4', 'R5'):
            self.assertEqual(plans.plan_of(self.items, i), 'R2', i)
        self.assertIsNone(plans.plan_of(self.items, 'R6'))
        self.assertIsNone(plans.plan_of(self.items, 'R1'))
        self.assertIsNone(plans.plan_of(self.items, 'R404'))
        # an authorized Quote of an authorized round is no new plan (R8385: only the round that makes it)
        self.items['R8'] = card('R8', 8, refs=['R2'])
        self.assertIsNone(plans.plan_of(self.items, 'R8'))

    def test_the_repair_of_a_plans_landing_works_on_base(self):
        """R17067: told by the card itself (`carries`, there from its post on). The registry names it only once the
        daemon's tick is saved: the owner's executor started R17058 before that, on the plan's branch."""
        self.items['R8'] = card('R8', 8, parent='R2', carries='R2')
        self.items['R9'] = card('R9', 9, parent='R8')
        self.assertEqual([plans.card_plan(self.items, i) for i in ('R3', 'R8', 'R9')], ['R2', None, None])

    def test_branch_names(self):
        self.assertEqual(plans.branch('R2'), 'plan/R2')
        self.assertEqual(plans.plan_id('plan/R2'), 'R2')
        self.assertIsNone(plans.plan_id('master'))
        self.assertIsNone(plans.plan_id('plan/'))

    def test_status_waits_for_every_part_merged_or_closed(self):
        self.assertEqual(plans.members(self.items, 'R2'), ['R2', 'R3', 'R4', 'R5'])    # the notice is no part
        s = plans.status(self.items, 'R2')
        self.assertFalse(s['ready'])
        self.assertEqual(s['blocking'], ['R2', 'R3', 'R4', 'R5'])
        merged = {'state': 'merged', 'branch': 'w/x', 'base': 'plan/R2'}
        self.items['R3'].update(state='done', merge=merged)
        self.items['R4'].update(state='cancelled')
        self.items['R5'].update(state='done', merge=dict(merged, state='pending'))       # not in the branch yet
        self.assertEqual(plans.status(self.items, 'R2')['blocking'], ['R2', 'R5'])
        # R16191: a part waiting for the user's answer holds the plan, and is named
        self.items['R5'].update(state='claimed', merge=None, waiting={'on': ['user']})
        self.assertEqual(plans.status(self.items, 'R2')['waiting_user'], ['R5'])
        # R16179 basis 3: merged counts, though it still waits on a restart
        self.items['R5'].update(merge=dict(merged), waiting={'on': ['restart:daemon'], 'pending': ['restart:daemon']})
        self.assertEqual(plans.status(self.items, 'R2')['blocking'], ['R2'])
        self.items['R2'].update(state='done', waiting=None)
        self.assertEqual(plans.status(self.items, 'R2'), {'ready': True, 'blocking': [], 'waiting_user': []})
        self.items['R2'].update(state='cancelled')          # R16253: never by itself: the user is asked
        self.assertFalse(plans.status(self.items, 'R2')['ready'])

    def test_a_restart_wait_does_not_hold_the_plan_it_waits_for(self):
        """R16253: a part waiting on a restart can only be met once the plan is live; its parent and the plan card
        wait for it, so they do not hold the plan either. A part that waits for anything else does."""
        merged = {'state': 'merged', 'branch': 'w/x', 'base': 'plan/R2'}
        self.items['R5'].update(state='claimed', merge=dict(merged), waiting={'pending': ['restart:daemon']})
        self.items['R3'].update(waiting={'pending': ['child:R5 (claimed)']})
        self.items['R4'].update(state='done')
        self.items['R2'].update(waiting={'pending': ['child:R3 (claimed)']})
        self.assertEqual(plans.status(self.items, 'R2'), {'ready': True, 'blocking': [], 'waiting_user': []})
        self.items['R5']['waiting'] = {'pending': ['restart:daemon', 'count:board:3']}
        self.assertEqual(plans.status(self.items, 'R2')['blocking'], ['R2', 'R3', 'R5'])

    def test_a_dependency_merged_into_the_plan_frees_only_the_plans_own_cards(self):
        """R16253: R6 (no plan) --after R3 starts from base, which lacks R3 until the plan lands; R4 starts from the
        plan's branch, which has it."""
        self.items['R3'].update(state='done', merge={'state': 'merged', 'base': 'plan/R2'})
        self.items['R4']['after'] = self.items['R6']['after'] = ['R3']
        self.assertTrue(board_waits.deps_done(self.items['R4'], self.items))
        self.assertFalse(board_waits.deps_done(self.items['R6'], self.items))
        self.items['R3'].update(state='claimed', waiting={'pending': ['restart:daemon']})
        self.assertTrue(board_waits.deps_done(self.items['R4'], self.items))
        self.items['R3'].update(state='done', waiting=None, merge={'state': 'merged', 'base': 'master'})
        self.assertTrue(board_waits.deps_done(self.items['R6'], self.items))

    def test_a_question_to_the_user_under_the_plan_holds_it(self):
        self.items['R9'] = card('R9', 9, to='user', parent='R3')
        s = plans.status(self.items, 'R2')
        self.assertIn('R9', s['blocking'])
        self.assertEqual(s['waiting_user'], ['R9'])

    # ---- R16254: what the console shows while a plan is not live yet
    def repo(self, *branches, packed=()):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        heads = os.path.join(tmp.name, '.git', 'refs', 'heads')
        os.makedirs(os.path.join(heads, 'plan'))
        for b in branches:
            with open(os.path.join(heads, *b.split('/')), 'w', encoding='utf-8') as f:
                f.write('a' * 40 + '\n')
        with open(os.path.join(tmp.name, '.git', 'packed-refs'), 'w', encoding='utf-8') as f:
            f.write('# pack-refs with: peeled fully-peeled sorted\n')
            f.writelines(f'{"b" * 40} refs/heads/{b}\n' for b in packed)
        return tmp.name

    def test_has_branch_reads_loose_and_packed_refs(self):
        r = self.repo('plan/R2', packed=['plan/R30'])
        self.assertIs(plans.has_branch(r, 'R2'), True)
        self.assertIs(plans.has_branch(r, 'R30'), True)
        self.assertIs(plans.has_branch(r, 'R3'), False)       # no prefix match with plan/R30
        self.assertIsNone(plans.has_branch(os.path.join(r, 'none'), 'R2'))
        self.assertIsNone(plans.has_branch(None, 'R2'))

    def test_merged_into_until_the_plan_branch_is_gone(self):
        r = self.repo('plan/R2')
        it = card('R3', 3, 'done', parent='R2', merge={'state': 'merged', 'base': 'plan/R2', 'repo': r})
        self.assertEqual(plans.merged_into(it), 'R2')
        self.assertIsNone(plans.merged_into(dict(it, merge=dict(it['merge'], state='pending'))))
        self.assertIsNone(plans.merged_into(dict(it, merge=dict(it['merge'], base='master'))))
        os.remove(os.path.join(r, '.git', 'refs', 'heads', 'plan', 'R2'))
        self.assertIsNone(plans.merged_into(it))               # landed: live as any merge

    def test_pending_line(self):
        self.assertIsNone(plans.pending_line(self.items, 'R2'))             # plan branches off, nothing merged there
        self.assertIsNone(plans.pending_line(self.items, 'R6', on=True))    # no plan
        self.items['R9'] = card('R9', 9, to='user', parent='R3')
        p = plans.pending_line(self.items, 'R2', on=True)
        self.assertEqual((p['ready'], p['blocking'], p['waiting_user']), (False, ['R3', 'R4', 'R5'], ['R9']))
        r = self.repo('plan/R2')
        rec = {'state': 'merged', 'base': 'plan/R2', 'repo': r}
        for i in ('R3', 'R4', 'R5', 'R9'):
            self.items[i].update(state='done', merge=dict(rec) if i != 'R9' else None)
        self.assertEqual(plans.pending_line(self.items, 'R2')['blocking'], ['R2'])    # only its own part is left
        self.items['R2'].update(state='done', waiting=None)
        self.assertTrue(plans.pending_line(self.items, 'R2')['ready'])
        os.remove(os.path.join(r, '.git', 'refs', 'heads', 'plan', 'R2'))
        self.assertIsNone(plans.pending_line(self.items, 'R2', on=True))              # landed: no line


class AfterAPlanTest(unittest.TestCase):
    """R16674 (R16623-3): a card outside a plan that waits on a card of it goes on once the plan is in base, not when
    that card is done: `--after`, `ab wait --on after: / child: / children` alike, on a real board."""
    def setUp(self):
        from brickyard.board import Board
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.b = Board(os.path.join(tmp.name, '_board'))
        self.n = 0

    def post(self, title, modify=True, **kw):
        return self.b.post('request', 'w', 'user', title, modify=modify, touches=[], **kw)['id']

    def plan(self, **kw):
        talk = self.post('how?', modify=False)
        self.b.claim(talk, 'w', 'i0')
        self.b.done(talk, 'i0', 'like this')
        return self.post('make it', refs=[talk], **kw)

    def claim(self, iid):
        self.n += 1
        self.b.claim(iid, 'w', f'w{self.n}')
        return f'w{self.n}'

    def done(self, iid, base=None):
        merge = {'repo': 'r', 'base': base, 'branch': 'w/x', 'path': 'wt', 'shas': ['abc1234']}
        self.b.done(iid, self.claim(iid), 'ok', extra={'merge': merge} if base else None)

    def finished_plan(self, code=True, **kw):
        """A plan card with no change of its own, done; its part is merged into the plan's branch only."""
        p = self.plan(**kw)
        kid = self.post('part', parent=p)
        self.done(kid, f'plan/{p}' if code else None)
        if code:
            self.b.mark_merge(kid, 'merged')
        self.done(p)
        return p, kid

    def waits(self, iid):
        from brickyard.board import card_waits
        items = self.b.fold()
        return card_waits(items, items[iid])

    def test_after_a_plan_card_holds_until_the_plan_lands(self):
        p, kid = self.finished_plan()
        other = self.plan(after=[p])
        items = self.b.fold()
        self.assertFalse(board_waits.deps_done(items[other], items))
        self.assertEqual([(g['pending'], g['text'], g['met']) for g in self.waits(other)],
                         [([f'after:{p} (done, live once plan {p} lands)'], f'{p} done, live once plan {p} lands', False)])
        from brickyard.control.planstate import dep_word
        self.assertEqual(dep_word(items[p], items[other], items), f'done, live once plan {p} lands')
        self.b.land_plan(kid, 'master', landed='d' * 40)
        items = self.b.fold()
        self.assertTrue(board_waits.deps_done(items[other], items))

    def test_waits_on_a_plan_card_hold_until_the_plan_lands(self):
        for on, parent in (('after', False), ('child', True), ('children', True)):
            with self.subTest(on):
                w = self.post('go on after it', modify=False)     # an unauthorized card: in no plan itself
                p, kid = self.finished_plan(**({'parent': w} if parent else {}))
                cond = on if on == 'children' else f'{on}:{p}'
                self.b.wait(w, self.claim(w), [cond], 'waiting', resume=True)
                self.b.settle()
                it = self.b.fold()[w]
                label = 'after' if on == 'after' else 'child'
                self.assertEqual((it['state'], (it['waiting'] or {}).get('pending')),
                                 ('claimed', [f'{label}:{p} (done, live once plan {p} lands)']))
                g, = self.waits(w)
                self.assertEqual((g['met'], g['done']), (False, 0))
                self.assertNotIn(f'{p} done', g['text'].replace(f'{p} done, live once', ''))
                self.b.land_plan(kid, 'master', landed='d' * 40)
                self.b.settle()
                self.assertEqual(self.b.fold()[w]['state'], 'open')

    def test_inside_the_plan_merged_into_its_branch_is_enough(self):
        p = self.plan()
        a, b, c = (self.post(x, parent=p) for x in 'abc')
        nxt = self.post('next', parent=p, after=[a])
        self.b.wait(b, self.claim(b), [f'after:{a}'], 'waiting', resume=True)
        self.b.cancel(c, 'ui', 'no')
        self.b.wait(p, self.claim(p), [f'child:{a}'], 'waiting', resume=True)
        self.done(a, f'plan/{p}')
        self.b.settle()
        self.assertEqual(self.b.fold()[p]['state'], 'claimed')             # not in the plan's branch yet
        self.b.mark_merge(a, 'merged')
        self.b.settle()
        items = self.b.fold()
        self.assertEqual((items[p]['state'], items[b]['state']), ('open', 'open'))
        self.assertTrue(board_waits.deps_done(items[nxt], items))

    def test_a_plan_with_no_code_or_a_dropped_change_lets_go_when_done(self):
        p, _ = self.finished_plan(code=False)
        q, kid = self.finished_plan()
        x, y = self.post('x', after=[p]), self.post('y', after=[q])
        items = self.b.fold()
        self.assertTrue(board_waits.deps_done(items[x], items))
        self.assertFalse(board_waits.deps_done(items[y], items))
        self.b.land_plan(kid, 'master', reason='thrown away')
        items = self.b.fold()
        self.assertTrue(board_waits.deps_done(items[y], items))

    def test_a_cycle_through_a_plans_landing_is_refused(self):
        """The plan lands only once all its cards closed: one of them waiting on an outside card that waits for the
        plan would hold both for good, though the card waited on is done."""
        from brickyard.board import BoardError
        p = self.plan()
        a, m = self.post('a', parent=p), self.post('m', parent=p)
        self.done(a, f'plan/{p}')
        self.b.mark_merge(a, 'merged')
        z = self.post('outside', after=[a])
        inst = self.claim(m)
        with self.assertRaises(BoardError) as e:
            self.b.wait(m, inst, [f'after:{z}'], 'n', resume=True)
        self.assertIn(f'{m} -> {z} -> plan/{p} -> {m}', str(e.exception))
        with self.assertRaises(BoardError):                                  # a new card of the plan --after it
            self.post('late part', parent=p, after=[z])
        with self.assertRaises(BoardError):                                  # under a closed card of it too
            self.post('late step', parent=a, after=[z])
        self.b.wait(m, inst, [f'after:{self.post("unrelated")}'], 'n', resume=True)
        free = self.post('in plan', parent=p, after=[a])                     # inside the plan: no landing needed
        self.assertIn(free, self.b.fold())


class PlanCardViewTest(unittest.TestCase):
    """R16254: the fields the console's card carries, from a real board."""
    def test_plan_card_and_its_merged_child(self):
        from brickyard.board import Board
        from brickyard.ui import views
        from brickyard.ui.views_tasks import merge_status, restart_when
        from test_ui import make_family
        with tempfile.TemporaryDirectory() as d:
            fdir = make_family(d, {'plan_branches': True})
            repo = os.path.join(d, 'repo')
            ref = os.path.join(repo, '.git', 'refs', 'heads', 'plan')
            os.makedirs(ref)
            b = Board(os.path.join(fdir, '_board'))
            talk = b.post('request', 'wl', 'user', 'how?', discuss=True)['id']
            b.claim(talk, 'wl', 'i0')
            b.done(talk, 'i0', 'like this')
            plan = b.post('request', 'wl', 'user', 'make it', refs=[talk], modify=True)['id']
            b.claim(plan, 'wl', 'i1')
            kids = [b.post('request', 'wl', 'wl', f'part {n}', parent=plan, modify=True)['id'] for n in (1, 2, 3)]
            with open(os.path.join(ref, plan), 'w', encoding='utf-8') as f:
                f.write('a' * 40 + '\n')
            rec = {'repo': repo, 'base': f'plan/{plan}', 'branch': 'wl/x', 'path': 'wt', 'shas': ['abc1234']}
            b.claim(kids[0], 'wl', 'i2')
            b.done(kids[0], 'i2', 'changed', extra={'merge': rec})
            b.mark_merge(kids[0], 'merged')
            b.claim(kids[1], 'wl', 'i3')
            b.wait(kids[1], 'i3', ['restart:daemon'], 'changed', 'abc1234', extra={'merge': rec})
            b.mark_merge(kids[1], 'merged')

            def shown():
                snap = views.Snapshot(fdir)
                return snap, next(c for c in views.tasks(snap)['tasks'] if c['id'] == plan)

            snap, c = shown()
            self.assertEqual((c['plan']['ready'], c['plan']['blocking'], c['plan']['waiting_user']),
                             (False, [kids[2]], []))
            self.assertEqual({x['id']: x['status'] for x in c['children']}[kids[0]], 'in_plan')
            self.assertEqual(merge_status(snap, snap.items[kids[1]]), 'in_plan')      # not 'missing' from master
            self.assertEqual(restart_when(snap, snap.items[kids[1]], 'daemon'), f'after plan {plan} goes live')
            os.remove(os.path.join(ref, plan))                                        # R16253: it landed
            snap, c = shown()
            self.assertIsNone(c['plan'])
            self.assertEqual({x['id']: x['status'] for x in c['children']}[kids[0]], 'done')
            self.assertNotEqual(merge_status(snap, snap.items[kids[1]]), 'in_plan')


if __name__ == '__main__':
    unittest.main()
