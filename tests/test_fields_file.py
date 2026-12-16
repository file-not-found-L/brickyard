"""R9109-2 (the user, R9109 / R9172 / R9209, authorized R9214): `ab done/wait --fields-file <path>` takes the
result as one JSON file; result_schema.json is the one definition of its keys, order and checks, and of what the
brief says of each field. A refusal names the JSON path. R9789: it is the only way in; the old per-field
options (--result, --conclusion, --basis, ...) are gone."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from test_board import ab  # noqa: E402

from brickyard import actionrules, result_schema  # noqa: E402
from brickyard.board import Board  # noqa: E402
from brickyard.board_text import RESULT_FIELDS  # noqa: E402


def good():
    return {'conclusion': '计划如此', 'explain': '这是阐述',
            'basis': [{'fact': '实测 30 分钟', 'from': 'R12'}, {'fact': '两处读同一份', 'from': 'R13'}],
            'checklist': [{'id': 'R9-1', 'kind': 'todo', 'under': 'R9-3', 'what': '把 a|b 两栏合并',
                           'cause': {'not_a_fix': '用户要的版面'}},
                          {'id': 'R9-2', 'kind': 'todo', 'under': 'R9-3', 'what': '左上角加按钮，点了出申请',
                           'after': ['R9-1'], 'cause': {'not_a_fix': '新功能'}},
                          {'id': 'R9-3', 'kind': 'acceptance', 'what': '能在一页里看完并申请',
                           'decided': ['一页看完（R439）']}],
            'dropped': [{'id': 'R8-3', 'why': '已做完'}],
            'changes': '', 'recheck': '', 'knowledge': 'none'}


class FieldsFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, '_board')
        with open(os.path.join(self.tmp.name, 'task_plan.md'), 'w', encoding='utf-8') as fh:
            fh.write('# Plan\n')

    def tearDown(self):
        self.tmp.cleanup()

    def card(self, discuss=True):
        rid = Board(self.dir).post('request', 'scripts', 'user', 'plan it', instance='ui', discuss=discuss)['id']
        rc, out = ab(self.dir, 'scripts', 's1', 'claim', rid)
        self.assertEqual(rc, 0, out)     # R16285: a failed claim showed later only as 'open' != 'claimed'
        return rid

    def file(self, data):
        p = os.path.join(self.tmp.name, 'fields.json')
        with open(p, 'w', encoding='utf-8') as fh:
            json.dump(data, fh, ensure_ascii=False)
        return p

    def events(self, rid, op):
        with open(os.path.join(self.dir, 'board.jsonl'), encoding='utf-8') as fh:
            return [e for e in map(json.loads, fh) if e.get('id') == rid and e.get('op') == op]

    def test_schema_is_the_field_order(self):
        self.assertEqual(result_schema.keys(), RESULT_FIELDS)

    def test_done_with_a_fields_file(self):
        rid = self.card()
        rc, out = ab(self.dir, 'scripts', 's1', 'done', rid, '--fields-file', self.file(good()))
        self.assertEqual(rc, 0, out)
        ev = self.events(rid, 'done')[-1]
        self.assertEqual(list(ev['fields']), list(RESULT_FIELDS))
        self.assertNotIn('handed', ev)
        f = Board(self.dir).fold()[rid]['fields']
        self.assertEqual(f['checklist'][0]['what'], '把 a|b 两栏合并')     # a `|` in a part is kept, not refused
        self.assertEqual(f['checklist'][0]['after'], [])
        self.assertEqual(f['basis'][1], {'fact': '两处读同一份', 'from': 'R13'})

    def test_knowledge_review_names_every_listed_entry(self):
        """R13311-1: like a plan checklist, a knowledge-review card is refused until its result names every entry
        its body lists."""
        body = ('2 knowledge entries to go through\n\n- knowledge/a.md: written or changed since the last pass '
                '(anchor -)\n- knowledge/b-c.md: listed on 10 items (anchor -)\n\nGo through each entry')
        rid = Board(self.dir).post('request', 'scripts', 'reconcile', 'knowledge: 2 entries', body,
                                   type='knowledge-review', modify=False)['id']
        ab(self.dir, 'scripts', 's1', 'claim', rid)
        g = dict(good(), checklist=[], dropped=[], explain='a.md: keep — read at every merge')
        g.pop('checklist'), g.pop('dropped')
        rc, out = ab(self.dir, 'scripts', 's1', 'done', rid, '--fields-file', self.file(g))
        self.assertNotEqual(rc, 0)
        self.assertIn('b-c.md', out)
        g['explain'] += '\nb-c.md: delete — only history'
        rc, out = ab(self.dir, 'scripts', 's1', 'done', rid, '--fields-file', self.file(g))
        self.assertEqual(rc, 0, out)

    def test_decided_choices_are_kept_and_read_back(self):
        """R10083: the settled choices go one per `decided` entry, shown as indented lines under the item that
        the text form reads back; a long what or entry is refused with where to move it. R16513: they stand on
        the acceptance, its to-dos under it."""
        from brickyard.board_text import checklist_text, parse_checklist
        rid = self.card()
        d = good()
        d['checklist'][2]['decided'] = ['帧距默认 0.1 秒（R439）', '总量不超过 20GB（R413）']
        rc, out = ab(self.dir, 'scripts', 's1', 'done', rid, '--fields-file', self.file(d))
        self.assertEqual(rc, 0, out)
        f = Board(self.dir).fold()[rid]['fields']
        self.assertEqual(f['checklist'][2]['decided'], ['帧距默认 0.1 秒（R439）', '总量不超过 20GB（R413）'])
        self.assertNotIn('decided', f['checklist'][1])
        self.assertNotIn('after', f['checklist'][2])
        text = checklist_text(f)
        self.assertIn('验收 R9-3 | 能在一页里看完并申请\n  - 帧距默认 0.1 秒（R439）\n  - 总量不超过 20GB（R413）\n'
                      '  待办 R9-1 | 把 a|b 两栏合并\n    不是修错：用户要的版面\n  待办 R9-2', text)   # R12148-3: the cause
        items, _ = parse_checklist(text)
        self.assertEqual(items[0]['decided'], f['checklist'][2]['decided'])
        self.assertEqual([(i['id'], i['kind']) for i in items],
                         [('R9-3', 'acceptance'), ('R9-1', 'todo'), ('R9-2', 'todo')])
        rid2 = self.card()
        d['checklist'][1]['what'] = '长' * 101
        rc, out = ab(self.dir, 'scripts', 's1', 'done', rid2, '--fields-file', self.file(d))
        self.assertNotEqual(rc, 0)
        self.assertIn('checklist[1].what', out)
        self.assertIn('decided', out)

    def test_wait_with_a_fields_file(self):
        rid = self.card()
        Board(self.dir).post('request', 'user', 'scripts', 'A or B?', refs=[rid])    # R14066-1: a card to wait on
        rc, out = ab(self.dir, 'scripts', 's1', 'wait', rid, '--on', 'user', '--fields-file', self.file(good()))
        self.assertEqual(rc, 0, out)
        self.assertEqual(Board(self.dir).fold()[rid]['waiting']['fields']['conclusion'], '计划如此')

    def test_refusal_names_the_json_path(self):
        rid = self.card()
        d = good()
        del d['basis'][1]['from']
        rc, out = ab(self.dir, 'scripts', 's1', 'done', rid, '--fields-file', self.file(d))
        self.assertNotEqual(rc, 0)
        self.assertIn('basis[1].from is missing', out)
        self.assertIn('This field: - `"basis"`', out)        # the brief's words for that field
        d = good()
        d['checklist'][1]['after'] = ['R9-7']
        rc, out = ab(self.dir, 'scripts', 's1', 'done', rid, '--fields-file', self.file(d))
        self.assertIn('checklist[1].after[0] R9-7 is not a to-do of this checklist', out)
        d = good()
        d['sources'] = 'a.py'
        rc, out = ab(self.dir, 'scripts', 's1', 'done', rid, '--fields-file', self.file(d))
        self.assertIn('sources is no field of the result', out)
        self.assertEqual(Board(self.dir).fold()[rid]['state'], 'claimed')

    def test_checklist_is_a_tree(self):
        """R16513 (R16381-1): every to-do hangs under an acceptance of the list or is shared; the frame holds the
        user's words with their card, or a question still open; a flat item (no kind) is refused."""
        def why(*items):
            return dict(result_schema.validate(dict(good(), checklist=list(items))))
        nf = {'not_a_fix': 'n'}
        acc = {'id': 'R9-1', 'kind': 'acceptance', 'what': 'a', 'decided': ['说过（R5）']}
        acc2 = dict(acc, id='R9-2')
        lim = {'id': 'R9-3', 'kind': 'limit', 'what': 'l', 'open': '能不能用？'}
        todo = {'id': 'R9-4', 'kind': 'todo', 'what': 't', 'under': 'R9-1', 'cause': nf}
        self.assertEqual(why(acc, acc2, lim, dict(todo, also=['R9-2']), dict(todo, id='R9-5', under='shared')), {})
        self.assertEqual(why({'id': 'R9-1', 'what': 'flat', 'cause': nf})['checklist[0].kind'], 'is missing')
        for bad, path in ((dict(todo, under='R9-3'), 'under'), (dict(todo, under='R9-8'), 'under'),
                          (dict(todo, also=['R9-1']), 'also[0]'), (dict(todo, decided=['选 A（R5）']), 'decided'),
                          (dict(todo, open='?'), 'open'), ({k: todo[k] for k in todo if k != 'under'}, 'under'),
                          ({k: todo[k] for k in todo if k != 'cause'}, 'cause')):
            self.assertEqual(list(why(acc, lim, bad)), [f'checklist[2].{path}'], bad)
        self.assertEqual(list(why(dict(todo, under='shared'))), ['checklist[0].under'])     # nothing it prepares
        self.assertIn('decided', why({'id': 'R9-1', 'kind': 'acceptance', 'what': 'mine'})['checklist[0]'])
        self.assertEqual(list(why(dict(acc, decided=['我觉得']))), ['checklist[0].decided[0]'])
        self.assertEqual(list(why(dict(acc, cause=nf))), ['checklist[0].cause'])

    def test_tree_text_shows_gaps_shared_and_open(self):
        from brickyard.board_text import checklist_text
        acc = {'id': 'R9-1', 'kind': 'acceptance', 'what': '推开箱子', 'decided': ['10 次成 8 次（R5）']}
        text = checklist_text({'dropped': [], 'checklist': [
            {'id': 'R9-4', 'kind': 'todo', 'what': '搭环境', 'under': 'shared', 'after': []},
            acc, dict(acc, id='R9-2', what='会停下'), dict(acc, id='R9-6', what='不伤人'),
            {'id': 'R9-5', 'kind': 'todo', 'what': '认箱子', 'under': 'R9-1', 'also': ['R9-6'], 'after': ['R9-4']},
            {'id': 'R9-3', 'kind': 'limit', 'what': '不用仿真真值', 'open': '相机能用几个？'}]})
        self.assertEqual(text, '限制 R9-3 | 不用仿真真值\n  还没定：相机能用几个？\n'
                               '验收 R9-1 | 推开箱子\n  - 10 次成 8 次（R5）\n  待办 R9-5 | 认箱子 | 也为 R9-6 | after R9-4\n'
                               '验收 R9-2 | 会停下\n  - 10 次成 8 次（R5）\n  （还没有待办）\n'
                               '验收 R9-6 | 不伤人\n  - 10 次成 8 次（R5）\n  （靠 R9-5）\n'
                               '共用\n  待办 R9-4 | 搭环境\ndropped: none')

    def test_no_new_todo_while_the_frame_is_open(self):
        """R16513 (R16355-1): the frame first, then the details: a new to-do is refused while an acceptance or limit
        has an open question; one carried on from the earlier list stays when the frame is reopened."""
        a = self.card()
        d = good()
        d['checklist'][2]['open'] = '手机上也要吗？'
        rc, out = ab(self.dir, 'scripts', 's1', 'done', a, '--fields-file', self.file(d))
        self.assertNotEqual(rc, 0)
        self.assertIn('has new to-dos (R9-1, R9-2) while R9-3 still has an open question', out)
        rc, out = ab(self.dir, 'scripts', 's1', 'done', a, '--fields-file', self.file(good()))
        self.assertEqual(rc, 0, out)
        b = Board(self.dir).post('request', 'scripts', 'user', 'more', instance='ui', discuss=True, refs=[a])['id']
        ab(self.dir, 'scripts', 's1', 'claim', b)
        rc, out = ab(self.dir, 'scripts', 's1', 'done', b, '--fields-file', self.file(d))
        self.assertEqual(rc, 0, out)
        self.assertEqual(Board(self.dir).fold()[b]['fields']['checklist'][2]['open'], '手机上也要吗？')

    def test_explain_may_name_the_acceptance_but_not_retell_the_todos(self):
        from brickyard.board_text import body_repeats_problem
        lst = good()['checklist'] + [{'id': 'R9-4', 'kind': 'limit', 'what': '不能多开一个页面', 'open': '?'}]
        self.assertEqual(body_repeats_problem('c', '- 能在一页里看完并申请\n- 不能多开一个页面', lst), '')
        self.assertIn('to-do items again', body_repeats_problem('c', '- 把 a|b 两栏合并\n- 左上角加按钮，点了出申请', lst))

    def test_plan_card_needs_the_checklist_key(self):
        rid = self.card()
        d = good()
        del d['checklist'], d['dropped']
        rc, out = ab(self.dir, 'scripts', 's1', 'done', rid, '--fields-file', self.file(d))
        self.assertNotEqual(rc, 0)
        self.assertIn('checklist is missing: a Plan card', out)
        d['checklist'] = []
        rc, out = ab(self.dir, 'scripts', 's1', 'done', rid, '--fields-file', self.file(d))
        self.assertEqual(rc, 0, out)

    def test_old_options_are_gone(self):
        """R9789: the per-field options (R6802) are no options any more."""
        rid = self.card(discuss=False)
        rc, out = ab(self.dir, 'scripts', 's1', 'done', rid, '--result', '阐述', '--conclusion', '结论')
        self.assertNotEqual(rc, 0)
        self.assertIn('unrecognized arguments: --result', out)
        self.assertEqual(Board(self.dir).fold()[rid]['state'], 'claimed')

    def test_fields_file_is_required(self):
        rid = self.card(discuss=False)
        for args in (('done', rid), ('wait', rid, '--on', 'user')):
            rc, out = ab(self.dir, 'scripts', 's1', *args)
            self.assertNotEqual(rc, 0)
            self.assertIn('--fields-file <path> is required', out)
        self.assertEqual(Board(self.dir).fold()[rid]['state'], 'claimed')

    def test_brief_lines_come_from_the_schema(self):
        s = result_schema.schema()['properties']
        t = actionrules.field_text('basis', {'ab': 'ab'})
        self.assertIn(s['basis']['x-brief'], t)
        self.assertIn(s['basis']['x-refused'], t)
        lines = result_schema.brief_lines({'plan': True, 'checklist': False}, {'knowledge-pointer': 'P'})
        self.assertEqual([ln.split('`')[1] for ln in lines.split('\n')],
                         ['"conclusion"', '"explain"', '"basis"', '"changes"', '"recheck"', '"knowledge"'])
        self.assertIn('Record what the item taught: P.', lines)


if __name__ == '__main__':
    unittest.main()
