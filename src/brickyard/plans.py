"""R16244 (R16179-1, decided in R16185 / R16191): every plan goes live as a whole.

A plan card is the round that makes a plan (thread_context.makes_plan: authorized, Quoting a round that was not).
Its cards -- the plan card itself and every card under it along `parent` -- start from the plan's own branch
`plan/<plan card id>` and the merge queue lands them there, not in base; master (what is live) does not move
until the whole plan is done (status(): every card of it closed, and each done one with a branch merged into the
plan branch or dropped), then the plan branch goes into base in one train (R16253). A card under no plan lands in
base as before. Plans are independent: one plan's branch never carries another's cards.

The daemon policy `plan_branches` turns it on (daemon/core_starts: the worktree a fresh instance gets; the merge
queue groups a train by its (repo, base), and lands a train whose base is a plan branch with `git update-ref`,
since the main checkout stays on base). No git here: board items only, plus ensure_branch."""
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


def settled(it):
    """A plan's card holds nothing back: cancelled, or done with no branch to land or one merged into the plan
    branch (or dropped). R16179 basis 3: merged, not done -- a card waiting on a restart counts once merged."""
    if it['state'] == 'cancelled':
        return True
    st = (it.get('merge') or {}).get('state')
    if it.get('merge') and st in ('merged', 'dropped'):
        return it['state'] == 'done' or bool(it.get('waiting'))
    return it['state'] == 'done' and not it.get('merge')


def status(items, pid):
    """-> {'ready': the plan's branch may go into base now, 'blocking': ids of its cards not settled (board order),
    'waiting_user': those of them that wait for the user (R16191: the console names them)}. The plan card itself
    must be done (it sums its children up after they all closed) or cancelled."""
    block = [i for i in members(items, pid) if not settled(items[i])]
    plan = items.get(pid)
    ready = bool(plan) and plan['state'] == 'done' and not block
    return {'ready': ready, 'blocking': block, 'waiting_user': [i for i in block if _on_user(items[i])]}


def ensure_branch(repo, pid, base, run):
    """The branch plan/<pid> in `repo`, made from `base` when it is not there yet. -> its name. Raises
    RuntimeError when git refuses (no start then: R261)."""
    name = branch(pid)
    rc, _ = run(['-C', repo, 'rev-parse', '--verify', '--quiet', f'refs/heads/{name}'])
    if rc == 0:
        return name
    rc, out = run(['-C', repo, 'branch', '--no-track', name, base])
    if rc != 0:
        raise RuntimeError(f'git branch {name} {base} failed: {out[-300:]}')
    return name
