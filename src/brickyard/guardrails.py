"""R12178 (R12144-5): guardrail metrics -- a small fixed set of daily numbers over every family, a card only when a
day falls outside its usual range.

A recheck looks at the one number its own change meant to move; nothing looked at whether something else got worse
(R12144, after Kohavi's guardrail metrics: a small fixed set shared by every experiment). brickyard merges many
changes a day, so the numbers are judged per day for all families together, not per change.

The set lives in the family's own `.brickyard/guardrails.json` (knowledge.HOME_DIR, the family's versioned folder):
a family without that file has no guardrails, so only the family that maintains brickyard (the one whose changes run
in every family) judges them, once, for all. Its shape:

  {"to": "<workload the card goes to>", "baseline_days": 14, "min_days": 7, "sigma": 3,
   "metrics": [{"name": "daemon_errors", "label": "<what it counts, in the card's words>",
                "source": "actions" | "board", "where": {<field>: <regex>} or [{…}, {…}] (any of them),
                "mean": "<numeric field>" (optional: the day's value is that field's mean, else the count),
                "min_excess": <n> (optional: a day must also exceed the baseline mean by this much)}]}

Reading is famcount's (R12171): every family beside this one, the board's archive months and the rolled action-log
days included. A day counts in the baseline when any family logged any action that day (the daemons ran)."""
import json
import math
import os
import re
from datetime import date, datetime, timedelta

from . import famcount
from .knowledge import HOME_DIR
from .prompttext import texts

TEXT = texts(__file__)
SPEC_FILE = 'guardrails.json'
DEFAULTS = {'baseline_days': 14, 'min_days': 7, 'sigma': 3.0}


def spec_path(family_dir):
    return os.path.join(family_dir, HOME_DIR, SPEC_FILE)


def load_spec(family_dir):
    """-> the family's guardrail set, defaults filled in; None when it has none. Raises ValueError on a bad file."""
    p = spec_path(family_dir)
    if not os.path.isfile(p):
        return None
    with open(p, encoding='utf-8') as fh:
        spec = json.load(fh)
    if not isinstance(spec, dict) or not isinstance(spec.get('metrics'), list) or not spec['metrics']:
        raise ValueError(f'{p}: needs a non-empty "metrics" list')
    out = dict(DEFAULTS, **spec)
    ms = []
    for m in spec['metrics']:
        if not isinstance(m, dict) or not m.get('name') or m.get('source') not in ('actions', 'board'):
            raise ValueError(f'{p}: every metric needs a name and source actions|board: {m!r}')
        where = m.get('where') or {}
        where = where if isinstance(where, list) else [where]
        if not all(isinstance(w, dict) for w in where):
            raise ValueError(f'{p}: {m["name"]}.where must be an object or a list of objects')
        ms.append(dict(m, where=[{k: re.compile(str(v)) for k, v in w.items()} for w in where]))
    out['metrics'] = ms
    return out


def matches(metric, rec):
    """Any of the metric's `where` objects whose every field regex searches str(rec[field]) ('' when absent)."""
    return any(all(rx.search(str(rec.get(k, ''))) for k, rx in w.items()) for w in metric['where'])


def _day(t):
    return datetime.fromtimestamp(t).strftime('%Y-%m-%d')


def _days_back(day, n):
    """-> the n day strings before `day`, oldest first."""
    d = date.fromisoformat(day)
    return [(d - timedelta(days=i)).isoformat() for i in range(n, 0, -1)]


def _value(metric, recs):
    if metric.get('mean'):
        xs = [r.get(metric['mean']) for r in recs]
        xs = [float(x) for x in xs if isinstance(x, (int, float)) and not isinstance(x, bool)]
        return round(sum(xs) / len(xs), 4) if xs else None
    return len(recs)


