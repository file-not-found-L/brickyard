"""R14531 (R14507-4): a member's machine runs the daemon's executor (daemon/core_executor.py) for a shared board; this
module is the machine side the runner used to set up (rule in knowledge shared-board-options, host API in
member-runner-api, this side in member-runner).

Config: the runner's JSON file, unchanged (default ~/.brickyard/runner.json, keys in DEFAULTS), so a member who ran
the runner needs no new file. url + token + family may instead come from `family_dir`, a family folder on this
machine that joined the board (members.coordinator).

Layout under `home` (prepare):
  repo/                the code clone (Repo): only from the host's git service (gitserve.remote_url: <url>/git/<family>/
                       code, the member token as a request header, git_env); core.hooksPath pinned on it and its
                       pre-push hook refuses every ref but refs/heads/ab/<id>; the host's pre-receive refuses the rest
                       too. A config file still naming repo / knowledge_repo (the old GitHub setup) is refused.
  <family>/            the executor's family folder: _runtime (registry, briefs, actions) as on the owner's machine
  <family>/.brickyard  the knowledge clone (KnowledgeRepo, /git/<family>/knowledge): knowledge.home of the briefs and
                       the family's approval classes (policy.read_policy_raw); a pull that fails is a problem line, the
                       cards go on with what it has. The runner's old home/knowledge-repo is moved here once.
  remote/executor.json the executor's RemoteBoard settings (url, family, token, member, root); holds the token
  status.json          what the member's console shows (console_status): rewritten after every tick

This machine's own budget (never the host's): runner.json's max_concurrent_turns and usd_per_day are the policy
overrides the executor ticks with (load_policy(..., overrides)); the member's own policy file gives the rest.
The member name is the host's (its cards reply names whose token this is), so RemoteBoard starts the cards
assigned to them."""
import json
import os
import re
import socket
import subprocess
import threading
import time

from . import gitserve, members, memberwork
from .winproc import quiet_kw

CONFIG = os.path.join('~', '.brickyard', 'runner.json')
DEFAULTS = {
    'url': members.PUBLIC_URL,     # the owner's console, as members reach it
    'family': None,                # the board's family name on the host
    'token': None,                 # this member's token (abm_...)
    'family_dir': None,            # or: a family folder here that joined the board (url, token, family)
    'base': None,                  # R11349: null = the code repository's default branch (origin/HEAD); or a name
    'home': os.path.join('~', '.brickyard', 'runner'),   # clones, worktrees, the executor's family folder, status
    'name': None,                  # this machine's name (default: the host name)
    'max_concurrent_turns': 1,
    'usd_per_day': None,           # null: no cap
    'poll_s': 30,
    'hold_s': memberwork.HOLD_MAX_S,   # R10318: ask the host to hold the cards call this long (0: plain polling)
    'heartbeat_s': 120,
    'lease_s': memberwork.MEMBER_LEASE_S,
    'turn_timeout_s': 3600,
    'agent': None,                 # the agent command (brief on stdin); null: Repo.default_agent
    'update_s': 300,               # R10306-1: check the clone for a new master this often when idle (0: never);
                                   # R14214: only until the host names its code sha in a cards reply
}
PRE_PUSH = """#!/bin/sh
# brickyard member machine (R9179): this clone pushes only card branches ab/<id>, never master or another branch
while read local_ref local_sha remote_ref remote_sha; do
  case "$remote_ref" in
    refs/heads/ab/*) ;;
    *) echo "brickyard: refusing to push $remote_ref (only refs/heads/ab/<card id>)" >&2; exit 1;;
  esac
done
exit 0
"""
NOREPLY_RE = re.compile(r'^(\d+\+)?[^@\s]+@users\.noreply\.github\.com$', re.I)   # GitHub's private commit email
PKG_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the folder brickyard is imported from


class MemberError(Exception):
    pass


