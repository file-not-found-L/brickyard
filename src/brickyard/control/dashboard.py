"""dashboard.md: a pure view over spec + status + board + proposals. No state of its own.

Sections, top to bottom: Waiting on you, Board state, Workloads (with the card counts), Monitors, Cost & health.
R2668: same split as the console: no Queue section; what a card waits for is a Monitors row (board.card_waits),
and why a ready card has no session is the daemon's recorded reason (registry `not_started`).
Every value is derived from the inputs and `now`, so the same inputs give the
same bytes (reconcile is deterministic).
"""
from ..board import BROADCAST, CLAIMABLE, card_waits, deps_done as _deps_done, waits_for
from ..prompttext import texts
from .common import cell, fmt_age, fmt_t
from .planstate import render_block

TEXT = texts(__file__)
CMD = 'python -m brickyard.control'
DAY = 86400


def _table(head, rows):
    out = ['| ' + ' | '.join(head) + ' |', '|' + '---|' * len(head)]
    out += ['| ' + ' | '.join(r) + ' |' for r in rows]
    return out


def _more(lst, n):
    return [f'', TEXT('more', n=len(lst) - n)] if len(lst) > n else []


def monitor_rows(view):
    """R2668: the console's Monitors rows (ui.views.monitors) for the markdown view, minus the parts that need
    the console's live facts (merge counts, kept processes). Every wait is a board.card_waits condition and every
    phrase is board.waits_for; the reason a ready card has no session is the daemon's own (registry
    `not_started`, written every tick by daemon.core.Tick.no_start), never re-derived here."""
    now, items = view['now'], view['items']
    out = []

    def row(it, waits, status, progress, since, deadline='—'):
        out.append({'id': it['id'], 'title': it['title'], 'waits_for': waits, 'status': status,
                    'progress': progress or '', 'since': since, 'deadline': deadline})
    for it in sorted(items.values(), key=lambda i: i['seq']):
        if it['state'] == 'claimed' and not (it.get('waiting') or {}).get('pending'):
            continue
        for g in card_waits(items, it):
            at = g['deadline_at']
            if g['stage'] == 'recheck':
                row(it, waits_for(g['on'], g['branch']), TEXT('monitor.recheck'), g['text'], g['since'],
                    TEXT('monitor.recheck-at', at=fmt_t(at)) if at else '—')
            elif g['stage'] == 'paused':
                if g['resolved'] or g['text'] is None:
                    continue    # met (settled next tick), or `user`: that is under Waiting on you
                verifying = g['kind'] == 'count'
                row(it, waits_for(g['on'], g['branch'], g['merge']),
                    TEXT('monitor.verifying') if verifying else TEXT('monitor.paused'),
                    g['text'], g['since'], TEXT('monitor.paused-until', at=fmt_t(at)) if at is not None
                    else ('none' if g['kind'] in ('merges', 'count') else '—'))
    for w in view['workloads']:
        for it in w['waiting']:
            for g in card_waits(items, it):
                if g['stage'] == 'not started' and not g['met']:
                    row(it, waits_for(g['on']), TEXT('monitor.not-started'), g['text'], g['since'])
    noted = view.get('not_started') or {}
    ready = sorted(((n, w['name'], i) for w in view['workloads'] if w['name'] not in view['human']
                    for n, i in enumerate(w['ready'])), key=lambda x: x[2]['seq'])
    for n, wl, it in ready[:30]:
        since = it.get('queued_t') or it['t']   # R7240: since it last went (back) to open
        line = [TEXT('monitor.queued', age=fmt_age(now - since))] + ([TEXT('monitor.ahead', n=n)] if n else [])
        if it.get('expired_from'):
            line.append(TEXT('monitor.expired'))
        if noted.get(wl):
            line.append(TEXT('monitor.no-start', why=noted[wl]))
        row(it, TEXT('monitor.needs-session'), TEXT('monitor.ready', to=it["to"]), ', '.join(line), since)
    return out


