"""A member's runner, retired (R14531 / R14574): the daemon's executor does its work now (memberhome, daemon
executor --member; rule in knowledge shared-board-options, this side in member-runner).

The command stays as a shell so a member switches by restarting once, with no new config: `run` starts the
executor's launcher on the same runner.json (same home, same token; memberhome.supervise), `once` one executor tick,
`status` the executor's status.json (memberhome.show_status). `machine <name>` (R16747) prints the config of one more
executor, for another machine, with a token of its own (memberhome.other_machine).

CLI: python -m brickyard.runner [--config PATH] run | once | status | machine <name> [--family-dir DIR]
"""
import argparse
import json
import os
import sys

from .memberhome import CONFIG, MemberError, executor_argv, load_config, other_machine, show_status, supervise


def main(argv=None):
    p = argparse.ArgumentParser(prog='python -m brickyard.runner', description="A member's runner for a shared "
                                'board, now the daemon\'s executor: claims your cards on the host, works them here on '
                                'your own quota.')
    p.add_argument('--config', help=f'JSON config (default {CONFIG})')
    p.add_argument('cmd', nargs='?', default='run', choices=('run', 'once', 'status', 'machine'))
    p.add_argument('name', nargs='?', help='machine: what the other machine is called')
    p.add_argument('--family-dir', help='machine: the family folder here that joined the board (default: the '
                                        'config\'s family_dir)')
    a = p.parse_args(argv)
    if (a.cmd == 'machine') != bool(a.name):
        p.error('machine <name>: the other machine\'s name')
    try:
        if a.cmd == 'machine':
            print(json.dumps(other_machine(a.name, a.config, a.family_dir), indent=1))
            print(f'runner: save this as {CONFIG} on {a.name} (the token is shown only now) and start '
                  '`python -m brickyard.runner run` there', file=sys.stderr)
            return 0
        cfg = load_config(a.config, {})
    except (MemberError, ValueError) as e:
        print(f'runner: {e}', file=sys.stderr)
        return 2
    if a.cmd == 'status':
        return show_status(cfg['home'])
    path = os.path.expanduser(a.config or CONFIG)
    print(f'runner: the runner is now the daemon\'s executor; starting `python -m brickyard.daemon '
          f'{" ".join(executor_argv(path, ["--once"] if a.cmd == "once" else []))}` (same home {cfg["home"]}, '
          'same token)', flush=True)
    if a.cmd == 'once':
        from .daemon.cli import main as daemon_main
        return daemon_main(executor_argv(path, ['--once']))
    return supervise(cfg, executor_argv(path))


if __name__ == '__main__':
    sys.exit(main())