# ------------------------------------------------------------------ config
def load_config(path=None, override=None):
    path = os.path.expanduser(path or CONFIG)
    cfg = dict(DEFAULTS)
    if os.path.exists(path):
        with open(path, encoding='utf-8-sig') as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            raise MemberError(f'{path}: not a JSON object')
        old = [k for k in ('repo', 'knowledge_repo') if k in data]
        if old:   # R12045 (R11511-3): the old setup's GitHub URLs; both clones now come only from the host
            raise MemberError(f'{path}: delete {" and ".join(old)}: the code and the knowledge now come only from '
                              'the host\'s address (no GitHub clone URL, no collaborator invite), the clones are '
                              'repointed by themselves')
        unknown = sorted(set(data) - set(DEFAULTS))
        if unknown:
            raise MemberError(f'{path}: unknown keys {", ".join(unknown)} (known: {", ".join(DEFAULTS)})')
        cfg.update(data)
    cfg.update(override or {})
    if cfg['family_dir']:
        fdir = os.path.expanduser(cfg['family_dir'])
        co = members.coordinator(fdir)
        cfg['url'] = co.get('url') or cfg['url']
        cfg['token'] = cfg['token'] or co.get('token')
        cfg['family'] = cfg['family'] or members.joining_status(fdir).get('family')
    missing = [k for k in ('url', 'token', 'family') if not cfg.get(k)]
    if missing:
        raise MemberError(f'{path}: set {", ".join(missing)} (the token and family name come with joining the '
                          'board)')
    # R11547-1 / R12045: both clones come only from the host's git service, the member token in a request header
    # (git_env); `override` may name other URLs (tests), the config file may not
    cfg['repo'] = cfg.get('repo') or gitserve.remote_url(cfg['url'], cfg['family'], 'code')
    cfg['knowledge_repo'] = cfg.get('knowledge_repo') or gitserve.remote_url(cfg['url'], cfg['family'], 'knowledge')
    cfg['home'] = os.path.abspath(os.path.expanduser(cfg['home']))
    cfg['name'] = re.sub(r'[^A-Za-z0-9_-]', '', cfg['name'] or socket.gethostname())[:20] or 'runner'
    cfg['config_path'] = path
    return cfg


# ------------------------------------------------------------------ the clones
def git_env(cfg):
    """R11547-1: -> the environment of the clones' git calls: the member token as a request header for the host's
    git service only (gitserve.auth_env); a clone of another URL gets nothing from it."""
    return gitserve.auth_env(cfg['url'], cfg['token'])


def git(args, cwd, timeout=600, env=None):
    p = subprocess.run(['git', *args], cwd=cwd, capture_output=True, text=True, encoding='utf-8',
                       errors='replace', timeout=timeout, env=env, **quiet_kw())
    if p.returncode:
        raise MemberError(f'git {" ".join(args)}: {(p.stderr or p.stdout).strip()[:500]}')
    return p.stdout.strip()


def _has(repo, ref):
    try:
        git(['rev-parse', '--verify', '--quiet', ref + '^{commit}'], cwd=repo)
        return True
    except MemberError:
        return False


