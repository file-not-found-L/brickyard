"""R17242: is a program file whose words moved to its text file (prompttext.py) the same program, and does an instance
read the same words? differences(before, after, sections) compares the two versions of the source:

The two syntax trees are walked side by side. Where they differ, both expressions are worked out to their text: a
value the program puts in stands for itself (`«<the expression>»`), TEXT('name', i=x) is filled by the real
prompttext.fill, and every condition is tried both ways. So `f'{i}: ' + ('a' if c else 'b')` equals
`TEXT('x', i=i, c=c)` with the body `{i}: {if c}a{end}{if no c}b{end}`, for every value there can be; one letter,
space or condition off is a difference. Anything else that changed in the file is one too, but for docstrings,
comments, the import of prompttext and `TEXT = texts(...)`.

Goes when all of them are moved (the last to-do of R17242)."""
import ast
import re

from brickyard import prompttext

MAX_CASES = 1 << 14


class _Ask(Exception):
    """A condition nobody has said true or false of yet."""


class _Val(str):
    """The stand-in of a value; its truth is one of the tried cases."""
    env, key, neg = None, '', False

    def __bool__(self):
        if self.key not in self.env:
            raise _Ask(self.key)
        return self.env[self.key] is not self.neg


class _Text:
    def __init__(self, env, sections):
        self.env, self.sections = env, sections

    def val(self, key, text=None, neg=False):
        v = _Val(f'«{key}»' if text is None else text)
        v.env, v.key, v.neg = self.env, key, neg
        return v

    def of(self, n):
        """The text of an expression in this case."""
        if isinstance(n, ast.Constant):
            return n.value if isinstance(n.value, str) else self.val(f'={n.value!r}', str(n.value))
        if isinstance(n, ast.JoinedStr):
            if len(n.values) == 1 and _plain(n.values[0]):
                return self.of(n.values[0].value)
            return ''.join(str.__str__(self.of(v)) for v in n.values)
        if isinstance(n, ast.FormattedValue):
            if _plain(n):
                return self.of(n.value)
            spec = self.of(n.format_spec) if n.format_spec else ''
            return self.val(f'{self.of(n.value)}!{n.conversion}:{spec}')
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
            return str.__str__(self.of(n.left)) + str.__str__(self.of(n.right))
        if _percent(n):         # R17289: '%s and %r' % (a, b)
            args = iter(n.right.elts if isinstance(n.right, ast.Tuple) else [n.right])
            return re.sub('%[sdr%]', lambda m: '%' if m.group() == '%%' else str.__str__(
                self.repr(next(args)) if m.group() == '%r' else self.of(next(args))), n.left.value)
        if isinstance(n, ast.IfExp):
            return self.of(n.body if self.truth(n.test) else n.orelse)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
            v = self.of(n.operand)
            return self.val(v.key, f'«not {v}»', not v.neg) if isinstance(v, _Val) else self.val(f'not {v!r}')
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
            if n.func.id == 'TEXT':
                return prompttext.fill(self.sections[n.args[0].value].body, {k.arg: self.of(k.value)
                                                                            for k in n.keywords})
            if n.func.id == 'shell_words':
                return prompttext.shell_words(*(str.__str__(self.of(a)) for a in n.args))
            if n.func.id in ('str', 'bool') and len(n.args) == 1 and not n.keywords:
                return self.of(n.args[0])
            if n.func.id == 'repr' and len(n.args) == 1 and not n.keywords:
                return self.repr(n.args[0])
        return self.val(self.dump(n))

    def repr(self, n):
        """`repr(x)`, the same as `{x!r}` in an f-string and `%r`."""
        return self.val(f'{self.of(n)}!{ord("r")}:')

    def truth(self, n):
        v = self.of(n)
        if isinstance(n, ast.Constant):
            return bool(n.value)
        return bool(v)

    def dump(self, n):
        """Any other code, with the texts inside it worked out."""
        if isinstance(n, list):
            return '[' + ', '.join(self.item(x) for x in n) + ']'
        if isinstance(n, ast.AST):
            return f'{type(n).__name__}(' + ', '.join(self.item(getattr(n, f, None)) for f in n._fields
                                                      if f not in ('ctx', 'kind', 'type_comment')) + ')'
        return repr(n)

    def item(self, x):
        if isinstance(x, ast.expr):
            v = self.of(x)
            return str.__str__(v) if isinstance(v, _Val) else repr(v)
        return self.dump(x)


