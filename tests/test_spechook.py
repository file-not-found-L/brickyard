"""R1197 (R1129 = 1B + hook): commit-msg guard on task_plan.md spec sections in the knowledge repo."""
import os
import subprocess

import pytest

from brickyard.board import Board
from brickyard.control import spechook

PLAN = """# Task Plan: x

## Goal
Do the thing.

## Goal Ledger
| Item | Status | Evidence |
|---|---|---|
| a | not started | |

## Current Phase
see dashboard.md

## Direction
- rule one (R1)

## Workloads
| Workload | Kind |
|---|---|
| w | long |

## Phases
### Phase 1
"""


def edit(text, old, new):
    assert old in text
    return text.replace(old, new)


def items():
    return {
        'R10': {'id': 'R10', 'to': 'user', 'from': 'w', 'state': 'done'},     # user answered
        'R11': {'id': 'R11', 'to': 'user', 'from': 'w', 'state': 'open'},     # asked, not answered
        'R12': {'id': 'R12', 'to': 'w', 'from': 'user', 'state': 'open'},     # user wrote it
        'R13': {'id': 'R13', 'to': 'w', 'from': 'w', 'state': 'done'},        # an instance's item
    }


def test_sections_keys_and_fences():
    s = spechook.sections(PLAN + '```\n## Goal\n```\n')
    assert set(s) >= {'', 'goal', 'goal ledger', 'current phase', 'direction', 'workloads', 'phases'}
    assert '## Goal' in s['phases']                      # fenced heading stays in its section
    assert spechook.section_key('Goal Ledger (one row per need)') == 'goal ledger'
    assert spechook.section_key('Workloads') == 'workloads'


@pytest.mark.parametrize('old,new', [('Do the thing.', 'Do another thing.'),
                                     ('- rule one (R1)', '- rule one (R1)\n- rule two'),
                                     ('| w | long |', '| w | script |')])
def test_spec_sections_need_a_user_item(old, new):
    after = edit(PLAN, old, new)
    assert spechook.check(PLAN, after, 'R13: tweak', items())         # instance item only: refused
    assert spechook.check(PLAN, after, 'no ref at all', items())
    assert spechook.check(PLAN, after, 'R11 asked', items())          # asked but not answered
    assert spechook.check(PLAN, after, 'R99 unknown', items())
    assert spechook.check(PLAN, after, 'R10=B: rule', items()) is None
    assert spechook.check(PLAN, after, 'per R12 and R13', items()) is None


def test_leftover_ledger_is_an_ordinary_section():
    """R445: the Goal Ledger was dropped; changing or removing a leftover one needs no citation."""
    after = edit(PLAN, '| a | not started | |', '| a | done | R13, abc123 |')
    assert spechook.check(PLAN, after, 'ledger', items()) is None
    gone = edit(PLAN, '## Goal Ledger\n| Item | Status | Evidence |\n|---|---|---|\n| a | not started | |\n\n', '')
    assert spechook.check(PLAN, gone, 'no ref', items()) is None


def test_principles_are_an_ordinary_section():
    # R2472: nothing reads `## Principles` any more, so a change to a leftover one needs no user item
    after = PLAN.replace('## Goal\n', '## Principles\n- judge by evidence\n\n## Goal\n')
    assert spechook.check(PLAN, after, 'R13: add', items()) is None


def test_other_sections_and_comment_lines():
    after = edit(PLAN, 'see dashboard.md', 'pointer')
    assert spechook.check(PLAN, after, 'whatever', items()) is None
    goal = edit(PLAN, 'Do the thing.', 'Changed.')
    assert spechook.check(PLAN, goal, 'x\n# R10 in a comment line', items())


def test_new_file_counts_as_spec_change():
    assert spechook.check('', PLAN, 'init', items())
    assert spechook.check('', PLAN, 'init (R10)', items()) is None