class Repo:
    """The member's clone of the family's code repository (home/repo)."""

    def __init__(self, url, home, base=None, env=None):
        self.url, self.home, self.want = url, home, base
        self.env = env                   # R11547-1: git_env, the member token for the host's git service
        self.base = base or None         # R11349: the branch in use; None until pull() read origin's default
        self.path = os.path.join(home, 'repo')
        self.lock = threading.Lock()     # clone-wide git (fetch, worktree add/remove) one at a time

    def ensure(self):
        if not os.path.isdir(os.path.join(self.path, '.git')):
            os.makedirs(self.home, exist_ok=True)
            git(['clone', '--no-tags', self.url, self.path], cwd=self.home, timeout=1800, env=self.env)
        elif self.url and git(['remote', 'get-url', 'origin'], cwd=self.path) != self.url:
            # R11349: the config names another repository (the private dev one gave way to the public one):
            # follow it; the branch is resolved again after the fetch
            git(['remote', 'set-url', 'origin', self.url], cwd=self.path)
            try:                         # the old default: resolve() asks the new remote after the fetch
                git(['remote', 'set-head', 'origin', '--delete'], cwd=self.path)
            except MemberError:
                pass
        hooks = os.path.join(self.path, '.git', 'hooks')
        os.makedirs(hooks, exist_ok=True)
        with open(os.path.join(hooks, 'pre-push'), 'w', encoding='utf-8', newline='\n') as fh:
            fh.write(PRE_PUSH)
        git(['config', 'core.hooksPath', hooks.replace('\\', '/')], cwd=self.path)   # over a global hooksPath

    def resolve(self):
        """R11349 -> the base branch: the config's `base` when it names one (it must exist on origin: else a clear
        error, e.g. an old base=master after the repository moved to main), else origin's default branch
        (refs/remotes/origin/HEAD, asked of the remote once when the clone has none)."""
        if self.want:
            if not self._has(f'refs/remotes/origin/{self.want}'):
                raise MemberError(
                    f'runner.json says base={self.want}, but {self.url} has no branch {self.want}'
                    f'{" (its default branch is " + self._default() + ")" if self._default() else ""}: '
                    f'delete the "base" line (the clone then follows the remote\'s default branch) or name a branch it has')
            return self.want
        name = self._default()
        if not name:
            git(['remote', 'set-head', 'origin', '--auto'], cwd=self.path, timeout=1800, env=self.env)
            name = self._default()
        if not name:
            raise MemberError(f'{self.url}: cannot tell its default branch; set "base" in runner.json')
        return name

    def _default(self):
        try:
            ref = git(['symbolic-ref', '--quiet', 'refs/remotes/origin/HEAD'], cwd=self.path)
        except MemberError:
            return ''
        name = ref[len('refs/remotes/origin/'):] if ref.startswith('refs/remotes/origin/') else ''
        return name if name and self._has(ref) else ''

    def pull(self):
        """Fetch origin and move the clone's checkout to origin/<base> (fast-forward only; R11349: a checkout on
        another branch, e.g. master after base became main, is switched to base first)."""
        with self.lock:
            self.ensure()
            git(['fetch', '--prune', 'origin'], cwd=self.path, timeout=1800, env=self.env)
            self.base = self.resolve()
            if git(['rev-parse', '--abbrev-ref', 'HEAD'], cwd=self.path) != self.base:
                git(['checkout', '-q', '-B', self.base, '--track', f'origin/{self.base}'], cwd=self.path)
            git(['merge', '--ff-only', f'origin/{self.base}'], cwd=self.path)

    def _has(self, ref):
        return _has(self.path, ref)

    def worktree(self, item_id):
        """-> the worktree path for card `item_id` on branch ab/<id>: kept from a run that stopped half way,
        else from the local branch, else from the branch an earlier run pushed, else from origin/<base>."""
        branch, path = f'ab/{item_id}', os.path.join(self.home, 'wt', item_id)
        with self.lock:
            if os.path.isdir(path) and git(['rev-parse', '--abbrev-ref', 'HEAD'], cwd=path) == branch:
                return path
            os.makedirs(os.path.dirname(path), exist_ok=True)
            git(['worktree', 'prune'], cwd=self.path)
            if self._has(f'refs/heads/{branch}'):
                git(['worktree', 'add', path, branch], cwd=self.path)
            else:
                start = f'origin/{branch}' if self._has(f'refs/remotes/origin/{branch}') else f'origin/{self.base}'
                git(['worktree', 'add', '--no-track', '-b', branch, path, start], cwd=self.path)
        return path

    def adapter(self):
        """-> adapter.json of the adapter adapters/default_runtime.json names, from this clone."""
        with open(os.path.join(self.path, 'adapters', 'default_runtime.json'), encoding='utf-8') as fh:
            folder = os.path.dirname(json.load(fh)['adapter'].split(':')[0])
        with open(os.path.join(self.path, folder, 'adapter.json'), encoding='utf-8') as fh:
            return json.load(fh)

    def pick_args(self):
        """R10226: -> the adapter's `runner_pick` ({'model'|'effort': [arg, ...] with '{}' for the value,
        'refused': {'model'|'effort': regex of the agent's output when this machine cannot take it}}), else {}."""
        try:
            spec = self.adapter().get('runner_pick')
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {}
        return spec if isinstance(spec, dict) else {}

    def own_picks(self):
        """R12888-1 (R12926): -> {'model'?, 'effort'?} this member's own console starts its work with by default:
        the model of this machine's accounts file (the console's `Default (<model>)`; none = the CLI's own) and
        the clone adapter's `default_effort` (`Default (medium)`). A card's model / effort is the owner's own
        setting and never reaches here (memberwork._row)."""
        from . import accounts
        out = {}
        try:
            m = accounts.model()
        except (OSError, ValueError, TypeError, AttributeError):
            m = None
        try:
            e = self.adapter().get('default_effort')
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            e = None
        for k, v in (('model', m), ('effort', e)):
            if isinstance(v, str) and v.strip():
                out[k] = v.strip()
        return out

    def default_agent(self):
        """-> the `runner_agent` command of the adapter adapters/default_runtime.json names, from this clone."""
        try:
            cmd = self.adapter()['runner_agent']
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            raise MemberError(f'no agent command: set "agent" in the config (the clone names none: {e!r})') from None
        if not (isinstance(cmd, list) and cmd and all(isinstance(x, str) for x in cmd)):
            raise MemberError('the adapter\'s runner_agent is not a list of strings: set "agent" in the config')
        return cmd

    def email(self):
        """R12041: -> the user.email the agents' commits in this clone carry (its own config, else the global
        one), '' when none is set."""
        try:
            return git(['config', 'user.email'], cwd=self.path)
        except MemberError:
            return ''

    def head(self):
        return git(['rev-parse', 'HEAD'], cwd=self.path)

    def code_root(self):
        """R10306-1: -> <clone>/src when the clone is brickyard's own repository (the executor can run from it)."""
        src = os.path.join(self.path, 'src')
        return src if os.path.isfile(os.path.join(src, 'brickyard', 'runner.py')) else None

    def drop(self, item_id):
        path = os.path.join(self.home, 'wt', item_id)
        with self.lock:
            try:
                git(['worktree', 'remove', '--force', path], cwd=self.path)
            except MemberError:
                pass
            try:
                git(['branch', '-D', f'ab/{item_id}'], cwd=self.path)
            except MemberError:
                pass


