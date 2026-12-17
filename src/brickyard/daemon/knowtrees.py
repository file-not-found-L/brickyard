"""R11131-1: every card writes knowledge on its own branch of the family's knowledge repository; the daemon merges
it into the repository's main checkout when the card takes effect.

The knowledge repository (`<plan folder>/.brickyard`, knowledge.knowledge_repo, R11095-1) has no merge train and no
tests. What it needed was the time a card's knowledge lands: a code card wrote knowledge at done about code that
waited for the train (or was cancelled), so knowledge described code master did not have (R11072, R11074, R11083).

- start: the card the daemon claims for an instance gets `card/<id>` and its worktree `<plan folder>/_runtime/kwt/
  <id>` (`ensure`); every card, a Plan or question card too: writing knowledge needs no permission to change code.
  The instance gets it as AB_KNOWLEDGE_HOME, which knowledge.home reads, so its brief, hooks and `ab plan
  knowledge` all name that folder. A later instance on the same card (a successor, a steal) gets the same one.
- takes effect (`plan` / `land`): a card with no code to land (no `merge` record) when it is done; a code card when
  its merge record is `merged`, which the one rule of R11095-4 sets (merging its commits into base would change
  nothing). What its worktree holds uncommitted is committed for it first. A cancelled card's branch is thrown
  away. A done card whose code still waits (pending, failed, dropped) keeps its branch.
- the main checkout has one writer, the daemon (this, reconcile, the push thread's merge with the cloud), so no
  new lock: `land` takes the repository's own base lock (knowledge.commit_lock) the push thread takes too. A merge
  that conflicts is undone and goes to the family as ONE knowledge-only card (no code permission) per card.
- R17953: a branch begun before the header lost `evidence:` / `as_of:` brings those lines back, or conflicts with
  their removal. land moves them into git first (_move_headers), and a conflict that is gone once the common
  ancestor is read without them too is none (_merge_without_headers).
"""
import os
import shutil
import tempfile

from .. import knowcheck
from .. import knowledge as kn
from .. import knowlog
from .. import plans
from ..prompttext import texts
from . import worktrees

TEXT = texts(__file__)

LAND, DROP, WAIT = 'land', 'drop', 'wait'


MEMBER_BRANCH = 'ab/'   # R14569: on a member's executor a card's knowledge branch is ab/<id> (remote.knowledge_delivery)


def member_base(repo):
    """R14569 -> what a member's card knowledge branch starts from and is compared with at `ab done`
    (remote.knowledge_delivery's knowledge_base): origin/<the branch the knowledge clone has checked out>."""
    return 'origin/' + kn.repo_branch(repo)


def _member_start(repo, iid, run):
    """R14569 (memberhome.KnowledgeRepo.worktree's rule): the ab/<iid> an earlier run pushed, else member_base, else
    the checked-out branch (a clone with no origin)."""
    for ref in (f'refs/remotes/origin/{MEMBER_BRANCH}{iid}', 'refs/remotes/' + member_base(repo)):
        rc, _ = run(['-C', repo, 'rev-parse', '--verify', '-q', ref + '^{commit}'])
        if rc == 0:
            return ref[len('refs/remotes/'):]
    return kn.repo_branch(repo)


def ensure(plan_dir, iid, run=worktrees.git, member=False):
    """-> card `iid`'s knowledge worktree (posix), made from the repository's branch when missing (its branch
    `card/<iid>` when it is left from an earlier instance); '' without a knowledge repository. Raises RuntimeError
    when git refuses. R14569: `member` (a member's executor) names the branch ab/<iid>, as the host takes it, and
    starts it from what an earlier run pushed, else from origin's branch (_member_start)."""
    repo = kn.knowledge_repo(plan_dir)
    if not repo or not iid:
        return ''
    have = kn.card_home(plan_dir, iid)
    if have:
        return have
    path = kn.card_path(plan_dir, iid)
    br = (MEMBER_BRANCH if member else kn.CARD_BRANCH) + iid
    run(['-C', repo, 'worktree', 'prune'])      # a folder deleted by hand: git's record of it goes first
    rc, _ = run(['-C', repo, 'rev-parse', '--verify', '-q', 'refs/heads/' + br])
    if rc == 0:
        args = ['worktree', 'add', path, br]
    elif member:
        args = ['worktree', 'add', '--no-track', '-b', br, path, _member_start(repo, iid, run)]
    else:
        args = ['worktree', 'add', '-b', br, path, kn.repo_branch(repo)]
    rc, out = run(['-C', repo] + args)
    if rc != 0:
        raise RuntimeError(f'git worktree add {path} failed: {out[-300:]}')
    return path


