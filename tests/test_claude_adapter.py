"""Claude Code adapter: hook-side inbox rendering (no Claude needed)."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, 'src'))
sys.path.insert(0, os.path.join(REPO, 'adapters', 'claude_code'))

import ab_inbox  # noqa: E402
from brickyard.board import Board  # noqa: E402


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.plan = os.path.join(self.tmp.name, '.planning', 'fam--scripts')
        os.makedirs(self.plan)
        self.board = Board(os.path.join(self.tmp.name, '.planning', 'fam', '_board'))

    def tearDown(self):
        self.tmp.cleanup()

    def test_silent_without_board(self):
        self.assertEqual(ab_inbox.render(self.plan, ['sess-1']), [])
        self.assertEqual(ab_inbox.render(self.plan, ['sess-1'], 'posttool'), [])

    def test_prompt_shows_new_work_once_and_rules_pointer_first_time(self):
        rid = self.board.post('request', 'scripts', 'female', 'mirror retry')['id']
        first = ab_inbox.render(self.plan, ['sess-1'])
        self.assertTrue(any(rid in ln and 'new request' in ln for ln in first), first)
        self.assertTrue(any('rules:' in ln for ln in first))
        second = ab_inbox.render(self.plan, ['sess-1'])
        self.assertFalse(any('new request' in ln for ln in second))
        self.assertFalse(any('rules:' in ln for ln in second))
        self.assertTrue(any(f'1 open for scripts: {rid}' in ln for ln in second))

    def test_posttool_only_when_something_new(self):
        self.board.post('notice', 'x', 'y', 'init')
        ab_inbox.render(self.plan, ['sess-2'])
        self.assertEqual(ab_inbox.render(self.plan, ['sess-2'], 'posttool'), [])
        self.board.post('request', 'scripts', 'male', 'new thing')
        out = ab_inbox.render(self.plan, ['sess-2'], 'posttool')
        self.assertTrue(0 < len(out) <= 4 and any('new thing' in ln for ln in out), out)


class R423BriefTests(unittest.TestCase):
    def test_brief_has_the_ways_of_calling_and_env_has_pythonpath(self):
        import runtime_claude as rc
        rt = rc.ClaudeRuntime(dry_run=True, git_bash=False)
        steps = rt.setup_steps('w', 'C:/p/.planning/fam', 'C:/p')
        rule = steps[0]
        for s in ('git -C', 'python -m pytest', 'with Edit', 'C:/p/.planning/fam/_scratch', 'python -c'):
            self.assertIn(s, rule)
        src = os.path.join(rc.REPO, 'src')
        e = rt.child_env({'PYTHONPATH': 'X'})
        self.assertEqual(e['PYTHONPATH'].split(os.pathsep), [src, 'X'])
        e = rt.child_env({'PYTHONPATH': src})
        self.assertEqual(e['PYTHONPATH'], src)


class R429CacheTtlTests(unittest.TestCase):
    KEY = 'CLAUDE_CODE_MESSAGES_PROMPT_CACHE_TTL'

    def test_conversation_cache_ttl_defaults_to_5m_and_the_environment_overrides_it(self):
        from unittest import mock
        import runtime_claude as rc
        rt = rc.ClaudeRuntime(dry_run=True, git_bash=False)
        clean = {k: v for k, v in os.environ.items() if k not in (self.KEY, 'FORCE_PROMPT_CACHING_5M')}
        with mock.patch.dict(os.environ, clean, clear=True):
            e = rt.child_env({})
            self.assertEqual(e[self.KEY], '5m')
            self.assertNotIn('FORCE_PROMPT_CACHING_5M', e)   # that one would move the shared prefix to 5m too
            self.assertEqual(rt.child_env({self.KEY: '1h'})[self.KEY], '1h')
        with mock.patch.dict(os.environ, {self.KEY: '1h'}):   # set in the daemon's environment
            self.assertEqual(rt.child_env({})[self.KEY], '1h')


class R3181RulesPointerTests(unittest.TestCase):
    def test_headless_brief_points_at_no_rules_file(self):   # R111: the brief is complete for headless
        import runtime_claude as rc
        from brickyard.daemon import briefs
        cmds = rc.ClaudeRuntime(dry_run=True, git_bash=False).tool_cmds()
        text = '\n'.join(briefs.headless_rules({'require_approval': []}, cmds, '/b', 'w', '/p'))
        self.assertNotIn('rules_', text)
        self.assertNotIn('Coordination rules', text)
        self.assertFalse(os.path.exists(os.path.join(rc.HERE, 'rules_claude.md')))
        # R1305: no rules file and no $AB_RULES for headless instances; rules_interactive.md is for the
        # interactive sessions the vscode branch's hooks serve
        self.assertIsNone(cmds['rules'])
        self.assertNotIn('AB_RULES', rc.ClaudeRuntime(dry_run=True, git_bash=False).child_env({}))

    def test_interactive_hooks_point_at_rules_interactive(self):
        import ab_inbox
        import rotation_hook
        for rules in (ab_inbox.RULES, rotation_hook.RULES):
            self.assertTrue(rules.endswith('rules_interactive.md'), rules)
            self.assertTrue(os.path.isfile(rules), rules)


class R727ArchiveCmdTests(unittest.TestCase):
    def test_default_archiver_is_the_core_command(self):   # R1519: `ab plan archive`, nothing under ~/.claude
        import runtime_claude as rc
        rt = rc.ClaudeRuntime(dry_run=True, git_bash=False)
        cmd = rt.plan_archive_cmd()
        self.assertEqual(cmd[0], 'python')
        self.assertEqual(cmd[1], rc.ABX)
        self.assertEqual(cmd[2:], ['ab', 'plan', 'archive', '{plan_dir}'])
        self.assertTrue(rt.tool_cmds()['lint'].endswith('abx.py" ab plan lint') or
                        rt.tool_cmds()['lint'].endswith('abx.py ab plan lint'))
        self.assertNotIn('.claude', rt.tool_cmds()['lint'])
        res = rc.ClaudeCode(mode='resident', dry_run=True, git_bash=False)
        self.assertEqual(res.plan_archive_cmd(), cmd)


if __name__ == '__main__':
    unittest.main()
