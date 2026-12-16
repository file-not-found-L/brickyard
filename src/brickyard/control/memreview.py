"""R13573 (R13311-1 / R13315-1, R13359): the memory that is not knowledge/ goes through the same keep / rewrite /
delete review as the entries (knowstale.review_body), called up when it is written or changed.

The units, each with a text hash (units):
    task_plan.md   one unit per content line of `## Goal` and `## Direction` (the goal and direction the user set)
    skills/<k>/<t> this plan's own rules (<knowledge home>/skills/<k>/<t>/RULE.md, ui/memory.py's 'skills' kind)
    actionrules/<k>/<t>  the rules every family shares: brickyard code (src/brickyard/actionrules); only in the
                   family whose mapped repos hold that folder (the one that maintains the engine), so one review
                   per change, not one per family
    guardrails.json, approval.json  the family's two configs (<plan>/.brickyard/)
    <path>#<symbol>  a prompt the program puts together (promptscan.py, prompt_index.json): refusals, bodies of cards
                   the program posts, the brief's joined sentences, the result fields' words; with actionrules.
                   R17242: `<file>.prompts.md#<section>` where its words are in a text file (prompttext.py)
    user-prefs     the `[user]` section of the user's config.toml (userprefs.path()): one file for the machine,
                   so it goes with actionrules to the engine family
A unit whose hash differs from the one last seen (knowstale.written_entries over state 'mem_seen') is listed in the
next review; the first pass only records the hashes (R13376 went through the stock); what a review listed is taken
as seen once that review is over, so its own change calls up no new one. The `watch:` lines are no text of a rule
(_sig), and the program's prompts are recorded without a card the first time they are looked at (take_as_seen).

R16904: the code a prompt depends on changed, its own text did not (code_moved). A rule names that code in `watch:`,
a program prompt has its own function and what prompt_index.json adds. As for a knowledge entry (knowstale.name_check): a
change of it counts only when the changed lines touch a name the prompt mentions, or the symbol its watch names. The prompt is then in the next review with what moved and its `stale_if`. Only the repositories' HEADs of
the last pass are kept (state 'mem_heads'), and what waits for a review ('mem_moved').

R17239 (R17209-7): a model runs that has not run before (look_models, model_new): neither text nor code changed, but
what a prompt makes up for may be gone. The models are those the boards' `ran` events name in the last MODEL_DAYS days:
this family's own for its own rules, every family's for the shared rules and the program's prompts. Every rule and
program prompt then goes into the next review but those whose `class:` (promptclass.py) is `interface` alone; what
the review asks is by class (section). The models already gone through are kept (state 'models'); with none kept yet
every model in use is new, so the first pass goes through the stock. The goal, the preferences and the configs are
never called up by a model.

Who decides (the review's text, section): rules by misfiring, duplication and whether there is a clear moment that
calls on them; a misfiring or duplicate rule (or sentence of one) is deleted by the reviewer without asking
(R13323, R13340 as changed in R13373), no record of a rule's effect is kept; a plan rule is changed in place (same
repository as knowledge/), a shared rule through a card to the brickyard workload (engine code, merge queue); both
without the user's tick: the review and its cards carry `modify: prompts` (R16901, promptscope.py). The
goal, the direction and the preferences only the user decides (R13315); the two configs too (dropping an approval
class widens permissions, R1446; a guardrail is a number the user watches): the reviewer asks the user in one
question card. A goal/direction line is listed by its text, not its line number (lines move)."""
import hashlib
import os
import re
from collections import namedtuple

from .. import knowledge as kn
from .. import promptclass, promptscan
from ..frontmatter import front_matter
from ..promptscope import RULES_DIR, is_engine
from .common import paths

SECTIONS = ('goal', 'direction')
PREFS = 'user-prefs'
ENGINE = promptscan.ENGINE
_USER_SEC_RE = re.compile(r'^\s*\[user\]\s*$(.*?)(?=^\s*\[|\Z)', re.M | re.S)


_NOT_TEXT_RES = [re.compile(r'\A(---\n(?:(?!---\n).*\n)*?)' + k + r':.*\n(?:[ \t]+-.*\n)*') for k in ('watch', 'class')]


def _sig(text):
    """A hash of the text; a rule's `watch:` and `class:` lines (what calls the review up, not what an instance reads)
    left out."""
    text = (text or '').replace('\r\n', '\n')
    for r in _NOT_TEXT_RES:
        text = r.sub(r'\1', text)
    return hashlib.sha1(text.encode('utf-8')).hexdigest()[:16]