def branches(repo, run=worktrees.git):
    """-> [card id] of every `card/<id>` branch of the knowledge repository (None when git fails)."""
    rc, out = run(['-C', repo, 'for-each-ref', '--format=%(refname:short)', 'refs/heads/' + kn.CARD_BRANCH])
    if rc != 0:
        return None
    return [l.strip()[len(kn.CARD_BRANCH):] for l in out.splitlines() if l.strip().startswith(kn.CARD_BRANCH)]


def verdict(it):
    """-> LAND / DROP / WAIT for a card (its folded board item; None = not on this board: WAIT)."""
    if not it:
        return WAIT
    if it.get('state') == 'cancelled':
        return DROP
    if it.get('state') != 'done':
        return WAIT
    m = it.get('merge') or {}
    if plans.in_plan_branch(it):
        return WAIT                 # R16253: it takes effect when its plan goes live
    return LAND if not m or m.get('state') == 'merged' else WAIT


def plan(plan_dir, items, run=worktrees.git):
    """-> [(card id, LAND|DROP)] of the card branches whose card took effect or was cancelled."""
    repo = kn.knowledge_repo(plan_dir)
    if not repo:
        return []
    out = []
    for iid in branches(repo, run) or []:
        v = verdict(items.get(iid))
        if v != WAIT:
            out.append((iid, v))
    return out


def commit_left(path, iid, run=worktrees.git):
    """What the card's worktree holds uncommitted at done is committed for it (R11131-1). -> (ok, output)."""
    rc, out = run(['-C', path, 'status', '--porcelain'])
    if rc != 0:
        return False, out
    if not out.strip():
        return True, ''
    rc, out = run(['-C', path, 'add', '-A'])
    if rc == 0:     # R11968-3: unchecked here, the merge into the main checkout (land) checks it and refuses
        rc, out = run(['-C', path, 'commit', '-q', '--no-verify', '-m',
                       f'{iid}: knowledge left uncommitted at done, committed by the daemon (R11131-1)'])
    return rc == 0, out


def _conflicts(repo, run):
    rc, out = run(['-C', repo, 'diff', '--name-only', '--diff-filter=U'])
    return [l.strip() for l in out.splitlines() if l.strip()] if rc == 0 else []


def remove(repo, path, iid, run=worktrees.git):
    """Its worktree (with what it holds) and its branch go. -> (ok, message)."""
    return worktrees.discard({'path': path, 'repo': repo, 'branch': kn.CARD_BRANCH + iid}, run)


def _move_headers(plan_dir, repo, iid, run):
    """R17953: the old header lines of the entries card `iid`'s branch changed go out of its files into the message
    of one more commit on it. A check counts only when this card made it (its as_of is not the ancestor's: else an
    old one would pass for new). -> (ok, output)."""
    br = kn.CARD_BRANCH + iid
    rc, base = run(['-C', repo, 'merge-base', 'HEAD', br])
    if rc != 0:
        return True, ''
    base = base.strip()
    rc, out = knowlog.git(repo, ['diff', '--name-only', '--no-renames', '--diff-filter=AM', base, br, '--',
                                 kn.KNOWLEDGE_DIR])
    rows, files, path = [], [], ''
    for rel in out.splitlines() if rc == 0 else ():
        rc, text = knowlog.git(repo, ['show', f'{br}:{rel}'])
        if rc != 0 or not rel.endswith('.md') or knowlog.strip(text)[0] == text:
            continue
        path = path or ensure(plan_dir, iid, run)
        p = os.path.join(path, *rel.split('/'))
        with open(p, encoding='utf-8', newline='') as fh:
            new, as_of, ids = knowlog.strip(fh.read())
        with open(p, 'w', encoding='utf-8', newline='') as fh:
            fh.write(new)
        rc, old = knowlog.git(repo, ['show', f'{base}:{rel}'])
        rows.append((os.path.basename(rel), as_of if rc != 0 or knowlog.strip(old)[1] != as_of else '', ids))
        files.append(rel)
    subject = f'{iid}: old header lines moved into git (R17953)'     # not-prompt: a commit message
    return knowlog.record(path, subject, rows, files) if rows else (True, '')


