"""Claude Code adapter, interactive sessions: the rolling 85% hand-off trigger (rotation) and the successor notice.

Upstream removed these from handoff_hook.py (R1305); this fork keeps them here for the interactive sessions the
Brickyard extension sets up (vscode branch), so handoff_hook.py stays upstream's (the daemon's --checkpoint).

Hooks get no context %, so it is derived the way handoff_hook.py does it (last_usage / window_for): input +
cache_read + cache_creation tokens of the last main-chain assistant message in the transcript, over the
model's window (CONTEXT_GUARD_WINDOW or AB_HANDOFF_WINDOW overrides).

render(transcript_path, plan_dir, ids)  -> lines for a UserPromptSubmit hook to print.
    Silent ([]) below the threshold, without a plan, with AB_HANDOFF_HOST=vscode when the plan has no board,
    and on any error (fail-open: never blocks).
    At >= threshold (AB_HANDOFF_PCT, default 85; "85,95" = remind again at 95) it prints the
    rotation instruction once per crossing: state file per session in AB_HANDOFF_STATE_DIR
    (default <tmp>/brickyard-rotation). Falling back below the threshold re-arms it.
successor_lines(plan_dir, ids)  -> one line when the workload has a hand-off nobody has read yet.

A script cannot start sessions; the printed lines tell the model in the session to do it
(start_session + detach_session). See rules_interactive.md. Environment: AB_HANDOFF_PCT (default 85, e.g. "85,95"),
AB_HANDOFF_AUTOSTART=1 (rotation pre-authorized), AB_HANDOFF_STATE_DIR, AB_HANDOFF_WINDOW. With AB_HANDOFF_HOST=vscode
(the VS Code extension has no session tools) they tell the model to ask the user to start the successor with the
Brickyard extension, which fills `--successor-prompt` into a new Claude Code tab (docs/vscode.md on the vscode
branch).

Manual check:   python rotation_hook.py <transcript.jsonl> <plan_dir> [session-id]
As a hook:      python rotation_hook.py --hook   (reads the hook JSON on stdin; plan from session_resolve.py:
                $AB_PLAN_DIR, the planning setup's resolver if installed, else $AB_DEFAULT_PLAN_DIR or the
                workspace; prints the lines; always exits 0)
Successor:      python rotation_hook.py --successor-prompt <plan_dir>   (the first message for a successor)
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for _p in (os.path.join(REPO, 'src'), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from handoff_hook import ABX, _posix, last_usage, window_for  # noqa: E402
from brickyard.prompttext import texts  # noqa: E402

TEXT = texts(__file__)

DEFAULT_PCT = (85.0,)
RULES = _posix(os.path.join(HERE, 'rules_interactive.md'))   # R111: the one rules file for interactive sessions


# ---------- context % (same method as handoff_hook.py) ----------
def context_pct(transcript_path):
    """-> (pct, used, window) or None."""
    found = last_usage(transcript_path)
    if not found:
        return None
    used, model = found
    window = window_for(model)
    return used * 100.0 / window, used, window


# ---------- once-per-crossing state ----------
def thresholds():
    raw = os.environ.get('AB_HANDOFF_PCT')
    if not raw:
        return DEFAULT_PCT
    vals = sorted(float(x) for x in raw.split(',') if x.strip())
    return tuple(vals) or DEFAULT_PCT


def _state_path(state_dir, key):
    safe = ''.join(c if c.isalnum() or c in '-_.' else '_' for c in key)[:120] or 'unknown'
    return os.path.join(state_dir, safe + '.json')


def _read_state(path):
    try:
        with open(path, encoding='utf-8') as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _write_state(path, st):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f'{path}.{os.getpid()}.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(st, fh)
        os.replace(tmp, path)
    except OSError:
        pass   # can't remember: worst case the reminder repeats, it never blocks


def crossing(pct, key, levels=None, state_dir=None):
    """-> the threshold level newly crossed (fire now), or None. Updates the state file."""
    levels = tuple(levels or thresholds())
    state_dir = state_dir or os.environ.get('AB_HANDOFF_STATE_DIR') or os.path.join(tempfile.gettempdir(),
                                                                                     'brickyard-rotation')
    path = _state_path(state_dir, key)
    st = _read_state(path)
    fired = float(st.get('fired') or 0)
    above = [lv for lv in levels if pct >= lv]
    top = max(above) if above else 0.0
    if top <= fired:
        if top < fired:          # context went back down (cleared / compacted): re-arm lower levels
            _write_state(path, {'fired': top, 'pct': round(pct, 1)})
        return None
    _write_state(path, {'fired': top, 'pct': round(pct, 1)})
    return top


# ---------- the instruction ----------
def _plan_parts(plan_dir):
    from brickyard.board import Board
    from brickyard.identity import board_for_plan, split_plan_name
    plan_dir = os.path.normpath(os.path.abspath(plan_dir))
    name = os.path.basename(plan_dir)
    family, workload = split_plan_name(name)
    root = os.path.dirname(os.path.dirname(plan_dir))
    board = Board(board_for_plan(plan_dir))
    return name, family, workload, root, board


def _autostart():
    return (os.environ.get('AB_HANDOFF_AUTOSTART') or '').strip().lower() in ('1', 'true', 'yes', 'on')


def _host():
    """AB_HANDOFF_HOST: `vscode` = the session runs in the VS Code extension, which has no start_session /
    detach_session tools; the user starts the successor with the Brickyard extension (vscode branch)."""
    return (os.environ.get('AB_HANDOFF_HOST') or '').strip().lower()


def background_line(plan_dir, pct=None):
    name, family, workload, root, board = _plan_parts(plan_dir)
    return TEXT('background', workload=workload, family=family, plan=_posix(plan_dir),
                pct=f'{pct:.0f}' if pct is not None else '', board=_posix(board.root) if board.exists() else '')


def successor_prompt(plan_dir):
    """The first message of a successor session started by hand (VS Code: `Brickyard: Start Successor
    Session` fills it into a new Claude Code tab): the Background line and the Brief."""
    has_board = _plan_parts(plan_dir)[4].exists()
    return background_line(plan_dir) + '\n\n' + successor_brief(plan_dir, has_board)


def successor_brief(plan_dir, has_board):
    from brickyard.handoff import successor_brief as core_brief
    name, family, workload, root, board = _plan_parts(plan_dir)
    pd = _posix(plan_dir)
    work = TEXT('work', root=_posix(root))
    if has_board:
        # Board plans use the daemon's setup and coordination rules.
        setup = [work, TEXT('board-setup')]
        return core_brief(workload, _posix(board.root), pd, f'{ABX} ab', f'{ABX} handoff', setup, RULES)
    return TEXT('plan-brief', workload=workload, work=work, name=name, plan=pd)


def rotation_lines(plan_dir, pct, used, window):
    name, family, workload, root, board = _plan_parts(plan_dir)
    has_board = board.exists()
    if _host() == 'vscode' and not has_board:
        return []   # no planning scripts there, and the extension starts successors only for a board family
    pd = _posix(plan_dir)
    out = [TEXT('rotate', pct=f'{pct:.0f}', used=f'{used / 1000:.0f}', window=f'{window / 1000:.0f}',
                workload=workload, name=name)]
    if has_board:
        from brickyard.daemon.briefs import flush_step
        out.append(TEXT('board-flush', flush=flush_step(pd, os.environ.get("AB_PLAN_LINT"))))
        out.append(TEXT('board-write', abx=ABX, board=_posix(board.root), workload=workload, plan=pd))
    else:
        out.append(TEXT('plan-flush', plan=pd))
    n = len(out)  # the opening context line is unnumbered
    if _host() == 'vscode':
        # No session tools in this host: the user opens the successor tab.
        out.append(TEXT('vscode-start', n=n, workload=workload))
        out.append(TEXT('vscode-retire', n=n + 1))
        return out
    auto = _autostart()
    out.append(TEXT('start', n=n, init='user_asked' if auto else 'own_initiative', auto=auto,
                    family=family, workload=workload))
    out.append(TEXT('retire', n=n + 1, board=has_board, workload=workload))
    out.append(background_line(plan_dir, pct))
    out.append(TEXT('brief-title'))
    out += ['  ' + ln if ln else '' for ln in successor_brief(plan_dir, has_board).splitlines()]
    return out


def _ownership(plan_dir, ids):
    """-> (already_handed_off, daemon_managed_self, other_live_instance_id) for this session's workload."""
    import json
    ids = {i for i in ids if i}
    name, family, workload, root, board = _plan_parts(plan_dir)
    handed = False
    if board.exists():
        for e in board.events():
            if e.get('op') == 'post' and e.get('kind') == 'notice' and e.get('type') == 'handoff' \
                    and e.get('instance') in ids:
                handed = True
    reg_path = os.path.join(os.path.dirname(board.root), '_runtime', 'instances.json')
    self_managed, other = False, None
    try:
        with open(reg_path, encoding='utf-8') as fh:
            inst = (json.load(fh) or {}).get('instances', {})
    except (OSError, ValueError):
        inst = {}
    for iid, rec in inst.items():
        if rec.get('workload', (rec.get('name') or '').split('/')[-1].split('#')[0]) != workload:
            continue
        if iid in ids:
            self_managed = True
        elif rec.get('state') in ('active', 'starting', 'running', 'idle'):
            other = iid
    return handed, self_managed, other


