"""R16244 (R16179-1, decided in R16185 / R16191): every plan goes live as a whole.

A plan card is the round that makes a plan (thread_context.makes_plan: authorized, Quoting a round that was not).
Its cards -- the plan card itself and every card under it along `parent` -- start from the plan's own branch
`plan/<plan card id>` and the merge queue lands them there, not in base; master (what is live) does not move
until the whole plan is done (status(): every card of it closed, and each done one with a branch merged into the
plan branch or dropped), then the plan branch goes into base in one train (R16253: daemon/core_plans). A card under
no plan lands in base as before. Plans are independent: one plan's branch never carries another's cards.

The daemon policy `plan_branches` turns it on (daemon/core_starts: the worktree a fresh instance gets; the merge
queue groups a train by its (repo, base), and lands a train whose base is a plan branch with `git update-ref`,
since the main checkout stays on base). No git here: board items only, plus ensure_branch."""
import os

from .thread_context import makes_plan, rounds

PREFIX = 'plan/'
WORK_KINDS = ('request', 'incident')    # the kinds someone works on; FYI kinds never close by work


def branch(pid):
    return PREFIX + pid


def plan_id(base):
    """-> the plan card id of a branch name `plan/<id>`, else None."""
    return base[len(PREFIX):] if isinstance(base, str) and base.startswith(PREFIX) and len(base) > len(PREFIX) \
        else None


def is_plan(it, items):
    """R8385: `it` is a plan card (the authorized round that makes a plan)."""
    return bool(it) and makes_plan(it, rounds(it, items, limit=1))


def plan_of(items, iid):
    """-> the id of the plan card `iid` belongs to, else None: the topmost plan card among itself and its
    ancestors along `parent` (topmost: a plan's every card lands in one branch, however deep it was split)."""
    found, seen, cur = None, set(), iid
    while cur and cur not in seen:
        seen.add(cur)
        it = items.get(cur)
        if not it:
            break
        if is_plan(it, items):
            found = cur
        cur = it.get('parent')
    return found


def card_plan(items, iid, landings):
    """-> the plan card id whose branch card `iid` starts from and lands in, else None (base): plan_of, but a card
    that repairs a plan's landing, or one under it, works on base. `landings`: the registry's `plans`
    (daemon/core_plans), whose entries name their repair card (`fix`)."""
    fixes = {e.get('fix') for e in (landings or {}).values()} - {None}
    cur, seen = iid, set()
    while cur and cur not in seen:
        if cur in fixes:
            return None
        seen.add(cur)
        cur = (items.get(cur) or {}).get('parent')
    return plan_of(items, iid)


def members(items, pid):
    """-> ids of plan `pid`'s cards: the plan card and every card under it (worked kinds only), in board order."""
    kids = {}
    for it in items.values():
        if it.get('parent'):
            kids.setdefault(it['parent'], []).append(it)
    out, todo, seen = [], [pid], set()
    while todo:
        cur = todo.pop()
        if cur in seen:
            continue
        seen.add(cur)
        it = items.get(cur)
        if it and (cur == pid or it.get('kind', 'request') in WORK_KINDS):
            out.append(it)
        todo.extend(k['id'] for k in kids.get(cur, ()))
    return [i['id'] for i in sorted(out, key=lambda i: i.get('seq') or 0)]


def _on_user(it):
    if it.get('to') == 'user' and it['state'] in ('open', 'claimed'):
        return True
    ons = (it.get('waiting') or {}).get('on') or () if it['state'] == 'claimed' else ()
    return any(o == 'user' or str(o).startswith('user:') for o in ons)


def in_plan_branch(it):
    """R16253: -> the plan card id when `it` is merged into its plan's branch but that branch has not gone into base
    yet (what it changed is not live), else None. The landing rewrites the record's base (Board.land_plan)."""
    m = (it or {}).get('merge') or {}
    return plan_id(m.get('base')) if m.get('state') == 'merged' else None


def holds_outside(items, o, it):
    """R16674 (R16623-3): -> the plan card id whose landing card `it` still waits for when it waits on the done card
    `o`, else None: `o`, or a card under it, has its change in (or on the way to) the branch of a plan `it` is not
    part of. A plan card mostly changed nothing itself, so its own merge record does not say whether it is live; its
    parts' do. Inside the plan the branch is enough. No change at all, or only dropped ones: None."""
    mine, todo, seen = None, [o['id']], set()
    while todo:
        cur = todo.pop()
        if cur in seen:
            continue
        seen.add(cur)
        c = items.get(cur) or {}
        m = c.get('merge') or {}
        pid = plan_id(m.get('base')) if m.get('state') in ('pending', 'failed', 'merged') else None
        if pid:
            mine = mine or plan_of(items, it['id']) or '-'
            if pid != mine:
                return pid
        todo.extend(c.get('children') or ())
    return None


def parked(items, it, _seen=()):
    """R16253: `it` waits for nothing but the plan going live: its branch (if any) is merged or dropped, and every
    pending part of its wait is a restart, or a card that is itself parked (a parent of such a card, the plan card
    too). Without this a plan whose card waits on a restart would wait for itself: the restart can only load what
    the plan brings into base."""
    w = it.get('waiting')
    if it['state'] != 'claimed' or not w or it['id'] in _seen:
        return False
    if it.get('merge') and it['merge'].get('state') not in ('merged', 'dropped'):
        return False
    pend = [p.split(' ', 1)[0] for p in w.get('pending') or ()]
    for p in pend:
        kind, _, ref = p.partition(':')
        if kind == 'restart':
            continue
        o = items.get(ref) if kind in ('child', 'after') else None
        if not o or not parked(items, o, (*_seen, it['id'])):
            return False
    return bool(pend)