def _git(repo, *a):
    subprocess.run(['git', '-C', str(repo), *a], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / 'plan'
    r.mkdir()
    _git(r, 'init', '-q', '-b', 'master')
    _git(r, 'config', 'user.email', 't@example.com')
    _git(r, 'config', 'user.name', 't')
    (r / 'task_plan.md').write_text(PLAN, encoding='utf-8', newline='\n')
    _git(r, 'add', 'task_plan.md')
    _git(r, 'commit', '-q', '--no-verify', '-m', 'init')
    b = Board(str(r / '_board'))
    b.ensure()
    q = b.post('request', 'user', 'w', 'which way?')['id']
    b.claim(q, 'user', 'u')
    b.done(q, 'u', 'B')
    mine = b.post('request', 'w', 'w', 'chore')['id']
    assert spechook.install(str(r)) is True
    assert spechook.install(str(r)) is False             # written once, then left alone
    return r, q, mine


def _commit(r, msg):
    return subprocess.run(['git', '-C', str(r), 'commit', '-q', '-m', msg], capture_output=True, text=True)


def test_hook_in_a_real_repo(repo):
    r, user_q, mine = repo
    p = r / 'task_plan.md'
    p.write_text(edit(PLAN, 'Do the thing.', 'Do more.'), encoding='utf-8', newline='\n')
    _git(r, 'add', 'task_plan.md')
    res = _commit(r, f'{mine}: goal')
    assert res.returncode != 0 and 'spechook' in res.stderr
    assert _commit(r, f'{user_q}=B: goal').returncode == 0
    (r / 'findings.md').write_text('x\n', encoding='utf-8')
    _git(r, 'add', 'findings.md')
    assert _commit(r, 'findings, no ref').returncode == 0
    p.write_text(edit(PLAN, 'Do the thing.', 'Do less.'), encoding='utf-8', newline='\n')   # not staged
    only = ['git', '-C', str(r), 'commit', '-q', '-m']
    assert subprocess.run(only + [f'{mine}: x', '--', 'task_plan.md'], capture_output=True).returncode != 0
    assert subprocess.run(only + [f'{user_q}: x', '--', 'task_plan.md'], capture_output=True).returncode == 0


def test_main_without_board_refuses_spec_change(tmp_path, repo):
    r, user_q, _ = repo
    (r / 'task_plan.md').write_text(edit(PLAN, '- rule one (R1)', '- rule'), encoding='utf-8', newline='\n')
    _git(r, 'add', 'task_plan.md')
    msg = tmp_path / 'msg'
    msg.write_text(f'{user_q}: x', encoding='utf-8')
    assert spechook.main([str(msg), '--repo', str(r)]) == 0
    assert spechook.main([str(msg), '--repo', str(r), '--board', str(tmp_path / 'none')]) == 1


def test_main_reads_the_board_through_its_service_only(tmp_path, repo, monkeypatch, capsys):
    """R14986: the hook reads the board through the board service; none: refused with exit 5, the files unread."""
    r, user_q, _ = repo
    (r / 'task_plan.md').write_text(edit(PLAN, '- rule one (R1)', '- rule'), encoding='utf-8', newline='\n')
    _git(r, 'add', 'task_plan.md')
    msg = tmp_path / 'msg'
    msg.write_text(f'{user_q}: x', encoding='utf-8')
    monkeypatch.setenv('AB_BOARD_TRANSPORT', '')
    monkeypatch.setattr(Board, 'events', lambda b: pytest.fail('read the board files'))
    assert spechook.main([str(msg), '--repo', str(r)]) == 5
    assert 'no board service recorded' in capsys.readouterr().err


def test_linked_worktree_reads_the_plan_folders_board(repo, tmp_path):
    """R17650: a spec branch in a worktree of the plan folder has no `_board` of its own."""
    r, user_q, mine = repo
    wt = tmp_path / 'wt'
    _git(r, 'worktree', 'add', '-q', '-b', 'spec', str(wt))
    (wt / 'task_plan.md').write_text(edit(PLAN, 'Do the thing.', 'Do more.'), encoding='utf-8', newline='\n')
    _git(wt, 'add', 'task_plan.md')
    assert _commit(wt, f'{mine}: goal').returncode != 0
    assert _commit(wt, f'{user_q}=B: goal').returncode == 0


def test_install_all_reaches_the_families_beside_it(repo, monkeypatch):
    """R17650: a starting daemon installs it for every family, also one whose own daemon is off; not the archive,
    not a folder that is no repository."""
    r, _, _ = repo
    monkeypatch.delenv('AB_FAMILIES_ROOT', raising=False)
    for name, git in (('other', True), ('_archive', True), ('plain', False)):
        d = r.parent / name
        (d / '_board').mkdir(parents=True)
        (d / '_board' / 'board.jsonl').write_text('', encoding='utf-8')
        (d / 'task_plan.md').write_text(PLAN, encoding='utf-8')
        if git:
            _git(d, 'init', '-q')
    assert [os.path.basename(d) for d in spechook.install_all(str(r))] == ['other']
    assert (r.parent / 'other' / '.git' / 'hooks' / 'commit-msg').is_file()
    assert spechook.install_all(str(r)) == []


def test_moved_install_lets_the_commit_through(repo, tmp_path):
    r, _, mine = repo
    spechook.install(str(r), src=str(tmp_path / 'nowhere'))
    (r / 'task_plan.md').write_text(edit(PLAN, 'Do the thing.', 'Do more.'), encoding='utf-8', newline='\n')
    _git(r, 'add', 'task_plan.md')
    res = _commit(r, f'{mine}: goal')
    assert res.returncode == 0 and 'not checked' in res.stderr


def test_program_edit_passes_but_carries_no_one_elses_spec_edit(repo):
    """R17650: Pause names a card this board does not hold; it still commits, unless the file already held an
    uncommitted Goal edit, which would go in with it."""
    from brickyard.daemon import power
    r, _, _ = repo
    p = r / 'task_plan.md'
    old = p.read_text(encoding='utf-8')
    mine = edit(old, '| w | long |', '| w | script |')
    p.write_text(mine, encoding='utf-8', newline='\n')
    ok, sha, err = power._commit_plan(str(r), 'R2267: pause', old)
    assert ok and sha, err
    sneaked = edit(mine, 'Do the thing.', 'Do less.')
    p.write_text(edit(sneaked, '| w | script |', '| w | long |'), encoding='utf-8', newline='\n')
    ok, _sha, err = power._commit_plan(str(r), 'R2267: pause', sneaked)
    assert not ok


@pytest.mark.parametrize('took_over', [None, '7'])
def test_a_starting_daemon_installs_it(repo, monkeypatch, took_over):
    """R17541: every start of the daemon, also the usual one on new code, which takes over from the process before
    it and so has no cold `startup` tick; a later start finds it as it should be and logs nothing."""
    import argparse
    from brickyard import launcher
    from brickyard.daemon import cli, selfrestart
    r, _, _ = repo
    hook = r / '.git' / 'hooks' / 'commit-msg'
    hook.unlink()
    monkeypatch.setattr(launcher, 'child_of', lambda: 1)

    def stop(*a, **kw):
        raise KeyboardInterrupt
    monkeypatch.setattr(cli, 'tick', stop)
    a = argparse.Namespace(once=False, cmd='run', dry_run=False, interval=1, runtime='fake', runtime_opt=None,
                           raw_argv=['run'], json=False)

    def logged():
        p = r / '_runtime' / 'actions.jsonl'
        return p.read_text(encoding='utf-8').count('spechook_installed') if p.is_file() else 0
    for _ in range(2):
        if took_over:
            monkeypatch.setenv(selfrestart.TAKEOVER_ENV, took_over)
        assert cli.cmd_run(a, str(r)) == 0
        assert hook.is_file() and logged() == 1
