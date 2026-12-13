"""Hand-off records: rolling replacement of a workload instance on the card(s) it holds.

When an instance has to retire before its card is done (its context is nearly
full), it writes a hand-off for its successor:

  doing     what it was in the middle of
  next      the single next step the successor should take
  threads   open threads (questions, half-done items, things to watch)
  released  the claims it held, released so the successor can claim them now
  notes     anything else; plan_dir: where the durable plan lives

The record is posted to the board as a `notice` from the workload to itself,
with item type `handoff` and a JSON body carrying `"handoff": 1`. Nothing in
board.py changes: the hand-off is an ordinary notice, so it is in the log,
in board.md, and in `ab show`.

Successor side: `latest_handoff(board, workload)` returns the newest record (with env AB_PREDECESSOR, set
by the daemon for a rotation successor: the newest one that predecessor wrote, R4571),
`reclaim(...)` claims the released items back (they are already open, so this
is an ordinary CAS claim), and `ack(...)` marks the record read by the workload.

On a member's machine (AB_REMOTE, R14733) the same commands go to the host (remote_main): the record is posted
there, the claims are kept and moved to the successor by the member's executor, never released to the queue.

CLI (identity resolution as in `ab`):
  python -m brickyard.handoff [--board B] [--as W] [--instance I] write --doing T --next T
        [--thread T]... [--note T] [--plan-dir P] [--keep-claims]
  python -m brickyard.handoff ... show [ID | --latest] [--json]
  python -m brickyard.handoff ... reclaim [ID | --latest] [--lease 4h]
  python -m brickyard.handoff ... brief [--plan-dir P] [--ab-cmd CMD] [--handoff-cmd CMD] [--step S]...
"""
import argparse
import json
import os
import sys

from . import identity
from .board import DEFAULT_LEASE_S, Board, BoardError, Conflict

MARK = 'handoff'
SCHEMA = 1


def _clip(s, n):
    s = ' '.join(str(s or '').split())
    return s if len(s) <= n else s[:n - 1] + '…'


def held_claims(board, instance, items=None):
    """Items currently claimed by this instance (lease still live)."""
    items = board.fold() if items is None else items
    return sorted((i for i in items.values() if i['state'] == 'claimed' and i['instance'] == instance),
                  key=lambda i: i['seq'])


def write_handoff(board, workload, instance, doing, next_step, threads=(), notes='', plan_dir=None,
                  release=True, moves=False):
    """Release this instance's claims (unless release=False) and post the hand-off notice.

    Returns the stored record (the parsed body plus `id`). Claims are released
    first so that a crash between the two steps leaves work reclaimable, not stuck.
    """
    if not workload or not instance:
        raise BoardError('a hand-off needs a workload and an instance id')
    if not (doing or next_step):
        raise BoardError('a hand-off needs at least --doing or --next')
    released, kept = [], []
    for it in held_claims(board, instance):
        entry = {'id': it['id'], 'title': it['title'], 'from': it.get('from')}
        if release:
            try:
                board.release(it['id'], instance)
                released.append(entry)
            except BoardError:   # lost it in the meantime (expired and re-claimed): nothing to hand over
                pass
        else:
            kept.append(entry)
    rec = {MARK: SCHEMA, 'workload': workload, 'instance': instance, 'doing': doing or '',
           'next': next_step or '', 'threads': [t for t in threads if t], 'notes': notes or '',
           'plan_dir': plan_dir, 'released': released, 'kept': kept}
    if moves:   # R14733: a member's executor moves the kept claims to the successor (format_handoff says so)
        rec['moves'] = True
    title = f'hand-off from {instance[:12]}: next: {_clip(next_step or doing, 70)}'
    ev = board.post('notice', workload, workload, title, json.dumps(rec, ensure_ascii=False, indent=1),
                    instance=instance, type=MARK)
    rec['id'] = ev['id']
    rec['seq'] = ev['seq']
    rec['ts'] = ev['ts']
    _retire_alive(board, instance)
    return rec


