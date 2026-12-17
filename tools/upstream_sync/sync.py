"""Bring upstream's new commits into this fork without a hand on the keyboard.

  python sync.py run [--config FILE] [--force] [--no-push] [--fresh]   one sync now (what the scheduled task runs)
  python sync.py stop [--config FILE]                        stop a running sync; the next `run` goes on from there
  python sync.py status [--config FILE]                      the last result
  python sync.py install [--config FILE] [--at 12:00]        register the daily Windows scheduled task
  python sync.py uninstall                                   remove it

A run: fetch upstream's branch (config `upstream_branch`, default main) into a separate clone (its remotes cannot push). Nothing new -> done. Otherwise
`claude -p` follows procedure.md in that clone: merge into `standalone`, then into `vscode`, port the VS Code
extension, translate new page text, tests, CHANGELOG, one commit per branch. This script then checks the result on
its own (history, versions, commit titles, conflict markers, native dialogs, page dictionary, the full test
suites) and pushes `main` = upstream, `standalone` and `vscode` in one atomic push. If enabled, the extension's auto-update
picks the new `vscode` up. A failed run pushes nothing; the same upstream commit is not tried again until
upstream moves on (or --force). Every run ends with a Windows notification and a line in sync.log.

Stopped half way (`stop`, a shutdown, the task's time limit): state.json keeps the run (upstream commit, version,
Claude session id, phase). The next `run` leaves the clone as it is and goes on: `claude -p --resume <session>`
while Claude was working, else only the checks and tests again. `run --fresh` drops it and starts over.

Config (JSON: --config, else $AB_SYNC_CONFIG, else sync.json beside this file; see sync.example.json): clone,
state, tmp, origin, upstream, upstream_branch (default main), gh_user, python, claude, npm_cache,
author {name, email}, model.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG = os.environ.get('AB_SYNC_CONFIG') or os.path.join(HERE, 'sync.json')   # sync.json is not committed
TASK = 'agentboard upstream sync'
NO_WINDOW = 0x08000000 if os.name == 'nt' else 0
CLAUDE_TIMEOUT = 4 * 3600
TEST_TIMEOUT = 3600          # npm steps
PYTEST_TIMEOUT = 20 * 60     # the full suite takes about 2 min
VERSION_RE = re.compile(r'^\d+\.\d+\.\d+$')


class Fail(Exception):
    pass


class Stopped(Fail):
    """Cut off half way: the run stays in state.json and the next `run` resumes it."""


# ------------------------------------------------------------------ plumbing
class Ctx:
    def __init__(self, cfg):
        self.cfg = cfg
        self.clone = cfg['clone']
        self.state = cfg['state']
        self.tmp = cfg['tmp']
        self.up = 'upstream/' + (cfg.get('upstream_branch') or 'main')   # upstream's branch, as fetched
        os.makedirs(self.state, exist_ok=True)
        os.makedirs(self.tmp, exist_ok=True)
        self.log_file = os.path.join(self.state, 'sync.log')

    def log(self, msg):
        line = time.strftime('%m-%d %H:%M:%S ') + msg
        print(line, flush=True)
        with open(self.log_file, 'a', encoding='utf-8') as f:
            f.write(line + '\n')

    def env(self):
        """The environment for everything run in the clone: the venv's python first on PATH, the clone's src on
        PYTHONPATH, temp files and the npm cache under _resources, the commit identity."""
        e = dict(os.environ)
        e.pop('ELECTRON_RUN_AS_NODE', None)
        scripts = os.path.dirname(self.cfg['python'])
        e['PATH'] = scripts + os.pathsep + e.get('PATH', '')
        e['PYTHONPATH'] = os.path.join(self.clone, 'src')
        e['PYTHONIOENCODING'] = 'utf-8'
        e['TMP'] = e['TEMP'] = self.tmp
        e['npm_config_cache'] = self.cfg['npm_cache']
        a = self.cfg['author']
        e['GIT_AUTHOR_NAME'] = e['GIT_COMMITTER_NAME'] = a['name']
        e['GIT_AUTHOR_EMAIL'] = e['GIT_COMMITTER_EMAIL'] = a['email']
        e.pop('VIRTUAL_ENV', None)
        return e

    def run(self, args, cwd=None, timeout=600, check=True, env=None):
        p = subprocess.run(args, cwd=cwd or self.clone, capture_output=True, text=True, encoding='utf-8',
                           errors='replace', timeout=timeout, env=env or self.env(), creationflags=NO_WINDOW,
                           stdin=subprocess.DEVNULL)
        if check and p.returncode:
            raise Fail(f'{" ".join(map(str, args[:4]))} … exit {p.returncode}: {(p.stderr or p.stdout).strip()[-800:]}')
        return p

    def cred(self):
        user = self.cfg['gh_user']
        helper = ('!f() { test "$1" = get && echo username=x-access-token && '
                  f'echo "password=$(gh auth token --user {user})"; }}; f')
        return ['-c', 'credential.helper=', '-c', f'credential.helper={helper}']

    def git(self, *args, net=False, check=True, timeout=600):
        return self.run(['git'] + (self.cred() if net else []) + list(args), check=check, timeout=timeout)

    def out(self, *args):
        return self.git(*args).stdout.strip()


def load_config(path):
    with open(path, encoding='utf-8') as f:
        cfg = json.load(f)
    for k in ('clone', 'state', 'tmp', 'origin', 'upstream', 'gh_user', 'python', 'npm_cache', 'author'):
        if not cfg.get(k):
            raise SystemExit(f'{path}: "{k}" is missing')
    cfg.setdefault('model', 'opus')
    if not (cfg.get('claude') and os.path.exists(cfg['claude'])):
        cfg['claude'] = find_claude() or cfg.get('claude') or ''
    return cfg


def find_claude():
    """claude.exe of the npm package beside the `claude` launcher on PATH (a Node update moves the folder)."""
    for name in ('claude.cmd', 'claude'):
        hit = shutil.which(name)
        if hit:
            exe = os.path.join(os.path.dirname(hit), 'node_modules', '@anthropic-ai', 'claude-code', 'bin', 'claude.exe')
            return exe if os.path.exists(exe) else hit
    return None


def notify(title, body):
    """A Windows toast (best effort: nothing happens where it cannot be shown)."""
    if os.name != 'nt':
        return
    ps = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
        "$t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
        "$x = $t.GetElementsByTagName('text');"
        "$x.Item(0).AppendChild($t.CreateTextNode($env:AB_T)) > $null; $x.Item(1).AppendChild($t.CreateTextNode($env:AB_B)) > $null;"
        "$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe';"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($t))")
    try:
        subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', ps], timeout=30,
                       env=dict(os.environ, AB_T=title, AB_B=body[:250]), creationflags=NO_WINDOW,
                       capture_output=True)
    except Exception:
        pass


# ------------------------------------------------------------------ state
def read_state(ctx):
    try:
        with open(os.path.join(ctx.state, 'state.json'), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write_state(ctx, **kw):
    st = read_state(ctx)
    st.update(kw, t=time.strftime('%Y-%m-%d %H:%M:%S'))
    tmp = os.path.join(ctx.state, 'state.json.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(ctx.state, 'state.json'))


def pid_alive(pid):
    if os.name == 'nt':
        out = subprocess.run(['tasklist', '/FI', f'PID eq {pid}', '/NH'], capture_output=True, text=True,
                             creationflags=NO_WINDOW).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


class Lock:
    def __init__(self, ctx):
        self.path = os.path.join(ctx.state, 'sync.lock')

    def __enter__(self):
        try:
            with open(self.path, encoding='utf-8') as f:
                pid = int(f.read().strip() or 0)
            if pid and pid != os.getpid() and pid_alive(pid):
                raise SystemExit(f'another sync runs (pid {pid})')
        except (OSError, ValueError):
            pass
        with open(self.path, 'w', encoding='utf-8') as f:
            f.write(str(os.getpid()))
        return self

    def __exit__(self, *exc):
        try:
            os.remove(self.path)
        except OSError:
            pass


# ------------------------------------------------------------------ steps
def ensure_clone(ctx):
    if not os.path.isdir(os.path.join(ctx.clone, '.git')):
        ctx.log(f'cloning {ctx.cfg["origin"]} into {ctx.clone}')
        os.makedirs(os.path.dirname(ctx.clone), exist_ok=True)
        ctx.run(['git'] + ctx.cred() + ['clone', '--no-checkout', ctx.cfg['origin'], ctx.clone], cwd=ctx.state,
                timeout=1800)
    if ctx.git('remote', check=False).stdout.split().count('upstream') == 0:
        ctx.git('remote', 'add', 'upstream', ctx.cfg['upstream'])
    ctx.git('remote', 'set-url', 'origin', ctx.cfg['origin'])
    ctx.git('remote', 'set-url', 'upstream', ctx.cfg['upstream'])
    # nothing pushes from this clone by its remotes: sync.py pushes to an explicit url after its checks
    ctx.git('remote', 'set-url', '--push', 'origin', 'DISABLED')
    ctx.git('remote', 'set-url', '--push', 'upstream', 'DISABLED')
    ctx.git('config', 'user.name', ctx.cfg['author']['name'])
    ctx.git('config', 'user.email', ctx.cfg['author']['email'])
    ctx.git('config', 'core.autocrlf', 'true')


def reset_clone(ctx):
    """Back to a clean `vscode` = origin/vscode, whatever a failed run left. vscode/node_modules stays."""
    ctx.git('merge', '--abort', check=False)
    ctx.git('reset', '-q', '--hard', check=False)
    ctx.git('checkout', '-q', '-f', '-B', 'vscode', 'origin/vscode')
    ctx.git('clean', '-q', '-fdx', '-e', 'vscode/node_modules')


def npm_ready(ctx):
    """npm ci in vscode/ when node_modules is missing or was installed from another package-lock."""
    vs = os.path.join(ctx.clone, 'vscode')
    lock = ctx.out('rev-parse', 'HEAD:vscode/package-lock.json')
    stamp = os.path.join(vs, 'node_modules', '.ab-sync-lock')
    try:
        with open(stamp, encoding='utf-8') as f:
            if f.read().strip() == lock:
                return
    except OSError:
        pass
    ctx.log('npm ci in vscode/')
    ctx.run(['npm.cmd' if os.name == 'nt' else 'npm', 'ci', '--no-audit', '--no-fund'], cwd=vs, timeout=1800)
    with open(stamp, 'w', encoding='utf-8') as f:
        f.write(lock)


def version_of(ctx, rev, path):
    text = ctx.git('show', f'{rev}:{path}').stdout
    m = (re.search(r'^version\s*=\s*"([^"]+)"', text, re.M) if path.endswith('.toml')
         else re.search(r'"version"\s*:\s*"([^"]+)"', text))
    if not m:
        raise Fail(f'no version in {rev}:{path}')
    return m.group(1)


def vtuple(v):
    return tuple(int(x) for x in v.split('.'))


def next_version(ctx):
    cur = max(version_of(ctx, 'origin/standalone', 'pyproject.toml'),
              version_of(ctx, 'origin/vscode', 'vscode/package.json'), key=vtuple)
    a, b, c = vtuple(cur)
    return cur, f'{a}.{b}.{c + 1}'


def sync_prompt(old, new, upstream, count, version, result, py, resume):
    """Use this script's checkout even when run outside the repo without an installed brickyard."""
    sys.path.insert(0, os.path.abspath(os.path.join(HERE, '..', '..', 'src')))
    try:
        from brickyard.prompttext import texts
    finally:
        sys.path.pop(0)
    TEXT = texts(__file__)
    params = TEXT('parameters', old=old, new=new, upstream=upstream, count=count, version=version,
                  result=result, python=py)
    return TEXT('resume', params=params) if resume else TEXT('start', params=params)