def _read(p):
    try:
        with open(p, encoding='utf-8', errors='replace', newline='') as fh:
            return fh.read()
    except OSError:
        return None


def plan_lines(text):
    """-> the content lines (stripped; comments and blank lines dropped) of the Goal and Direction sections."""
    from .planschema import _content, _sections
    out = []
    for name, _, body in _sections(text or ''):
        if name in SECTIONS:
            out += [ln.strip() for ln in _content(body) if ln.strip()]
    return out


def engine_repo(repo_map):
    """-> the mapped repo that holds brickyard's shared rules (src/brickyard/actionrules), or ''."""
    for k in sorted(repo_map or {}):
        root = repo_map[k]
        if is_engine(root):
            return root
    return ''


def _rule_dirs(base):
    """-> [(k/t, RULE.md path)] of a skills folder (<base>/<k>/<t>/RULE.md)."""
    out = []
    try:
        kinds = sorted(os.listdir(base))
    except OSError:
        return out
    for k in kinds:
        try:
            topics = sorted(os.listdir(os.path.join(base, k)))
        except OSError:
            continue
        for t in topics:
            p = os.path.join(base, k, t, 'RULE.md')
            if os.path.isfile(p):
                out.append((f'{k}/{t}', p))
    return out


def files(family, repo_map):
    """-> {unit name or 'task_plan.md': path} of every file a unit is read from (prefs: the config.toml)."""
    from ..daemon.policy import APPROVAL_FILE
    from ..guardrails import spec_path
    out = {'task_plan.md': paths(family)['plan'], 'guardrails.json': spec_path(family),
           'approval.json': os.path.join(family, kn.HOME_DIR, APPROVAL_FILE)}
    out.update({f'skills/{n}': p for n, p in _rule_dirs(os.path.join(kn.home(family), 'skills'))})
    eng = engine_repo(repo_map)
    if eng:
        from .. import userprefs
        out.update({f'actionrules/{n}': p
                    for n, p in _rule_dirs(os.path.join(eng, *RULES_DIR.split('/')))})
        out[PREFS] = userprefs.path()
    return out


def units(family, repo_map):
    """-> ({unit: text hash}, {unit: goal/direction line text}, {rule or program prompt: Dep}). A task_plan.md line
    is the unit 'task_plan.md#<hash of the line>'; a missing file is no unit."""
    sigs, lines, deps = {}, {}, {}
    for n, p in files(family, repo_map).items():
        text = _read(p)
        if text is None:
            continue
        if n == 'task_plan.md':
            for ln in plan_lines(text):
                s = _sig(ln)
                sigs[f'task_plan.md#{s}'] = s
                lines[f'task_plan.md#{s}'] = ln
        elif n == PREFS:
            m = _USER_SEC_RE.search(text)
            if m and m.group(1).strip():
                sigs[n] = _sig(m.group(1).strip())
        else:
            sigs[n] = _sig(text)
            if n.endswith('.json'):
                continue
            deps[n] = rule_dep(text)
    eng = engine_repo(repo_map)
    for n, u in (promptscan.units(eng) if eng else {}).items():
        sigs[n] = _sig(u.text)
        deps[n] = Dep([*u.own, *u.watch], u.text, '', symbols_of(u.watch), u.classes)
    return sigs, lines, deps


# what a prompt depends on: watch (None: the rule does not say), the text its names are looked for in, its stale_if, the
# symbols its watch names (its own function is none: that every edit of it touches its name says nothing), its classes
Dep = namedtuple('Dep', 'watch text stale_if named classes', defaults=(None,))


def symbols_of(watch):
    """['brickyard:a.py#B.m', 'brickyard:c.py'] -> ['m']."""
    return sorted({w.rsplit('#', 1)[1].rsplit('.', 1)[-1] for w in watch or () if '#' in w})


def watch_of(fm):
    """-> the `watch:` values of a rule's front matter; [] for `none (<why>)`, None when it has no such line."""
    vals = kn.as_list(fm.get('watch'))
    if not vals:
        return None
    return [] if vals[0].lower().split('(')[0].strip() == 'none' else vals


