"""R16904 (R16888-8, R16888-9): the prompts that are written in the program, found in its source, and what a change
to a source file does to them.

A prompt is any text an instance reads: what a rule says (actionrules/, its own files), and, here, the text code
puts together: refusals, the bodies of cards posted by the program, the brief's joined sentences, hook output, what
the result fields say of themselves. The review of the prompts (control/memreview.py) lists them one by one, so none
may be missing; a hand-kept list alone would miss the next one written. So:

found       found(root): every symbol (function, method, module-level name) of the Python files under SOURCES with
            prose in a string literal (is_prose; docstrings and comments are not given to anyone), every object
            of a JSON file there with prose, and a git hook script as a whole. `<path>#<symbol>`, the form knowledge
            anchors have.
classified  INDEX (prompt_index.json) says of each whether it is a prompt: `prompts` (with the code it depends on
            besides its own function) or `not_prompts` (a symbol, or a file none of whose text an instance reads, with
            why: who reads it instead). unlisted(): what it says nothing of; tests/test_promptscan.py fails on any, and
            on an index row whose symbol is gone (gone()).
units       units(root): the prompts, {name: Unit}; their `text` is the symbol's string literals, so a change of the
            code around them is not a change of the text (it is one of the code they depend on).

only_text(rel, before, after): a `modify: prompts` card (promptscope) may change the prompts in such a file, not its
code: the two versions are the same program but for the words of its prose literals, which may be rewritten or
emptied. A value an f-string puts in may be dropped or repeated, never be a new one (an expression is code).
prompt_edit() adds that only text INDEX calls a prompt is touched, not the console's.

`ab plan prompts <plan>` prints the whole list."""
import ast
import copy
import json
import os
import re
from collections import namedtuple

SOURCES = ('src/brickyard', 'adapters', 'tools', '.githooks')
INDEX = 'src/brickyard/prompt_index.json'
MODULE = '(module)'         # statements of a file that are in no function and set no name; a whole script
MIN_WORDS = 5
MIN_CJK = 8
SKIP_DIRS = ('__pycache__', 'static', 'node_modules', 'actionrules')    # actionrules: each RULE.md is its own unit
_WORD_RE = re.compile(r"(?<![\w/.\\-])[A-Za-z][a-z']*(?![\w/\\(=-])")
_CJK_RE = re.compile(r'[一-鿿]')
_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef)

Unit = namedtuple('Unit', 'name text watch')


def is_prose(s):
    """A sentence or a good part of one: MIN_WORDS plain words (no paths, flags, calls), or MIN_CJK CJK characters."""
    return len(_WORD_RE.findall(s)) >= MIN_WORDS and ' ' in s.strip() or len(_CJK_RE.findall(s)) >= MIN_CJK


