"""Claude Code adapter: surface the board inbox through the planning hooks.

Called as a project hook (`ab_inbox.py --hook prompt|posttool`; docs/setup-claude-code.md, and docs/vscode.md on
the vscode branch) or
through render() from the planning setup's ~/.claude/scripts/pln_hook.py:
    prompt   (UserPromptSubmit): up to 12 lines — new items for my workload, replies
             to my requests, open/held/unread counts; renews my leases. The first time an
             instance sees a board it also gets a one-line pointer to the rules.
    posttool (PostToolUse Write|Edit): only items that arrived since the last check,
             at most 3 lines, so a long autonomous turn still notices new work.
Silent (returns []) when the plan's family has no board, and never raises.
"""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, 'src'))
# R111: an interactive session (this hook's reader) has one rules file: board rules, ingress, rotation.
RULES = os.path.join(REPO, 'adapters', 'claude_code', 'rules_interactive.md').replace('\\', '/')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import session_resolve   # noqa: E402  (plan + instance, with or without planning-with-files)
from brickyard.prompttext import texts  # noqa: E402

TEXT = texts(__file__)


def canonical_instance(ids):
    """Oldest id of this conversation's chain (stable across resume/continue)."""
    return session_resolve.canonical_instance(ids)


def render(plan_dir, ids, mode='prompt'):
    try:
        from brickyard.board import Board
        from brickyard.identity import board_for_plan, split_plan_name
        from brickyard.inbox import compute, get_cursor
        b = Board(board_for_plan(plan_dir))
        if not b.exists():
            return []
        workload = split_plan_name(os.path.basename(os.path.normpath(plan_dir)))[1]
        inst = canonical_instance(ids)
        first = inst is not None and get_cursor(b, inst) == 0
        if mode == 'posttool':
            lines, stats = compute(b, workload, inst, max_lines=4, max_chars=600)
            if not (stats.get('new') or stats.get('replies')):
                return []
            return lines[:4]
        lines, _ = compute(b, workload, inst)
        if first:
            abx = os.path.join(REPO, 'adapters', 'claude_code', 'abx.py').replace('\\', '/')
            lines.append(TEXT('rules', rules=RULES, abx=abx))
        return lines
    except Exception:
        return []


def hook_main(mode):
    """Project-level hook entry: `python ab_inbox.py --hook prompt|posttool` reads the hook JSON on stdin,
    finds this session's plan (session_resolve: $AB_PLAN_DIR, the planning setup's resolver if installed, else
    $AB_DEFAULT_PLAN_DIR or the one board family above the cwd) and prints the board lines. Always exits 0,
    prints nothing on any problem."""
    import json
    try:
        data = json.loads(sys.stdin.buffer.read().decode('utf-8') or '{}')
    except ValueError:
        data = {}
    tp = data.get('transcript_path') or ''
    ids = [os.environ.get('CLAUDE_CODE_SESSION_ID', ''), data.get('session_id', ''),
           os.path.splitext(os.path.basename(tp))[0] if tp else '']
    ids = [i for i in dict.fromkeys(ids) if i]
    plan = session_resolve.resolve_plan(ids, data.get('cwd'))
    if plan:
        lines = render(plan, ids, mode)
        if lines:
            print('\n'.join(lines))


if __name__ == '__main__':   # manual check: ab_inbox.py <plan_dir> <session-id> [prompt|posttool]
    sys.stdout.reconfigure(encoding='utf-8')
    if len(sys.argv) > 1 and sys.argv[1] == '--hook':
        try:
            hook_main(sys.argv[2] if len(sys.argv) > 2 else 'prompt')
        except Exception:
            pass
        sys.exit(0)
    print('\n'.join(render(sys.argv[1], [sys.argv[2]], sys.argv[3] if len(sys.argv) > 3 else 'prompt')))