def _retire_alive(board, instance):
    """A session that handed off is no longer a live instance of its workload: drop its liveness mark so
    leases and instance counts stop treating it as online (bug 2026-11-18). Best effort. R14784: the board
    service's board (boardclient.SvcBoard) drops it there."""
    if hasattr(board, 'drop_alive'):
        try:
            board.drop_alive(instance)
        except BoardError:
            pass
        return
    try:
        from .board import _safe
        p = os.path.join(board.root, 'alive', _safe(instance))
        if os.path.exists(p):
            os.remove(p)
    except OSError:
        pass


def parse(item):
    """-> hand-off record dict if this folded item is a hand-off, else None."""
    if item.get('kind') != 'notice':
        return None
    try:
        body = json.loads(item.get('body') or '')
    except ValueError:
        body = None
    if not isinstance(body, dict) or not body.get(MARK):
        if item.get('type') != MARK:
            return None
        body = {MARK: SCHEMA, 'doing': item.get('body') or '', 'next': '', 'threads': [], 'released': []}
    rec = dict(body)
    rec.update(id=item['id'], seq=item['seq'], t=item['t'], state=item['state'], to=item['to'],
               readers=list(item.get('readers') or []))
    return rec


def handoffs(board, workload, items=None):
    """All live hand-offs addressed to this workload, oldest first."""
    items = board.fold() if items is None else items
    out = []
    for it in sorted(items.values(), key=lambda i: i['seq']):
        if it['to'] != workload or it['state'] == 'cancelled':
            continue
        rec = parse(it)
        if rec is not None:
            out.append(rec)
    return out


PRED_ENV = 'AB_PREDECESSOR'   # R4571: the daemon tells a rotation successor whose hand-off is its own


def latest_handoff(board, workload, items=None, writer=None):
    """Newest hand-off for this workload, or None. `writer` (R4571): the instance whose hand-off is wanted (a
    rotation successor's predecessor): its newest one when it wrote any, else the newest of all as before.
    Two instances handing off at once (both cut off by one account's plan limit) each have a successor; by
    "newest" alone both read the later hand-off and one took the other's item, away from its own worktree."""
    hs = handoffs(board, workload, items)
    own = [h for h in hs if writer and h.get('instance') == writer]
    return (own or hs)[-1] if hs else None


RESERVE_S = 900   # R3596: longest a hand-off's released items wait for the daemon's own successor


def successor_pending(rec, instances, now, reserve_s=RESERVE_S):
    """R3596: is the daemon about to hand this hand-off to the successor it starts for the writer (rotation)?
    True while the writer is a registry instance still active/rotating (its turn may still be running: the
    successor starts when it ends), or its successor has started and is in its first turn (it reclaims there).
    False for a hand-off nobody reads yet but no daemon successor will take (a manual session, a stop hand-off,
    a successor that failed or finished), once the workload read it, or past `reserve_s`: a scale start may
    take those, with the hand-off brief. `instances`: the registry's id -> record."""
    if not rec or rec.get('state') == 'cancelled' or (rec.get('to') or rec.get('workload')) in (rec.get('readers') or []):
        return False
    if now - (rec.get('t') or now) > reserve_s:
        return False
    w = (instances or {}).get(rec.get('instance'))
    if not w:
        return False
    if w.get('state') in ('active', 'rotating'):
        return True
    s = (instances or {}).get(w.get('successor')) if w.get('successor') else None
    turn = (s or {}).get('turn') or {}
    return bool(s) and s.get('state') in ('starting', 'active') and turn.get('n') == 1 and bool(turn.get('running'))


def reserved_items(items, instances, now, reserve_s=RESERVE_S):
    """R3596: open items released by a hand-off whose daemon successor is pending (successor_pending) ->
    {item id: hand-off id}. Not ready for a scale start or a preclaim: between `handoff write` and the end of
    the writer's turn, and until the successor reclaims, they belong to that successor."""
    out = {}
    for it in items.values():
        if it.get('kind') != 'notice' or it.get('state') == 'cancelled':
            continue
        rec = parse(it)
        if rec is None or not rec.get('released') or not successor_pending(rec, instances, now, reserve_s):
            continue
        for e in rec['released']:
            if (items.get(e.get('id')) or {}).get('state') == 'open':
                out[e['id']] = rec['id']
    return out