def run_claude(ctx, old, new, count, version, result, session, resume=False):
    """`claude -p` on procedure.md under the session id `session`; resume=True continues that session (a run
    stopped half way: the clone is as it was left)."""
    claude = ctx.cfg['claude']
    if not claude or not os.path.exists(claude):
        raise Fail('claude CLI not found (config "claude")')
    py = ctx.cfg['python'].replace('\\', '/')
    prompt = sync_prompt(old, new, ctx.up, count, version, result, py, resume)
    tools = ['Read', 'Edit', 'Write', 'Glob', 'Grep', 'TodoWrite',
             'Bash(git:*)', 'Bash(npm:*)', 'Bash(npx:*)', 'Bash(node:*)', 'Bash(python:*)', f'Bash({py}:*)',
             'Bash(cd:*)', 'Bash(ls:*)', 'Bash(cat:*)', 'Bash(head:*)', 'Bash(tail:*)', 'Bash(grep:*)',
             'Bash(sed -n:*)', 'Bash(wc:*)', 'Bash(diff:*)', 'Bash(sort:*)', 'Bash(find:*)', 'Bash(echo:*)',
             'Bash(test:*)', 'Bash(mkdir:*)']
    settings = {'includeCoAuthoredBy': False, 'attribution': {'commit': '', 'pr': ''}}
    args = ([claude, '-p', prompt] + (['--resume', session] if resume else ['--session-id', session]) +
            ['--model', ctx.cfg['model'], '--output-format', 'json',
             '--permission-mode', 'acceptEdits', '--settings', json.dumps(settings),
             '--add-dir', ctx.state, '--add-dir', ctx.tmp, '--allowedTools'] + tools)
    ctx.log(f'claude -p ({ctx.cfg["model"]}) for {count} upstream commit(s) -> {version}'
            + (f', resuming session {session}' if resume else f', session {session}'))
    t0 = time.time()
    out_path = os.path.join(ctx.state, 'claude_last.json')
    # files, not pipes: a process a test left behind would keep a pipe open after claude exits
    with open(out_path, 'w', encoding='utf-8') as out, \
            open(os.path.join(ctx.state, 'claude_last.stderr.txt'), 'w', encoding='utf-8') as err:
        p = subprocess.Popen(args, cwd=ctx.clone, env=ctx.env(), stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                             creationflags=NO_WINDOW)
        try:
            code = p.wait(timeout=CLAUDE_TIMEOUT)
        except subprocess.TimeoutExpired:
            kill_tree(p.pid)
            p.wait(timeout=60)
            raise Stopped(f'claude ran past {CLAUDE_TIMEOUT // 3600} h and was stopped (`run` resumes it)')
    with open(out_path, encoding='utf-8', errors='replace') as f:
        stdout = f.read()
    ctx.log(f'claude finished in {(time.time() - t0) / 60:.0f} min, exit {code}' + usage_note(stdout))
    try:
        with open(result, encoding='utf-8') as f:
            res = json.load(f)
    except (OSError, ValueError):
        raise Fail(f'claude wrote no result (exit {p.returncode}); see claude_last.json')
    if not res.get('ok'):
        raise Fail('claude did not finish: ' + '; '.join(map(str, res.get('problems') or ['no reason given'])))
    return res


