"""R16904 (R16888-8, R16888-9): the prompts in the program are found in its source, none is left out of the list the
review goes through, and a `modify: prompts` card may change their words only."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))
sys.path.insert(0, os.path.join(ROOT, 'tests'))

import moved_text  # noqa: E402  (next to this file)
from brickyard import actionrules, codemap, promptclass, prompttext, promptscan as ps, result_schema  # noqa: E402
from brickyard.control import memreview  # noqa: E402

HOW = (f'\nSay in {ps.INDEX} what each is. An instance reads it (a refusal, a card body, a brief or hook line): a row '
       'under "prompts" with the code it depends on besides its own function. Nobody but the user or the log does: a '
       'row under "not_prompts" with who reads it.')


def checkout(tmp, files, index):
    for rel, text in {**files, ps.INDEX: json.dumps(index)}.items():
        p = os.path.join(tmp, *rel.split('/'))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w', encoding='utf-8') as fh:
            fh.write(text)
    return tmp


class Listed(unittest.TestCase):
    maxDiff = None          # every name that is missing, not the first one

    def blocks(self, path):
        with open(os.path.join(ROOT, *path.split('/')), encoding='utf-8') as fh:
            return codemap.symbol_blocks(path, fh.read())

    def bad_watch(self, values):
        """The `brickyard:<path>#<symbol>` values that name no file or Python symbol of this checkout."""
        out = []
        for v in values:
            repo, _, rest = v.partition(':')
            path, _, sym = rest.partition('#')
            if repo != memreview.ENGINE or not os.path.exists(os.path.join(ROOT, *path.split('/'))):
                out.append(v)
            elif sym and path.endswith('.py') and sym not in self.blocks(path):
                out.append(v)
        return out

    def test_every_text_of_the_program_is_listed(self):
        self.assertEqual(ps.unlisted(ROOT), [], HOW)
        self.assertEqual(ps.gone(ROOT), [], f'\nThese rows of {ps.INDEX} name nothing any more: delete or rename them.')

    def test_every_prompt_names_the_code_it_depends_on(self):
        for k, r in actionrules.RULES.items():
            w = memreview.watch_of({'watch': r['watch']})
            self.assertIsNotNone(w, f'{k}/RULE.md has no `watch:` line (actionrules/__init__.py, front matter)')
            self.assertEqual(self.bad_watch(w), [], f'{k}/RULE.md: `watch:` names code that is not there')
        for name, watch in ps.index(ROOT)['prompts'].items():
            self.assertEqual(self.bad_watch(watch), [], f'{name}: its row names code that is not there')
            # a text that is no function has no code of its own: its row must name some
            path, sym = name.split('#')
            if 'def ' not in (self.blocks(path).get(sym, '') if path.endswith('.py') else ''):
                self.assertTrue(watch, f'{name} is a bare text: name the code that gives it or that it tells of')

    def test_a_prompt_left_out_is_found(self):
        """The example R16888-9 asks for: the check above fails on a new text nobody listed, however it is put
        together, and on a row whose text is gone."""
        with tempfile.TemporaryDirectory() as tmp:
            src = {'src/brickyard/x.py':
                   '"""A docstring that is long enough to be a sentence."""\n'
                   'import os  # a comment that is long enough to be a sentence\n'
                   'def old(b):\n    raise ValueError("do not close this card before its children are done")\n'
                   'def new(i):\n    return f"{i}: hand the result in as one file of fields first"\n'
                   'class C:\n    HINT = "wait for the user to answer " "this question first"\n'
                   '    def glued(self, a):\n        return "you hold " + a + ", go on with " + "that card"\n'
                   'def quiet():\n    """Says nothing to anybody at all, this function."""\n    return "git", "a b"\n',
                   'adapters/v/hook.py': 'print("先把这一步的结果写在看板上再继续")\n'}
            checkout(tmp, src, {'prompts': {'src/brickyard/x.py#old': [], 'src/brickyard/x.py#away': []}})
            self.assertEqual(ps.unlisted(tmp), ['adapters/v/hook.py#(module)', 'src/brickyard/x.py#C.HINT',
                                                'src/brickyard/x.py#C.glued', 'src/brickyard/x.py#new'])
            self.assertEqual(ps.gone(tmp), ['src/brickyard/x.py#away'])
            self.assertIn('src/brickyard/x.py#new', ps.units(tmp))      # ... and is reviewed meanwhile


class Moved(unittest.TestCase):
    """R17242: the program files whose words are in a text file (prompttext.py)."""
    maxDiff = None
    bad_watch, blocks = Listed.bad_watch, Listed.blocks

    def files(self):
        out = [r for r in ps.source_files(ROOT) if r.endswith('.py') and ps.moved(ROOT, r)]
        self.assertIn('src/brickyard/causegate.py', out)
        return out

    def read(self, rel):
        with open(os.path.join(ROOT, *rel.split('/')), encoding='utf-8') as fh:
            return fh.read()

    def test_every_section_says_its_class_and_its_code(self):
        for rel in self.files():
            text_rel = prompttext.path_of(rel)
            secs = prompttext.parse(self.read(text_rel))            # raises on one that cannot be read
            units = ps.sections(ROOT, rel)
            for s in secs.values():
                with self.subTest(f'{text_rel} @@ {s.name}'):
                    self.assertTrue(promptclass.parse(s.cls), 'no `class:`')
                    u = units[f'{text_rel}#{s.name}']
                    self.assertTrue(u.own, 'its `watch:` names no function of the program file (`#<symbol>`)')
                    self.assertEqual(self.bad_watch(u.own + u.watch), [], '`watch:` names code that is not there')

    SCHEMA = 'src/brickyard/result_schema.json'

    def test_program_and_text_file_fit(self):
        for rel in self.files():
            secs, used = prompttext.parse(self.read(prompttext.path_of(rel))), set()
            for name, values, line in ps.calls(self.read(rel)):
                with self.subTest(f'{rel}:{line} TEXT({name!r})'):
                    self.assertIn(name, secs, 'no such section (its name is a plain string in the call)')
                    self.assertEqual(prompttext.names(secs[name].body) - values, set(), 'a value it names is not given')
                used.add(name)
            if prompttext.path_of(rel) == prompttext.path_of(self.SCHEMA):
                # R17288: the result fields' words are named in the JSON file, result_schema.schema puts them in
                named = set(re.findall(r'"@@ ([^"]*)"', self.read(self.SCHEMA)))
                self.assertEqual(sorted(named - set(secs)), [], f'{self.SCHEMA} names no section of the text file')
                self.assertEqual([n for n in sorted(named) if prompttext.names(secs[n].body)], [], 'gets no values')
                used |= named
            self.assertEqual(sorted(set(secs) - used), [], f'{rel} uses none of these sections')

    def test_no_text_for_an_instance_is_left_in_the_program(self):
        left = [x for rel in [*self.files(), self.SCHEMA] for x in ps.left_in(ROOT, rel)]
        self.assertEqual(left, [], '\nMove it to the text file. Only the user, the log or nobody reads it: a comment '
                                   '`# not-prompt: <who reads it>` on its line.')

    def git(self, *args):
        p = subprocess.run(['git', '-C', ROOT, *args], capture_output=True, text=True, encoding='utf-8')
        return p.stdout if p.returncode == 0 else None

    def test_the_move_changed_no_word(self):
        """Each file at the commit that brought its text file, against the commit before (not committed yet: the
        working tree against HEAD)."""
        git = self.git
        if git('rev-parse', 'HEAD') is None:
            self.skipTest('no git history here')
        for rel in self.files():
            text_rel = prompttext.path_of(rel)
            sha = (git('log', '-1', '--diff-filter=A', '--format=%H', '--', text_rel) or '').strip()
            before = git('show', f'{sha}^:{rel}' if sha else f'HEAD:{rel}')
            if before is None:          # a program file that came with its text file
                continue
            after, text = (git('show', f'{sha}:{r}') if sha else self.read(r) for r in (rel, text_rel))
            with self.subTest(rel):
                self.assertEqual('\n'.join(moved_text.differences(before, after, prompttext.parse(text))), '')

    def test_the_move_changed_no_word_of_the_result_schema(self):
        """R17288: the same for the JSON file (moved_text reads programs only): what result_schema.schema makes of it
        at the commit that took its words out equals the file before. Goes with moved_text."""
        if self.git('rev-parse', 'HEAD') is None:
            self.skipTest('no git history here')
        sha = (self.git('log', '-S"@@ schema.title"', '--format=%H', '--', self.SCHEMA) or '').split()[-1:]
        before = self.git('show', f'{sha[0]}^:{self.SCHEMA}' if sha else f'HEAD:{self.SCHEMA}')
        after, text = (self.git('show', f'{sha[0]}:{r}') if sha else self.read(r)
                       for r in (self.SCHEMA, prompttext.path_of(self.SCHEMA)))
        got = result_schema.with_words(json.loads(after), prompttext.parse(text))
        self.assertEqual(json.dumps(got, indent=1), json.dumps(json.loads(before), indent=1))


class OnlyText(unittest.TestCase):
    SRC = ('def f(i):\n    if i > 3:\n        return f"{i}: do not close this card before {i + 1} is done"\n'
           '    return run("short arg", "this line goes to the log of the daemon")\n')

    def edit(self, old, new):
        self.assertIn(old, self.SRC)
        return ps.only_text('x.py', self.SRC, self.SRC.replace(old, new))

    def test_words_change_code_does_not(self):
        self.assertTrue(self.edit('do not close this card before', 'close it only when'))
        self.assertTrue(self.edit('f"{i}: do not close this card before {i + 1} is done"', '""'))     # emptied
        self.assertTrue(self.edit('    if i > 3:', '    # why\n    if i > 3:'))
        self.assertFalse(self.edit('i > 3', 'i > 4'))
        self.assertFalse(self.edit('short arg', 'other arg'))                       # no prose: an argument
        self.assertFalse(self.edit('{i + 1}', '{other()}'))                         # a new expression is code
        self.assertFalse(self.edit('    return run(', '    x()\n    return run('))
        j = json.dumps({'type': 'object', 'x-brief': 'what you did and what you saw'})
        self.assertTrue(ps.only_text('a.json', j, j.replace('what you saw', 'found')))
        self.assertFalse(ps.only_text('a.json', j, j.replace('object', 'array')))

    def test_only_listed_prompts_are_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = self.SRC + 'def label():\n    return "the console shows this line to the user"\n'
            rel = 'src/brickyard/x.py'
            checkout(tmp, {rel: src}, {'prompts': {rel + '#f': []}, 'not_prompts': {rel + '#label': 'the user'}})
            self.assertTrue(ps.prompt_edit(tmp, rel, src, src.replace('do not close', 'never close')))
            self.assertFalse(ps.prompt_edit(tmp, rel, src, src.replace('console shows', 'page shows')))
            self.assertFalse(ps.prompt_edit(tmp, rel, None, src))
            self.assertFalse(ps.prompt_edit(tmp, 'README.md', 'a', 'b'))


if __name__ == '__main__':
    unittest.main()