def get_handoff(board, item_id):
    it = board.fold().get(item_id)
    rec = parse(it) if it else None
    if rec is None:
        raise BoardError(f'{item_id} is not a hand-off')
    return rec


def reclaim(board, rec, workload, instance, lease_s=DEFAULT_LEASE_S):
    """Successor: claim back what the predecessor released. -> {claimed, lost, gone}.

    lost = someone else claimed it first (exit code 3 semantics); gone = it was
    finished or cancelled in the meantime. Neither is an error.
    """
    out = {'claimed': [], 'lost': [], 'gone': []}
    for entry in rec.get('released') or []:
        iid = entry['id']
        try:
            board.claim(iid, workload, instance, lease_s)
            out['claimed'].append(iid)
        except Conflict as e:
            (out['gone'] if ('done' in str(e) or 'cancelled' in str(e)) else out['lost']).append(iid)
        except BoardError:
            out['gone'].append(iid)
    return out


def ack(board, rec, workload, instance=None):
    """Mark the hand-off read by this workload (shows the successor picked it up)."""
    if workload in (rec.get('readers') or []):
        return None
    return board.read(rec['id'], workload, instance)


def format_handoff(rec):
    lines = [f'hand-off {rec.get("id")} for {rec.get("workload") or rec.get("to")} '
             f'from instance {rec.get("instance") or "?"}']
    if rec.get('doing'):
        lines.append(f'doing: {rec["doing"]}')
    if rec.get('next'):
        lines.append(f'next step: {rec["next"]}')
    for t in rec.get('threads') or []:
        lines.append(f'open thread: {t}')
    if rec.get('released'):
        lines.append('released claims (reclaim them): '
                     + ', '.join(f'{e["id"]} ({_clip(e.get("title"), 50)})' for e in rec['released']))
    if rec.get('kept') and rec.get('moves'):    # R14733: a member's record: the executor moves them to the successor
        lines.append('cards handed to the successor (reclaim prints them): ' + ', '.join(e['id'] for e in rec['kept']))
    elif rec.get('kept'):
        lines.append('claims still held by the predecessor: ' + ', '.join(e['id'] for e in rec['kept']))
    if rec.get('plan_dir'):
        lines.append(f'plan: {rec["plan_dir"]}')
    if rec.get('notes'):
        lines.append(f'notes: {rec["notes"]}')
    return '\n'.join(lines)


def successor_brief(workload, board_root, plan_dir=None, ab_cmd='ab', handoff_cmd='python -m brickyard.handoff',
                    setup_steps=(), rules=None, pending_message=None):
    """A self-contained brief for the successor instance. Adapters add runtime-specific setup steps
    (how to arm the plan, where to start) through `setup_steps`.
    R2086: the text is the start skill `start-successor` (actionrules/start-successor/RULE.md); this only works
    out its facts and values. The daemon's start brief renders the same skill (daemon/briefs.py `_start`)."""
    from . import actionrules       # here, not at the top: `handoff write` / `show` need no skill texts
    from .knowledge import knowledge_dir
    know = bool(plan_dir and knowledge_dir(plan_dir))
    facts = {'plan': bool(plan_dir), 'knowledge': know, 'findings': bool(plan_dir) and not know,
             'pending': bool(pending_message), 'rules': bool(rules)}
    values = {'workload': workload, 'plan': plan_dir, 'setup': list(setup_steps),
              'handoff': f'{handoff_cmd} --board "{board_root}" --as {workload}',
              'ab-full': f'{ab_cmd} --board "{board_root}" --as {workload}',
              'pending': pending_message, 'rules': rules}
    return actionrules.render('start-successor', facts, values)[0]


