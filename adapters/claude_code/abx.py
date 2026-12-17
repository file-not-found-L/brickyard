"""Run an brickyard module with the Claude Code adapter's identity config, no install needed.

    python <repo>/adapters/claude_code/abx.py ab       <ab args>        (= the `ab` CLI)
    python <repo>/adapters/claude_code/abx.py handoff  <handoff args>

Sets PYTHONPATH-equivalent and AB_CONFIG (adapter config.toml: instance = oldest id of this
conversation's session chain, plan = the armed plan) unless already set. Without the planning setup's
scripts it sets AB_PLAN_DIR / AB_INSTANCE itself (session_resolve.py: $AB_DEFAULT_PLAN_DIR or the one board
family above the cwd, a registered daemon instance's own plan; the session id). Also sets AB_CMD so that
rendered briefs name a command that works in a fresh session without `ab` on PATH.
"""
import os
import runpy
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
MODULES = {'ab': 'brickyard', 'handoff': 'brickyard.handoff'}


def cmd_prefix():
    """Shell-ready command for this shim (forward slashes work in both Bash and PowerShell)."""
    return f'python "{os.path.abspath(__file__).replace(os.sep, "/")}"'


def preset_identity(env=None, cwd=None):
    """Without the planning setup's scripts (a plain Claude Code install, e.g. VS Code), config.toml's commands
    find nothing, so set the plan and instance here (session_resolve.py). Only fills what is unset; the
    daemon's instances already have AB_PLAN_DIR / AB_INSTANCE."""
    env = os.environ if env is None else env
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import session_resolve
    if not env.get('AB_INSTANCE') and not os.path.isfile(session_resolve.CHAIN):
        sid = session_resolve.canonical_instance([], env)
        if sid:
            env['AB_INSTANCE'] = sid
    # with the planning setup installed, config.toml's plan_cmd decides, as the hooks leave it to its resolver
    if not (env.get('AB_PLAN_DIR') or env.get('AB_BOARD')) and not os.path.isfile(session_resolve.PLN_RESOLVE):
        plan = session_resolve.resolve_plan([env.get('CLAUDE_CODE_SESSION_ID', '')], cwd or os.getcwd(), env)
        if plan:
            env['AB_PLAN_DIR'] = plan


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in MODULES:
        print(f'usage: abx.py {{{"|".join(MODULES)}}} ...', file=sys.stderr)
        return 2
    sys.path.insert(0, os.path.join(REPO, 'src'))
    preset_identity()
    os.environ.setdefault('AB_CONFIG', os.path.join(HERE, 'config.toml'))
    os.environ.setdefault('AB_CMD', f'{cmd_prefix()} ab')
    os.environ.setdefault('AB_RULES', os.path.join(HERE, 'rules_interactive.md').replace(os.sep, '/'))
    mod = MODULES[sys.argv[1]]
    sys.argv = [mod] + sys.argv[2:]
    runpy.run_module(mod, run_name='__main__', alter_sys=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