def _joined(node):
    """The text of a string literal node, `{}` where an f-string puts a value in."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else ''
    return ''.join(v.value if isinstance(v, ast.Constant) else '{}' for v in node.values)


def _doc_ids(tree):
    """ids of the nodes that are docstrings (any bare string statement: it does nothing)."""
    return {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}


def _literals(node, skip):
    """The string literals under `node` in source order, an f-string as one (the strings inside its values too)."""
    out = []

    def walk(n):
        if id(n) in skip:
            return
        if isinstance(n, ast.JoinedStr):
            out.append(_joined(n))
            for v in n.values:
                if isinstance(v, ast.FormattedValue):
                    walk(v.value)
            return
        if isinstance(n, ast.Constant):
            if isinstance(n.value, str):
                out.append(n.value)
            return
        for c in ast.iter_child_nodes(n):
            walk(c)
    walk(node)
    return out


def _names(stmt):
    targets = stmt.targets if isinstance(stmt, ast.Assign) else \
        [stmt.target] if isinstance(stmt, (ast.AnnAssign, ast.AugAssign)) else []
    return [t.id for t in targets if isinstance(t, ast.Name)]


def _symbols(body, prefix=''):
    """-> [(symbol, node)] of a module's or class's statements."""
    for st in body:
        if isinstance(st, _DEFS):
            yield prefix + st.name, st
        elif isinstance(st, ast.ClassDef):
            yield from _symbols(st.body, f'{prefix}{st.name}.')
        else:
            names = _names(st)
            yield (prefix + names[0] if names else prefix.rstrip('.') or MODULE), st


def python_texts(source):
    """-> {symbol: its string literals with more than one word, joined} of the symbols that hold prose."""
    tree = ast.parse(source)
    skip, lits, prose = _doc_ids(tree), {}, set()
    for sym, node in _symbols(tree.body):
        lits.setdefault(sym, []).extend(_literals(node, skip))
        # a sentence put together with `+` from pieces too short to tell by themselves
        if any(isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add) and is_prose(''.join(_literals(n, skip)))
               for n in ast.walk(node)):
            prose.add(sym)
    return {sym: '\n'.join(s for s in ls if ' ' in s.strip() or _CJK_RE.search(s))
            for sym, ls in lits.items() if sym in prose or any(is_prose(s) for s in ls)}


def json_texts(source):
    """-> {dotted key of the object: its prose values, one `key: text` a line}: the objects of a JSON file that hold
    prose of their own (a result field with its `x-brief` and `x-refused` is one)."""
    out = {}

    def walk(v, path):
        if isinstance(v, dict):
            own = [f'{k}: {x}' for k, x in v.items() if isinstance(x, str) and is_prose(x)]
            if own:
                out['.'.join(path) or MODULE] = '\n'.join(own)
            for k, x in v.items():
                walk(x, path + [k])
        elif isinstance(v, list):
            for i, x in enumerate(v):
                walk(x, path + [str(i)])
    walk(json.loads(source), [])
    return out


def texts(rel, source):
    """-> {symbol: text} of one source file ({} for a file that does not parse)."""
    try:
        if rel.startswith('.githooks/'):
            return {MODULE: source} if is_prose(source) else {}
        return json_texts(source) if rel.endswith('.json') else python_texts(source)
    except (SyntaxError, ValueError):
        return {}


def source_files(root):
    """-> the repo-relative paths of the Python and JSON files (and git hooks) under SOURCES, INDEX itself left out."""
    out = []
    for top in SOURCES:
        for d, dirs, names in os.walk(os.path.join(root, *top.split('/'))):
            dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
            rel = os.path.relpath(d, root).replace('\\', '/')
            out += [f'{rel}/{n}' for n in sorted(names) if n.endswith(('.py', '.json')) or top == '.githooks']
    # the actionrules package's own code (its RULE.md files are units by themselves)
    own = 'src/brickyard/actionrules/__init__.py'
    if os.path.isfile(os.path.join(root, *own.split('/'))):
        out.append(own)
    return [r for r in out if r != INDEX]


_FILE_MEMO = {}         # path -> ((size, mtime), {symbol: text}): a pass of the review parses only what changed


def _file_texts(root, rel):
    p = os.path.join(root, *rel.split('/'))
    try:
        s = os.stat(p)
        key = (s.st_size, s.st_mtime_ns)
        if _FILE_MEMO.get(p, (None,))[0] != key:
            with open(p, encoding='utf-8', errors='replace') as fh:
                _FILE_MEMO[p] = (key, texts(rel, fh.read()))
    except OSError:
        return {}
    return _FILE_MEMO[p][1]


def found(root):
    """-> {`<path>#<symbol>`: text} of everything under SOURCES that holds prose."""
    return {f'{rel}#{sym}': t for rel in source_files(root) for sym, t in _file_texts(root, rel).items()}


def index(root):
    """-> INDEX of this checkout: {'prompts': {name: [watch]}, 'not_prompts': {name or file: why}}."""
    try:
        with open(os.path.join(root, *INDEX.split('/')), encoding='utf-8') as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        d = {}
    return {'prompts': d.get('prompts') or {}, 'not_prompts': d.get('not_prompts') or {}}


def _excluded(name, not_prompts):
    return name in not_prompts or name.split('#', 1)[0] in not_prompts


def unlisted(root):
    """-> the names found that INDEX says nothing of (sorted)."""
    ix = index(root)
    return sorted(n for n in found(root) if n not in ix['prompts'] and not _excluded(n, ix['not_prompts']))


def gone(root):
    """-> the INDEX rows whose symbol, file or folder holds no prose any more (sorted)."""
    ix, have = index(root), found(root)
    rels = {n.split('#', 1)[0] for n in have}
    return sorted([n for n in ix['prompts'] if n not in have]
                  + [k for k in ix['not_prompts'] if k not in have and k not in rels])


def units(root):
    """-> {name: Unit}: the prompts in the program. One found that INDEX does not know yet is listed too (a prompt
    until someone says it is none), so a checkout that skipped the test hides nothing. {} for one without INDEX (older
    than it)."""
    ix = index(root)
    if not ix['prompts']:
        return {}
    return {n: Unit(n, t, list(ix['prompts'].get(n) or ())) for n, t in found(root).items()
            if n in ix['prompts'] or not _excluded(n, ix['not_prompts'])}


# --- what a `modify: prompts` card may do to such a file

def _literal(n):
    """Is `n` a string literal node (an f-string too)?"""
    return isinstance(n, ast.JoinedStr) or isinstance(n, ast.Constant) and isinstance(n.value, str)


class _Blank(ast.NodeTransformer):
    def visit_JoinedStr(self, n):
        return ast.Constant('<prose>') if is_prose(_joined(n)) else self.generic_visit(n)

    def visit_Constant(self, n):
        return ast.Constant('<prose>') if _literal(n) and is_prose(n.value) else n


def _values(n):
    """What an f-string puts in, as dumps (the prose inside an expression blanked)."""
    return {ast.dump(_Blank().visit(copy.deepcopy(v))) for v in getattr(n, 'values', ())
            if isinstance(v, ast.FormattedValue)}


def _same(a, b):
    """Are two syntax trees (nodes, lists of them, their plain fields) alike but for the words of a's prose?"""
    if isinstance(a, ast.AST):
        if _literal(a) and is_prose(_joined(a)):
            return isinstance(b, ast.AST) and _literal(b) and _values(b) <= _values(a)
        return type(a) is type(b) and all(_same(getattr(a, f, None), getattr(b, f, None)) for f in a._fields)
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(map(_same, a, b))
    return a == b