def usage_note(stdout):
    """`; 157 turns, 102k output tokens, 28.1M cache-read tokens` from the CLI's JSON answer (empty if none)."""
    try:
        j = json.loads(stdout)
    except (TypeError, ValueError):
        return ''
    u = j.get('usage') or {}
    k = lambda n: f'{n / 1e6:.1f}M' if n >= 1e6 else f'{n / 1e3:.0f}k'
    bits = [f'{j.get("num_turns", "?")} turns', f'{k(u.get("output_tokens", 0))} output tokens',
            f'{k(u.get("cache_read_input_tokens", 0))} cache-read tokens']
    if j.get('total_cost_usd') is not None:
        bits.append(f'CLI cost estimate ${j["total_cost_usd"]:.2f}')
    return '; ' + ', '.join(bits)


APP_JS = 'src/brickyard/ui/static/app.js'
NATIVE = re.compile(r'(?<![.\w])(confirm|alert|prompt)\(')


def native_dialogs(text):
    """Lines of app.js that call confirm/alert/prompt directly, other than the three helpers and comments."""
    bad = []
    for i, line in enumerate(text.splitlines(), 1):
        code = line.split('//', 1)[0]
        if NATIVE.search(code) and not re.match(r'\s*function (ask|askText|tell)\(', line):
            bad.append(f'{APP_JS}:{i}')
    return bad