def rule_dep(text):
    fm = front_matter(text) or {}
    said = [str(fm.get(k) or '') for k in ('brief', 'stale_if', 'when', 'head')]
    body = re.sub(r'\A---\r?\n.*?\r?\n---[ \t]*\r?\n', '', text, count=1, flags=re.S)
    return Dep(watch_of(fm), '\n'.join(said + [body]), said[1], symbols_of(watch_of(fm)),
               promptclass.read(fm.get('class')))


def is_program(name):
    """Is the unit a prompt of the program (`<path>#<symbol>`)?"""
    return '#' in name and not name.startswith('task_plan.md#')


FORM = 2        # how the program's prompts are kept: 2 = in text files (R17242), True = among the code


def take_as_seen(st, sigs):
    """The first pass that knows the program's prompts records them and lists none (the stock is gone through apart,
    R16888-10); one written later is new text and is listed. R17242: so does the first pass after they moved to the
    text files, word for word under new names. -> the units taken as seen."""
    mine = {n: s for n, s in sigs.items() if is_program(n)}
    if not mine or st.get('mem_program') == FORM:
        return set()
    if isinstance(st.get('mem_seen'), dict):
        st['mem_seen'] = {**mine, **st['mem_seen']}
    st['mem_program'] = FORM
    return set(mine)


def code_moved(deps, st, repo_map, skip=()):
    """-> {unit: why} of the prompts whose code changed since the last pass, with those still waiting for a review.
    skip: units taken as seen in this pass (take_as_seen): the change that moved their words out is no change of
    what they say."""
    from . import knowstale as ks
    moved = st['mem_moved'] = {n: w for n, w in (st.get('mem_moved') or {}).items() if n in deps}
    deps = {n: d for n, d in deps.items() if d.watch and n not in skip}
    repos = dict(repo_map)
    eng = engine_repo(repo_map) or ks.engine_root()
    if eng:
        repos[ENGINE] = eng
    used = {k for d in deps.values() for k in ks._code_paths({'watch': d.watch}, repos)}
    heads = {}
    for k in used:
        rc, out = ks._git(['rev-parse', 'HEAD'], repos[k])
        if rc == 0:
            heads[k] = out.strip()
    last = st.get('mem_heads') or {}
    # a HEAD git no longer has (history replaced): counted from now on
    base = {k: last[k] for k in heads if last.get(k) and last[k] != heads[k]
            and ks._git(['cat-file', '-e', last[k] + '^{commit}'], repos[k])[0] == 0}
    now = {**last, **heads}
    log = ks.touched_files(repos).commits
    logs = {k: log(k, base[k], heads[k]) for k in base}
    changed = _changed(repos, base, heads)
    found = {}
    for n, d in deps.items() if base and None not in logs.values() else ():
        files = {} if n in moved else changed(d.watch, logs)
        if files:
            found[n] = files
    # the changed lines are read once for all of them: hundreds of prompts watch the same few files
    lines = ks._changed_lines({'watch': sorted({w for n in found for w in deps[n].watch})}, repos, heads, base) \
        if found else []
    if None in logs.values() or lines is None:      # git can't tell: the next pass looks at the same commits again
        now.update(base)
        found = {}
    for n, files in found.items():
        d = deps[n]
        mine = [r for r in lines if r[1] in files.get(r[0], ())]
        k, fs = sorted(files.items())[0]
        rows = [h for h, touched in logs[k] if fs & set(touched)]
        sha, day, subj = (rows[-1].split(' ', 2) + ['', ''])[:3]       # the oldest one
        why = (f'{len(rows)} commit(s) on {", ".join(f"{k}:{f}" for f in sorted(fs)[:3])} since the last pass: '
               f'first {sha} {day} "{subj[:50]}"')
        names = {*ks.entry_names(d.text), *d.named}
        hit = ks.names_hit(sorted(names), mine, repos, heads, d.named)
        if hit or not names and not is_program(n):      # a rule that names nothing: as an entry that does
            moved[n] = ks.with_names(why, hit) if hit else why
    st['mem_heads'] = now
    return moved