def render(transcript_path, plan_dir, ids=(), levels=None, state_dir=None):
    """Rotation instruction once per threshold crossing; [] otherwise. Never raises.

    Guards (bug report 2026-11-18: an already-handed-off session was told to start a successor while a
    daemon instance owned the workload): no rotation for a session that already posted its hand-off or
    whose workload is run by another live daemon instance; a daemon-managed instance only writes the
    hand-off and ends its turn, because the daemon starts the successor."""
    try:
        if not transcript_path or not plan_dir or not os.path.isfile(os.path.join(plan_dir, 'task_plan.md')):
            return []
        if _host() == 'vscode' and not _plan_parts(plan_dir)[4].exists():
            return []   # as rotation_lines, but before crossing() records the level
        got = context_pct(transcript_path)
        if not got:
            return []
        pct, used, window = got
        key = next((i for i in ids if i), None) or os.path.splitext(os.path.basename(transcript_path))[0]
        if crossing(pct, key, levels, state_dir) is None:
            return []
        handed, self_managed, other = _ownership(plan_dir, list(ids) + [key])
        workload = _plan_parts(plan_dir)[2]
        if handed or other:
            return [TEXT('not-rotating', workload=workload, other=other)]
        lines = rotation_lines(plan_dir, pct, used, window)
        if self_managed:   # header, flush, hand-off; the daemon does the rest
            keep = lines[:3] if _plan_parts(plan_dir)[4].exists() else lines[:2]
            return keep + [TEXT('daemon-retire')]
        return lines
    except Exception:
        return []