def check(ctx, old, new, version):
    """Everything sync.py verifies on its own before it pushes. -> (sha standalone, sha vscode)."""
    s = ctx.out('rev-parse', 'refs/heads/standalone')
    v = ctx.out('rev-parse', 'refs/heads/vscode')
    anc = lambda a, b: ctx.git('merge-base', '--is-ancestor', a, b, check=False).returncode == 0
    for a, b, why in ((new, s, f'standalone lacks {ctx.up}'), (s, v, 'vscode lacks standalone'),
                      ('origin/standalone', s, 'standalone rewrote origin history'),
                      ('origin/vscode', v, 'vscode rewrote origin history')):
        if not anc(a, b):
            raise Fail(why)
    a = ctx.cfg['author']
    for base, tip in (('origin/standalone', s), ('origin/vscode', v)):
        # this fork's own commits (the merge and any fix): first-parent only, upstream's commits are not ours
        for line in ctx.out('log', '--first-parent', '--format=%H%x09%s%x09%an%x09%ae', f'{base}..{tip}').splitlines():
            sha, subj, an, ae = line.split('\t')
            if subj != version:
                raise Fail(f'commit {sha[:7]} is titled "{subj}", not "{version}"')
            if (an, ae) != (a['name'], a['email']):
                raise Fail(f'commit {sha[:7]} has author {an} <{ae}>')
        body = ctx.out('log', '--first-parent', '--format=%B', f'{base}..{tip}')
        if re.search(r'Co-Authored-By|Generated with', body, re.I):
            raise Fail('a commit message carries an attribution line')
    for rev in ('refs/heads/standalone', 'refs/heads/vscode'):
        if version_of(ctx, rev, 'pyproject.toml') != version:
            raise Fail(f'{rev}: pyproject.toml is not {version}')
        log = ctx.git('show', f'{rev}:CHANGELOG.md').stdout
        top = re.search(r'^## (\S+)', log, re.M)
        if not top or top.group(1) != version:
            raise Fail(f'{rev}: CHANGELOG.md does not start with ## {version}')
        names = ctx.out('ls-tree', '-r', '--name-only', rev).splitlines()
        if any(n.startswith('.brickyard/') or n.startswith('metrics/') for n in names):
            raise Fail(f'{rev}: carries .brickyard/ or a top-level metrics/')
        hits = ctx.git('grep', '-n', '-I', '-E', '^(<<<<<<<|>>>>>>>) ', rev, check=False).stdout.strip()
        if hits:
            raise Fail(f'conflict markers: {hits.splitlines()[0]}')
        bad = native_dialogs(ctx.git('show', f'{rev}:{APP_JS}').stdout)
        if bad:
            raise Fail('native dialogs in the console page: ' + ', '.join(bad[:5]))
        # Upstream moves existing Chinese prose into *.prompts.md. Check only the fork's
        # own additions there, while keeping the previous release as the base everywhere else.
        base = f'origin/{rev.rsplit("/", 1)[1]}'
        added = ctx.git('diff', base, rev, '--', '*.md', ':(exclude)*.prompts.md', 'vscode/i18n',
                        'vscode/l10n', 'vscode/package.nls.zh-cn.json').stdout
        added += ctx.git('diff', new, rev, '--', '*.prompts.md').stdout
        if any(l.startswith('+') and '才' in l for l in added.splitlines()):
            raise Fail(f'{rev}: new text uses 才')
    for f, pat in (('vscode/package.json', r'"version"\s*:\s*"([^"]+)"'),):
        m = re.search(pat, ctx.git('show', f'{v}:{f}').stdout)
        if not m or m.group(1) != version:
            raise Fail(f'{f} is not {version}')
    lock = json.loads(ctx.git('show', f'{v}:vscode/package-lock.json').stdout)
    if lock.get('version') != version or lock.get('packages', {}).get('', {}).get('version') != version:
        raise Fail(f'vscode/package-lock.json is not {version}')
    return s, v