class KnowledgeRepo:
    """R11202 (R11095-1b): the member's clone of the family's knowledge repository (knowledge/, skills/). R12075: a
    card's agent writes in a worktree of its own (worktree: home/kwt/<id>, branch ab/<id>), never in the clone's
    checkout; its `ab done` pushes that branch to the host (remote.knowledge_delivery), which takes it into the
    knowledge repository. `path`: where the clone is (the executor's <family>/.brickyard; default
    home/knowledge-repo, the runner's)."""

    def __init__(self, url, home, env=None, path=None):
        self.url, self.home, self.env = url, home, env
        self.path = path or os.path.join(home, 'knowledge-repo')
        self.lock = threading.Lock()

    def pull(self):
        """Clone it when missing, else fetch origin and fast-forward the checked-out branch to its upstream
        (R11547-1: a clone of another URL, the old GitHub one, follows the config's)."""
        with self.lock:
            if not os.path.isdir(os.path.join(self.path, '.git')):
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                git(['clone', '--no-tags', self.url, self.path], cwd=os.path.dirname(self.path), timeout=1800,
                    env=self.env)
                return
            if git(['remote', 'get-url', 'origin'], cwd=self.path) != self.url:
                git(['remote', 'set-url', 'origin', self.url], cwd=self.path)
            git(['fetch', '--prune', 'origin'], cwd=self.path, timeout=1800, env=self.env)
            git(['merge', '--ff-only', '@{u}'], cwd=self.path)

    def base(self):
        """-> origin/<the branch the clone has checked out> (the host's knowledge branch)."""
        return 'origin/' + git(['rev-parse', '--abbrev-ref', 'HEAD'], cwd=self.path)

    def worktree(self, item_id):
        """R12075 -> (path, base) of card `item_id`'s knowledge worktree home/kwt/<id> on branch ab/<id>: kept from
        a run that stopped half way, else from the local branch, else from the branch an earlier run pushed, else
        from the base."""
        branch, path = f'ab/{item_id}', os.path.join(self.home, 'kwt', item_id)
        with self.lock:
            base = self.base()
            if os.path.isdir(path) and git(['rev-parse', '--abbrev-ref', 'HEAD'], cwd=path) == branch:
                return path, base
            os.makedirs(os.path.dirname(path), exist_ok=True)
            git(['worktree', 'prune'], cwd=self.path)
            if _has(self.path, f'refs/heads/{branch}'):
                git(['worktree', 'add', path, branch], cwd=self.path)
            else:
                pushed = f'refs/remotes/origin/{branch}'
                git(['worktree', 'add', '--no-track', '-b', branch, path,
                     pushed if _has(self.path, pushed) else base], cwd=self.path)
        return path, base

    def drop(self, item_id):
        """The card was handed in: its knowledge worktree and local branch go (the host has what it pushed)."""
        with self.lock:
            for args in (['worktree', 'remove', '--force', os.path.join(self.home, 'kwt', item_id)],
                         ['branch', '-D', f'ab/{item_id}']):
                try:
                    git(args, cwd=self.path)
                except MemberError:
                    pass


