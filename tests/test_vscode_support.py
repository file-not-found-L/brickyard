"""VS Code support (R1540, ported from PR #1): the Claude Code adapter without the planning-with-files scripts, the
hand-off text for the VS Code host, editor variables kept away from headless agents and from what detach.spawn
starts, the CLI bundled with the Claude Code extension for VS Code, `python -m brickyard.ui --detach`, and the console
page inside a VS Code webview."""
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
ADAPTER = os.path.join(REPO, 'adapters', 'claude_code')
sys.path.insert(0, os.path.join(REPO, 'src'))
sys.path.insert(0, ADAPTER)

import abx  # noqa: E402
import rotation_hook  # noqa: E402
import runtime_claude as rc  # noqa: E402
import session_resolve as sr  # noqa: E402
from brickyard import detach  # noqa: E402
from brickyard.board import Board  # noqa: E402
from brickyard.runtime import editor_env  # noqa: E402

HELPER = r'C:\Program Files\Microsoft VS Code\resources\app\extensions\git\dist'
NOWHERE = os.path.join(tempfile.gettempdir(), 'ab-no-such-dir', 'x.py')


def _family(root, name):
    fdir = os.path.join(root, '.planning', name)
    Board(os.path.join(fdir, '_board')).ensure()
    with open(os.path.join(fdir, 'task_plan.md'), 'w', encoding='utf-8') as fh:
        fh.write('# plan\n')
    return fdir


def _plan(root, name):
    d = os.path.join(root, '.planning', name)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, 'task_plan.md'), 'w', encoding='utf-8') as fh:
        fh.write('# plan\n')
    return d


def _register(fdir, iid, workload, archived=False):
    """An instance record as the daemon's registry keeps it (instances.json, or the archive once it ended)."""
    rt = os.path.join(fdir, '_runtime')
    os.makedirs(rt, exist_ok=True)
    rec = {'id': iid, 'workload': workload, 'kind': 'long', 'name': f'fam/{workload}#1', 'state': 'stopped'}
    if archived:
        with open(os.path.join(rt, 'instances_history.jsonl'), 'a', encoding='utf-8') as fh:
            fh.write(json.dumps({'id': 'other', 'workload': 'x', 'predecessor': iid}) + '\n')
            fh.write(json.dumps(rec) + '\n')
    else:
        with open(os.path.join(rt, 'instances.json'), 'w', encoding='utf-8') as fh:
            json.dump({'version': 1, 'instances': {iid: rec}}, fh)


def _transcript(path, used):
    """A transcript whose last assistant message used `used` tokens of a 200k window."""
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write(json.dumps({'type': 'assistant', 'isSidechain': False, 'message': {
            'model': 'claude-opus-4-1', 'usage': {'input_tokens': used, 'cache_read_input_tokens': 0,
                                                  'cache_creation_input_tokens': 0, 'output_tokens': 1}}}) + '\n')
    return path


def _hook_env(home, **extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith(('AB_', 'CLAUDE_CODE', 'CLAUDECODE'))}
    env.update(USERPROFILE=home, HOME=home, PYTHONIOENCODING='utf-8', **extra)
    return env


def _run_hook(script, args, data, env, cwd):
    out = subprocess.run([sys.executable, os.path.join(ADAPTER, script)] + args, input=json.dumps(data).encode('utf-8'),
                         capture_output=True, env=env, cwd=cwd, timeout=60)
    return out.returncode, out.stdout.decode('utf-8').strip()


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        # the machine running the tests may have the planning setup installed: never use it here
        for p in (mock.patch.object(sr, 'CHAIN', NOWHERE), mock.patch.object(sr, 'PLN_RESOLVE', NOWHERE)):
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.tmp.cleanup()


