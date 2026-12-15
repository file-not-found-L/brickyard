"""R16244 (R16179-1): plans.py -- which plan a card belongs to, and when a plan may go live as a whole.

Run: python -m pytest tests/test_plans.py
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'src'))

from brickyard import plans  # noqa: E402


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
        self.items['R5'].update(merge=dict(merged), waiting={'on': ['restart:daemon']})
        self.assertEqual(plans.status(self.items, 'R2')['blocking'], ['R2'])
        self.items['R2'].update(state='done', waiting=None)
        self.assertEqual(plans.status(self.items, 'R2'), {'ready': True, 'blocking': [], 'waiting_user': []})

    def test_a_question_to_the_user_under_the_plan_holds_it(self):
        self.items['R9'] = card('R9', 9, to='user', parent='R3')
        s = plans.status(self.items, 'R2')
        self.assertIn('R9', s['blocking'])
        self.assertEqual(s['waiting_user'], ['R9'])


if __name__ == '__main__':
    unittest.main()