def _merge_without_headers(repo, files, run):
    """R17953: in the conflicting merge under way in `repo`, merge each conflicting entry again with the ancestor read
    without its old header lines (main lost them; next to a changed line git calls that a conflict), with git
    merge-file; an entry one side deleted and the other changed only by losing those lines is deleted. All clean: the
    merge is committed -> True; any other conflict -> False, the caller undoes it."""
    tmp = tempfile.mkdtemp(prefix='knowmerge-')
    try:
        for rel in files:
            base, ours, theirs = (text if rc == 0 else None for rc, text in
                                  (knowlog.git(repo, ['show', f':{k}:{rel}']) for k in (1, 2, 3)))
            bare = knowlog.strip(base or '')[0]
            if bare == (base or ''):
                return False                # no old header: a conflict of the texts
            if ours is None or theirs is None:
                if knowlog.strip(ours or theirs or '')[0] != bare or run(['-C', repo, 'rm', '-q', '-f', '--', rel])[0]:
                    return False
                continue
            paths = [os.path.join(tmp, x) for x in ('ours', 'base', 'theirs')]
            # main's own old header, not moved into git yet, stays (then this merge conflicts as before)
            for p, text in zip(paths, (ours, bare, knowlog.strip(theirs)[0])):
                with open(p, 'w', encoding='utf-8', newline='') as fh:
                    fh.write(text)
            rc, text = knowlog.git(repo, ['merge-file', '-p'] + paths)
            if rc != 0:
                return False
            with open(os.path.join(repo, *rel.split('/')), 'w', encoding='utf-8', newline='') as fh:
                fh.write(text)
            if run(['-C', repo, 'add', '--', rel])[0] != 0:
                return False
        return run(['-C', repo, 'commit', '-q', '--no-edit'])[0] == 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def land(plan_dir, iid, run=worktrees.git):
    """Merge card `iid`'s branch into the knowledge repository's checked-out branch, then remove its worktree and
    branch. -> {'status': 'landed'|'conflict'|'rejected'|'failed', 'files': [...], 'output': str}. R11968-3:
    always a merge commit (`--no-ff`), so the repository's pre-merge-commit hook (knowcheck) checks what the card
    brings even when the main checkout did not move; 'rejected' = that check refused it (files: its lines)."""
    repo = kn.knowledge_repo(plan_dir)
    path = kn.card_path(plan_dir, iid)
    br = kn.CARD_BRANCH + iid
    if os.path.isdir(path):
        ok, out = commit_left(path, iid, run)
        if not ok:
            return {'status': 'failed', 'files': [], 'output': f'commit in {path}: {out[-300:]}'}
    ok, out = _move_headers(plan_dir, repo, iid, run)
    if not ok:
        return {'status': 'failed', 'files': [], 'output': f'old header lines of {br}: {out[-300:]}'}
    with kn.commit_lock(repo):
        rc, out = run(['-C', repo, 'merge', '--no-ff', '--no-edit', '-m', f'{iid}: knowledge of the card (R11131-1)',
                       br])
        if rc != 0:
            files = _conflicts(repo, run)
            if files and _merge_without_headers(repo, files, run):
                rc = 0
        if rc != 0:
            run(['-C', repo, 'merge', '--abort'])
            refused = [l[len(knowcheck.MARK) + 2:] for l in out.splitlines() if l.startswith(knowcheck.MARK + ': ')]
            if not files and refused:
                return {'status': 'rejected', 'files': refused[1:] or refused, 'output': out[-1500:]}
            return {'status': 'conflict' if files else 'failed', 'files': files, 'output': out[-500:]}
    ok, msg = remove(repo, path, iid, run)
    return {'status': 'landed', 'files': [], 'output': '' if ok else msg}