def kill_tree(pid):
    if os.name == 'nt':
        subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'], capture_output=True, creationflags=NO_WINDOW)
    else:
        try:
            os.killpg(pid, 9)
        except OSError:
            pass


def pytest(ctx, args, log):
    """pytest with its output in the file `log` (a pipe would stay open as long as any test's child lives).
    -> (exit code, last line, failed node ids); exit None = it ran past PYTEST_TIMEOUT and its tree was killed
    (upstream's tests have no time limits since R11189: one stuck WMI call holds a worker for good)."""
    with open(log, 'w', encoding='utf-8') as out:
        p = subprocess.Popen([ctx.cfg['python'], '-m', 'pytest'] + args + ['-q', '-p', 'no:cacheprovider'],
                             cwd=ctx.clone, env=ctx.env(), stdin=subprocess.DEVNULL, stdout=out,
                             stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        try:
            code = p.wait(timeout=PYTEST_TIMEOUT)
        except subprocess.TimeoutExpired:
            kill_tree(p.pid)
            p.wait(timeout=60)
            code = None
    with open(log, encoding='utf-8', errors='replace') as f:
        text = f.read()
    lines = text.strip().splitlines()
    failed = sorted(set(re.findall(r'^(?:FAILED|ERROR) (\S+::\S+)', text, re.M)))
    return code, (lines[-1] if lines else ''), failed


def run_pytest(ctx, rev):
    """The full suite; a run that hangs or fails is followed by one rerun of what did not pass (a flaky test,
    a WMI call that never returned). Only what fails twice fails the sync."""
    log = os.path.join(ctx.state, f'pytest_{rev}.log')
    code, last, failed = pytest(ctx, ['tests', '-n', 'auto', '--dist', 'loadgroup'], log)
    ctx.log(f'  {last}' if code is not None else f'  stopped after {PYTEST_TIMEOUT // 60} min (a test hung)')
    if code == 0:
        return
    again = failed if code is not None and failed else ['tests']
    if again == ['tests'] and code is not None:
        raise Fail(f'pytest failed on {rev}: {last} (see {os.path.basename(log)})')
    ctx.log(f'  rerun once: {", ".join(again) if again != ["tests"] else "the whole suite"}')
    log2 = os.path.join(ctx.state, f'pytest_{rev}_rerun.log')
    code, last, failed = pytest(ctx, again + ['-n', 'auto', '--dist', 'loadgroup'] if again == ['tests'] else again,
                                log2)
    ctx.log(f'  rerun: {last}' if code is not None else '  rerun hung as well')
    if code != 0:
        raise Fail(f'pytest failed twice on {rev}: {last or "hung"} (see {os.path.basename(log2)})')
    ctx.log(f'  passed on the rerun (flaky): {", ".join(again)}')


def run_tests(ctx, rev):
    """The full pytest suite on `rev` (and for vscode: page dictionary, npm test, npm run package)."""
    ctx.git('checkout', '-q', '-f', rev)
    ctx.git('clean', '-q', '-fdx', '-e', 'vscode/node_modules')
    for f in os.listdir(ctx.tmp):   # what earlier test runs left in TMP (killed tests do not clean up)
        p = os.path.join(ctx.tmp, f)
        if os.path.isdir(p):
            shutil.rmtree(p, ignore_errors=True)
        else:
            try:
                os.remove(p)
            except OSError:
                pass
    ctx.log(f'pytest on {rev}')
    run_pytest(ctx, rev)
    if rev != 'vscode':
        return
    npm_ready(ctx)
    node = 'node'
    p = ctx.run([node, 'tools/upstream_sync/i18n_missing.js'], check=False)
    if p.returncode:
        raise Fail('page text without a translation or skip entry: ' + p.stdout.strip()[:400])
    npm = 'npm.cmd' if os.name == 'nt' else 'npm'
    vs = os.path.join(ctx.clone, 'vscode')
    for step in (['test'], ['run', 'package']):
        ctx.log(f'npm {" ".join(step)}')
        ctx.run([npm] + step, cwd=vs, timeout=TEST_TIMEOUT)
    for f in os.listdir(vs):
        if f.endswith('.vsix'):
            os.remove(os.path.join(vs, f))


def kill_leftovers(ctx):
    """Processes a test run left behind under this sync's temp folder (a console a test started, say)."""
    if os.name != 'nt':
        return
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and $_.CommandLine.Contains($env:AB_TMP) } "
          "| ForEach-Object { $_.ProcessId }")
    out = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', ps], capture_output=True,
                         text=True, env=dict(os.environ, AB_TMP=os.path.normpath(ctx.tmp)), creationflags=NO_WINDOW)
    for pid in out.stdout.split():
        if pid.isdigit() and int(pid) != os.getpid():
            subprocess.run(['taskkill', '/PID', pid, '/T', '/F'], capture_output=True, creationflags=NO_WINDOW)
            ctx.log(f'stopped leftover process {pid}')