def identity(email):
    """R12041 (R11506-1): -> (ok, message) about the user.email the member's commits carry. GitHub credits a commit
    to the account whose email it carries; the GitHub noreply address keeps a private one out of the public
    history. Only shown (status and console), never changed for the member (R11506)."""
    how = ('GitHub noreply address (GitHub > Settings > Emails, "<id>+<login>@users.noreply.github.com"): '
           'git config --global user.email <that address>')
    if not email:
        return False, ('git has no user.email: your cards\' commits will not be credited to your GitHub account. '
                       'Set your ' + how)
    if not NOREPLY_RE.match(email):
        return False, (f'your cards\' commits carry user.email {email}: it becomes public in the repository\'s '
                       'history, and GitHub credits them to you only when it is an email on your account. '
                       'Recommended: your ' + how)
    return True, f'commits are signed {email}'


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# ------------------------------------------------------------------ the executor's home
def family_dir(cfg):
    """-> the executor's family folder: home/<family> (its basename is the family, as plan_dir_for wants)."""
    return os.path.join(cfg['home'], cfg['family'])


def policy_overrides(cfg):
    """-> what the executor's policy takes from runner.json over the member's own policy file: this machine's
    budget (max_concurrent_turns, usd_per_day; never the host's)."""
    return {'max_concurrent_turns': int(cfg['max_concurrent_turns']), 'usd_per_day': cfg['usd_per_day']}


