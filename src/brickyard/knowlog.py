"""Who changed a knowledge entry and where it was last checked, read from git (R17953; the user's pick in R17931).

An entry's header used to repeat what git already knows: `evidence:` (the ids of the cards that changed it) and
`as_of:` (the commit it was last checked at). Every card rewrote both lines, so two cards on one entry nearly always
conflicted. Now the header has neither:

- who changed it: the R id(s) a commit's subject starts with, for every commit that touches knowledge/<file>;
- a check (`ab plan knowledge stamp`): a commit of its own that changes no file (record), with one line per entry in
  its message. Two cards' checks are two commits: nothing to conflict. The newest by commit time counts.

Lines in a commit message (written only here):
    Knowledge-check: <file>.md | <as_of>        the anchor repo's HEAD, a tool version or a date
    Knowledge-cites: <file>.md | R1 R2          ids an old header named (they need not be in this repo's history)

read() makes one `git log` pass and keeps the result in the repository's common git dir (CACHE_FILE; linked worktrees
read it and add their own commits), so later calls read only the new commits. Renames are followed.

Old headers: strip() takes the two lines out of a text; reconcile does it to every family's entries (one commit,
knowstale._move_headers), the landing of a card's branch to what that branch changed (daemon/knowtrees.py).
"""
import json
import os
import re
import subprocess

from .winproc import quiet_kw

OLD_KEYS = ('evidence', 'as_of')
CACHE_FILE = 'brickyard-knowledge-log.json'
VERSION = 1
TIMEOUT = 60
_RID_RE = re.compile(r'\bR\d+\b')
_LEAD_RE = re.compile(r'^\s*(R\d+(?:[\s,/+&、]+R\d+)*)\b')
_LINE_RE = re.compile(r'^Knowledge-(check|cites): (.+?\.md) \| (.+?)\s*$', re.M)
_OLD_RE = re.compile(r'^(' + '|'.join(OLD_KEYS) + r')\s*:\s*(.*)$', re.I)
# an old `evidence:` that names where a number was measured (a result file, a data path), not only cards and code
_SOURCE_RE = re.compile(r'_scratch|_archive|(?<![A-Za-z])[A-Z]:[/\\]|/root/|\.(?:jsonl?|csv|tsv|npz|parquet|log)\b')
_MEMO = {}              # kh -> (HEAD, entries)


def git(kh, args, stdin=None):
    """-> (returncode, output as git wrote it, its errors added when it failed)."""
    try:
        r = subprocess.run(['git', '-c', 'core.quotepath=false', '-C', kh] + args, capture_output=True, timeout=TIMEOUT,
                           **({'input': stdin.encode('utf-8')} if stdin is not None else {'stdin': subprocess.DEVNULL}),
                           **quiet_kw())
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)
    out = r.stdout.decode('utf-8', errors='replace')
    return r.returncode, out + (r.stderr.decode('utf-8', errors='replace') if r.returncode else '')


# ---------------------------------------------------------------- reading

def _name(path):
    """'knowledge/x.md' -> 'x.md' ('' for anything else: a file in a subfolder is no entry)."""
    d, _, n = path.partition('/')
    return n if d == 'knowledge' and n.endswith('.md') and '/' not in n else ''


def _add_ids(rec, ids):
    rec['ids'] += [i for i in ids if i not in rec['ids']]


def _apply(data, out):
    """Add the commits of one `git log` output (parents first) to data {'files', 'moved'}."""
    files, moved = data['files'], data['moved']

    def rec(n):
        while n not in files and n in moved:        # a branch that still used the old name
            n = moved[n]
        return files.setdefault(n, {'as_of': '', 't': 0, 'ids': []})
    for block in out.split('\x01')[1:]:
        t, subject, body, rows = (block.split('\x02') + ['', '', ''])[:4]
        t = int(t or 0)
        lead = _LEAD_RE.match(subject)
        ids = _RID_RE.findall(lead.group(1)) if lead else []
        for ln in rows.splitlines():
            parts = ln.split('\t')
            if len(parts) < 2:
                continue
            kind, n = parts[0][:1], _name(parts[-1])
            old = _name(parts[1]) if kind == 'R' else ''
            if not n or kind == 'D':
                files.pop(old or n, None)           # deleted, or moved out of knowledge/
                continue
            if kind in 'AR':
                moved.pop(n, None)
            if old in files:
                was, now = files.pop(old), rec(n)
                _add_ids(now, was['ids'])
                if was['t'] >= now['t']:
                    now.update(as_of=was['as_of'], t=was['t'])
                moved[old] = n
            _add_ids(rec(n), ids)
        for what, n, v in _LINE_RE.findall(body):
            r = rec(n)
            if what == 'cites':
                _add_ids(r, _RID_RE.findall(v))
            elif t >= r['t']:
                r.update(as_of=v, t=t)


