"""R15489 (plan item R15470-2): every wait added on the board is checked for a cycle, and one that closes a cycle is
refused with the cycle named.

A card cannot finish before what holds it: its --after cards, its children (`ab done` and the board's settle both
refuse a card with live children, R601), and the after:/child:/children conditions of its `ab wait`. A done or
cancelled card holds nothing any more. A wait that makes a card hold itself through that chain never settles: the
cards sat there silently (R15007/R15008 under R14498, R15225). Up to R15489 only the overlap placement of a new card
avoided one (board_overlap's own narrow walk); `ab post --after` by hand and `ab wait` took one without a word.
Now the one walk here serves every path: Board.post (the card's --after, the placement's fold / --after targets),
Board.wait (its after:/child:/children conditions).

R16676: a plan goes live as a whole (plans.py), so a card that waits on a card of another plan waits until that
plan has landed, i.e. until its plan card and every card under it are done: such a wait holds on the plan card too
(landing), else two plans could wait on each other unseen."""
from .board_base import HUMAN
from .plans import plan_of

DONE = ('done', 'cancelled')
NEW = '(new card)'        # the card being posted, before the board gives it an id
CAP = 20000               # cards walked at most (a board has a few thousand live and closed cards)


def landing(items, pid, deps):
    """-> `deps` of a card of plan `pid` (None: no plan), plus the plan card of each that is in another plan. A
    question to the user brings no change: its answer is enough."""
    out = list(deps)
    for d in deps:
        o = items.get(d)
        p = plan_of(items, d) if o and o.get('to') not in HUMAN else None
        if p and p != pid and p not in out:
            out.append(p)
    return out


def plan_of_new(items, ev):
    """-> the plan the card being posted (post event `ev`, not in `items` yet) will belong to: its parent's, or
    itself (NEW) when it is a plan card; None for no plan."""
    return plan_of({**items, NEW: {**ev, 'id': NEW}}, NEW)


def holds(items, cid):
    """-> the ids card `cid` cannot finish before (see the module doc); [] for a closed or unknown card."""
    it = items.get(cid)
    if not it or it.get('state') in DONE:
        return []
    w = it.get('waiting') or {}
    out = list(it.get('after') or [])
    out += [on.split(':', 1)[1] for on in w.get('on') or [] if on.startswith(('after:', 'child:'))]
    if out:
        out = landing(items, plan_of(items, cid), out)
    return out + list(it.get('children') or [])       # a child is in its parent's plan


def wait_deps(it, on):
    """The cards an `ab wait --on <on>` of card `it` makes it hold on."""
    out = []
    for x in on or []:
        if x == 'children':
            out += list(it.get('children') or [])
        elif x.startswith(('after:', 'child:')):
            out.append(x.split(':', 1)[1])
    return out


def cycle(items, card, deps, extra=None):
    """-> [card, d, ..., card] when `card` holding on `deps` closes a cycle (each one waits on the next), else
    None. `extra`: {id: [ids]} holds not in `items` yet (the new card's parent holds the new card)."""
    extra = extra or {}
    back, todo = {}, []
    for d in deps:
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
        for n in holds(items, s) + list(extra.get(s) or []):
            if n not in back:
                back[n] = s
                todo.append(n)
    return None


def text(path):
    return ' -> '.join(path)


def refuse_post(items, ev, error):
    """Board.post: raise `error` when the new card `ev` (its after, the card it is folded into) closes a cycle
    through its parent, which holds it."""
    deps = list(ev.get('after') or []) + ([ev['folded_into']] if ev.get('folded_into') else [])
    if deps:
        deps = landing(items, plan_of_new(items, ev), deps)
    path = cycle(items, NEW, deps, {ev['parent']: [NEW]} if ev.get('parent') else None)
    if path:
        raise error(f'refused (R15489): this card would wait on itself: {text(path)} (each waits on the next: '
                    f'--after, a child of it, or its `ab wait`), so none of them could ever finish. Leave out the '
                    f'--after that closes it, or post the card under another parent (a step for after your own '
                    f'card has landed: `ab done --after-merge "<the step>"`)')


def refuse_wait(items, it, on, error):
    """Board.wait: raise `error` when card `it` waiting on `on` closes a cycle."""
    path = cycle(items, it['id'], landing(items, plan_of(items, it['id']), wait_deps(it, on)))
    if path:
        raise error(f'refused (R15489): {it["id"]} would wait on itself: {text(path)} (each waits on the next: '
                    f'--after, a child of it, or its `ab wait`), so none of them could ever finish. Wait only on '
                    f'what does not wait on {it["id"]}, or cancel the card in the cycle that is not needed')
