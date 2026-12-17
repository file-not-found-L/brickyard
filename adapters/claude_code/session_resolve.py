"""Which plan and which instance an interactive Claude Code session is, with or without planning-with-files.

The adapter's hooks and the `abx.py` shim used to need two scripts of the author's planning-with-files setup
(`~/.claude/scripts/pln_resolve.py`, `pln_session_chain.py`). They are still used when present. The plan:

  1. $AB_PLAN_DIR (the daemon sets it for every instance it starts)
  2. with the planning setup installed, its resolver's answer, and nothing else: no armed plan means no plan,
     as before this module existed

Without the planning setup (a plain Claude Code install, e.g. the VS Code extension):

  3. $AB_DEFAULT_PLAN_DIR (what `Brickyard: Set Up Workspace` writes into .claude/settings.local.json)
  4. the cwd and its parents: the first `.planning` folder found with exactly one family that has a board
     (`.planning/<family>/_board/board.jsonl`) gives that family's top plan `.planning/<family>`

In 3 and 4, a session id that the family's daemon registered as an instance (a daemon instance resumed in an
editor tab) gets that instance's own workload plan instead, or no plan when the workload has no plan folder.

The instance id is the oldest id of the session chain if the chain script is installed, else the session id
itself ($CLAUDE_CODE_SESSION_ID, or the id from the hook input).
"""
import json
import os
import subprocess
import sys

SCRIPTS = os.path.join(os.path.expanduser('~'), '.claude', 'scripts')
CHAIN = os.path.join(SCRIPTS, 'pln_session_chain.py')
PLN_RESOLVE = os.path.join(SCRIPTS, 'pln_resolve.py')
MAX_UP = 12   # parent folders searched for `.planning`


def boards_in(planning):
    """-> sorted family dirs under a `.planning` folder that carry a board."""
    try:
        names = sorted(os.listdir(planning))
    except OSError:
        return []
    out = []
    for n in names:
        if '--' in n or n.startswith(('.', '_')):
            continue
        d = os.path.join(planning, n)
        if os.path.isfile(os.path.join(d, '_board', 'board.jsonl')):
            out.append(d)
    return out


def find_family(cwd):
    """-> the one board family above `cwd`, or None (no `.planning`, or several families with a board)."""
    d = os.path.abspath(cwd or os.getcwd())
    for _ in range(MAX_UP):
        p = os.path.join(d, '.planning')
        if os.path.isdir(p):
            fams = boards_in(p)
            if len(fams) == 1:
                return fams[0]
            if fams:
                return None   # ambiguous: $AB_DEFAULT_PLAN_DIR has to say which
        up = os.path.dirname(d)
        if up == d:
            break
        d = up
    return None


def _pln_resolve(ids, cwd):
    if not ids or not os.path.isfile(PLN_RESOLVE):
        return None
    try:
        if SCRIPTS not in sys.path:
            sys.path.insert(0, SCRIPTS)
        import pln_resolve
        return pln_resolve.resolve(ids, cwd)
    except Exception:
        return None


def _registered(runtime, ids):
    """The daemon registry's record of the first of `ids` it knows (instances.json, else the archive
    instances_history.jsonl, last line per id wins). Read directly: importing brickyard.daemon would cost every
    prompt ~75 ms. -> dict or None."""
    try:
        with open(os.path.join(runtime, 'instances.json'), encoding='utf-8') as fh:
            live = (json.load(fh) or {}).get('instances') or {}
        rec = next((live[i] for i in ids if isinstance(live.get(i), dict)), None)
        if rec:
            return rec
    except (OSError, ValueError, AttributeError):
        pass
    try:
        with open(os.path.join(runtime, 'instances_history.jsonl'), 'rb') as fh:
            raw = fh.read()
    except OSError:
        return None
    for iid in ids:
        key, found = iid.encode('utf-8'), None
        if key not in raw:
            continue
        for line in raw.splitlines():
            if key in line:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if isinstance(rec, dict) and rec.get('id') == iid:
                    found = rec
        if found:
            return found
    return None


def registered_plan(plan, ids):
    """`plan` (the workspace default or the one found from the cwd), unless one of `ids` is an instance in its
    family's registry: then that instance's own workload plan, or None when the workload has no plan folder."""
    p = os.path.normpath(os.path.abspath(plan))
    family = os.path.basename(p).split('--', 1)[0]
    fdir = os.path.join(os.path.dirname(p), family)
    runtime = os.path.join(fdir, '_runtime')
    ids = [i for i in dict.fromkeys(ids) if i]
    rec = _registered(runtime, ids) if ids and os.path.isdir(runtime) else None
    wl = rec and (rec.get('workload') or (rec.get('name') or '').split('/')[-1].split('#')[0])
    if not wl:
        return plan
    d = fdir if wl == family else os.path.join(os.path.dirname(fdir), f'{family}--{wl}')
    return d if os.path.isdir(d) else None


def resolve_plan(ids=(), cwd=None, env=None):
    """-> absolute plan dir or None. Never raises."""
    env = os.environ if env is None else env
    try:
        if env.get('AB_PLAN_DIR'):
            return env['AB_PLAN_DIR']
        ids = [i for i in ids if i]
        if os.path.isfile(PLN_RESOLVE):
            return _pln_resolve(ids, cwd)   # its answer is final, None included (upstream behaviour)
        if env.get('AB_DEFAULT_PLAN_DIR'):
            plan = os.path.abspath(env['AB_DEFAULT_PLAN_DIR'])
        else:
            plan = find_family(cwd)
        return registered_plan(plan, ids) if plan else None
    except Exception:
        return None


def canonical_instance(ids, env=None):
    """Oldest id of this conversation's chain (stable across resume) when the chain script is installed, else
    the first id given (or $CLAUDE_CODE_SESSION_ID). -> id or None. Never raises."""
    env = os.environ if env is None else env
    ids = [i for i in ids if i] or [env.get('CLAUDE_CODE_SESSION_ID') or '']
    sid = next((i for i in ids if i), None)
    if not sid:
        return None
    if os.path.isfile(CHAIN):
        try:
            out = subprocess.run([sys.executable, CHAIN, sid], capture_output=True, text=True, timeout=10,
                                 creationflags=0x08000000 if os.name == 'nt' else 0).stdout   # NO_WINDOW
            lines = [x.strip() for x in out.splitlines() if x.strip()]
            if lines:
                return lines[-1]
        except (OSError, subprocess.SubprocessError):
            pass
    return sid