def drop(plan_dir, iid, run=worktrees.git):
    """A cancelled card: its knowledge branch is thrown away. -> {'status': 'dropped'|'failed', 'output'}."""
    repo = kn.knowledge_repo(plan_dir)
    ok, msg = remove(repo, kn.card_path(plan_dir, iid), iid, run)
    return {'status': 'dropped' if ok else 'failed', 'files': [], 'output': msg}


def member_drop(plan_dir, iid, run=worktrees.git, patch_dir=None):
    """R14569: on a member's executor, card `iid` is done (its `ab done` pushed the knowledge to the host) or
    cancelled: its knowledge worktree and local ab/<iid> go. -> (removed, message)."""
    repo = kn.knowledge_repo(plan_dir)
    if not repo:
        return True, 'no knowledge repository'
    return worktrees.discard({'path': kn.card_path(plan_dir, iid), 'repo': repo, 'branch': MEMBER_BRANCH + iid},
                             run, patch_dir=patch_dir)


def member_ref(ns, iid):
    """-> where a member's pushed knowledge branch of card `iid` is in the knowledge repository (gitserve: their
    namespace `ns`, their ab/<id>)."""
    return f'refs/namespaces/{ns}/refs/heads/ab/{iid}'


def take_member(plan_dir, iid, ns, sha, run=worktrees.git):
    """R12075 (R11547-1): a member hands card `iid` in with knowledge they pushed to the host's knowledge repository
    (gitserve: lands in their namespace `ns` as ab/<iid>, never on its branch). It becomes the card's `card/<iid>`
    branch, so it lands the way any card's does (plan / land: when the card takes effect, conflicts and the
    repository's check go to a knowledge card). A `card/<iid>` already there (an earlier run of the card on the
    host): the member's commit is merged into it in its worktree. -> 'taken' | 'conflict' (merge undone, the
    member's commit stays in their namespace only). ValueError: no knowledge repository, or the pushed branch is
    not at `sha`."""
    repo = kn.knowledge_repo(plan_dir)
    if not repo:
        raise ValueError(TEXT('take.no-repo'))
    rc, got = run(['-C', repo, 'rev-parse', '--verify', '-q', member_ref(ns, iid) + '^{commit}'])
    if rc != 0 or got.strip().lower() != sha.lower():
        raise ValueError(TEXT('take.not-at', iid=iid, got=got.strip()[:10] or TEXT('take.nothing'), sha=sha[:10]))
    br = kn.CARD_BRANCH + iid
    rc, _ = run(['-C', repo, 'rev-parse', '--verify', '-q', 'refs/heads/' + br])
    if rc != 0:
        rc, out = run(['-C', repo, 'branch', br, sha])
        if rc != 0:
            raise ValueError(TEXT('take.branch-failed', br=br, out=out[-300:]))
        return 'taken'
    rc, _ = run(['-C', repo, 'merge-base', '--is-ancestor', sha, 'refs/heads/' + br])
    if rc == 0:
        return 'taken'
    path = ensure(plan_dir, iid, run)
    ok, out = commit_left(path, iid, run)
    if not ok:
        raise ValueError(TEXT('take.commit-failed', path=path, out=out[-300:]))
    rc, _ = run(['-C', path, 'merge', '--no-ff', '--no-edit', '-m', f'{iid}: knowledge the member pushed (R12075)',
                 sha])
    if rc != 0:
        run(['-C', path, 'merge', '--abort'])
        return 'conflict'
    return 'taken'


def conflict_body(repo, iid, files):
    """The knowledge-only card a conflicting merge goes to (posted once per card)."""
    return TEXT('conflict', iid=iid, br=f'{kn.CARD_BRANCH}{iid}', repo=repo, files=", ".join(files) or "?")


def member_conflict_body(iid, ns):
    """R12075: the knowledge-only card when a member's pushed knowledge of `iid` conflicts with the card/<iid> the
    host already had (take_member; posted by memberwork.done)."""
    return TEXT('member-conflict', iid=iid, ref=member_ref(ns, iid), br=f'{kn.CARD_BRANCH}{iid}')


def rejected_body(repo, iid, problems):
    """R11968-3: the knowledge-only card a merge the repository's check refused goes to (posted once per card)."""
    lines = '\n'.join(f'- {p}' for p in problems[:20]) or '- ?'
    return TEXT('rejected', iid=iid, br=f'{kn.CARD_BRANCH}{iid}', repo=repo, lines=lines)