def _changed(repos, base, heads):
    """-> changed(watch, logs): {repo: the files that moved the prompt between the two HEADs}: a watched file or one in
    a watched folder; with `#symbol` only when that symbol's text differs (one found on neither side: by its file, as
    for a knowledge entry, knowstale._symbol_moved). The two ends are compared, not each commit: a pass after a long
    review covers dozens. A file of the engine in which only words of prompts changed is no change of the code (it is
    one of the text, _sig), so correcting one prompt does not call up the others of its file."""
    from . import knowstale as ks
    memo = {}

    def words_only(k, f):
        if repos[k] != repos.get(ENGINE) or not f.startswith(tuple(s + '/' for s in promptscan.SOURCES)) \
                or not f.endswith(('.py', '.json')):
            return False
        if f not in memo:
            (a, before), (b, after) = (ks._git(['show', f'{h[k]}:{f}'], repos[k]) for h in (base, heads))
            memo[f] = a == 0 and b == 0 and promptscan.only_text(f, before, after)
        return memo[f]

    def differs(k, f, sym):
        before, after = (ks._symbol_at(repos[k], h[k], f, sym) for h in (base, heads))
        return before is None and after is None or before != after

    def changed(watch, logs):
        out = {}
        for k, path, sym, _ in ks._roles({'watch': watch}, repos):
            for f in {f for _, fs in logs.get(k) or () for f in fs if ks._under(f, path)}:
                if (not sym or differs(k, f, sym)) and not words_only(k, f):
                    out.setdefault(k, set()).add(f)
        return out
    return changed


MODEL_DAYS = 30         # a model is in use when an instance started on it in the last MODEL_DAYS days
MODELS_EVERY = 3600.0   # the other families' boards are asked which models they ran at most this often
PEERS_WAIT = 6 * 3600.0     # a family that never answered holds the shared rules' first review back this long


def look_models(family, repo_map, items, now, st):
    """Bring state 'models' up to date: `use` {'own': this family's models in use, 'all': every family's (only where
    the shared rules are kept)}, `unread` the families whose board did not answer (what they last said stays).
    No 'all' while a family has not answered yet, for PEERS_WAIT at most: after an update the board services come up
    one by one, and each family heard later would call the same rules up again for its models.
    -> the models not gone through yet, as one string for knowstale.gate_key ('' for none)."""
    from ..famcount import models_run, peer_models
    since = now - MODEL_DAYS * 86400
    m = st.setdefault('models', {})
    own = models_run(items, since)
    m['use'] = {'own': sorted(own)}
    if engine_repo(repo_map):
        if now - float(m.get('t') or 0) >= MODELS_EVERY:
            got, m['unread'] = peer_models(family, since)
            m['peers'] = {**{n: p for n, p in (m.get('peers') or {}).items() if n in m['unread']}, **got}
            m['t'] = now
        if now - m.setdefault('asked', now) >= PEERS_WAIT or all(n in m['peers'] for n in m['unread']):
            m['use']['all'] = sorted({*own, *(x for p in m['peers'].values() for x, t in p.items() if t >= since)})
    return ''.join(f'|{k}:{x}' for k, new in sorted(_new_models(st).items()) for x in new)


def _new_models(st):
    m = st.get('models') or {}
    return {k: [x for x in use if x not in ((m.get('seen') or {}).get(k) or ())]
            for k, use in (m.get('use') or {}).items()}


def model_new(deps, st):
    """-> {unit: what its row says of the new models} of the rules and program prompts a model not seen before calls
    up, with those still waiting for a review (state 'mem_model': {unit: the new models})."""
    def scope(n):
        return 'own' if n.startswith('skills/') else 'all'
    ask = {n for n, d in deps.items() if promptclass.needs_review(d.classes)}
    waiting = st['mem_model'] = {n: w for n, w in (st.get('mem_model') or {}).items() if n in ask}
    new, m = _new_models(st), st.get('models') or {}
    for n in ask:
        if new.get(scope(n)):
            waiting[n] = sorted({*waiting.get(n, ()), *new[scope(n)]})
    for k, xs in new.items():
        if xs:
            seen = m.setdefault('seen', {})
            seen[k] = sorted({*(seen.get(k) or ()), *xs})

    def say(n):
        use = ', '.join((m.get('use') or {}).get(scope(n)) or ()) or 'none'
        unread = ', '.join(m.get('unread') or ()) if scope(n) == 'all' else ''
        return (f'{", ".join(waiting[n])} (in use in the last {MODEL_DAYS} days: {use}'
                + (f'; not known for {unread}, whose board did not answer' if unread else '') + ')')
    return {n: say(n) for n in waiting}