def push(ctx, new, s, v):
    ctx.log('push main, standalone, vscode')
    ctx.git('push', '--atomic', ctx.cfg['origin'], f'{new}:refs/heads/main', f'{s}:refs/heads/standalone',
            f'{v}:refs/heads/vscode', net=True, timeout=600)


# ------------------------------------------------------------------ commands
def cmd_run(ctx, force=False, no_push=False, replay=None, fresh=False):
    with Lock(ctx):
        ensure_clone(ctx)
        ctx.git('fetch', '-q', '--prune', 'origin', net=True, timeout=1200)
        ctx.git('fetch', '-q', 'upstream', ctx.up.split('/', 1)[1], net=True, timeout=1200)
        run = read_state(ctx).get('run')
        if run and fresh:
            ctx.log(f'dropping the interrupted sync to {run.get("version")} (--fresh)')
            write_state(ctx, run=None)
            run = None
        if run:   # stopped half way (sync.py stop, a shutdown): go on from there, same upstream commit and version
            replay = run.get('replay')
            no_push = no_push or bool(replay)
        if replay:   # a test: pretend origin's branches are older (only in this clone; the next fetch undoes it)
            for branch, sha in replay.items():
                ctx.git('update-ref', f'refs/remotes/origin/{branch}', ctx.out('rev-parse', sha))
            ctx.log('replay: ' + ', '.join(f'origin/{b} = {s[:9]}' for b, s in replay.items()))
            force, no_push = True, True
        result = os.path.join(ctx.state, 'result.json')
        if run:
            old, new, count, version = run['old'], run['upstream'], run['count'], run['version']
            ctx.log(f'resuming the sync to {version} ({run["phase"]}), upstream {old[:7]}..{new[:7]}')
            lock = os.path.join(ctx.clone, '.git', 'index.lock')
            if os.path.exists(lock):   # left by a git command that was killed
                os.remove(lock)
        else:
            old = ctx.out('rev-parse', 'origin/main')
            new = ctx.out('rev-parse', ctx.up)
            if old == new and not force:
                ctx.log(f'up to date ({new[:7]})')
                write_state(ctx, last='up to date', upstream=new)
                return 0
            if ctx.git('merge-base', '--is-ancestor', old, new, check=False).returncode:
                raise Fail(f'{ctx.up} {new[:7]} does not contain origin/main {old[:7]}: upstream rewrote history')
            if read_state(ctx).get('failed') == new and not force:
                ctx.log(f'{new[:7]} failed before; waiting for upstream to move on (or --force)')
                return 0
            count = int(ctx.out('rev-list', '--count', f'{old}..{new}'))
            cur, version = next_version(ctx)
            ctx.log(f'upstream {old[:7]}..{new[:7]}: {count} commit(s); {cur} -> {version}')
            reset_clone(ctx)
            if os.path.exists(result):
                os.remove(result)
            run = {'old': old, 'upstream': new, 'count': count, 'version': version, 'session': str(uuid.uuid4()),
                   'phase': 'claude', 'replay': replay, 'started': time.strftime('%Y-%m-%d %H:%M:%S')}
            write_state(ctx, run=run)
        try:
            if run['phase'] == 'claude':
                npm_ready(ctx)
                resume = run.get('claude_started', False)
                run['claude_started'] = True
                write_state(ctx, run=run)
                res = run_claude(ctx, old, new, count, version, result, run['session'], resume=resume)
                run.update(phase='checks', summary=res.get('summary_zh') or '')
                write_state(ctx, run=run)
            s, v = check(ctx, old, new, version)
            run_tests(ctx, 'standalone')
            run_tests(ctx, 'vscode')
        except (Fail, subprocess.TimeoutExpired) as e:
            if not isinstance(e, Stopped):
                write_state(ctx, run=None)   # it ended: the next run starts afresh
            raise
        finally:
            kill_leftovers(ctx)
        summary = run.get('summary') or ''
        if no_push:
            ctx.log(f'checks passed; not pushed (--no-push): standalone {s[:7]}, vscode {v[:7]}')
            write_state(ctx, run=None, last=f'{version} ready, not pushed', upstream=new, failed=None)
            return 0
        push(ctx, new, s, v)
        ctx.log(f'{version} pushed: {summary}')
        write_state(ctx, run=None, last=f'{version} pushed', version=version, upstream=new, failed=None,
                    summary=summary)
        notify(f'Brickyard 已同步到 {version}', summary or f'上游 {count} 个新提交已合入')
        return 0