class SessionResolveTests(Tmp):
    def test_one_family_above_the_cwd(self):
        fdir = _family(self.root, 'fam')
        os.makedirs(os.path.join(self.root, '.planning', 'fam--scripts'))   # a workload plan, not a family
        os.makedirs(os.path.join(self.root, '.planning', '_trash', 'old', '_board'))
        sub = os.path.join(self.root, 'src', 'pkg')
        os.makedirs(sub)
        self.assertEqual(sr.find_family(sub), fdir)
        self.assertEqual(sr.resolve_plan([], sub, env={}), fdir)

    def test_two_families_need_the_default(self):
        _family(self.root, 'a')
        b = _family(self.root, 'b')
        self.assertIsNone(sr.find_family(self.root))
        self.assertIsNone(sr.resolve_plan([], self.root, env={}))
        self.assertEqual(sr.resolve_plan([], self.root, env={'AB_DEFAULT_PLAN_DIR': b}), os.path.abspath(b))

    def test_plan_dir_env_wins(self):
        _family(self.root, 'fam')
        env = {'AB_PLAN_DIR': 'X:/daemon/plan', 'AB_DEFAULT_PLAN_DIR': 'Y:/other'}
        self.assertEqual(sr.resolve_plan([], self.root, env=env), 'X:/daemon/plan')

    def test_no_planning_folder(self):
        self.assertIsNone(sr.resolve_plan([], self.root, env={}))

    def test_instance_is_the_session_id_without_the_chain_script(self):
        self.assertEqual(sr.canonical_instance(['', 'sess-9'], env={}), 'sess-9')
        self.assertEqual(sr.canonical_instance([], env={'CLAUDE_CODE_SESSION_ID': 'sess-env'}), 'sess-env')
        self.assertIsNone(sr.canonical_instance([], env={}))

    def test_abx_presets_only_what_is_unset(self):
        fdir = _family(self.root, 'fam')
        env = {'CLAUDE_CODE_SESSION_ID': 'sess-1'}
        abx.preset_identity(env, cwd=self.root)
        self.assertEqual(env['AB_PLAN_DIR'], fdir)
        self.assertEqual(env['AB_INSTANCE'], 'sess-1')
        env = {'CLAUDE_CODE_SESSION_ID': 'sess-1', 'AB_INSTANCE': 'daemon-inst', 'AB_BOARD': 'B'}
        abx.preset_identity(env, cwd=self.root)
        self.assertEqual(env['AB_INSTANCE'], 'daemon-inst')
        self.assertNotIn('AB_PLAN_DIR', env)

    def _installed_resolver(self, resolve):
        """The planning setup's resolver installed, answering with `resolve(ids, cwd)`."""
        stub = os.path.join(self.root, 'scripts', 'pln_resolve.py')
        os.makedirs(os.path.dirname(stub))
        open(stub, 'w').close()
        for p in (mock.patch.object(sr, 'PLN_RESOLVE', stub), mock.patch.object(sr, 'SCRIPTS', os.path.dirname(stub)),
                  mock.patch.dict(sys.modules, {'pln_resolve': types.SimpleNamespace(resolve=resolve)})):
            p.start()
            self.addCleanup(p.stop)

    def test_installed_resolver_answer_is_final(self):
        fdir = _family(self.root, 'fam')
        sub = os.path.join(self.root, 'src')
        os.makedirs(sub)
        env = {'AB_DEFAULT_PLAN_DIR': fdir}
        answers = {'armed': 'P:/armed/plan'}

        def resolve(ids, cwd):
            if 'boom' in ids:
                raise RuntimeError('resolver failed')
            return answers.get(ids[0])
        self._installed_resolver(resolve)
        self.assertEqual(sr.resolve_plan(['armed'], sub, env=env), 'P:/armed/plan')
        # not armed, or the resolver failed: no plan, although a default and a board family above the cwd exist
        self.assertIsNone(sr.resolve_plan(['not-armed'], sub, env=env))
        self.assertIsNone(sr.resolve_plan(['not-armed'], sub, env={}))
        self.assertIsNone(sr.resolve_plan(['boom'], sub, env=env))
        self.assertEqual(sr.resolve_plan(['x'], sub, env={'AB_PLAN_DIR': 'X:/daemon'}), 'X:/daemon')
        # abx leaves the plan to config.toml's plan_cmd (the same resolver), so it agrees with the hooks
        env = {'CLAUDE_CODE_SESSION_ID': 'not-armed', 'AB_DEFAULT_PLAN_DIR': fdir}
        abx.preset_identity(env, cwd=sub)
        self.assertNotIn('AB_PLAN_DIR', env)

    def test_registered_instance_gets_its_own_workload_plan(self):
        fdir = _family(self.root, 'fam')
        scripts = _plan(self.root, 'fam--scripts')
        _register(fdir, 'inst-1', 'scripts')
        self.assertEqual(sr.resolve_plan(['inst-1'], self.root, env={'AB_DEFAULT_PLAN_DIR': fdir}), scripts)
        self.assertEqual(sr.resolve_plan(['', 'inst-1'], self.root, env={}), scripts)   # found from the cwd
        self.assertEqual(sr.resolve_plan(['ad-hoc'], self.root, env={'AB_DEFAULT_PLAN_DIR': fdir}), fdir)
        env = {'CLAUDE_CODE_SESSION_ID': 'inst-1'}
        abx.preset_identity(env, cwd=self.root)
        self.assertEqual(env['AB_PLAN_DIR'], scripts)
        self.assertEqual(env['AB_INSTANCE'], 'inst-1')

    def test_registered_instance_archived_top_or_without_plan(self):
        fdir = _family(self.root, 'fam')
        scripts = _plan(self.root, 'fam--scripts')
        _register(fdir, 'old-1', 'scripts', archived=True)
        self.assertEqual(sr.resolve_plan(['old-1'], self.root, env={'AB_DEFAULT_PLAN_DIR': fdir}), scripts)
        _register(fdir, 'top-1', 'fam')
        self.assertEqual(sr.resolve_plan(['top-1'], self.root, env={'AB_DEFAULT_PLAN_DIR': scripts}), fdir)
        _register(fdir, 'gone-1', 'docs')   # no fam--docs folder: no plan, not the top workload's inbox
        self.assertIsNone(sr.resolve_plan(['gone-1'], self.root, env={'AB_DEFAULT_PLAN_DIR': fdir}))

    def test_session_resolve_has_no_command_line(self):
        self.assertFalse(hasattr(sr, 'main'))


