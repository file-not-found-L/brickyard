"""R15489 (plan item R15470-2): every wait added on the board is checked for a cycle, and one that closes a cycle is
refused with the cycle named.

A card cannot finish before what holds it: its --after cards, its children (`ab done` and the board's settle both
refuse a card with live children, R601), and the after:/child:/children conditions of its `ab wait`. A done or
cancelled card holds nothing any more. A wait that makes a card hold itself through that chain never settles: the
cards sat there silently (R15007/R15008 under R14498, R15225). Up to R15489 only the overlap placement of a new card
avoided one (board_overlap's own narrow walk); `ab post --after` by hand and `ab wait` took one without a word.
Now the one walk here serves every path: Board.post (the card's --after, the placement's fold / --after targets),
Board.wait (its after:/child:/children conditions).

R16676, R16674: a plan goes live as a whole (plans.py), so a card that waits on a card of a plan it is not part of
waits until that plan has landed (board_waits.dep_met), and that takes every card of the plan (plans.status); else
two plans could wait on each other unseen. So such a hold goes on to `plan/<plan card>` (landing), which holds on the
plan's unfinished cards; inside the plan its branch is enough and no such step is added. A live card counts as one
with a change to land (nobody knows yet); a done one only if it has one."""
from . import plans
from .board_base import HUMAN

DONE = ('done', 'cancelled')
NEW = '(new card)'        # the card being posted, before the board gives it an id
CAP = 20000               # cards walked at most (a board has a few thousand live and closed cards)


def landing(items, cid, pid, deps):
    """-> `deps` of card `cid` of plan `pid` (None: no plan), plus `plan/<id>` for each other plan one of them goes
    live with. A question to the user brings no change: its answer is enough."""
    out = list(deps)
    for d in deps:
        o = items.get(d)
        if not o or o.get('state') == 'cancelled' or o.get('to') in HUMAN:
            continue
        p = plans.holds_outside(items, o, {'id': cid}) if o.get('state') == 'done' else plans.plan_of(items, d)
        if p and p != pid and plans.branch(p) not in out:
            out.append(plans.branch(p))
    return out


def plan_of_new(items, ev):
    """-> the plan the card being posted (post event `ev`, not in `items` yet) will belong to: its parent's, or
    itself (NEW) when it is a plan card; None for no plan."""
    return plans.plan_of({**items, NEW: {**ev, 'id': NEW}}, NEW)


def holds(items, cid):
    """-> the ids card `cid` itself names that it cannot finish before (see the module doc; cycle adds the landing of
    their plans); [] for a closed or unknown card."""
    it = items.get(cid)
    if not it or it.get('state') in DONE:
        return []
    out = list(it.get('after') or []) + list(it.get('children') or [])
    w = it.get('waiting') or {}
    out += [on.split(':', 1)[1] for on in w.get('on') or [] if on.startswith(('after:', 'child:'))]
    return out


def wait_deps(it, on):
    """The cards an `ab wait --on <on>` of card `it` makes it hold on."""
    out = []
    for x in on or []:
        if x == 'children':
            out += list(it.get('children') or [])
        elif x.startswith(('after:', 'child:')):
            out.append(x.split(':', 1)[1])
    return out


def cycle(items, card, deps, extra=None, new_plan=None):
    """-> [card, d, ..., card] when `card` holding on `deps` closes a cycle (each one waits on the next), else
    None. `extra`: {id: [ids]} holds not in `items` yet (the new card's parent holds the new card). `new_plan`: the
    plan of the card being posted (plan_of_new): that plan lands only once the new card is done too."""
    extra = extra or {}
    back, todo = {}, []

    def steps(s, ids):
        return landing(items, s, new_plan if s == NEW else plans.plan_of(items, s), ids) if ids else []

    for d in steps(card, deps):
        if d not in back:
            back[d] = card
            todo.append(d)
    while todo and len(back) < CAP:
        s = todo.pop(0)
        if s == card:
            path = [card]
            p = back[card]
            while p != card:
                path.append(p)
                p = back[p]
            return [card] + path[1:][::-1] + [card]
        pid = plans.plan_id(s)
        if pid:
            nxt = plans.status(items, pid)['blocking'] + ([NEW] if pid == new_plan else [])
        else:
            nxt = steps(s, holds(items, s) + list(extra.get(s) or []))
        for n in nxt:
            if n not in back:
                back[n] = s
                todo.append(n)
    return None


def text(path):
    return ' -> '.join(path)


def refuse_post(items, ev, error):
    """Board.post: raise `error` when the new card `ev` (its after, the card it is folded into) closes a cycle
    through its parent, which holds it, or through its plan, which lands only with it."""
    deps = list(ev.get('after') or []) + ([ev['folded_into']] if ev.get('folded_into') else [])
    if not deps:
        return
    path = cycle(items, NEW, deps, {ev['parent']: [NEW]} if ev.get('parent') else None, plan_of_new(items, ev))
    if path:
        raise error(f'refused (R15489): this card would wait on itself: {text(path)} (each waits on the next: '
                    f'--after, a child of it, its `ab wait`, or the plan it goes live with), so none of them could ever '
                    f'finish. Leave out the '
                    f'--after that closes it, or post the card under another parent (a step for after your own '
                    f'card has landed: `ab done --after-merge "<the step>"`)')


def refuse_wait(items, it, on, error):
    """Board.wait: raise `error` when card `it` waiting on `on` closes a cycle."""
    path = cycle(items, it['id'], wait_deps(it, on))
    if path:
        raise error(f'refused (R15489): {it["id"]} would wait on itself: {text(path)} (each waits on the next: '
                    f'--after, a child of it, its `ab wait`, or the plan it goes live with), so none of them could ever '
                    f'finish. Wait only on '
                    f'what does not wait on {it["id"]}, or cancel the card in the cycle that is not needed')