def cmd_stop(ctx):
    """Stop a running sync (its whole process tree). The next `run` goes on from where it stopped."""
    try:
        with open(os.path.join(ctx.state, 'sync.lock'), encoding='utf-8') as f:
            pid = int(f.read().strip() or 0)
    except (OSError, ValueError):
        pid = 0
    if not pid or not pid_alive(pid):
        print('no sync is running')
        return 0
    subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'], capture_output=True, creationflags=NO_WINDOW)
    kill_leftovers(ctx)
    run = read_state(ctx).get('run') or {}
    ctx.log(f'stopped (pid {pid}); `sync.py run` resumes the sync to {run.get("version", "?")} at {run.get("phase", "?")}')
    return 0


def cmd_status(ctx):
    print(json.dumps(read_state(ctx), ensure_ascii=False, indent=1))
    try:
        with open(ctx.log_file, encoding='utf-8') as f:
            print(''.join(f.readlines()[-15:]), end='')
    except OSError:
        pass
    return 0


def cmd_install(cfg_path, at):
    py = load_config(cfg_path)['python']
    pyw = os.path.join(os.path.dirname(py), 'pythonw.exe')
    ps = ("$a = New-ScheduledTaskAction -Execute $env:AB_PYW -Argument ('\"' + $env:AB_SCRIPT + '\" run --config \"' + $env:AB_CFG + '\"');"
          "$t = New-ScheduledTaskTrigger -Daily -At $env:AB_AT;"
          "$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 6) -MultipleInstances IgnoreNew;"
          f"Register-ScheduledTask -TaskName '{TASK}' -Action $a -Trigger $t -Settings $s -Force "
          "-Description 'Merges upstream brickyard into the Brickyard fork (tools/upstream_sync/sync.py)' | Out-Null;"
          f"Get-ScheduledTask -TaskName '{TASK}' | Select-Object TaskName, State")
    env = dict(os.environ, AB_PYW=pyw, AB_SCRIPT=os.path.abspath(__file__), AB_CFG=os.path.abspath(cfg_path), AB_AT=at)
    p = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', ps], env=env, text=True,
                       capture_output=True)
    print(p.stdout or p.stderr)
    return p.returncode