class Home:
    """The executor's setup on a member's machine (module doc): `prepare()` once at start, `status()` after every
    tick. `call(path, body)` -> the host's reply (tests pass a fake; default remote.call on the settings)."""

    def __init__(self, cfg, call=None, clock=time.time, out=None):
        self.cfg, self.clock = cfg, clock
        self.out = out or (lambda s: print(s, flush=True))
        env = git_env(cfg)
        self.repo = Repo(cfg['repo'], cfg['home'], cfg['base'], env)
        self.fdir = family_dir(cfg)
        from .knowledge import HOME_DIR
        self.knowledge = KnowledgeRepo(cfg['knowledge_repo'], cfg['home'], env, os.path.join(self.fdir, HOME_DIR))
        self._call = call
        self.member = None
        self.problems = {}
        self.contact = None
        self.started = clock()
        self.stopped = False
        self.remote_path = os.path.join(cfg['home'], 'remote', 'executor.json')

    def call(self, path, body=None):
        if self._call is not None:
            return self._call(path, dict(body or {}))
        from . import remote
        return remote.call(self.settings(), path, body)

    def settings(self):
        """-> the RemoteBoard settings (boardport.remote_config's keys)."""
        return {'url': self.cfg['url'].rstrip('/'), 'family': self.cfg['family'], 'token': self.cfg['token'],
                'member': self.member, 'root': self.fdir}

    # ---- what the member sees
    def say(self, key, msg):
        if self.problems.get(key) != msg:
            self.problems[key] = msg
            self.out(f'[{time.strftime("%H:%M:%S")}] {msg}')

    def clear(self, key, msg=None):
        if self.problems.pop(key, None) is not None and msg:
            self.out(f'[{time.strftime("%H:%M:%S")}] {msg}')

    def contacted(self, ok, msg):
        self.contact = {'t': self.clock(), 'ok': bool(ok), 'msg': msg}

    # ---- set up
    def adopt_old_knowledge(self):
        """The runner kept its knowledge clone at home/knowledge-repo: move it to <family>/.brickyard once (no
        second download); its worktrees are re-registered by `worktree prune` at the next card."""
        old = os.path.join(self.cfg['home'], 'knowledge-repo')
        if os.path.isdir(os.path.join(old, '.git')) and not os.path.exists(self.knowledge.path):
            os.makedirs(os.path.dirname(self.knowledge.path), exist_ok=True)
            os.replace(old, self.knowledge.path)

    def pull_knowledge(self):
        """R11202: clone / update the knowledge clone. Failing (offline, no access yet) is shown, never stops a
        card: its agent reads the knowledge the clone already has."""
        try:
            self.knowledge.pull()
        except (MemberError, OSError, subprocess.SubprocessError) as e:
            self.say('knowledge', f'could not update the knowledge clone {self.knowledge.path}: {e} (cards go on '
                                  'with what it has)')
            return False
        self.clear('knowledge', 'the knowledge clone is up to date again')
        return True

    def check_identity(self):
        try:
            ok, msg = identity(self.repo.email())
        except (OSError, subprocess.SubprocessError):
            return
        if ok:
            self.clear('identity', msg)
        else:
            self.say('identity', msg)

    def ask_member(self):
        """-> this token's member name (the host's cards reply names it; R14531). An older host names none."""
        from .remote import RemoteError
        try:
            got = self.call('/api/member/cards')
        except RemoteError as e:
            self.contacted(False, str(e))
            raise MemberError(f'the host board at {self.cfg["url"]} did not answer: {e}') from None
        self.contacted(True, 'answered')
        member = got.get('member')
        if not member:
            raise MemberError(f'the host board at {self.cfg["url"]} does not say whose token this is: the owner\'s '
                              'brickyard is older than this executor; asked again at the next start')
        return member

    def prepare(self):
        """Clones up to date, the family folder, the member name, the RemoteBoard settings file. -> (family_dir,
        settings path, policy overrides). A code clone that cannot be pulled raises (nothing to work in)."""
        os.makedirs(self.fdir, exist_ok=True)
        self.repo.pull()
        self.adopt_old_knowledge()
        self.pull_knowledge()
        self.check_identity()
        self.member = self.ask_member()
        write_json(self.remote_path, self.settings())
        self.save_status()
        return self.fdir, self.remote_path, policy_overrides(self.cfg)

    # ---- after every tick
    def save_status(self, working=(), spent=0.0, every_s=None):
        """home/status.json, for the member's console (console_status) and `runner status`: rewritten after every
        tick, so its `t` says the executor is alive; every_s is the console's staleness yardstick."""
        st = {'t': self.clock(), 'url': self.cfg['url'], 'family': self.cfg['family'], 'member': self.member,
              'problems': dict(self.problems), 'working': sorted(working), 'spent_today': round(float(spent), 4),
              'usd_per_day': self.cfg['usd_per_day'], 'name': self.cfg['name'], 'pid': os.getpid(),
              'started': self.started, 'every_s': every_s or int(self.cfg['poll_s']), 'contact': self.contact,
              'stopped': self.stopped, 'executor': True}
        write_json(os.path.join(self.cfg['home'], 'status.json'), st)
        from . import wakeup
        wakeup.ring_console(self.cfg['home'])   # R14211: the member's console tells its open page

    def after_tick(self, error=None, every_s=None):
        """The executor's status after one tick: the host answered (error None) or not, the cards its instances
        hold, today's spend, the budget line."""
        from .daemon.registry import Registry, day_of
        if error is None:
            self.contacted(True, 'answered')
            self.clear('host', f'the host board at {self.cfg["url"]} answers again')
        else:
            self.contacted(False, str(error))
            self.say('host', f'cannot reach the host board: {error}; retried every tick (instances go on)')
        reg = Registry(self.fdir, dry_run=True)
        working = {r.get('preclaimed') or r.get('kcard') for r in reg.active()} - {None}
        spent = reg.spent_on(day_of(self.clock()))
        cap = self.cfg['usd_per_day']
        if cap is not None and spent >= float(cap):
            self.say('budget', f'today\'s spend ${spent:.2f} reached usd_per_day ${float(cap):.2f} in '
                               f'{self.cfg.get("config_path") or "the config"}: no new cards until tomorrow')
        else:
            self.clear('budget')
        self.save_status(working, spent, every_s)