def listing(family, repo_map):
    """-> [(unit, watch values or None, text, its class in words)] of everything the review goes through besides
    knowledge/ (`ab plan prompts`)."""
    sigs, lines, deps = units(family, repo_map)
    fs = files(family, repo_map)
    return [(n, deps[n].watch if n in deps else [],
             deps[n].text if n in deps else lines.get(n) or f'(the user decides: {fs.get(n, "")})',
             (promptclass.words(deps[n].classes) or '(no class)') if n in deps else '-') for n in sorted(sigs)]


def unwatched(family):
    """-> the warnings of `ab plan lint` about this family's own rules: no `watch:` line, or a repo nothing maps; no
    `class:` line, or one that does not parse."""
    out, known = [], {k.casefold() for k in kn.repos(family)} | {ENGINE}
    for n, p in _rule_dirs(os.path.join(kn.home(family), 'skills')):
        fm = front_matter(_read(p) or '') or {}
        w = watch_of(fm)
        try:
            if promptclass.parse(fm.get('class')) is None:
                out.append(f'skills/{n}: no `class:` line: say whether it is `interface` (how the program is used), '
                           '`wish` (what the user requires) or `habit` (a mistake models make), one `- <class>: <part>` '
                           'line each for a mixed text; without it every new model calls all of it up for review')
        except ValueError as e:
            out.append(f'skills/{n}: {e}')
        if w is None:
            out.append(f'skills/{n}: no `watch:` line: name the code it depends on (`watch: [<repo>:<path>#<symbol>]`, '
                       'or `watch: none (<why>)`), else a change of that code never calls it up for review')
        out += [f'skills/{n}: watch "{x}" names no repo of this family (`<repo>:<path>`, or `{ENGINE}:<path>` for '
                'brickyard\'s own code): it is never checked'
                for x in w or () if x.partition(':')[0].casefold() not in known or ':' not in x]
    return out


def fingerprint(family, repo_map):
    """-> a hash of the unit files' paths, sizes and mtimes (os.stat only), for knowstale.gate_key: an edit of
    task_plan.md or config.toml moves no HEAD."""
    h = hashlib.sha1()
    for n, p in sorted(files(family, repo_map).items()):
        try:
            s = os.stat(p)
        except OSError:
            continue
        h.update(f'{n}|{s.st_size}|{s.st_mtime_ns}\n'.encode('utf-8'))
    return h.hexdigest()[:16]


WHY = 'written or changed since the last pass'


def rows(names, lines, family, repo_map, written, moved, deps, models=None):
    """-> [(listed name, row text)] of the review's memory part, one row per file (the goal/direction lines of
    task_plan.md go under one row, each quoted). written: those whose text changed; moved {unit: why}, deps:
    code_moved; models {unit: which}: model_new."""
    fs, models = files(family, repo_map), models or {}

    def why(n):
        d = deps.get(n)
        out = '; '.join(([WHY] if n in written else [])
                        + ([f'its text did not change, the code it depends on did: {moved[n]}'
                            if n not in written else f'its code changed too: {moved[n]}'] if n in moved else [])
                        + ([f'a model runs that did not run before: {models[n]}'] if n in models else []))
        if d and d.watch is None:
            out += '; it has no `watch:` line: add one that names the code it depends on'
        if d and d.classes:
            out += f'; class: {promptclass.words(d.classes)}'
        elif d and is_program(n):
            out += '; class: not said' if n in models else ''
        elif d:
            out += '; it has no `class:` line: add one'
        return out + (f'; stale_if: {d.stale_if}' if d and d.stale_if else '')
    out = []
    plan = [lines[n] for n in names if n.startswith('task_plan.md#') and n in lines]
    if plan:
        quoted = '\n'.join(f'    > {ln}' for ln in plan)
        out.append(('task_plan.md', f'{len(plan)} Goal / Direction line{"s" if len(plan) > 1 else ""} {WHY} '
                                    f'(the user decides; {fs["task_plan.md"]}):\n{quoted}'))
    for n in names:
        if n.startswith('task_plan.md#'):
            continue
        p = fs.get(n, '').replace('\\', '/')
        if n.startswith('skills/'):
            what = f'this plan\'s rule, {why(n)} ({p}, the repository of knowledge/: change it in place)'
        elif n.startswith('actionrules/'):
            what = f'a rule every family shares, {why(n)} (brickyard code {p}: a change is a card to brickyard)'
        elif is_program(n):
            what = f'a prompt the program puts together, {why(n)} (brickyard code: a change is a card to brickyard)'
        elif n == PREFS:
            what = f'the user\'s preferences ([user] of {p}), {WHY} (the user decides)'
        else:
            what = f'this family\'s config, {WHY} ({p}; the user decides)'
        out.append((n, what))
    return out