def daily(fams, spec, day):
    """-> {'days': [baseline days…, day], 'active': {day: bool}, 'values': {metric: {day: value}},
    'by': {metric: {family: value on `day`}}, 'errors': {family: why}} over every family in `fams`
    (famcount.Families)."""
    days = _days_back(day, int(spec['baseline_days'])) + [day]
    since = datetime.fromisoformat(days[0]).timestamp() - 1
    want = set(days)
    hits = {m['name']: {d: {} for d in days} for m in spec['metrics']}     # metric -> day -> family -> [records]
    active, errors = {d: False for d in days}, {}
    for name, d in fams.fams:
        for source in ('actions', 'board'):
            ms = [m for m in spec['metrics'] if m['source'] == source]
            if not ms and source == 'board':
                continue
            try:
                recs = fams.records(name, d, source, since)
            except Exception as e:
                errors[name] = repr(e)[:200]
                continue
            for r in recs:
                t = r.get('t')
                if not isinstance(t, (int, float)):
                    continue
                k = _day(t)
                if k not in want:
                    continue
                if source == 'actions':
                    active[k] = True
                for m in ms:
                    if matches(m, r):
                        hits[m['name']][k].setdefault(name, []).append(r)
    values, by = {}, {}
    for m in spec['metrics']:
        h = hits[m['name']]
        values[m['name']] = {k: _value(m, [r for rs in h[k].values() for r in rs]) for k in days}
        by[m['name']] = {n: _value(m, rs) for n, rs in h[day].items()}
    return {'days': days, 'active': active, 'values': values, 'by': by, 'errors': errors}


def judge(spec, d):
    """-> [{name, label, value, mean, sd, upper, n_days, over, by, is_mean}] for the last day of `d` (daily()), each
    against the baseline days the daemons ran on. Not judged (over False, upper None) with fewer than min_days of
    them; a day with no value (a mean metric without a record) is never over."""
    day, base = d['days'][-1], [k for k in d['days'][:-1] if d['active'][k]]
    out = []
    for m in spec['metrics']:
        vals = d['values'][m['name']]
        xs = [vals[k] for k in base if vals[k] is not None]
        v = vals[day]
        row = {'name': m['name'], 'label': m.get('label') or m['name'], 'value': v, 'n_days': len(xs),
               'mean': None, 'sd': None, 'upper': None, 'over': False, 'by': d['by'][m['name']],
               'is_mean': bool(m.get('mean'))}
        if len(xs) >= int(spec['min_days']):
            mu = sum(xs) / len(xs)
            sd = math.sqrt(sum((x - mu) ** 2 for x in xs) / len(xs))
            upper = max(mu + float(spec['sigma']) * sd, mu + float(m.get('min_excess') or 0))
            row.update(mean=round(mu, 4), sd=round(sd, 4), upper=round(upper, 4),
                       over=v is not None and v > upper)
        out.append(row)
    return out


def _num(x, is_mean):
    if x is None:
        return '-'
    return f'{x:.2f}' if is_mean else (str(int(x)) if float(x).is_integer() else f'{x:.1f}')


def card_text(day, rows, spec, errors=None):
    """-> (title, body) of the card for the rows that are over (Chinese, as the family's cards)."""
    over = [r for r in rows if r['over']]
    title = TEXT('card.title', day=day, over='；'.join(
        TEXT('card.title-one', label=r["label"], value=_num(r["value"], r["is_mean"]),
             upper=_num(r["upper"], r["is_mean"])) for r in over))
    lines = [TEXT('card.head', days=spec["baseline_days"], sigma=f'{float(spec["sigma"]):g}', day=day), '']
    for r in over:
        fam = '、'.join(f'{n} {_num(v, r["is_mean"])}'
                       for n, v in sorted(r['by'].items(), key=lambda kv: -(kv[1] or 0)))
        lines.append(TEXT('card.one', label=r["label"], name=r["name"], value=_num(r["value"], r["is_mean"]),
                          mean=_num(r["mean"], r["is_mean"]), upper=_num(r["upper"], r["is_mean"]),
                          n_days=r["n_days"], fam=fam or "无"))
    rest = [r for r in rows if not r['over']]
    if rest:
        lines += ['', TEXT('card.rest', rest='；'.join(
            TEXT('card.rest-one', label=r["label"], value=_num(r["value"], r["is_mean"]),
                 judged=r['upper'] is not None, upper=_num(r["upper"], r["is_mean"]))
            for r in rest))]
    if errors:
        lines += ['', TEXT('card.errors', names="、".join(sorted(errors)))]
    lines += ['', TEXT('card.ask'), TEXT('card.ask-broken'), TEXT('card.ask-not-broken'), TEXT('card.ask-unknown'),
              TEXT('card.records', day=day, spec=SPEC_FILE)]
    return title[:200], '\n'.join(lines)


def run(family_dir, now, fams=None):
    """One day's judgement: the day before `now` -> {'day', 'rows', 'errors', 'spec'} or None (no guardrail set)."""
    spec = load_spec(family_dir)
    if spec is None:
        return None
    day = (datetime.fromtimestamp(now).date() - timedelta(days=1)).isoformat()
    d = daily(fams or famcount.Families(family_dir), spec, day)
    return {'day': day, 'rows': judge(spec, d), 'errors': d['errors'], 'spec': spec}