def cmd_uninstall():
    p = subprocess.run(['schtasks', '/Delete', '/TN', TASK, '/F'], text=True, capture_output=True)
    print(p.stdout or p.stderr)
    return p.returncode


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('cmd', choices=['run', 'stop', 'status', 'install', 'uninstall'])
    ap.add_argument('--config', default=DEFAULT_CONFIG)
    ap.add_argument('--force', action='store_true', help='run even when up to date or after a failure')
    ap.add_argument('--no-push', action='store_true', help='do everything but the push')
    ap.add_argument('--fresh', action='store_true', help='drop an interrupted sync and start over')
    ap.add_argument('--at', default='12:00', help='install: daily start time (HH:MM)')
    ap.add_argument('--replay', metavar='main=REV,standalone=REV,vscode=REV',
                    help='test: start from these origin branches (implies --force --no-push)')
    a = ap.parse_args(argv)
    replay = dict(x.split('=', 1) for x in a.replay.split(',')) if a.replay else None
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    if a.cmd == 'uninstall':
        return cmd_uninstall()
    if a.cmd == 'install':
        return cmd_install(a.config, a.at)
    ctx = Ctx(load_config(a.config))
    if a.cmd == 'status':
        return cmd_status(ctx)
    if a.cmd == 'stop':
        return cmd_stop(ctx)
    try:
        return cmd_run(ctx, a.force, a.no_push, replay, a.fresh)
    except Stopped as e:
        ctx.log(f'STOPPED: {e}')
        notify('Brickyard 上游同步已中断', '下次运行时从中断处继续')
        return 1
    except (Fail, subprocess.TimeoutExpired) as e:
        ctx.log(f'FAILED: {e}')
        if replay:
            return 1
        try:
            write_state(ctx, last='failed', failed=ctx.out('rev-parse', ctx.up), error=str(e)[:1000])
        except Exception:
            write_state(ctx, last='failed', error=str(e)[:1000])
        notify('Brickyard 上游同步失败', f'{str(e)[:180]}（详情见 sync.log）')
        return 1


if __name__ == '__main__':
    sys.exit(main())