def settled(items, it):
    """A plan's card holds nothing back: cancelled, or done with no branch to land or one merged into the plan
    branch (or dropped). R16179 basis 3: merged, not done -- a card waiting on a restart counts once merged."""
    if it['state'] == 'done':
        return (it.get('merge') or {}).get('state') in (None, 'merged', 'dropped')
    return it['state'] == 'cancelled' or parked(items, it)


def status(items, pid):
    """-> {'ready': the plan's branch may go into base now, 'blocking': ids of its cards not settled (board order),
    'waiting_user': those of them that wait for the user (R16191: the console names them)}. The plan card itself
    must be done (it sums its children up after they all closed) or parked; a cancelled plan is never ready by
    itself (daemon/core_plans asks the user)."""
    block = [i for i in members(items, pid) if not settled(items, items[i])]
    plan = items.get(pid)
    ready = bool(plan) and plan['state'] != 'cancelled' and not block
    return {'ready': ready, 'blocking': block, 'waiting_user': [i for i in block if _on_user(items[i])]}


def has_branch(repo, pid):
    """R16254: whether repo `repo` still has the branch plan/<pid>, read from its ref files (no git: the console
    asks this on every state build). False once the plan landed (R16253 deletes the branch then); None when `repo`
    is not a git checkout this machine can read (cannot tell)."""
    if not repo:
        return None
    gd = os.path.join(repo, '.git')
    try:
        if os.path.isfile(gd):           # a worktree / submodule: `gitdir: <dir>`, refs live in its commondir
            with open(gd, encoding='utf-8') as f:
                gd = os.path.join(repo, f.read().strip().partition('gitdir:')[2].strip())
            cd = os.path.join(gd, 'commondir')
            if os.path.isfile(cd):
                with open(cd, encoding='utf-8') as f:
                    gd = os.path.join(gd, f.read().strip())
        if not os.path.isdir(gd):
            return None
        ref = 'refs/heads/' + branch(pid)
        if os.path.isfile(os.path.join(gd, *ref.split('/'))):
            return True
        packed = os.path.join(gd, 'packed-refs')
        if os.path.isfile(packed):
            with open(packed, encoding='utf-8', errors='replace') as f:
                return any(line.split()[1:2] == [ref] for line in f if not line.startswith(('#', '^')))
        return False
    except OSError:
        return None


def _branch_left(repo, pid, memo):
    """has_branch, with "cannot tell" read as still there (not live yet is the safe thing to say)."""
    key = (repo, pid)
    if memo is not None and key in memo:
        return memo[key]
    v = has_branch(repo, pid) is not False
    if memo is not None:
        memo[key] = v
    return v


def merged_into(it, memo=None):
    """R16254: the plan card id when `it` is merged into its plan's branch and that branch has not gone into base yet
    (its merge record's base is plan/<P>, state merged, the branch still there), else None. The console then says
    "merged into plan P (not live)" instead of a merge that is live. `memo`: {(repo, P): branch still there}."""
    m = it.get('merge') or {}
    pid = plan_id(m.get('base'))
    if not pid or m.get('state') != 'merged':
        return None
    return pid if _branch_left(m.get('repo'), pid, memo) else None


def pending_line(items, pid, on=False, memo=None):
    """R16254 (R16191): what the console shows on plan card `pid` while its changes are not live yet ->
    {'ready', 'blocking': its unsettled cards (status) not waiting for the user, without the plan card itself unless
    it is the only one, 'waiting_user', 'branch'}. None when: it is not a plan; none of its cards went to the plan
    branch and plan branches are off (`on`: policy plan_branches) or it has no card but itself; or it landed already
    (every repo its cards merged into has lost plan/<pid>: R16253 deletes the branch once it is in base)."""
    it = items.get(pid)
    if not is_plan(it, items):
        return None
    ids = members(items, pid)
    name = branch(pid)
    repos = {(items[i].get('merge') or {}).get('repo') for i in ids
             if (items[i].get('merge') or {}).get('base') == name}
    if not repos and (not on or len(ids) < 2):
        return None
    if repos and not any(_branch_left(r, pid, memo) for r in repos):
        return None
    st = status(items, pid)
    block = [i for i in st['blocking'] if i != pid] or st['blocking']
    return {'ready': st['ready'], 'blocking': [i for i in block if i not in st['waiting_user']],
            'waiting_user': [i for i in block if i in st['waiting_user']], 'branch': name}


def ensure_branch(repo, pid, base, run):
    """The branch plan/<pid> in `repo`, made from `base` when it is not there yet. -> its name. Raises
    RuntimeError when git refuses (no start then: R261)."""
    name = branch(pid)
    rc, _ = run(['-C', repo, 'rev-parse', '--verify', '--quiet', f'refs/heads/{name}'])
    if rc == 0:
        return name
    rc, out = run(['-C', repo, 'branch', '--no-track', name, base])
    # R16255: the daemon and the board service (a member's claim) may both make it: the other one's is as good
    if rc != 0 and run(['-C', repo, 'rev-parse', '--verify', '--quiet', f'refs/heads/{name}'])[0] != 0:
        raise RuntimeError(f'git branch {name} {base} failed: {out[-300:]}')
    return name
