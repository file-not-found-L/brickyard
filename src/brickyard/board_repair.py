"""R16438 (the user, R16429): a repair card is treated as the card it repairs, so nobody has to work out afterwards
whether that card landed.

The daemon tags the card it posts for a failed merge with `repairs`: the card(s) whose branch it is to land (a repair
of a failed repair names the first ones again). Both cards have one merge record: what the repair card hands in
becomes the origin's record (awaiting merge, the repair's branch and commits), so one landing marks both merged with
the same commit, and cancelling the repair card gives the merge up. Whoever waits on a card reads only its merge
record. It holds for merging, landing and waits only: the repair card keeps its own instance and result.

The one condition: the repair's branch starts from the failed one (core_starts.repair_next), so it has the origin's
change. These are fold helpers (Board.fold); `own(id)` gives an item that may be written."""
from .board_base import HUMAN, LIVE
from .prompttext import texts

TEXT = texts(__file__)


def tag(items, own, fix, origins):
    """Card `fix` repairs `origins`. A card for a person is not tagged (a merge git refused on the main checkout:
    nobody hands a branch in there)."""
    if fix not in items or items[fix]['to'] in HUMAN:
        return
    it = own(fix)
    for rid in origins:
        if rid in items and rid != fix and rid not in it.setdefault('repairs', []):
            it['repairs'].append(rid)


def origins_of(items, ids):
    """-> the first cards a repair of `ids` repairs: their own origins where they are repairs themselves."""
    out = []
    for i in ids:
        out += [r for r in (items.get(i) or {}).get('repairs') or [i] if r not in out]
    return out


def share(items, own, it, t):
    """Repair card `it` was handed in with a branch (done / wait) or cancelled: its origins' record follows, while
    they still await their merge. `was`: the branches handed in before, for their clean-up (stale_merges)."""
    for rid in it.get('repairs') or ():
        m = (items.get(rid) or {}).get('merge') or {}
        if m.get('state') not in ('pending', 'failed'):
            continue
        if it['state'] == 'cancelled':
            if m.get('fix') == it['id']:
                own(rid)['merge'] = dict(m, state='dropped', t=t, by='daemon',
                                         reason=TEXT('share.cancelled', card=it["id"]))
        elif (it.get('merge') or {}).get('state') in ('pending', 'merged'):     # merged: read back compacted
            was = list(m.get('was') or []) + [{k: m.get(k) for k in ('repo', 'base', 'branch', 'shas')}]
            own(rid)['merge'] = dict(it['merge'], fix=it['id'], followup=m.get('followup'), was=was)


def land(items, own, it):
    """Repair card `it` was marked merged with its landed commit: so is an origin marked merged without one."""
    landed = (it.get('merge') or {}).get('landed')
    for rid in (it.get('repairs') or ()) if landed else ():
        m = (items.get(rid) or {}).get('merge') or {}
        if m.get('state') == 'merged' and not m.get('landed'):
            own(rid)['merge'] = dict(m, landed=landed)


def being_repaired(items, it):
    """-> True while the failed merge of `it` has a repair card at work: what that card hands in decides."""
    m = it.get('merge') or {}
    fix = items.get(m.get('fix')) or {}
    return m.get('state') == 'failed' and bool(fix.get('repairs')) and fix['state'] in LIVE


def to_repair(items, it):
    """-> the failed merge record repair card `it` starts from, None when `it` repairs nothing (any more)."""
    for rid in it.get('repairs') or ():
        m = (items.get(rid) or {}).get('merge') or {}
        if m.get('state') in ('pending', 'failed') and m.get('repo') and m.get('branch'):
            return m
    return None
