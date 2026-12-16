"""R12171 (R12144-2): a recheck's numbers counted by the daemon over every family's boards and action logs, before
and after the change over windows of the same length (famcount)."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'src'))
sys.path.insert(0, HERE)

from brickyard import famcount  # noqa: E402
from brickyard.board import Board  # noqa: E402
from test_board import Clock  # noqa: E402

BASE = 1_765_000_000.0


def write(path, recs):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'a', encoding='utf-8') as fh:
        for r in recs:
            fh.write(json.dumps(r, ensure_ascii=False) + '\n')


class FamCountTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.a, self.b = os.path.join(self.root, 'a'), os.path.join(self.root, 'b')
        old = os.environ.get('AB_FAMILIES_ROOT')
        os.environ['AB_FAMILIES_ROOT'] = self.root
        self.addCleanup(lambda: os.environ.__setitem__('AB_FAMILIES_ROOT', old) if old is not None
                        else os.environ.pop('AB_FAMILIES_ROOT', None))
        os.makedirs(os.path.join(self.root, 'c'))                    # no board, no action log: not a family
        month = datetime.fromtimestamp(BASE + 200).strftime('%Y-%m')
        day = datetime.fromtimestamp(BASE + 50).strftime('%Y-%m-%d')
        write(os.path.join(self.a, '_board', 'board.jsonl'), [
            {'seq': 1, 't': BASE + 100, 'op': 'post', 'id': 'R5', 'title': 'hit'},
            {'seq': 3, 't': BASE + 300, 'op': 'done', 'id': 'R1', 'result': 'hit'}])     # the waiting card's own
        write(os.path.join(self.a, '_board', 'archive', month + '.jsonl'), [        # compacted out of board.jsonl
            {'seq': 2, 't': BASE + 200, 'op': 'post', 'id': 'R9', 'title': 'hit'}])
        write(os.path.join(self.b, '_board', 'board.jsonl'), [
            {'seq': 1, 't': BASE + 150, 'op': 'post', 'id': 'R1', 'title': 'hit'}])     # same id, another board
        write(os.path.join(self.b, '_runtime', 'actions.jsonl'), [{'t': BASE + 500, 'action': 'hit'}])
        write(os.path.join(self.b, '_runtime', 'actions', day + '.jsonl'), [{'t': BASE + 50, 'action': 'hit'}])

    def tearDown(self):
        self.tmp.cleanup()

    def test_family_dirs_lists_own_first_then_the_families_beside_it(self):
        self.assertEqual([n for n, _ in famcount.family_dirs(self.a)], ['a', 'b'])
        os.environ['AB_FAMILIES_ROOT'] = 'off'
        self.assertEqual([n for n, _ in famcount.family_dirs(self.a)], ['a'])

    def test_count_per_family_with_archives_and_own_card_echoes(self):
        f = famcount.Families(self.a)
        r = f.count('board', 'hit', BASE, None, 'R1')
        self.assertEqual(r['by'], {'a': 2, 'b': 1})        # a: R5 + archived R9 (R1 is its own echo); b: its R1
        self.assertEqual(r['total'], 3)
        self.assertEqual(f.count('board', 'hit', BASE, BASE + 120, 'R1')['by'], {'a': 1, 'b': 0})
        acts = famcount.Families(self.a).count('actions', 'hit', BASE - 100)
        self.assertEqual(acts['by'], {'a': 0, 'b': 2})      # the rolled day file too
        with self.assertRaises(Exception):
            f.count('board', '(', BASE)

    def test_sibling_board_read_through_its_service_not_its_file(self):
        """R15349: another family's board comes from that family's board service (the owner call board_records);
        this process opens no board.jsonl of it, and a family whose service is not there is an error, not a read
        of its files."""
        from unittest import mock
        from brickyard import boardclient
        opened, asked = [], []
        real = famcount._records

        def records(path):
            opened.append(os.path.normcase(os.path.abspath(path)))
            return real(path)

        def call(root, method, *args, **kwargs):
            asked.append((os.path.basename(os.path.dirname(root)), method))
            if os.path.normcase(os.path.abspath(root)) == os.path.normcase(os.path.join(self.b, '_board')):
                raise boardclient.ServiceError('no board service recorded for family b')
            return [{'seq': 1, 't': BASE + 100, 'op': 'post', 'id': 'R5', 'title': 'hit'}]
        with mock.patch.object(famcount, '_records', records), mock.patch.object(boardclient, 'call', call):
            r = famcount.Families(self.a).count('board', 'hit', BASE)
        self.assertEqual(sorted(asked), [('a', 'board_records'), ('b', 'board_records')])
        self.assertFalse([p for p in opened if p.endswith('board.jsonl')], opened)
        self.assertEqual(r['by'], {'a': 1, 'b': 0})
        self.assertIn('no board service', r['errors']['b'])

    def test_models_run_and_the_other_families_models(self):
        """R17239: the models instances ran on, from the cards' runs; a failed turn's `<synthetic>` and an alias are
        no model; the families beside this one are asked through their board service, one that does not answer is
        named."""
        from unittest import mock
        from brickyard import boardclient, memberwork
        items = {'R1': {'runs': [{'model': 'claude-x-5', 't': BASE}, {'model': '<synthetic>', 't': BASE + 9},
                                 {'model': None, 't': BASE}, {'model': 'opus', 't': BASE}]},
                 'R2': {'runs': [{'model': 'claude-x-5[1m]', 't': BASE + 5}, {'model': 'claude-old-4', 't': BASE - 50}]},
                 'R3': {}}
        self.assertEqual(famcount.models_run(items, BASE), {'claude-x-5': BASE + 5})
        board = mock.Mock(**{'fold.return_value': items})
        self.assertEqual(memberwork.board_call(board, 'models', [BASE], {}), {'claude-x-5': BASE + 5})
        self.assertIn('models', memberwork.READ_METHODS)
        with mock.patch.object(boardclient, 'call', lambda root, method, since: {'claude-y-6': since}):
            self.assertEqual(famcount.peer_models(self.a, BASE), ({'b': {'claude-y-6': BASE}}, []))

        def down(*a):
            raise boardclient.ServiceError('no board service recorded for family b')
        with mock.patch.object(boardclient, 'call', down):
            self.assertEqual(famcount.peer_models(self.a, BASE), ({}, ['b']))

    def turn(self, family, inst, n, **rec):
        p = os.path.join(family, '_runtime', 'claude', inst, f'turn-{n}.result.json')
        write(p, [{'ended': True, 'ok': True, **rec}])

    def test_the_runs_before_the_cards_named_them_count_as_models_in_use(self):
        """R17235: cards name the model a run was on only since 2026-12-12; a run before that is known from its
        turn's saved result. Without it a model in use within the 30 days was missing from what a review asks about."""
        from unittest import mock
        from brickyard.control import memreview
        day = 86400
        self.turn(self.a, 'i1', 1, model='claude-x-4', ended_t=BASE - 10 * day)
        self.turn(self.a, 'i1', 2, model='claude-x-4[1m]', ended_t=BASE - 9 * day)
        self.turn(self.a, 'i2', 1, model='<synthetic>', ended_t=BASE)
        self.turn(self.a, 'i3', 1, model='claude-bad-1', ended_t=BASE, ok=False)     # refused: it never ran
        self.turn(self.b, 'i4', 1, model='claude-y-6', ended_t=BASE - 5 * day)
        self.assertEqual(famcount.turn_models(self.a), {'claude-x-4': BASE - 9 * day})
        items = {'R1': {'runs': [{'model': 'claude-x-5', 't': BASE}]}}
        st = {}
        with mock.patch.object(memreview, 'engine_repo', lambda m: True), \
                mock.patch.object(famcount, 'peer_models', lambda d, since: ({'b': {}}, [])):
            memreview.look_models(self.a, {}, items, BASE, st)
            self.assertEqual(st['models']['use'], {'own': ['claude-x-4', 'claude-x-5'],
                                                   'all': ['claude-x-4', 'claude-x-5', 'claude-y-6']})
            with mock.patch.object(famcount, 'turn_models', side_effect=AssertionError('read once')):
                memreview.look_models(self.a, {}, items, BASE + 22 * day, st)      # x-4 is out of the 30 days
            self.assertEqual(st['models']['use'], {'own': ['claude-x-5'], 'all': ['claude-x-5', 'claude-y-6']})

    def test_a_model_only_the_old_turns_name_is_in_use_but_calls_up_no_review(self):
        """R17735: after the first pass a model known only from the saved turn results is taken as gone through; one
        a card's run names is new as ever, also when a saved turn names it too."""
        from unittest import mock
        from brickyard.control import memreview
        day = 86400
        self.turn(self.a, 'i1', 1, model='claude-x-4', ended_t=BASE - 10 * day)
        self.turn(self.a, 'i2', 1, model='claude-x-6', ended_t=BASE)
        self.turn(self.b, 'i3', 1, model='claude-y-4', ended_t=BASE - 5 * day)
        items = {'R1': {'runs': [{'model': 'claude-x-5', 't': BASE}]}}
        newer = {**items, 'R2': {'runs': [{'model': 'claude-x-6', 't': BASE}]}}

        def look(items, peers=({'b': {}}, []), **models):
            st = {'models': models}
            with mock.patch.object(memreview, 'engine_repo', lambda m: True), \
                    mock.patch.object(famcount, 'peer_models', lambda d, since: peers):
                return memreview.look_models(self.a, {}, items, BASE, st), st
        seen = {'own': ['claude-x-5'], 'all': ['claude-x-5']}
        new, st = look(newer, seen=dict(seen))
        self.assertEqual(new, '|all:claude-x-6|own:claude-x-6')
        self.assertEqual(st['models']['use']['all'], ['claude-x-4', 'claude-x-5', 'claude-x-6', 'claude-y-4'])
        self.assertEqual(st['models']['seen'], {'own': ['claude-x-4', 'claude-x-5'],
                                                'all': ['claude-x-4', 'claude-x-5', 'claude-y-4']})
        new, _ = look(items, ({'b': {'claude-y-4': BASE}}, []), seen=dict(seen))      # it runs again, on a card
        self.assertEqual(new, '|all:claude-y-4')
        new, _ = look(items, ({}, ['b']), seen=dict(seen), asked=BASE - day)           # b never said what it ran
        self.assertEqual(new, '|all:claude-y-4')
        new, _ = look(items)                                                           # the first pass: the stock
        self.assertEqual(new.count('|'), 7)

    def test_kept_records_and_counts_are_used_again_until_keep_s_passes(self):
        """R15722: the daemon's run loop runs gate_waits on every board event; with keep_s a later Families of the
        process reads no family again (nor counts a gate again) until keep_s has passed, then reads afresh."""
        from unittest import mock
        famcount._KEPT.clear()
        self.addCleanup(famcount._KEPT.clear)
        reads, counts = [], []
        real_read, real_count = famcount.action_records, famcount.count_since

        def action_records(d, since_t=None):
            reads.append(os.path.basename(d))
            return real_read(d, since_t)

        def count_since(*a, **kw):
            counts.append(a[2])
            return real_count(*a, **kw)
        with mock.patch.object(famcount, 'action_records', action_records), \
                mock.patch.object(famcount, 'count_since', count_since):
            first = famcount.Families(self.a, keep_s=3600, now=BASE).count('actions', 'hit', BASE - 100)
            write(os.path.join(self.b, '_runtime', 'actions.jsonl'), [{'t': BASE + 600, 'action': 'hit'}])
            again = famcount.Families(self.a, keep_s=3600, now=BASE + 3599).count('actions', 'hit', BASE - 100)
            self.assertEqual((first['by'], again['by']), ({'a': 0, 'b': 2}, {'a': 0, 'b': 2}))
            self.assertEqual((sorted(reads), len(counts)), (['a', 'b'], 2))
            later = famcount.Families(self.a, keep_s=3600, now=BASE + 3600).count('actions', 'hit', BASE - 100)
            self.assertEqual(later['by'], {'a': 0, 'b': 3})         # read afresh: the new record is in
            fresh = famcount.Families(self.a)                     # no keep_s: never kept; the own family per call
            self.assertEqual(fresh.count('actions', 'hit', BASE - 100)['by'], {'a': 0, 'b': 3})
            fresh.count('actions', 'hit', BASE - 100)
            self.assertEqual(sorted(reads[4:]), ['a', 'a', 'b'])

    def test_own_tail_carries_the_own_count_and_matches_only_new_records(self):
        """R15792: the console counts each Monitors row on every /api/state build; with own_tail the own family's
        count is carried across Families of the process and only records newer than its base (TAIL_SLACK before the
        newest) are matched again; a late record inside the slack still counts; a record that left the list stays
        counted; a change of the waiting card's own done text starts the board count over."""
        from unittest import mock
        famcount._TAIL.clear()
        self.addCleanup(famcount._TAIL.clear)
        own = [{'t': BASE + i * 100, 'action': 'hit'} for i in range(1, 6)]           # newest BASE + 500
        matched = []
        real_count = famcount.count_since

        def count_since(source, recs, pattern, t, card=None, until=None):
            matched.extend(r['t'] for r in recs if r['t'] > (t or 0) and (until is None or r['t'] <= until))
            return real_count(source, recs, pattern, t, card, until)

        def fams():
            return famcount.Families(self.a, own_actions=lambda s: list(own), keep_s=3600, now=BASE, own_tail=True)
        with mock.patch.object(famcount, 'count_since', count_since):
            self.assertEqual(fams().count('actions', 'hit', BASE)['by']['a'], 5)
            matched.clear()
            own.append({'t': BASE + 600, 'action': 'hit'})
            own.append({'t': BASE + 590, 'action': 'hit'})                            # logged late, inside the slack
            del own[0]                                                                # rolled out of the hot file
            self.assertEqual(fams().count('actions', 'hit', BASE)['by']['a'], 7)
            self.assertNotIn(BASE + 100, matched)
            self.assertNotIn(BASE + 300, matched)                                     # counted last time already
        famcount._TAIL.clear()
        board = [{'seq': 1, 't': BASE + 100, 'op': 'post', 'id': 'R5', 'title': 'hit one'},
                 {'seq': 2, 't': BASE + 200, 'op': 'done', 'id': 'R1', 'result': 'x'},
                 {'seq': 3, 't': BASE + 300, 'op': 'post', 'id': 'R6', 'title': 'the count is: hit records each day'}]
        f = famcount.Families(self.a, own_board=lambda s: list(board), keep_s=3600, now=BASE, own_tail=True)
        self.assertEqual(f.count('board', 'hit', BASE, None, 'R1')['by']['a'], 2)
        board.append({'seq': 4, 't': BASE + 400, 'op': 'done', 'id': 'R1', 'result': 'the count is: hit records each day'})
        self.assertEqual(f.count('board', 'hit', BASE, None, 'R1')['by']['a'], 1)   # R6 now quotes R1's own result
        self.assertEqual(f.count('board', 'hit', BASE, None, 'R1')['by']['a'],
                         famcount.count_since('board', board, 'hit', BASE, 'R1'))

    def test_before_and_after_over_windows_of_the_same_length(self):
        m = famcount.before_after(famcount.Families(self.a), 'board', 'hit', BASE + 200, BASE + 300, 'R1')
        self.assertEqual(m['window_s'], 100)
        self.assertEqual((m['before']['since'], m['before']['until']), (BASE + 100, BASE + 200))
        self.assertEqual(m['before']['by'], {'a': 1, 'b': 1})
        self.assertEqual(m['after']['total'], 0)
        text = famcount.before_after_text(m, 'board', 'hit')
        self.assertIn('正则 `hit`', text)
        self.assertIn('改前', text)
        self.assertIn('合计 2；a 1、b 1', text)
        self.assertIn('合计 0；a 0、b 0', text)

    def test_daemon_gate_counts_every_family_and_the_recheck_card_carries_both_figures(self):
        from brickyard.daemon.core import Tick
        clock = Clock(BASE + 1000)
        g = os.path.join(self.root, 'g')                    # a real board of its own; a and b sit beside it
        b = Board(os.path.join(g, '_board'), clock=clock)
        rid = b.post('request', 'w', 'user', 'fix')['id']
        b.claim(rid, 'w', 'i1')
        b.wait(rid, 'i1', ['count:actions:1'], 'x\n复查: 数 kill | 现在 1 | 预期 0 | 何时 1d', deadline_s=86400,
               count_pattern='kill')
        write(os.path.join(self.b, '_runtime', 'actions.jsonl'),
              [{'t': BASE + 900, 'action': 'kill'}, {'t': BASE + 1100, 'action': 'kill'}])
        logged = []
        reg = SimpleNamespace(instances={}, actions=lambda since_t=None: [])     # nothing in the own family
        t = SimpleNamespace(dry=False, board=b, reg=reg, now=BASE + 1200, pol={}, family_dir=g,
                            log=lambda what, **kw: logged.append((what, kw)))
        Tick.gate_waits(t)
        self.assertEqual([w for w, _ in logged], ['recheck_fired'])              # met by family b's record
        card = b.fold()[b.fold()[rid]['recheck']['fired']['card']]
        self.assertIn('改前（', card['body'])
        self.assertIn('合计 1；g 0、b 1；其余 1 个族两段都是 0', card['body'])      # 200 s on each side of the wait
        fev = [e for e in b.events() if e.get('op') == 'recheck_fired'][-1]
        self.assertEqual((fev['figures']['before'], fev['figures']['after']), (1, 1))


if __name__ == '__main__':
    unittest.main()