def _same_data(a, b):
    """_same for JSON, where a prose string may become any string."""
    if isinstance(a, str) and is_prose(a):
        return isinstance(b, str)
    if type(a) is type(b) and isinstance(a, list):
        return len(a) == len(b) and all(map(_same_data, a, b))
    if type(a) is type(b) and isinstance(a, dict):
        return list(a) == list(b) and all(_same_data(a[k], b[k]) for k in a)
    return type(a) is type(b) and a == b


def only_text(rel, before, after):
    """Is `after` the same program (or data) as `before` but for the words of its prose literals (and comments)?"""
    try:
        if rel.endswith('.json'):
            return _same_data(json.loads(before), json.loads(after))
        return rel.endswith('.py') and _same(ast.parse(before), ast.parse(after))
    except (SyntaxError, ValueError):
        return False


def prompt_edit(root, rel, before, after):
    """Does turning `before` into `after` (None: no such file) change only prompts of `rel`, a file of the checkout
    `root` (spelled as the caller has it: case-folded on Windows)?"""
    rel = next((r for r in source_files(root) if r.casefold() == rel.replace('\\', '/').casefold()), None)
    if rel is None or before is None or after is None or not only_text(rel, before, after):
        return False
    old, new, ix = texts(rel, before), texts(rel, after), index(root)
    return all(f'{rel}#{sym}' in ix['prompts'] for sym in {*old, *new} if old.get(sym) != new.get(sym))