def console_status(config=None, clock=time.time):
    """R10582 (R10564-5): this machine's executor as the member's console shows it beside a shared board: the config
    it would run with (only its `home` is read: the console must not fail on a half-written config), its
    status.json and whether it still runs (rewritten after every tick: not older than two ticks)."""
    path = os.path.expanduser(config or CONFIG)
    home, configured = DEFAULTS['home'], os.path.exists(path)
    try:
        with open(path, encoding='utf-8-sig') as fh:
            home = (json.load(fh) or {}).get('home') or home
    except (OSError, ValueError, AttributeError):
        pass
    home = os.path.abspath(os.path.expanduser(home))
    try:
        with open(os.path.join(home, 'status.json'), encoding='utf-8') as fh:
            st = json.load(fh)
    except (OSError, ValueError):
        st = None
    if not isinstance(st, dict) or not isinstance(st.get('t'), (int, float)):
        return {'config': path, 'configured': configured, 'home': home, 'status': None, 'running': False}
    age = max(0.0, clock() - st['t'])
    every = st.get('every_s') if isinstance(st.get('every_s'), (int, float)) else DEFAULTS['poll_s']
    running = not st.get('stopped') and age <= 2 * every + 30
    return {'config': path, 'configured': configured, 'home': home, 'status': st, 'running': running,
            'age_s': round(age)}


def show_status(home, out=print):
    try:
        with open(os.path.join(home, 'status.json'), encoding='utf-8') as fh:
            st = json.load(fh)
    except (OSError, ValueError):
        out('no status yet: the executor has not run in this home')
        return 1
    out(f'board {st["family"]} at {st["url"]} (as of {time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st["t"]))})')
    out('working on: ' + (', '.join(st['working']) or 'nothing'))
    c = st.get('contact')
    if c:
        out(f'last call to the host ({time.strftime("%H:%M:%S", time.localtime(c["t"]))}): '
            + ('ok' if c['ok'] else 'failed: ' + c['msg']))
    cap = st.get('usd_per_day')
    out(f'spent today: ${st["spent_today"]:.2f}' + (f' of ${float(cap):.2f}' if cap is not None else ''))
    for msg in st['problems'].values():
        out('! ' + msg)
    return 0
