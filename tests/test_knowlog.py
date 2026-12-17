"""brickyard/knowlog.py (R17953): who changed a knowledge entry and its last check, read from git."""
import json
import os
import subprocess

from brickyard import knowlog


def _git(d, *a, t=None):
    env = dict(os.environ, **({'GIT_AUTHOR_DATE': f'@{t} +0000', 'GIT_COMMITTER_DATE': f'@{t} +0000'} if t else {}))
    p = subprocess.run(['git', '-C', str(d), *a], capture_output=True, text=True, env=env)
    assert p.returncode == 0, p.stdout + p.stderr
    return p.stdout.strip()


def _repo(tmp_path):
    d = tmp_path / 'home'
    (d / 'knowledge').mkdir(parents=True)
    _git(d, 'init', '-q', '-b', 'master')
    _git(d, 'config', 'user.email', 't@t')
    _git(d, 'config', 'user.name', 't')
    return d


def _put(d, name, text, msg):
    (d / 'knowledge' / name).write_text(text, encoding='utf-8')
    _git(d, 'add', '-A')
    _git(d, 'commit', '-q', '-m', msg)


def test_ids_come_from_the_start_of_the_subject_and_follow_a_rename(tmp_path):
    d = _repo(tmp_path)
    assert knowlog.read(str(d)) == {}                                   # no commit yet
    _put(d, 'a.md', 'one\ntwo\nthree\n', 'R1, R2: new (as R99 asked)')
    _put(d, 'b.md', 'x\n', 'typo')
    assert knowlog.record(str(d), 'R3: checked', [('a.md', 'abc1234', []), ('b.md', '1.0 (tool)', ['R8'])])[0]
    _git(d, 'mv', 'knowledge/a.md', 'knowledge/c.md')
    _git(d, 'commit', '-q', '-m', 'R4: renamed')
    got = knowlog.read(str(d))
    assert got['c.md']['ids'] == ['R1', 'R2', 'R4'] and got['c.md']['as_of'] == 'abc1234' and 'a.md' not in got
    assert got['b.md']['ids'] == ['R8'] and got['b.md']['as_of'] == '1.0 (tool)'
    _git(d, 'rm', '-q', 'knowledge/c.md')
    _git(d, 'commit', '-q', '-m', 'R5: gone')
    assert 'c.md' not in knowlog.read(str(d))


def test_only_new_commits_are_read_and_a_replaced_history_is_read_again(tmp_path, monkeypatch):
    d = _repo(tmp_path)
    _put(d, 'a.md', '1\n', 'R1: a')
    knowlog.read(str(d))
    knowlog._MEMO.clear()
    _put(d, 'a.md', '2\n', 'R2: a')
    real, logs = knowlog.git, []
    monkeypatch.setattr(knowlog, 'git', lambda kh, a, stdin=None: (a[0] == 'log' and logs.append(a[-1]), real(kh, a, stdin))[1])
    assert knowlog.read(str(d))['a.md']['ids'] == ['R1', 'R2']
    assert len(logs) == 1 and '..' in logs[0]
    cache = d / '.git' / knowlog.CACHE_FILE
    c = json.loads(cache.read_text(encoding='utf-8'))
    cache.write_text(json.dumps(dict(c, head='0' * 40)), encoding='utf-8')
    knowlog._MEMO.clear()
    assert knowlog.read(str(d))['a.md']['ids'] == ['R1', 'R2']


def test_the_newest_check_counts_whatever_order_branches_merge_in(tmp_path):
    d = _repo(tmp_path)
    _put(d, 'a.md', '1\n', 'R1: a')
    msg = 'x\n\nKnowledge-check: a.md | {}'
    _git(d, 'checkout', '-q', '-b', 'old')
    _git(d, 'commit', '-q', '--allow-empty', '-m', msg.format('older'), t=2000000000)
    _git(d, 'checkout', '-q', 'master')
    _git(d, 'commit', '-q', '--allow-empty', '-m', msg.format('newer'), t=2000000100)
    assert knowlog.read(str(d))['a.md']['as_of'] == 'newer'
    _git(d, 'merge', '-q', '--no-ff', '--no-edit', 'old')
    assert knowlog.read(str(d))['a.md']['as_of'] == 'newer'


def test_a_check_leaves_staged_and_changed_files_alone(tmp_path):
    d = _repo(tmp_path)
    _put(d, 'a.md', '1\n', 'R1: a')
    (d / 'staged.txt').write_text('s', encoding='utf-8')
    _git(d, 'add', 'staged.txt')
    (d / 'knowledge' / 'a.md').write_text('2\n', encoding='utf-8')
    assert knowlog.record(str(d), 'R2: checked', [('a.md', 'abc', [])])[0]
    assert _git(d, 'show', '--name-only', '--format=', 'HEAD') == ''
    assert _git(d, 'status', '--porcelain').splitlines() == ['M knowledge/a.md', 'A  staged.txt']


def test_strip():
    t = '---\ntitle: T\nevidence: "R1 (x); R2"\nanchor: a:b\nas_of: 12ab\n---\nevidence: stays in the body\n'
    assert knowlog.strip(t) == ('---\ntitle: T\nanchor: a:b\n---\nevidence: stays in the body\n', '12ab', ['R1', 'R2'])
    assert knowlog.strip('no header\nas_of: x\n') == ('no header\nas_of: x\n', '', [])
    crlf = '---\r\ntitle: 题\r\nevidence: R1（D:/x/r.json）\r\n---\r\n正文\r\n'
    assert knowlog.strip(crlf)[0] == '---\r\ntitle: 题\r\n---\r\n正文\r\n\r\n来源：R1（D:/x/r.json）\r\n'
