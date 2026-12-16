"""R17242 (R17209-8): the text files that hold the words the program gives an instance (prompttext.py), and the
comparison that shows a move changed no word (moved_text.py)."""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))
sys.path.insert(0, os.path.join(ROOT, 'tests'))

import moved_text  # noqa: E402
from brickyard import promptscan as ps, prompttext as pt  # noqa: E402

FILE = """For whoever edits this.

@@ no
class: interface
watch: [#f]

{i}: wait for the user{if why} ({why}){end}

@@ two.parts
class:
  - wish: never push
  - interface: the rest
watch: [#f, brickyard:src/brickyard/y.py]

Never push.

  {"a": {"b": 1}} and {{i}}{_}
"""


class Reader(unittest.TestCase):
    def test_sections(self):
        s = pt.parse(FILE)
        self.assertEqual(list(s), ['no', 'two.parts'])
        self.assertEqual(s['two.parts'].cls, ['wish: never push', 'interface: the rest'])
        self.assertEqual(s['no'].body, '{i}: wait for the user{if why} ({why}){end}')
        self.assertEqual(pt.fill(s['two.parts'].body, {}), 'Never push.\n\n  {"a": {"b": 1}} and {i} ')
        self.assertEqual(pt.names(s['no'].body), {'i', 'why'})
        self.assertEqual(pt.names(s['two.parts'].body), set())
        for bad in (FILE + '@@ no\nclass: wish\n\nagain\n', '@@ x\n\nno head\n'):
            self.assertRaises(ValueError, pt.parse, bad)

    def test_fill(self):
        def f(body, **v):
            return pt.fill(body, v)
        self.assertEqual(f('{a}{if b} and {b}{end}', a=1, b=''), '1')
        self.assertEqual(f('{a}{if b} and {b}{end}', a=None, b='{a}'), 'None and {a}')      # a value is never read
        self.assertEqual(f('{if a}x{if no b}y{end}z{end}{if no a}-{end}', a=1, b=0), 'xyz')
        self.assertEqual(f('{if a}x{if no b}y{end}z{end}{if no a}-{end}', a=0, b=0), '-')
        self.assertEqual(f('{nl}a{_}'), '\na ')
        self.assertRaises(KeyError, f, '{gone}')

    def test_shell_words(self):
        """Any wording stays words in a hook script (gitserve.HOOK, memberhome.PRE_PUSH); only the named variable is
        one."""
        self.assertEqual(pt.shell_words('not $ref, or ab/<id> (x)', 'ref'), 'not $ref, or ab/<id> (x)')
        self.assertEqual(pt.shell_words('$refs ${ref} $(a) `b` "c" \\', 'ref'),
                         '\\$refs \\${ref} \\$(a) \\`b\\` \\"c\\" \\\\')
        self.assertEqual(pt.shell_words('$ref'), '\\$ref')
        with tempfile.TemporaryDirectory() as tmp:
            text = '''it's "; touch a; echo " $(touch b) `touch c` $HOME ${ref} $refs & | > d; $ref'''
            hook = os.path.join(tmp, 'hook')
            with open(hook, 'w', encoding='utf-8', newline='\n') as fh:
                fh.write(f'ref=\'$(touch e)"\'\nprintf %s "{pt.shell_words(text, "ref")}"\n')
            # git runs a hook with its own sh, on Windows too: `git -c alias` finds that one
            p = subprocess.run(['git', '-c', 'alias.run=!sh ./hook', 'run'], cwd=tmp, capture_output=True, text=True,
                               env=dict(os.environ, GIT_CEILING_DIRECTORIES=os.path.dirname(tmp)))
            self.assertEqual((p.stdout, p.stderr), (text[:-4] + '$(touch e)"', ''))
            self.assertEqual(os.listdir(tmp), ['hook'])

    def test_units(self):
        """The review of the prompts sees each section, with its class, its function and the rest it depends on."""
        with tempfile.TemporaryDirectory() as tmp:
            d = os.path.join(tmp, 'src', 'brickyard')
            os.makedirs(d)
            src = ('from .prompttext import texts\nTEXT = texts(__file__)\n'
                   'def f(i, why):\n    log("this line goes to the log of the daemon")  # not-prompt: the log\n'
                   '    return TEXT("no", i=i, why=why) + TEXT("two.parts")\n')
            for n, t in (('x.py', src), ('x.prompts.md', FILE)):
                with open(os.path.join(d, n), 'w', encoding='utf-8') as fh:
                    fh.write(t)
            rel = 'src/brickyard/x.py'
            u = ps.units(tmp)['src/brickyard/x.prompts.md#two.parts']
            self.assertEqual((u.own, u.watch), ([f'brickyard:{rel}#f'], ['brickyard:src/brickyard/y.py']))
            self.assertEqual(u.classes, [('wish', 'never push'), ('interface', 'the rest')])
            self.assertEqual([ps.unlisted(tmp), ps.left_in(tmp, rel)], [[], []])
            self.assertEqual(ps.calls(src), [('no', {'i', 'why'}, 5), ('two.parts', set(), 5)])
            with open(os.path.join(d, 'x.py'), 'a', encoding='utf-8') as fh:
                fh.write('def g(a):\n    return f"{a}: hand the result in first, then close"\n')
            self.assertEqual(len(ps.left_in(tmp, rel)), 1)          # an instance's text written in the program


