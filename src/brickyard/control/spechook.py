"""commit-msg hook for a plan family's knowledge repo (R1129 = 1B + hook, R1197).

Instances change the spec in task_plan.md themselves once the user decided on the board, and commit straight
to the knowledge repo's master; git log is the decision history, a revert is `git revert`. This hook is the
guard ("what can be intercepted must not rely on memory"):

- a commit whose staged task_plan.md changes `## Goal`, `## Direction` or `## Workloads` must
  cite, in its message, an item the user answered (to=user and done) or wrote (from=user);
- any other change (findings.md, other sections) needs nothing. (`## Goal Ledger` was dropped, R445, and
  `## Principles`, R2472: a leftover one is an ordinary section, so removing it needs no citation.)

Installed (R17650) as `.git/hooks/commit-msg` of every family's plan folder: by a starting daemon for its own family
and the ones beside it (install_all), by `ab plan init|adopt` for a new one; nobody installs it by hand. The program's
own edits of the Workloads table (Pause, Start, a rename) pass without a citation (daemon/power.py _commit_plan).
Git runs hooks from the top of the work tree, so the repo is the cwd; the board is `_board` there, or beside the
repository's `.git` when the commit is made in a linked worktree.
"""
import argparse
import os
import re
import subprocess
import sys

from .. import famcount, knowcheck
from ..board_base import BoardError
from ..boardclient import open_board
from ..prompttext import texts
from ..winproc import quiet_kw

TEXT = texts(__file__)
PLAN = 'task_plan.md'
USER_KEYS = ('goal', 'direction', 'workloads')
_H2 = re.compile(r'^##\s+(.+?)\s*#*\s*$')
_REF = re.compile(r'\bR(\d+)\b')


def section_key(title):
    """`Goal (…)` -> 'goal'; `Goal Ledger` -> 'goal ledger' (not the Goal); others -> lower-cased words."""
    words = re.sub(r'\([^)]*\)', ' ', title).lower()
    words = re.sub(r'[^a-z0-9 ]', ' ', words).split()
    if words[:2] == ['goal', 'ledger']:
        return 'goal ledger'
    if words and words[0] in USER_KEYS:
        return words[0]
    return ' '.join(words)


def sections(text):
    """-> {key: body text} of the level-2 sections (fenced code is not a heading). Text before the first
    `##` is keyed ''."""
    out, key, buf, fence = {}, '', [], False
    for ln in (text or '').splitlines():
        if ln.strip().startswith('```'):
            fence = not fence
        m = None if fence else _H2.match(ln)
        if m:
            out[key] = out.get(key, '') + '\n'.join(buf)
            key, buf = section_key(m.group(1)), []
        else:
            buf.append(ln.rstrip())
    out[key] = out.get(key, '') + '\n'.join(buf)
    return {k: v.strip() for k, v in out.items()}


def changed_sections(old, new):
    a, b = sections(old), sections(new)
    return {k for k in set(a) | set(b) if a.get(k) != b.get(k)}


def refs(message):
    """Item ids cited in a commit message (git's `#` comment lines ignored)."""
    body = '\n'.join(ln for ln in message.splitlines() if not ln.startswith('#'))
    return ['R' + n for n in dict.fromkeys(_REF.findall(body))]


def user_decided(item):
    return item.get('from') == 'user' or (item.get('to') == 'user' and item.get('state') == 'done')


def check(old, new, message, items):
    """-> None if the commit may go in, else the reason it may not."""
    changed = changed_sections(old, new)
    need_user = sorted(changed & set(USER_KEYS))
    if not need_user:
        return None
    cited = refs(message)
    known = [r for r in cited if r in items]
    if any(user_decided(items[r]) for r in known):
        return None
    what = ', '.join(f'## {k.capitalize()}' for k in need_user)
    return TEXT('check', plan=PLAN, what=what, cited=", ".join(cited) or TEXT('check.none-cited'), known=known)


def _git(repo, *args):
    r = subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True, encoding='utf-8',
                       stdin=subprocess.DEVNULL, **quiet_kw())
    return r.returncode, r.stdout


def staged_plan(repo):
    """-> (old, new) task_plan.md text, or None when the commit does not touch it."""
    code, out = _git(repo, 'diff', '--cached', '--name-only', '--', PLAN)
    if code != 0 or not out.strip():
        return None
    code, old = _git(repo, 'show', f'HEAD:{PLAN}')
    if code != 0:
        old = ''
    code, new = _git(repo, 'show', f':{PLAN}')
    if code != 0:
        new = ''          # deleted
    return old, new


def board_dir(repo):
    """-> `<repo>/_board`; in a linked worktree, which has none, the one of the plan folder it belongs to."""
    here = os.path.join(repo, '_board')
    if not os.path.isdir(here):
        code, out = _git(repo, 'rev-parse', '--path-format=absolute', '--git-common-dir')
        main_one = os.path.join(os.path.dirname(os.path.normpath(out.strip())), '_board') if code == 0 else ''
        if main_one and os.path.isdir(main_one):
            return main_one
    return here


def install(plan_dir, python=None, src=None):
    """R17650: write this check as the commit-msg hook of the plan folder's own repository. -> True when something
    was written; a folder without a repository of its own, or without task_plan.md, is left alone. Idempotent."""
    if not os.path.isfile(os.path.join(plan_dir, PLAN)):
        return False
    py, src = knowcheck.where(python, src)
    return knowcheck.write_hooks(plan_dir, ('commit-msg',), TEXT('hook-script', py=py, src=src))


def install_all(family_dir):
    """install() for this family and every one beside it: one whose daemon is off gets it too. -> [plan dirs
    written]. A folder that cannot be written is skipped."""
    out = []
    for name, d in famcount.family_dirs(family_dir):
        if name[:1] in ('_', '.'):
            continue        # archive, trash
        try:
            if install(d):
                out.append(d)
        except OSError:
            pass
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog='python -m brickyard.control.spechook', description=__doc__.split('\n')[0])
    ap.add_argument('msgfile')
    ap.add_argument('--repo', default='.')
    ap.add_argument('--board', default=None, help='default: <repo>/_board')
    a = ap.parse_args(argv)
    repo = os.path.abspath(a.repo)
    pair = staged_plan(repo)
    if pair is None:
        return 0
    with open(a.msgfile, encoding='utf-8', errors='replace') as fh:
        message = fh.read()
    board = open_board(a.board or board_dir(repo))     # R14986: through the board service
    try:
        there = board.exists()
        items = board.fold() if there else {}
    except BoardError as e:     # ServiceError: no service (exit 5); never a read of the board files instead
        print(TEXT('main.no-board-answer', e=e), file=sys.stderr)
        return getattr(e, 'code', 1)
    why = check(pair[0], pair[1], message, items)
    if why is None:
        return 0
    if not there:
        why += TEXT('main.no-board', root=board.root)
    print(TEXT('main.refused', why=why), file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