class InboxHookProcessTests(unittest.TestCase):
    """The real hook process in a project with no planning setup: the user profile is an empty folder."""
    def test_prompt_hook_finds_the_family_from_the_cwd(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.realpath(tmp)
            fdir = _family(root, 'fam')
            rid = Board(os.path.join(fdir, '_board')).post('request', 'fam', 'user', 'tidy the docs')['id']
            home = os.path.join(root, 'home')
            os.makedirs(home)
            env = {k: v for k, v in os.environ.items() if not k.startswith(('AB_', 'CLAUDE_CODE'))}
            env.update(USERPROFILE=home, HOME=home, PYTHONIOENCODING='utf-8')
            data = json.dumps({'session_id': 'sess-vs', 'cwd': root, 'transcript_path': ''})
            out = subprocess.run([sys.executable, os.path.join(ADAPTER, 'ab_inbox.py'), '--hook', 'prompt'],
                                 input=data.encode('utf-8'), capture_output=True, env=env, cwd=root, timeout=60)
            text = out.stdout.decode('utf-8')
            self.assertEqual(out.returncode, 0)
            self.assertIn(rid, text)
            self.assertIn('rules:', text)

    def test_unarmed_session_with_the_planning_setup_stays_silent(self):
        """With planning-with-files installed, a session it finds no plan for gets nothing from either hook and
        leaves no trace on the board, even with a workspace default and a board family above the cwd."""
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.realpath(tmp)
            fdir = _family(root, 'fam')
            Board(os.path.join(fdir, '_board')).post('request', 'fam', 'user', 'tidy the docs')
            home = os.path.join(root, 'home')
            os.makedirs(os.path.join(home, '.claude', 'scripts'))
            with open(os.path.join(home, '.claude', 'scripts', 'pln_resolve.py'), 'w', encoding='utf-8') as fh:
                fh.write('def resolve(ids, cwd):\n    return None\n')
            env = _hook_env(home, AB_DEFAULT_PLAN_DIR=fdir, AB_HANDOFF_STATE_DIR=os.path.join(root, 'state'))
            sub = os.path.join(root, 'src')
            os.makedirs(sub)
            tp = _transcript(os.path.join(root, 'sess-u.jsonl'), 180_000)   # 90%
            data = {'session_id': 'sess-u', 'cwd': sub, 'transcript_path': tp, 'hook_event_name': 'UserPromptSubmit'}
            self.assertEqual(_run_hook('ab_inbox.py', ['--hook', 'prompt'], data, env, sub), (0, ''))
            self.assertEqual(_run_hook('rotation_hook.py', ['--hook'], data, env, sub), (0, ''))
            for d in ('alive', 'cursors'):
                self.assertEqual(os.listdir(os.path.join(fdir, '_board', d)), [], d)

    def test_resumed_daemon_instance_sees_its_own_workload(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.realpath(tmp)
            fdir = _family(root, 'fam')
            _plan(root, 'fam--scripts')
            b = Board(os.path.join(fdir, '_board'))
            b.post('request', 'fam', 'user', 'item for the top workload')
            b.post('request', 'scripts', 'user', 'item for scripts')
            _register(fdir, 'inst-9', 'scripts')
            home = os.path.join(root, 'home')
            os.makedirs(home)
            env = _hook_env(home, CLAUDE_CODE_SESSION_ID='inst-9', AB_DEFAULT_PLAN_DIR=fdir, AB_HANDOFF_HOST='vscode')
            rc, text = _run_hook('ab_inbox.py', ['--hook', 'prompt'], {'session_id': 'inst-9', 'cwd': root}, env, root)
            self.assertEqual(rc, 0)
            self.assertIn('item for scripts', text)
            self.assertNotIn('item for the top workload', text)


class HandoffHostTests(Tmp):
    def setUp(self):
        super().setUp()
        self.fdir = _family(self.root, 'fam')
        self._env = os.environ.pop('AB_HANDOFF_HOST', None)

    def tearDown(self):
        os.environ.pop('AB_HANDOFF_HOST', None)
        if self._env is not None:
            os.environ['AB_HANDOFF_HOST'] = self._env
        super().tearDown()

    def test_default_host_keeps_the_session_tools(self):
        text = '\n'.join(rotation_hook.rotation_lines(self.fdir, 86.0, 860_000, 1_000_000))
        self.assertIn('start_session', text)
        self.assertIn('Brief:', text)

    def test_vscode_host_asks_the_user_to_start_the_successor(self):
        os.environ['AB_HANDOFF_HOST'] = 'vscode'
        lines = rotation_hook.rotation_lines(self.fdir, 86.0, 860_000, 1_000_000)
        text = '\n'.join(lines)
        self.assertNotIn('start_session with', text)
        self.assertNotIn('Brief:', text)
        self.assertIn('Brickyard: Start Successor Session', text)
        self.assertIn('handoff --board', text)   # the hand-off record is still written first
        self.assertTrue(lines[-1].startswith('4. Retire'), lines[-1])
        self.assertNotIn('pln_', text)

    def test_vscode_host_is_silent_for_a_plan_without_a_board(self):
        plan = _plan(self.root, 'solo')   # a workspace default whose board was never made or was renamed away
        tp = _transcript(os.path.join(self.root, 't.jsonl'), 180_000)
        state = os.path.join(self.root, 'state')
        os.environ['AB_HANDOFF_HOST'] = 'vscode'
        self.assertEqual(rotation_hook.rotation_lines(plan, 90.0, 180_000, 200_000), [])
        self.assertEqual(rotation_hook.render(tp, plan, ['s1'], state_dir=state), [])
        os.environ.pop('AB_HANDOFF_HOST')   # elsewhere the planning-with-files text stays, as before
        self.assertIn('Skill(planning-with-files)', '\n'.join(rotation_hook.render(tp, plan, ['s1'], state_dir=state)))

    def test_successor_prompt(self):
        text = rotation_hook.successor_prompt(self.fdir)
        self.assertTrue(text.startswith('Background: long-lived workstream `fam`'), text[:80])
        self.assertIn('handoff', text)


class EditorEnvTests(unittest.TestCase):
    def test_editor_variables_do_not_reach_an_agent(self):
        env = {'PATH': 'p', 'AB_ACCOUNTS': 'off', 'VSCODE_GIT_IPC_HANDLE': r'\\.\pipe\vscode-git',
               'VSCODE_IPC_HOOK_CLI': 'x', 'ELECTRON_RUN_AS_NODE': '1', 'CLAUDE_CODE_SSE_PORT': '1234',
               'AB_ACCOUNT': 'someone', 'GIT_ASKPASS': HELPER + r'\askpass.sh',
               'TERM_PROGRAM': 'vscode', 'TERM_PROGRAM_VERSION': '1.147.0'}
        with mock.patch.dict(os.environ, env, clear=True):
            kept = rc.ClaudeRuntime(dry_run=True, git_bash=False).child_env({})
        for k in ('VSCODE_GIT_IPC_HANDLE', 'VSCODE_IPC_HOOK_CLI', 'ELECTRON_RUN_AS_NODE', 'CLAUDE_CODE_SSE_PORT',
                  'AB_ACCOUNT', 'GIT_ASKPASS', 'TERM_PROGRAM', 'TERM_PROGRAM_VERSION'):
            self.assertNotIn(k, kept)
        self.assertEqual(kept['PATH'], 'p')

    def test_users_own_askpass_and_terminal_stay(self):
        env = {'PATH': 'p', 'AB_ACCOUNTS': 'off', 'GIT_ASKPASS': r'C:\tools\my-askpass.exe', 'TERM_PROGRAM': 'WezTerm'}
        with mock.patch.dict(os.environ, env, clear=True):
            kept = rc.ClaudeRuntime(dry_run=True, git_bash=False).child_env({})
        self.assertEqual(kept['GIT_ASKPASS'], r'C:\tools\my-askpass.exe')
        self.assertEqual(kept['TERM_PROGRAM'], 'WezTerm')

    def test_core_editor_env(self):
        env = {'PATH': 'p', 'VSCODE_GIT_EDITOR_NODE': 'node', 'ELECTRON_RUN_AS_NODE': '1',
               'ENABLE_IDE_INTEGRATION': '1', 'TERM_PROGRAM': 'vscode', 'TERM_PROGRAM_VERSION': '1.147.0',
               'GIT_ASKPASS': HELPER + r'\askpass.sh', 'GIT_EDITOR': f'"{HELPER}\\git-editor.sh"',
               'MY_SESSION': 'x', 'MY_SESSION_PORT': '1', 'KEEP': 'k'}
        out = editor_env(env, drop=('MY_SESSION',), drop_prefixes=('MY_SESSION_',))
        self.assertEqual(out, {'PATH': 'p', 'GIT_EDITOR': 'true', 'KEEP': 'k'})
        self.assertIn('GIT_ASKPASS', env)   # a copy: the input is untouched
        mine = {'GIT_ASKPASS': '/usr/bin/ksshaskpass', 'GIT_EDITOR': 'nano', 'TERM_PROGRAM': 'iTerm.app'}
        self.assertEqual(editor_env(mine), mine)

    def test_instance_env_wins_over_the_filtered_one(self):
        env = {'PATH': 'p', 'AB_ACCOUNTS': 'off', 'CLAUDECODE': '1', 'CLAUDE_CODE_ENTRYPOINT': 'claude-vscode',
               'CLAUDE_CODE_GIT_BASH_PATH': r'C:\Git\usr\bin\bash.exe', 'GIT_EDITOR': f'"{HELPER}\\git-editor.sh"'}
        with mock.patch.dict(os.environ, env, clear=True):
            kept = rc.ClaudeRuntime(dry_run=True, git_bash=False).child_env({})
            own = rc.ClaudeRuntime(dry_run=True, git_bash=False).child_env({'GIT_EDITOR': 'vim'})
        self.assertEqual(kept['GIT_EDITOR'], 'true')
        self.assertEqual(own['GIT_EDITOR'], 'vim')
        self.assertNotIn('CLAUDECODE', kept)
        self.assertNotIn('CLAUDE_CODE_ENTRYPOINT', kept)
        self.assertEqual(kept['CLAUDE_CODE_GIT_BASH_PATH'], r'C:\Git\usr\bin\bash.exe')

    def test_detached_process_gets_no_editor_variables(self):
        """The daemon / console started by detach.spawn from a VS Code terminal: its own git must not use the
        editor's helpers either."""
        env = {'PATH': 'p', 'AB_INSTANCE': 'sess', 'VSCODE_GIT_IPC_HANDLE': 'x', 'GIT_ASKPASS': HELPER + r'\a.sh',
               'TERM_PROGRAM': 'vscode', 'KEEP': 'k'}
        self.assertEqual(detach.child_env(env, log='L'), {'PATH': 'p', 'KEEP': 'k', detach.LOG_ENV: 'L'})


class FindExeTests(unittest.TestCase):
    def _ext(self, home, ver, rel, mtime, root='.vscode'):
        d = os.path.join(home, root, 'extensions', f'anthropic.claude-code-{ver}-win32-x64')
        p = os.path.join(d, 'resources', *rel)
        os.makedirs(os.path.dirname(p))
        open(p, 'w').close()
        os.utime(p, (mtime, mtime))
        return p

    def test_newest_extension_in_either_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(os.path.realpath(tmp), 'resources', 'me')   # `\resources` in the home path too
            t = time.time()
            self._ext(home, '2.1.99', ('native-binary', 'claude.exe'), t)   # newest mtime, older version
            new = self._ext(home, '2.1.330', ('native-binaries', 'win32-x64', 'claude.exe'), t - 100)
            self._ext(home, '2.0.1000', ('native-binary', 'claude.exe'), t - 50, root='.vscode-insiders')
            self.assertEqual(rc.vscode_extension_exe(home, plat='win32', arch='x64'), new)
            newer = self._ext(home, '2.2.0', ('native-binaries', 'win32-x64', 'claude.exe'), t - 200,
                              root='.vscode-server')
            self.assertEqual(rc.vscode_extension_exe(home, plat='win32', arch='x64'), newer)
            with mock.patch.dict(os.environ, {'LOCALAPPDATA': os.path.join(home, 'none'), 'USERPROFILE': home,
                                              'HOME': home}), \
                    mock.patch('shutil.which', return_value=None):
                os.environ.pop('AB_CLAUDE_EXE', None)
                self.assertEqual(rc.find_exe(), rc.vscode_extension_exe(home))

    def test_npm_shim_gives_the_native_cli(self):   # cmd.exe would read the `|` in --settings as a pipe
        with tempfile.TemporaryDirectory() as tmp:
            d = os.path.realpath(tmp)
            shim = os.path.join(d, 'claude.CMD')
            exe = os.path.join(d, 'node_modules', '@anthropic-ai', 'claude-code', 'bin', 'claude.exe')
            with mock.patch('shutil.which', return_value=shim), mock.patch.dict(os.environ):
                os.environ.pop('AB_CLAUDE_EXE', None)
                self.assertEqual(rc.find_exe(), shim)          # no native binary in the package: as before
                os.makedirs(os.path.dirname(exe))
                open(exe, 'w').close()
                self.assertEqual(rc.find_exe(), exe)
            self.assertIsNone(rc.npm_native_exe(os.path.join(d, 'claude')))   # not a shim

    def test_lookup_order_inside_one_extension(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = os.path.realpath(tmp)
            res = os.path.join(d, 'resources')
            for rel in (('native-binary', 'claude.exe'), ('native-binaries', 'win32-x64', 'claude.exe'),
                        ('native-binaries', 'linux-arm64', 'claude'),
                        ('native-binaries', 'linux-arm64-musl', 'claude')):
                os.makedirs(os.path.join(res, *rel[:-1]), exist_ok=True)
                open(os.path.join(res, *rel), 'w').close()
            nb = os.path.join(res, 'native-binaries')
            self.assertEqual(rc.extension_binary(d, 'win32', 'x64'), os.path.join(nb, 'win32-x64', 'claude.exe'))
            self.assertEqual(rc.extension_binary(d, 'win32', 'arm64'), os.path.join(nb, 'win32-x64', 'claude.exe'))
            self.assertEqual(rc.extension_binary(d, 'linux', 'arm64', musl=False),
                             os.path.join(nb, 'linux-arm64', 'claude'))
            self.assertEqual(rc.extension_binary(d, 'linux', 'arm64', musl=True),
                             os.path.join(nb, 'linux-arm64-musl', 'claude'))
            os.remove(os.path.join(nb, 'win32-x64', 'claude.exe'))
            self.assertEqual(rc.extension_binary(d, 'win32', 'x64'), os.path.join(res, 'native-binary', 'claude.exe'))
            self.assertIsNone(rc.extension_binary(d, 'darwin', 'arm64'))


class DetachConsoleTests(unittest.TestCase):
    def test_detach_starts_the_same_console_without_the_flag(self):
        from brickyard.ui.__main__ import detach_console
        calls = []

        def spawn(argv, log, cwd=None, env=None):
            calls.append((argv, log, cwd, env))
            return 4242, 'test'
        with tempfile.TemporaryDirectory() as tmp:
            fdir = os.path.join(tmp, 'fam')
            pid, how, log = detach_console(fdir, ['--port', '0', '--detach', '--open', '--family-dir', fdir],
                                           spawn=spawn)
        self.assertEqual((pid, how), (4242, 'test'))
        argv, log2, cwd, env = calls[0]
        self.assertEqual(argv[1:], ['-m', 'brickyard.ui', '--port', '0', '--family-dir', fdir])
        self.assertEqual(log, log2)
        self.assertTrue(log.endswith(os.path.join('_runtime', 'console.log')), log)
        self.assertIn(os.path.join(REPO, 'src'), env['PYTHONPATH'].split(os.pathsep))
        self.assertEqual(env['AB_UI_DETACHED'], '1')

    def test_abbreviated_flags_do_not_reach_the_child(self):
        from brickyard.ui.__main__ import _parser, detach_console
        calls = []
        with tempfile.TemporaryDirectory() as tmp:
            argv = ['--det', '--port', '0', '--o', '--no-attach']
            self.assertTrue(_parser().parse_args(argv).detach)   # argparse takes the abbreviation
            detach_console(tmp, argv, spawn=lambda a, log, cwd=None, env=None: calls.append(a) or (1, 'test'))
        child = calls[0][3:]
        self.assertEqual(child, ['--port', '0', '--no-attach', '--family-dir', tmp])
        a = _parser().parse_args(child)
        self.assertFalse(a.detach or a.open)

    def test_a_detached_console_does_not_detach_again(self):
        from brickyard.ui import __main__ as ui

        class Served(Exception):
            pass
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {'AB_UI_DETACHED': '1'}), \
                mock.patch.object(ui, 'detach_console') as dc, \
                mock.patch('brickyard.launcher.supervise', side_effect=Served) as sv, \
                mock.patch('sys.stderr', new_callable=io.StringIO):
            with self.assertRaises(Served):   # went on to run as the console's launcher (R10306-4)
                ui.main(['--family-dir', tmp, '--det', '--no-attach'])
            self.assertNotIn('AB_UI_DETACHED', os.environ)   # not passed on to what the console starts
            command = sv.call_args[0][0]
            self.assertNotIn('--det', command(1)[0])   # a restarted console drops --detach too
        dc.assert_not_called()
        sv.assert_called_once()

    def _detach_open(self, rec, wait=5.0):
        from brickyard.daemon.console import save_record
        from brickyard.ui import __main__ as ui
        with tempfile.TemporaryDirectory() as tmp:
            def fake(fdir, argv):
                if rec:
                    save_record(fdir, dict(rec, started_t=rec.get('started_t', time.time())))
                return 4242, 'test', os.path.join(fdir, '_runtime', 'console.log')
            with mock.patch.object(ui, 'detach_console', side_effect=fake), \
                    mock.patch.object(ui, 'OPEN_WAIT_S', wait), \
                    mock.patch.object(ui.webbrowser, 'open') as wb, \
                    mock.patch('sys.stderr', new_callable=io.StringIO) as err:
                os.environ.pop('AB_UI_DETACHED', None)
                self.assertEqual(ui.main(['--family-dir', tmp, '--detach', '--open']), 0)
        return [c.args[0] for c in wb.call_args_list], err.getvalue()

    def test_detach_open_opens_the_page_once_the_console_listens(self):
        opened, err = self._detach_open({'pid': 4242, 'url': 'http://127.0.0.1:5555/', 'started_t': 1.0})
        self.assertEqual(opened, ['http://127.0.0.1:5555/'])
        # a venv's launcher pid differs from the interpreter's: a record written after the start counts too
        opened, err = self._detach_open({'pid': 777, 'url': 'http://127.0.0.1:5556/'})
        self.assertEqual(opened, ['http://127.0.0.1:5556/'])

    def test_detach_open_says_so_when_no_console_answers(self):
        opened, err = self._detach_open({'pid': 777, 'url': 'http://127.0.0.1:9/', 'started_t': 1.0}, wait=0.3)
        self.assertEqual(opened, [])
        self.assertIn('no page was opened', err)


class EmbeddedConsoleTests(unittest.TestCase):
    """The console in a VS Code webview (?embed=vscode): the webview sandbox blocks confirm / prompt / alert and new
    windows, so the page draws its own dialogs and posts links and copies to the webview around it."""
    @classmethod
    def setUpClass(cls):
        static = os.path.join(REPO, 'src', 'brickyard', 'ui', 'static')
        with open(os.path.join(static, 'app.js'), encoding='utf-8') as fh:
            cls.js = fh.read()
        with open(os.path.join(static, 'index.html'), encoding='utf-8') as fh:
            cls.html = fh.read()

    def test_no_browser_dialog_outside_the_wrappers(self):
        bare = [line for line in self.js.splitlines() if re.search(r'\b(confirm|prompt|alert)\(', line)
                and not line.lstrip().startswith('//') and not re.match(r'function (ask|askText|tell)\(', line)]
        self.assertEqual(bare, [])
        self.assertRegex(self.html, r'<dialog id="ask-dlg"[\s\S]*id="ask-input"[\s\S]*id="ask-ok"')
        # OK / Cancel settle the dialog themselves; a late close event must not cancel the next one
        self.assertIn("$('#ask-ok').addEventListener('click', () => closeAsk(true));", self.js)
        self.assertIn("addEventListener('close', () => { if (!$('#ask-dlg').open) closeAsk(false); });", self.js)

    def test_only_a_vscode_webview_parent_gets_messages(self):
        self.assertIn(r"/^vscode-webview:\/\//.test(a[0])", self.js)
        self.assertIn("const EMBED = PARENT && new URLSearchParams(location.search).get('embed')", self.js)
        self.assertIn('function toFrame(msg) { if (PARENT) window.parent.postMessage(msg, PARENT); }', self.js)
        self.assertNotRegex(self.js, r"postMessage\([^)]*'\*'\)")
        self.assertIn("toFrame({ type: 'brickyard.open', url: a.href })", self.js)
        self.assertIn("toFrame({ type: 'brickyard.copy', text: path })", self.js)


if __name__ == '__main__':
    unittest.main()