class SameWords(unittest.TestCase):
    BEFORE = ('import os\n\ndef f(i, why, n):\n    """Doc."""\n    if n > 3:\n'
              '        raise ValueError(f\'{i}: wait\' + (f\' ({why})\' if why else \'\') + \' now\')\n'
              '    return [f\'{x!r} is {n:.1f}\' for x in i]\n')
    AFTER = ('import os\nfrom .prompttext import texts\n\nTEXT = texts(__file__)\n\ndef f(i, why, n):\n'
             '    if n > 3:\n        raise ValueError(TEXT(\'w\', i=i, why=why))\n'
             '    return [TEXT(\'is\', x=f\'{x!r}\', n=f\'{n:.1f}\') for x in i]\n')
    BODY = '@@ w\nclass: wish\n\n{i}: wait{if why} ({why}){end} now\n\n@@ is\nclass: wish\n\n{x} is {n}\n'

    def diff(self, after=('', ''), body=('', '')):
        self.assertIn(after[0], self.AFTER)
        self.assertIn(body[0], self.BODY)
        return moved_text.differences(self.BEFORE, self.AFTER.replace(*after), pt.parse(self.BODY.replace(*body)))

    def test_same(self):
        self.assertEqual(self.diff(), [])
        self.assertEqual(self.diff(body=('{if why} ({why}){end}', '{if no why}{end}{if why} ({why}){end}')), [])

    def test_different(self):
        for kw in ({'body': ('wait{if', 'Wait{if')}, {'body': ('{end} now', '{end}  now')},
                   {'body': ('{if why}', '{if no why}')}, {'body': ('{x} is', '{n} is')},
                   {'after': ('why=why', 'why=i')}, {'after': ('!r}', '}')}, {'after': ('n > 3', 'n > 4')},
                   {'after': ('import os\n', 'import os\nimport re\n')}):
            with self.subTest(str(kw)):
                self.assertEqual(len(self.diff(**kw)), 1)

    def test_percent(self):
        """R17289: a text put together with `%` (the gateway's) is compared too."""
        before = 'def f(a, b):\n    return "no %r, 100%% of %s (%d)" % (a, b or "none", len(b))\n'
        after = 'def f(a, b):\n    return TEXT("w", a=repr(a), b=b or "none", n=len(b))\n'
        body = '@@ w\nclass: wish\n\nno {a}, 100% of {b} ({n})\n'
        self.assertEqual(moved_text.differences(before, after, pt.parse(body)), [])
        for a, b in ((after.replace('repr(a)', 'a'), body), (after.replace('"none"', '"-"'), body),
                     (after, body.replace('100%', '100%%')), (after, body.replace('{a}, ', '{b}, '))):
            self.assertEqual(len(moved_text.differences(before, a, pt.parse(b))), 1)


if __name__ == '__main__':
    unittest.main()