# ---------------- CLI ----------------
def _parser():
    p = argparse.ArgumentParser(prog='brickyard.handoff', description='Hand-off records for rolling replacement.')
    p.add_argument('--board')
    p.add_argument('--as', dest='workload')
    p.add_argument('--instance')
    sub = p.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('write', help='release my claims and post a hand-off for my successor')
    s.add_argument('--doing', default='')
    s.add_argument('--next', dest='next_step', default='')
    s.add_argument('--thread', action='append', default=[])
    s.add_argument('--note', default='')
    s.add_argument('--plan-dir')
    s.add_argument('--keep-claims', action='store_true', help="list my claims but don't release them")
    s.add_argument('--json', action='store_true')
    for name in ('show', 'reclaim'):
        s = sub.add_parser(name)
        s.add_argument('id', nargs='?')
        s.add_argument('--latest', action='store_true')
        s.add_argument('--json', action='store_true')
        if name == 'reclaim':
            s.add_argument('--lease', default=str(DEFAULT_LEASE_S))
        else:
            s.add_argument('--no-ack', action='store_true', help="don't mark it read")
    s = sub.add_parser('brief', help="print a successor brief (neutral; adapters add setup steps)")
    s.add_argument('--plan-dir')
    s.add_argument('--ab-cmd', default='ab')
    s.add_argument('--handoff-cmd', default='python -m brickyard.handoff')
    s.add_argument('--step', action='append', default=[], help='extra setup step, placed first')
    s.add_argument('--rules')
    return p


def _remote_rec(item):
    """-> the hand-off record of a card as /api/member/show sends it (no seq / t there), or None."""
    return parse(dict({'seq': None, 't': None, 'state': 'open', 'to': item.get('to')}, **item))


def remote_main(a):
    """R14733: `handoff` on a member's machine (AB_REMOTE; the executor's module doc, core_executor). The record is
    posted on the host's board (/api/member/post, type handoff) and the instance KEEPS its claims (`kept`): when its
    turn ends the executor moves them to the successor (RemoteBoard.move_claims), so a card never goes back to the
    queue. show / reclaim read the hand-off the executor named in the successor's AB_REMOTE file (`handoff`; an id
    given wins); reclaim moves what the predecessor still holds (/api/member/hand_over) and prints each card held."""
    from . import remote
    try:
        cfg = remote.config()
        wl = a.workload or os.environ.get('AB_WORKLOAD') or ''
        me = a.instance or os.environ.get('AB_INSTANCE') or cfg['instance']
        if a.cmd == 'brief':
            print('handoff: brief is the daemon\'s, not a member instance\'s', file=sys.stderr)
            return 2
        if a.cmd == 'write':
            if not wl:
                print('handoff: need a workload (--as or AB_WORKLOAD)', file=sys.stderr)
                return 2
            if not (a.doing or a.next_step):
                raise BoardError('a hand-off needs at least --doing or --next')
            held = remote.call(cfg, '/api/member/guard', {'instance': cfg['instance']}).get('held') or []
            rec = {MARK: SCHEMA, 'workload': wl, 'instance': me, 'doing': a.doing or '', 'next': a.next_step or '',
                   'threads': [t for t in a.thread if t], 'notes': a.note or '', 'plan_dir': None, 'released': [],
                   'kept': [{'id': h['id']} for h in held if h.get('id')], 'moves': True}
            title = f'hand-off from {me[:12]}: next: {_clip(a.next_step or a.doing, 70)}'
            got = remote.call(cfg, '/api/member/post', {
                'instance': cfg['instance'], 'kind': 'notice', 'to': wl, 'from': wl, 'title': title,
                'body': json.dumps(rec, ensure_ascii=False, indent=1), 'type': MARK})
            rec['id'] = got.get('id')
            if a.json:
                print(json.dumps(rec, ensure_ascii=False))
            else:
                kept = ', '.join(e['id'] for e in rec['kept']) or 'none'
                print(f'{rec["id"]} hand-off posted; your cards go to your successor when this turn ends: {kept}')
            return 0
        hid = a.id or cfg.get('handoff')
        if not hid:
            print(f'handoff: no hand-off for {wl or "this instance"} (the executor names one only for a rotation '
                  'successor)', file=sys.stderr)
            return 4
        rec = _remote_rec(remote.fetch(cfg, hid)['item'])
        if rec is None:
            raise BoardError(f'{hid} is not a hand-off')
        if a.cmd == 'show':
            if not a.no_ack:
                remote.call(cfg, '/api/member/read', {'id': rec['id'], 'instance': cfg['instance']})
            print(json.dumps(rec, ensure_ascii=False) if a.json else format_handoff(rec))
            return 0
        res = {'claimed': [], 'lost': [], 'gone': []}
        pred = cfg.get('predecessor')
        if pred and pred != cfg['instance']:
            remote.call(cfg, '/api/member/hand_over', {'from_instance': pred, 'to_instance': cfg['instance']})
        for e in rec.get('released') or []:     # an older record that released its cards: claim them back
            try:
                remote.call(cfg, '/api/member/claim', {'id': e['id'], 'instance': cfg['instance']})
            except remote.RemoteError:
                pass
        mine = {h.get('id') for h in remote.call(cfg, '/api/member/guard', {'instance': cfg['instance']})
                .get('held') or []}
        for e in (rec.get('kept') or []) + (rec.get('released') or []):
            res['claimed' if e['id'] in mine else 'lost'].append(e['id'])
        if a.json:
            print(json.dumps(res))
            return 0
        print('; '.join(f'{k}: {", ".join(v)}' for k, v in res.items() if v) or 'nothing to reclaim')
        for iid in res['claimed']:      # each card as `ab claim` prints it (R7481)
            print('\n' + remote.fetch(cfg, iid)['text'])
        return 0
    except remote.RemoteError as e:
        print(f'handoff: {e}', file=sys.stderr)
        return e.code
    except BoardError as e:
        print(f'handoff: {e}', file=sys.stderr)
        return e.code