def section(mem_rows):
    """The review's part for the memory that is not knowledge/ (mem_rows: rows())."""
    lines = '\n'.join(f'- memory: {n}: {what}' for n, what in mem_rows)
    return (f'Other memory to go through, keep / rewrite / delete (R13573: the same pass, for the goal, direction, '
            f'rules, the prompts the program puts together, preferences and configs; called up because their text or '
            f'the code they depend on changed, or a model runs that did not run before):\n\n{lines}\n\n'
            'Go through each one unit by unit (a rule one by one, a goal/direction line one by one, a config entry by '
            'entry), sentence by sentence, as above: a sentence stays only when there is a clear moment that calls '
            'on it and nothing else already says it. A line or rule the user just wrote or answered (git log names '
            'a user item) is kept. Then:\n'
            '- called up by its code: look at what changed (`git -C <repo> log -p <the commit named>^.. -- <path>`), '
            'then check each sentence against the code as it is now, and its `stale_if` first: the condition is met '
            '-> delete the rule; the condition itself names something that is gone -> correct it. `watch:` names the '
            'wrong code -> correct that line.\n'
            '- called up by a new model (R17209): by the class of each part, which its row names. `habit` (it makes up '
            'for a mistake models make): for every model the row says is in use, not only the new one, ask whether it '
            'would still make that mistake without the sentence; delete it only when none would; not sure, or a '
            'board did not answer -> keep it. `wish` (what the user requires): the meaning stays as it is; look only '
            'whether fewer words, without emphasis or urging, say the same. `interface` (how the program is used): '
            'not looked at for a model. No class given: judge which one each sentence is, then the same.\n'
            '- no `class:` line in a rule: add it. `class: interface`, `class: wish` or `class: habit`; a text of '
            'several classes has under `class:` one line `  - <class>: <which part>` for each.\n'
            '- an important requirement that only words hold up (nothing in the program refuses or checks it when an '
            'instance does not follow it), and a program could tell for certain that it was broken: ask the user '
            'whether to make it a check in the program, one question card per requirement (`ab post --to user --kind '
            'request --needs-changes`): what is required, what happens now when it is ignored, what the check would look '
            'at and refuse; options: make the check / leave it as words. Not when a program can only guess, '
            'and not what the user was asked already (`ab list` has the cards). Keep the words meanwhile and name the '
            'card in that memory\'s line of the result.\n'
            '- a rule (skills/, actionrules/) or a program prompt (`<file>#<symbol>`; `ab plan prompts <plan> --text` '
            'prints each): it misfires (fires at moments it does not fit) or repeats another '
            'rule, the code or docs -> delete it (or the sentence) yourself, no question to the user (R13323, '
            'R13340); a rule with no clear moment that calls on it -> rewrite it to name that moment, or ask the '
            'user with delete as your pick. No record of how often a rule fired or was followed. A plan rule: '
            'change skills/ and commit it with `ab plan knowledge commit`; a shared rule or a program prompt '
            '(brickyard code): post one card per rule or prompt, `ab post --to brickyard --parent <id> --title ... --body ...` (what is '
            'wrong, the new text or trigger, the test): it carries this card\'s `modify: prompts`, so its worker '
            'changes the rule, its trigger and the tests itself and the merge queue lands it. In a program '
            'file that card may rewrite or empty the words of a prompt, not the code around them; '
            'the code it depends on is listed in `src/brickyard/prompt_index.json`.\n'
            '- a goal / direction line, the preferences, guardrails.json or approval.json: only the user decides '
            '(R13315; dropping an approval class widens permissions): out of date or of no use -> one question card '
            'to the user (`ab post --to user --kind request`) with each line and the rewrite or delete you propose; '
            'change nothing yourself. A goal/direction line that says how it is done now or how far it got belongs '
            'in a knowledge entry with an anchor: propose moving it.\n'
            'In the result write one line per listed memory, its name first (`task_plan.md`, `skills/<k>/<t>`, '
            '`actionrules/<k>/<t>`, `<file>#<symbol>`, `user-prefs`, `guardrails.json`, `approval.json`): '
            '`<name>: keep | rewrite | delete | asked <card id> — <reason>`.')
