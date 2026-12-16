"""board.md: a regenerated, read-only human view of the board."""
import os
from datetime import datetime

from .prompttext import texts

TEXT = texts(__file__)


def _ts(t):
    return datetime.fromtimestamp(t).strftime('%m-%d %H:%M')


def _one(s, n=70):
    s = ' '.join(str(s or '').split())
    return s if len(s) <= n else s[:n - 1] + '…'


def render_md(board, events, now):
    items = board.fold(events, now)
    rows = sorted(items.values(), key=lambda i: i['seq'])
    live = [i for i in rows if i['state'] in ('open', 'claimed') and i['kind'] in ('request', 'incident')]
    info = [i for i in rows if i['kind'] not in ('request', 'incident')][-20:]
    closed = [i for i in rows if i['state'] in ('done', 'cancelled') and i['kind'] in ('request', 'incident')][-15:]
    out = [TEXT('title'), '', TEXT('generated', at=_ts(now)), '',
           TEXT('open', n=len(live)), '', TEXT('open.columns'), '|---|---|---|---|---|---|']
    for i in live:
        st = TEXT('claimed-by', by=i["by"]) if i['state'] == 'claimed' else (TEXT('lease-expired') if i.get('expired_from') else 'open')
        out.append(f'| {i["id"]} | {i["to"]} | {i["from"]} | {st} | {_one(i["title"])} | {_ts(i["t"])} |')
    out += ['', TEXT('recent'), '', TEXT('recent.columns'),
            '|---|---|---|---|---|---|---|']
    for i in reversed(info):
        out.append(f'| {i["id"]} | {i["kind"]} | {i["to"]} | {i["from"]} | {_one(i["title"])} | '
                   f'{", ".join(i["readers"]) or "—"} | {_ts(i["t"])} |')
    out += ['', TEXT('closed'), '', TEXT('closed.columns'), '|---|---|---|---|']
    for i in reversed(closed):
        out.append(f'| {i["id"]} | {i["to"]} | {i["state"]} | {_one(i["result"])} |')
    from .board import atomic_write
    atomic_write(os.path.join(board.root, 'board.md'), '\n'.join(out) + '\n')