def _dur(s):
    from .cli import _dur as d
    return d(s)


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    a = _parser().parse_args(argv)
    if os.environ.get('AB_REMOTE'):     # R14733: the board is the host's: the record goes there (remote_main)
        return remote_main(a)
    who = identity.resolve(a.board, a.workload, a.instance)
    if not who['board'] or not who['workload']:
        print('handoff: need a board and a workload (--board/--as, or an armed plan)', file=sys.stderr)
        return 2
    from .boardclient import open_board
    b = open_board(who['board'])     # R14784: through the board service, as `ab`
    wl, inst = who['workload'], who['instance']
    try:
        if a.cmd == 'brief':
            print(successor_brief(wl, b.root, a.plan_dir or who.get('plan_dir'), a.ab_cmd, a.handoff_cmd,
                                  a.step, a.rules))
            return 0
        if not b.exists():
            raise BoardError(f'no board at {b.root}')
        if a.cmd == 'write':
            if not inst:
                print('handoff: unknown instance id (pass --instance or set AB_INSTANCE)', file=sys.stderr)
                return 2
            b.touch(inst)
            rec = write_handoff(b, wl, inst, a.doing, a.next_step, a.thread, a.note,
                                a.plan_dir or who.get('plan_dir'), release=not a.keep_claims)
            if a.json:
                print(json.dumps(rec, ensure_ascii=False))
            else:
                rel = ', '.join(e['id'] for e in rec['released']) or 'none'
                print(f'{rec["id"]} hand-off posted; released: {rel}')
            return 0
        rec = get_handoff(b, a.id) if a.id else latest_handoff(b, wl, writer=os.environ.get(PRED_ENV))
        if rec is None:
            print(f'handoff: no hand-off for {wl}', file=sys.stderr)
            return 4
        if a.cmd == 'show':
            if not a.no_ack:
                ack(b, rec, wl, inst)
            print(json.dumps(rec, ensure_ascii=False) if a.json else format_handoff(rec))
            return 0
        if a.cmd == 'reclaim':
            if not inst:
                print('handoff: unknown instance id (pass --instance or set AB_INSTANCE)', file=sys.stderr)
                return 2
            b.touch(inst)
            res = reclaim(b, rec, wl, inst, _dur(a.lease))
            if a.json:
                print(json.dumps(res))
            else:
                print('; '.join(f'{k}: {", ".join(v)}' for k, v in res.items() if v) or 'nothing to reclaim')
                if res['claimed']:      # R7481: each card as `ab claim` prints it (Thread so far included)
                    from .itemview import item_lines
                    items = b.fold()
                    for iid in res['claimed']:
                        if iid in items:
                            print('\n' + '\n'.join(item_lines(items[iid], items)))
            return 0
    except BoardError as e:
        print(f'handoff: {e}', file=sys.stderr)
        return e.code
    return 2


if __name__ == '__main__':
    sys.exit(main())