def _plain(v):
    return isinstance(v, ast.FormattedValue) and v.conversion == -1 and not v.format_spec


def _percent(n):
    """`'...' % values` with plain %s, %d (of a whole number) and %r only, a value for each."""
    if not (isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mod) and isinstance(n.left, ast.Constant)
            and isinstance(n.left.value, str)):
        return False
    marks = re.findall('%.?', n.left.value, re.S)
    given = len(n.right.elts) if isinstance(n.right, ast.Tuple) else 1
    return set(marks) <= {'%s', '%d', '%r', '%%'} and len([m for m in marks if m != '%%']) == given


def _cases(a, b, sections):
    """-> '' when the two expressions give the same text in every case, else what differs in the first one found."""
    todo, n = [{}], 0
    while todo:
        env, n = todo.pop(), n + 1
        if n > MAX_CASES:
            return 'too many conditions in one expression to try them all'
        t = _Text(env, sections)
        try:
            x, y = t.of(a), t.of(b)
        except _Ask as e:
            todo += [{**env, e.args[0]: v} for v in (True, False)]
            continue
        x, y = (str.__str__(v) for v in (x, y))
        if x != y:
            i = next((i for i, (p, q) in enumerate(zip(x, y)) if p != q), min(len(x), len(y)))
            case = ''.join(f'\n    when {k}: {v}' for k, v in env.items())
            return f'\n    before ...{x[max(0, i - 40):i + 60]!r}\n    after  ...{y[max(0, i - 40):i + 60]!r}{case}'
    return ''


def _new(st):
    """A statement the move adds: the import of prompttext, `TEXT = texts(...)`, a docstring."""
    if isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant):
        return True
    if isinstance(st, ast.ImportFrom):
        return (st.module or '').rsplit('.', 1)[-1] == 'prompttext'
    return isinstance(st, ast.Assign) and [getattr(t, 'id', '') for t in st.targets] == ['TEXT']


def differences(before, after, sections):
    """-> [what differs, with the line in `after`] of two versions of a program file; `sections`: prompttext.parse of
    the text file that goes with `after`."""
    out = []

    def walk(a, b, at):
        """Compare; True when alike. An expression that differs is worked out as a whole, from the outside in only
        where the two are not the same kind of code."""
        line = getattr(b, 'lineno', at)
        if isinstance(a, ast.AST) and isinstance(b, ast.AST):
            if ast.dump(a) == ast.dump(b):
                return True
            if isinstance(a, ast.expr) and (_textual(a) or _textual(b)):
                why = _cases(a, b, sections)
                if why:
                    out.append(f'line {line}:{why}')
                return not why
            if type(a) is type(b):
                return all([walk(getattr(a, f, None), getattr(b, f, None), line) for f in a._fields])
        elif isinstance(a, list) and isinstance(b, list):
            if a and isinstance(a[0], ast.stmt) or b and isinstance(b[0], ast.stmt):
                a, b = ([s for s in x if not _new(s)] for x in (a, b))
            if len(a) == len(b):
                return all([walk(x, y, at) for x, y in zip(a, b)])
        elif a == b:
            return True
        out.append(f'line {line}: the code changed: {_short(a)} -> {_short(b)}')
        return False
    walk(ast.parse(before), ast.parse(after), 0)
    return out


def _textual(n):
    return isinstance(n, ast.JoinedStr) or isinstance(n, ast.Constant) and isinstance(n.value, str) \
        or isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add) or isinstance(n, ast.IfExp) \
        or isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'TEXT'


def _short(n):
    try:
        return ast.unparse(n)[:120] if isinstance(n, ast.AST) else f'{len(n)} parts' if isinstance(n, list) else repr(n)
    except Exception:
        return type(n).__name__