def successor_lines(plan_dir, ids=()):
    """One line when this workload has a hand-off its workload hasn't read yet. Never raises."""
    try:
        from brickyard.handoff import latest_handoff
        name, family, workload, root, board = _plan_parts(plan_dir)
        if not board.exists():
            return []
        rec = latest_handoff(board, workload)
        if not rec or workload in rec.get('readers', []) or rec.get('instance') in set(ids):
            return []
        nxt = ' '.join(str(rec.get('next') or rec.get('doing') or '').split())[:100]
        rel = ', '.join(e['id'] for e in rec.get('released') or [])
        hb = f'{ABX} handoff --board "{_posix(board.root)}" --as {workload}'
        return [TEXT('received', id=rec['id'], next=nxt, released=rel, handoff=hb)]
    except Exception:
        return []



def _hook_main():
    data = json.loads(sys.stdin.buffer.read().decode('utf-8'))
    tp = data.get('transcript_path') or ''
    ids = [os.environ.get('CLAUDE_CODE_SESSION_ID', ''), data.get('session_id', ''),
           os.path.splitext(os.path.basename(tp))[0] if tp else '']
    ids = [i for i in ids if i]
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import session_resolve   # $AB_PLAN_DIR, the planning setup's resolver if installed, else the workspace's plan
    plan = session_resolve.resolve_plan(ids, data.get('cwd'))
    if not plan:
        return
    lines = render(tp, plan, ids) or successor_lines(plan, ids)
    if lines:
        print('\n'.join(lines))


if __name__ == '__main__':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    try:
        if len(sys.argv) > 1 and sys.argv[1] == '--hook':
            _hook_main()
        elif len(sys.argv) > 2 and sys.argv[1] == '--successor-prompt':
            print(successor_prompt(sys.argv[2]))
        elif len(sys.argv) >= 3:
            print('\n'.join(render(sys.argv[1], sys.argv[2], sys.argv[3:])))
    except Exception:
        pass
    sys.exit(0)