def render(doc, view):
    now = view['now']
    items = view['items']
    rows = sorted(items.values(), key=lambda i: i['seq'])
    props = doc['proposals']
    open_p = [p for p in props if p['state'] == 'open']
    approved = [p for p in props if p['state'] == 'approved']
    rejected = [p for p in props if p['state'] == 'rejected']
    questions = [i for i in rows if i['kind'] in CLAIMABLE and i['state'] in ('open', 'claimed')
                 and i['to'] in view['human']]

    out = [TEXT('head', family=view["family"]), '',
           TEXT('head.generated', cmd=CMD, t=fmt_t(now)), '']

    # ---------------- waiting on you
    out += [TEXT('waiting', n=len(open_p) + len(questions)), '']
    if open_p:
        out += _table(['id', 'proposal', 'why', 'suggested action', 'since'],
                      [[f'`{p["id"]}`', cell(p['summary'], 90), cell(p['reason'], 70), cell(p['action'], 70),
                        fmt_t(p['first_t'])] for p in open_p])
        out += ['', TEXT('waiting.answer', cmd=CMD), '']
    else:
        out += [TEXT('waiting.none'), '']
    if questions:
        out += [TEXT('waiting.questions', n=len(questions)), '']
        out += _table(['id', 'from', 'state', 'title', 'age'],
                      [[i['id'], cell(i['from']), i['state'], cell(i['title']), fmt_age(now - i['t'])]
                       for i in questions])
        out += ['']
    # R470: a proposal the daemon already acted on is not "not yet acted on"; one it waits on or skips says why
    acted, held = view.get('actuated') or {}, view.get('daemon_held') or {}
    pending = [p for p in approved if p['id'] not in acted]
    skipped = [p for p in approved if (acted.get(p['id']) or {}).get('skipped')]
    if pending:
        out += [TEXT('approved', n=len(pending)), '']
        out += [TEXT('approved.row', id=p["id"], summary=cell(p["summary"], 90), t=fmt_t(p["decided_t"]),
                     by=TEXT('approved.by', by=p["decided_by"]) if p.get("decided_by") else "",
                     action=cell(p["action"], 80),
                     next=cell(TEXT('approved.waiting', reason=held[p["id"]]["reason"]), 120) if p["id"] in held
                     else TEXT('approved.next-tick'))
                for p in pending]
        out += ['']
    if skipped:
        out += [TEXT('skipped', n=len(skipped)), '']
        out += [f'- `{p["id"]}`: {cell(p["summary"], 90)}: {cell(acted[p["id"]]["skipped"], 80)}' for p in skipped]
        out += ['']
    if rejected:
        out += [TEXT('rejected', n=len(rejected)), '']
        out += [f'- `{p["id"]}`: {cell(p["summary"], 90)}' for p in rejected]
        out += ['', '</details>', '']
    spec = view['spec']
    if spec.get('missing_file'):
        out += [TEXT('spec.no-plan'), '']
    elif not spec['found']:
        out += [TEXT('spec.no-table'), '']
    if spec['errors']:
        out += [TEXT('spec.problems'), ''] + [f'- {cell(e, 200)}' for e in spec['errors']] + ['']

    # ---------------- board state (R369 block; lives here, not in task_plan.md, since R1129)
    out += [TEXT('board-state'), '', render_block(items, tuple(view['human'])), '']

    # ---------------- workloads
    out += [TEXT('workloads'), '']
    wrows = []
    for w in view['workloads']:
        insts = []
        for s in w['instances']:
            if s['stale']:
                continue
            ctx = f' {s["context_pct"]:.0f}%' if s.get('context_pct') is not None else ''
            insts.append(f'{s["instance"]} {s["state"]}{ctx}')
        if w['stale']:
            insts.append(TEXT('workloads.stale', n=len(w["stale"])))
        desired = '—' if w['desired'] is None else (w['desired_raw'] if w['desired_raw'] in ('running', 'paused')
                                                    else str(w['desired']))
        backlog = TEXT('workloads.ready', n=len(w["ready"]))
        if w['waiting']:
            backlog += TEXT('workloads.waiting', n=len(w["waiting"]))
        if w['claimed']:
            backlog += TEXT('workloads.claimed', n=len(w["claimed"]))
        name = w['name'] if w['in_spec'] else TEXT('workloads.not-in-spec', name=w["name"])
        wrows.append([cell(name, 40), w['kind'] or '—', w['executor'] or '—',
                      f'{desired} / {len(w["live"])}' + (TEXT('workloads.max', max=w["max"]) if w['max'] else ''),
                      cell(', '.join(insts), 80),
                      '—' if w['context_pct'] is None else f'{w["context_pct"]:.0f}%',
                      TEXT('workloads.ago', age=fmt_age(now - w['last_activity'])) if w['last_activity'] else '—',
                      backlog])
    if wrows:
        out += _table(['workload', 'kind', 'executor', 'desired / live', 'instances', 'context', 'last activity',
                       'backlog'], wrows)
    else:
        out += [TEXT('workloads.none')]
    out += ['']

    # card counts (R2668: the old Queue section's totals line lives under Workloads, as on the console)
    claim = [i for i in rows if i['kind'] in CLAIMABLE]
    n_ready = sum(1 for i in claim if i['state'] == 'open' and _deps_done(i, items)
                  and i['to'] not in view['human'])      # a question to you is under Waiting on you
    n_after = sum(1 for i in claim if i['state'] == 'open' and not _deps_done(i, items))
    claimed = [i for i in claim if i['state'] == 'claimed']
    n_paused = sum(1 for i in claimed if i.get('waiting'))
    unread = [p for p in props if p['kind'] == 'unread']
    out += [TEXT('cards', ready=n_ready, after=n_after, claimed=len(claimed), paused=n_paused,
                 done=sum(1 for i in claim if i["state"] == "done"),
                 cancelled=sum(1 for i in claim if i["state"] == "cancelled"),
                 unread_after=fmt_age(view["policy"]["unread_after"]), unread=len(unread)), '']

    # ---------------- monitors
    mrows = monitor_rows(view)
    out += [TEXT('monitors', n=len(mrows)), '', TEXT('monitors.what'), '']
    if mrows:
        out += _table(['waits for', 'card', 'status', 'progress', 'since', 'deadline'],
                      [[cell(r['waits_for'], 60), cell(f'{r["id"]} {r["title"]}', 90), cell(r['status'], 40),
                        cell(r['progress'], 120), fmt_t(r['since']) if r['since'] else '—', r['deadline']]
                       for r in mrows[:60]])
        out += _more(mrows, 60) + ['']
    else:
        out += [TEXT('monitors.none'), '']

    # ---------------- cost & health
    recent = [e for e in view['events'] if now - e['t'] <= DAY]
    posts = {}
    for e in recent:
        if e['op'] == 'post':
            posts[e['kind']] = posts.get(e['kind'], 0) + 1
    st = view['statuses']
    live = [s for s in st if s['live']]
    tok = [s['tokens'] for s in live if isinstance(s.get('tokens'), (int, float))]
    usd = [s['cost_usd'] for s in live if isinstance(s.get('cost_usd'), (int, float))]
    tele = []
    if tok:
        tele.append(TEXT('health.tokens', n=f'{int(sum(tok)):,}'))
    if usd:
        tele.append(f'${sum(usd):.2f}')
    stray = sorted({i['to'] for i in claim if i['state'] in ('open', 'claimed') and i['to'] not in view['human']
                    and i['to'] != BROADCAST} - {w['name'] for w in view['workloads'] if w['in_spec']})
    health = [
        [TEXT('health.events'), str(len(recent))],
        [TEXT('health.posts'), ', '.join(f'{k} {v}' for k, v in sorted(posts.items())) or '0'],
        [TEXT('health.done'), str(sum(1 for e in recent if e['op'] == 'done'))],
        [TEXT('health.expired'), str(sum(1 for i in claim if i.get('expired_from')))],
        [TEXT('health.instances'), f'{len(live)} / {sum(1 for s in st if not s["stale"] and s["state"] == "ending")}'
                                                   f' / {sum(1 for s in st if s["stale"])}'],
        [TEXT('health.cost'), ', '.join(tele) or TEXT('health.cost-none')],
        [TEXT('health.stray'), cell(', '.join(stray), 80) if stray and view['spec']['found'] else '0'],
    ]
    if view['policy']['max_total'] is not None:
        health.append([TEXT('health.cap'), TEXT(
            'health.cap-value', live=sum(len(w["live"]) for w in view["workloads"] if (w["executor"] or "ai") == "ai"),
            cap=view["policy"]["max_total"])])
    for h in view['held']:
        health.append([TEXT('health.held'), cell(h, 80)])
    out += [TEXT('health'), ''] + _table(['metric', 'value'], health) + ['']
    return '\n'.join(out) + '\n'
