"""tests/metrics/ab_bench.py (R14770; upstream keeps it in tools/): one round runs on a small board copy and times
every command; the source board is not written. No time is asserted (knowledge timing-tests-under-full-suite)."""
import hashlib
import importlib.util
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
_spec = importlib.util.spec_from_file_location('ab_bench', os.path.join(REPO, 'tests', 'metrics', 'ab_bench.py'))
ab_bench = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ab_bench)


def test_percentile_and_median_nearest_rank():
    xs = list(range(1, 11))
    assert ab_bench.percentile(xs, 90) == 9
    assert ab_bench.percentile(xs, 100) == 10
    assert ab_bench.percentile([5], 90) == 5
    assert ab_bench.median([3, 1, 2]) == 2
    assert ab_bench.median([4, 1, 2, 3]) == 2.5


def _digest(d):
    h = hashlib.sha256()
    for name in sorted(os.listdir(d)):
        p = os.path.join(d, name)
        if os.path.isfile(p):
            with open(p, 'rb') as fh:
                h.update(name.encode() + fh.read())
    return h.hexdigest()


def test_one_round_times_every_command_and_leaves_source_alone(tmp_path):
    src = tmp_path / 'fam' / '_board'
    env = dict(os.environ, PYTHONPATH=os.path.join(REPO, 'src'))
    r = subprocess.run([sys.executable, '-m', 'brickyard', '--board', str(src), 'init'], capture_output=True,
                       text=True, env=env, stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stdout + r.stderr
    r = subprocess.run([sys.executable, '-m', 'brickyard', '--board', str(src), '--as', 'brickyard', 'post', '--to',
                        'brickyard', '--title', 'one item', '--touches', '-'], capture_output=True, text=True,
                       encoding='utf-8', env=env, stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stdout + r.stderr
    before = _digest(src)
    res = ab_bench.run(str(src), reps=1, warmup=0, keep_dir=str(tmp_path / 'copy'))
    assert {c: s['n'] for c, s in res['commands'].items()} == {c: 1 for c in ab_bench.COMMANDS}
    assert res['board']['board_jsonl_events'] == 1     # the copy's size before the rounds
    assert _digest(src) == before


def test_service_path_skips_commands_remote_ab_lacks():
    s = ab_bench.summary({'show': [1.0]}, ab_bench.REMOTE_COMMANDS)
    assert s['show']['n'] == 1 and s['list'] == {'n': 0, 'note': 'unsupported'}
    assert s['claim']['note'] == 'unsupported'
