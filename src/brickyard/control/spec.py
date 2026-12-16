"""Spec: the `## Workloads` table in the family's top task_plan.md.

    ## Workloads
    | Workload | Kind (long|script) | Executor (ai|script|human) | Desired (running|paused|N) | Max | Owns (shared resources) | Notes |
    |---|---|---|---|---|---|---|
    | scripts  | long | ai     | running | 2 | `scripts/`, bot config | |
    | mirror   | script | script | running | 1 | | game bot |

Columns are matched by the first word of the header (parenthesised text is
ignored, so an unescaped `|` inside the parentheses is fine). Unknown columns
are ignored; a missing table or file gives an empty spec. Problems are reported
in `errors`, never raised. Row order is priority order (first = most important).
load_spec also appends the plan-format problems of the whole file (planschema.py, docs/plan.md)
when the plan has a Workloads table, i.e. is daemon-managed.
"""
import os
import re

from ..prompttext import texts
from . import planschema
from .common import paths

TEXT = texts(__file__)
KINDS = ('long', 'script')   # R2108: `job` is gone (a row that still says it is reported and runs as long)
EXECUTORS = ('ai', 'script', 'human')
FIELDS = ('workload', 'kind', 'executor', 'desired', 'max', 'owns', 'notes')
_SYN = {'name': 'workload', 'executors': 'executor', 'owner': 'owns', 'note': 'notes', 'maximum': 'max'}
_HEAD = re.compile(r'^#{1,6}\s+workloads\b', re.I)
_SEP = re.compile(r'^\|?[\s:|-]+\|?$')
_RUNNING = {'running', 'run', 'on', 'up', 'yes'}
_PAUSED = {'paused', 'pause', 'off', 'stopped', 'down', 'no', 'none'}


def _cells(line):
    s = line.strip()
    if s.startswith('|'):
        s = s[1:]
    if s.endswith('|') and not s.endswith('\\|'):
        s = s[:-1]
    return [c.replace('\\|', '|').strip() for c in re.split(r'(?<!\\)\|', s)]


def _name(v):
    return v.strip().strip('`*').strip()


def _table_rows(text):
    """Lines of the first table under a `Workloads` heading; None if no heading."""
    lines = text.splitlines()
    start = None
    fence = False
    for i, ln in enumerate(lines):
        s = ln.strip()
        if s.startswith('```'):
            fence = not fence
        if not fence and _HEAD.match(s):
            start = i
            break
    if start is None:
        return None
    rows = []
    for ln in lines[start + 1:]:
        s = ln.strip()
        if s.startswith('#'):
            break
        if s.startswith('|'):
            rows.append(s)
        elif rows:
            break
    return rows


def _desired(v):
    s = _name(v).lower()
    if s in _RUNNING:
        return 1
    if s in _PAUSED:
        return 0
    if s.isdigit():
        return int(s)
    raise ValueError(v)


def parse_spec(text):
    """-> {'found': bool, 'workloads': [row...], 'errors': [str...]}"""
    out = {'found': False, 'workloads': [], 'errors': []}
    rows = _table_rows(text or '')
    if rows is None:
        return out
    out['found'] = True
    if not rows:
        out['errors'].append(TEXT('no-table'))
        return out
    header = _cells(re.sub(r'\([^)]*\)', '', rows[0]))
    col = {}
    for idx, h in enumerate(header):
        words = re.sub(r'[^a-z]', ' ', h.lower()).split()
        if not words:
            continue
        key = _SYN.get(words[0], words[0])
        if key in FIELDS and key not in col:
            col[key] = idx
    if 'workload' not in col:
        out['errors'].append(TEXT('no-column'))
        return out
    body = rows[1:]
    if body and _SEP.match(body[0]):
        body = body[1:]
    seen = set()
    for n, raw in enumerate(body, 1):
        if _SEP.match(raw):
            continue
        cells = _cells(raw)

        def get(field):
            i = col.get(field)
            return cells[i].strip() if i is not None and i < len(cells) else ''

        name = _name(get('workload'))
        if not name:
            continue
        where = TEXT('row', n=n, name=name)
        if name in seen:
            out['errors'].append(TEXT('row.duplicate', where=where))
            continue
        seen.add(name)
        kind = _name(get('kind')).lower() or 'long'
        if kind not in KINDS:
            out['errors'].append(TEXT('row.kind', where=where, kind=f'{kind!r}', kinds="/".join(KINDS)))
            kind = 'long'
        ex = _name(get('executor')).lower() or 'ai'
        if ex not in EXECUTORS:
            out['errors'].append(TEXT('row.executor', where=where, executor=f'{ex!r}', executors="/".join(EXECUTORS)))
            ex = 'ai'
        draw = _name(get('desired'))
        if not draw:
            out['errors'].append(TEXT('row.desired-empty', where=where))
            desired = 0
        else:
            try:
                desired = _desired(draw)
            except ValueError:
                out['errors'].append(TEXT('row.desired', where=where, desired=f'{draw!r}'))
                desired = 0
        mraw = _name(get('max'))
        mx = max(desired, 1)
        if mraw:
            if mraw.isdigit():
                mx = int(mraw)
                if mx < desired:
                    out['errors'].append(TEXT('row.max-below', where=where, max=mx, desired=desired))
                    mx = desired
            else:
                out['errors'].append(TEXT('row.max', where=where, raw=f'{mraw!r}', max=mx))
        owns = [_name(x) for x in re.split(r'[,;]', get('owns')) if _name(x)]
        out['workloads'].append({
            'name': name, 'kind': kind, 'executor': ex, 'desired': desired,
            'desired_raw': draw or 'paused', 'max': mx, 'owns': owns, 'notes': get('notes'),
            'priority': len(out['workloads']),
        })
    owners = {}
    for w in out['workloads']:
        for r in w['owns']:
            if r in owners:
                out['errors'].append(TEXT('two-owners', resource=f'{r!r}', first=owners[r], second=w["name"]))
            else:
                owners[r] = w['name']
    return out


def load_spec(family_dir):
    p = paths(family_dir)['plan']
    if not os.path.isfile(p):
        spec = parse_spec('')
        spec['missing_file'] = True
        return spec
    with open(p, encoding='utf-8') as fh:
        text = fh.read()
    spec = parse_spec(text)
    if spec['found']:   # R1520: a daemon-managed plan follows plan format ab/v1 (docs/plan.md); report only
        spec['errors'] += planschema.check(text)
    return spec