def _cached(path):
    try:
        with open(path, encoding='utf-8') as fh:
            d = json.load(fh)
        if d.get('v') == VERSION and d.get('head') and isinstance(d['files'], dict) and isinstance(d['moved'], dict):
            return d
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        pass
    return None


def read(kh):
    """-> {'<file>.md': {'as_of': last check or '', 't': its commit time, 'ids': [R ids that changed it]}} of the
    knowledge home `kh` at its HEAD; {} when it is no git repository (or git fails). Not to be changed by callers."""
    if not kh:
        return {}
    rc, out = git(kh, ['rev-parse', '--git-dir', '--git-common-dir', 'HEAD'])
    got = out.splitlines()
    if rc != 0 or len(got) < 3:
        return {}
    gd, common = (os.path.normcase(os.path.abspath(os.path.join(kh, x))) for x in got[:2])
    head, key = got[2].strip(), os.path.normcase(os.path.abspath(kh))
    if key in _MEMO and _MEMO[key][0] == head:
        return _MEMO[key][1]
    path = os.path.join(common, CACHE_FILE)
    d = _cached(path)
    if not d or d['head'] != head:
        log = ['log', '--reverse', '--topo-order', '-M', '--name-status', '--relative', '--format=%x01%ct%x02%s%x02%b%x02']
        rc, out = git(kh, log + [f'{d["head"]}..{head}']) if d else (1, '')
        if rc != 0:         # nothing cached, or its commit is gone (history replaced): all of it
            d = {'v': VERSION, 'files': {}, 'moved': {}}
            rc, out = git(kh, log + [head])
            if rc != 0:
                return {}
        _apply(d, out)
        d['head'] = head
        if gd == common:    # a card's worktree has commits the main checkout may never get: not kept
            _save(path, d)
    _MEMO[key] = (head, d['files'])
    return d['files']


def _save(path, d):
    tmp = f'{path}.{os.getpid()}.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(d, fh, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        pass                # only a cache


# ---------------------------------------------------------------- writing

def record(kh, subject, rows, files=()):
    """Commit the checks rows = [(file, as_of or '', [ids])]. files (repo-relative): changed files that go into the
    same commit; none: a commit that changes nothing and leaves what is staged alone (--only). The caller holds
    kn.commit_lock(kh). --no-verify: no entry text is written here that the commit check should judge.
    -> (ok, git's output)."""
    lines = []
    for n, as_of, ids in rows:
        if as_of:
            lines.append(f'Knowledge-check: {n} | {as_of}')
        if ids:
            lines.append(f'Knowledge-cites: {n} | {" ".join(ids)}')
    rc, out = git(kh, ['commit', '-q', '--no-verify', '--only', '--allow-empty', '-F', '-']
                  + (['--'] + list(files) if files else []), stdin=subject + '\n\n' + '\n'.join(lines) + '\n')
    return rc == 0, out.strip()


# ---------------------------------------------------------------- old headers

def _plain(v):
    if len(v) > 1 and v[0] == v[-1] == '"':
        try:
            return str(json.loads(v)).strip()
        except ValueError:
            return v[1:-1].strip()
    if len(v) > 1 and (v[0], v[-1]) in (("'", "'"), ('[', ']')):
        return v[1:-1].strip()
    return v.strip()


def strip(text):
    """-> (text without the `evidence:` / `as_of:` header lines, the old as_of, [ids the old evidence named]). An old
    evidence that names where a number was measured (_SOURCE_RE) stays as the body's last line: which sentence it
    belongs to only a reader can tell. The same text when its header has neither line."""
    lines = text.splitlines(keepends=True)
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == '---'), None) \
        if lines and lines[0].strip() == '---' else None
    keep, vals, cur = lines[:1], {}, ''
    for ln in lines[1:end] if end else ():
        m = _OLD_RE.match(ln.rstrip('\r\n'))
        if m:
            cur = m.group(1).lower()
            vals[cur] = m.group(2).strip()
        elif cur and ln[:1] in (' ', '\t'):         # the value goes on over the next line
            vals[cur] += ' ' + ln.strip()
        else:
            cur = ''
            keep.append(ln)
    if not vals:
        return text, '', []
    new, ev = ''.join(keep + lines[end:]), _plain(vals.get('evidence', ''))
    if _SOURCE_RE.search(ev):
        nl = '\r\n' if lines[0].endswith('\r\n') else '\n'
        new = new.rstrip('\r\n') + nl + nl + ('来源：' if re.search(r'[一-鿿]', new) else 'Sources: ') + ev + nl
    return new, _plain(vals.get('as_of', '')), list(dict.fromkeys(_RID_RE.findall(ev)))
