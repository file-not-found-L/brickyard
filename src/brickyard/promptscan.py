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

R17242 (R17209-8): the words are being moved out of the program into text files (prompttext.py: `<file>.prompts.md`
next to `<file>.py`). A file that has one holds no text for an instance any more: its INDEX `prompts` rows count for
nothing, its units are the sections (sections(): `<text file>#<section>`, with their own `watch:` and `class:`), and
left_in() names what is still written in the program: every prose literal that INDEX `not_prompts` does not give and
that has no `# not-prompt: <who reads it>` comment on one of its lines (for a log line inside a function that also
gives an instance text).

only_text(rel, before, after): a `modify: prompts` card (promptscope) may change the prompts in such a file, not its
code: the two versions are the same program but for the words of its prose literals, which may be rewritten or
emptied. A value an f-string puts in may be dropped or repeated, never be a new one (an expression is code).
prompt_edit() adds that only text INDEX calls a prompt is touched, not the console's.

`ab plan prompts <plan>` prints the whole list."""
import ast
import copy
import io
import json
import os
import re
import tokenize
from collections import namedtuple

from . import knowledge as kn
from . import promptclass, prompttext

SOURCES = ('src/brickyard', 'adapters', 'tools', '.githooks')
INDEX = 'src/brickyard/prompt_index.json'
MODULE = '(module)'         # statements of a file that are in no function and set no name; a whole script
ENGINE = 'brickyard'         # this repository's name in a `watch:`, for every family
MIN_WORDS = 5
MIN_CJK = 8
SKIP_DIRS = ('__pycache__', 'static', 'node_modules', 'actionrules')    # actionrules: each RULE.md is its own unit
_WORD_RE = re.compile(r"(?<![\w/.\\-])[A-Za-z][a-z']*(?![\w/\\(=-])")
_CJK_RE = re.compile(r'[一-鿿]')
_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef)

NOT_PROMPT_RE = re.compile(r'#\s*not-prompt:\s*\S')

# own: the symbols of the program file that give the text; watch: the rest of the code it depends on; classes: promptclass
Unit = namedtuple('Unit', 'name text watch own classes', defaults=((), None))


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
    return sorted(n for n in found(root) if n not in ix['prompts'] and not _excluded(n, ix['not_prompts'])
                  and not moved(root, n.split('#', 1)[0]))


def gone(root):
    """-> the INDEX rows whose symbol, file or folder holds no prose any more (sorted)."""
    ix, have = index(root), found(root)
    rels = {n.split('#', 1)[0] for n in have}
    return sorted([n for n in ix['prompts'] if n not in have and not moved(root, n.split('#', 1)[0])]
                  + [k for k in ix['not_prompts'] if k not in have and k not in rels])


def units(root):
    """-> {name: Unit}: the prompts in the program. One found that INDEX does not know yet is listed too (a prompt
    until someone says it is none), so a checkout that skipped the test hides nothing. {} for one without INDEX (older
    than it)."""
    ix, out = index(root), {}
    for rel in source_files(root):
        if moved(root, rel):
            out.update(sections(root, rel))
    if not ix['prompts']:
        return out
    for n, t in found(root).items():
        if not moved(root, n.split('#', 1)[0]) and (n in ix['prompts'] or not _excluded(n, ix['not_prompts'])):
            own = [f'{ENGINE}:{n}'] if n.split('#', 1)[0].endswith('.py') and not n.endswith('#' + MODULE) else []
            out[n] = Unit(n, t, list(ix['prompts'].get(n) or ()), own)
    return out


# --- the text files (prompttext.py)

def moved(root, rel):
    """Does the program file `rel` have its words in a text file?"""
    return os.path.isfile(os.path.join(root, *prompttext.path_of(rel).split('/')))


def sections(root, rel):
    """-> {`<text file>#<section>`: Unit} of the text file of `rel`; {} for one that cannot be read or parsed."""
    text_rel, out = prompttext.path_of(rel), {}
    try:
        with open(os.path.join(root, *text_rel.split('/')), encoding='utf-8') as fh:
            secs = prompttext.parse(fh.read())
    except (OSError, ValueError):
        return {}
    for s in secs.values():
        watch = kn.as_list(s.watch)
        own = [f'{ENGINE}:{_program(root, text_rel)}{w}' for w in watch if w.startswith('#')]
        out[f'{text_rel}#{s.name}'] = Unit(f'{text_rel}#{s.name}', s.body, [w for w in watch if not w.startswith('#')],
                                           own, promptclass.read(s.cls))
    return out


def _program(root, text_rel):
    stem = text_rel[:-len(prompttext.EXT)]
    return stem + ('.py' if os.path.isfile(os.path.join(root, *(stem + '.py').split('/'))) else '.json')


def _marked_lines(source):
    return {t.start[0] for t in tokenize.generate_tokens(io.StringIO(source).readline)
            if t.type == tokenize.COMMENT and NOT_PROMPT_RE.search(t.string)}


def left_in(root, rel):
    """-> [`<rel>:<line> <symbol>: <text>`] of the prose still written in a program file that has a text file."""
    with open(os.path.join(root, *rel.split('/')), encoding='utf-8') as fh:
        source = fh.read()
    no = index(root)['not_prompts']
    if not rel.endswith('.py'):
        return [f'{rel} {sym}: {t[:60]}' for sym, t in texts(rel, source).items() if not _excluded(f'{rel}#{sym}', no)]
    tree, marked, out = ast.parse(source), _marked_lines(source), []
    skip = _doc_ids(tree)
    for sym, top in _symbols(tree.body):
        if _excluded(f'{rel}#{sym}', no):
            continue
        inner = {id(v) for n in ast.walk(top) if isinstance(n, ast.JoinedStr) for v in n.values}
        for n in ast.walk(top):
            glued = isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add)
            said = "".join(_literals(n, skip)) if glued else _joined(n) if _literal(n) else ""
            if said and id(n) not in skip and id(n) not in inner and is_prose(said) \
                    and not marked & set(range(n.lineno, n.end_lineno + 1)):
                out.append(f'{rel}:{n.lineno} {sym}: {said[:60]!r}')
    return out


def calls(source, name='TEXT'):
    """-> [(section or None when it is no plain string, the values' names, line)] of the TEXT(...)
    calls of a program file."""
    out = []
    for n in ast.walk(ast.parse(source)):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == name:
            a = n.args[0] if len(n.args) == 1 else None
            sec = a.value if isinstance(a, ast.Constant) and isinstance(a.value, str) else None
            out.append((sec, {k.arg for k in n.keywords}, n.lineno))
    return out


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
