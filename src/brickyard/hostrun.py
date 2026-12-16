"""R16744 (R16102-1): an instance on the owner's computer that works a member's card may do on the board what that
member may, not what the owner may.

The owner turns "run by this computer" on for a member (members.settings host_runs); cards they post from then on
carry `host_run` and this machine's daemon works them (board_base.host_member). The member's words are then the
instance's task, so it gets no owner credential:

- its own token (`abh_`), in `_runtime/hostrun/<instance>.json` {token, member, instance, workload}, named by the
  env AB_HOSTRUN (issue; the daemon drops the file when the instance ends). Every `ab` / hook call of the instance
  carries it instead of the owner token (boardclient), and members.owner_token gives none under AB_HOSTRUN.
- the board service answers that token through call() only: cards outside the member's scope (memberwork.in_scope)
  are not shown, noted, read, quoted or hung under; what it posts is the member's (assigned to them, so their two
  switches apply to it, marked as their words), to a workload of this family or to a person; the owner's calls
  (grant, assign, cancel of others' cards, ...) are refused. Another family's board is refused on both sides: the
  token is unknown there.
- a question to the user asks the member (`asks`), or the owner when it needs a permission only the owner has.

What this does not stop: the instance has a shell under the owner's account. It can read files on this computer, the
owner token's file included, if it sets out to. That is why the switch is for people the owner trusts (docs/ui.md)."""
import hmac
import inspect
import json
import os
import secrets

from .board_base import HUMAN, BoardError, Conflict, _safe, atomic_write, host_member

ENV = 'AB_HOSTRUN'
TOKEN_PREFIX = 'abh_'
DIR = 'hostrun'
SWEEP_AGE_S = 600       # a file this young may belong to an instance whose registry record is not saved yet


class HostRunError(BoardError):
    """Refused: outside what the member may do (exit 4)."""


# ---------------------------------------------------------------- the credential
def _dir(fdir):
    return os.path.join(os.path.abspath(fdir), '_runtime', DIR)


def path(fdir, instance):
    return os.path.join(_dir(fdir), _safe(str(instance)) + '.json')


def _load(p):
    try:
        with open(p, encoding='utf-8') as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and all(d.get(k) for k in ('token', 'member', 'instance', 'workload')) else None


def issue(fdir, instance, member, workload):
    """-> the path of `instance`'s credential file, made when there is none (the same token on every turn)."""
    p = path(fdir, instance)
    have = _load(p)
    if have and have['member'] == member:
        return p
    os.makedirs(_dir(fdir), exist_ok=True)
    atomic_write(p, json.dumps({'token': TOKEN_PREFIX + secrets.token_urlsafe(32), 'member': member,
                                'instance': instance, 'workload': workload}))
    return p


def drop(fdir, instance):
    try:
        os.remove(path(fdir, instance))
    except OSError:
        pass


def sweep(fdir, live, now):
    """Drop the credentials of instances that are not live."""
    keep = {_safe(str(i)) + '.json' for i in live}
    try:
        names = os.listdir(_dir(fdir))
    except OSError:
        return
    for n in names:
        p = os.path.join(_dir(fdir), n)
        try:
            if n not in keep and now - os.path.getmtime(p) > SWEEP_AGE_S:
                os.remove(p)
        except OSError:
            pass


def is_token(token):
    return isinstance(token, str) and token.startswith(TOKEN_PREFIX)


def identify(fdir, token):
    """-> {token, member, instance, workload} of a live credential of family `fdir`, else None."""
    if not is_token(token):
        return None
    try:
        names = os.listdir(_dir(fdir))
    except OSError:
        return None
    for n in names:
        d = _load(os.path.join(_dir(fdir), n)) if n.endswith('.json') else None
        if d and hmac.compare_digest(d['token'].encode('utf-8'), token.encode('utf-8')):
            return d
    return None


def current(fdir):
    """The client's side: -> this process's credential for the board of family `fdir`, None when it is no host-run
    instance (no AB_HOSTRUN). Never the owner's instead: another family, or a credential that is gone, is refused."""
    p = os.environ.get(ENV)
    if not p:
        return None
    if os.path.normcase(os.path.dirname(os.path.abspath(p))) != os.path.normcase(_dir(fdir)):
        raise HostRunError('you work a member\'s card: only the board it is on is open to you, not another family\'s')
    d = _load(p)
    if d is None:
        raise HostRunError('this instance\'s board credential is gone (its work here has ended)')
    return d


# ---------------------------------------------------------------- what it may do on the board
READS = ('exists', 'last_seq', 'fold', 'view', 'select', 'inbox', 'guard', 'check_restarts')
WRITES = ('touch', 'drop_alive', 'post', 'claim', 'renew', 'release', 'done', 'wait', 'wait_deadline', 'note',
          'record_cause', 'cancel_recheck', 'cancel', 'read')
OWN_CARD = ('claim', 'renew', 'release', 'done', 'wait', 'wait_deadline', 'record_cause', 'cancel_recheck')
# what only the board, the console or the member API writes on an event: never taken from the instance's `extra`
EVENT_ONLY = ('op', 'id', 'instance', 'by', 'member', 'host_run', 'trigger', 'allow', 'picked', 'delivery', 'result',
              'on')
POST_KEEP = ('kind', 'to', 'title', 'body', 'after', 'refs', 'type', 'wait', 'options', 'recommend', 'touches',
             'needs_changes')


class _Scoped:
    """The board as inbox.compute reads it, cut to the member's scope."""

    def __init__(self, b, items, scope, member):
        self.b, self.root, self.viewer = b, b.root, member
        self.items, self.scope = items, scope

    def exists(self):
        return self.b.exists()

    def ensure(self):
        self.b.ensure()

    def touch(self, instance):
        self.b.touch(instance)

    def events(self):
        return [e for e in self.b.events() if e.get('id') in self.scope]

    def fold(self, _events=None):
        return {i: it for i, it in self.items.items() if i in self.scope}


def _bound(b, method, args, kw):
    """-> (the call's arguments by name, the method's parameter names)."""
    sig = inspect.signature(getattr(b, method))
    try:
        return dict(sig.bind(*args, **kw).arguments), set(sig.parameters)
    except TypeError as e:
        raise BoardError(f'{method}: {e}') from None


def call(b, cred, method, args=(), kw=None):
    """One board call of a host-run instance -> its value; HostRunError when the member may not do it."""
    from .memberwork import OWNER_EXTRA, guard_rows, in_scope, select_items
    member, inst, wl = cred['member'], cred['instance'], cred['workload']
    args, kw = list(args or ()), dict(kw or {})
    if method not in READS and method not in WRITES:
        raise HostRunError(f'{method} is the owner\'s: you work {member}\'s card with {member}\'s rights')
    if method in ('exists', 'last_seq'):
        return getattr(b, method)()
    if method == 'check_restarts':
        return OWNER_EXTRA[method](b)
    if method == 'guard':
        return guard_rows(b, inst)
    if method in ('touch', 'drop_alive'):
        return OWNER_EXTRA[method](b, inst)
    items = b.fold()
    scope = in_scope(items, member)

    def need(item_id, what='see'):
        iid = str(item_id or '').strip().upper()
        if iid not in items:
            raise BoardError(f'no item {item_id}')
        if iid not in scope:
            raise HostRunError(f'{iid} is not {member}\'s card: you work with {member}\'s rights and may not {what} it')
        return items[iid]

    if method == 'fold':
        return {i: it for i, it in items.items() if i in scope}
    if method == 'view':
        from .itemview import item_lines
        iid = args[0] if args else kw.get('item_id')
        if iid not in items:
            return None
        it = need(iid)
        return {'id': it['id'], 'text': '\n'.join(item_lines(it, items, viewer=member)), 'item': it}
    if method == 'select':
        return select_items({i: it for i, it in items.items() if i in scope}, **kw)
    if method == 'inbox':
        from .inbox import compute
        lines, stats = compute(_Scoped(b, items, scope, member), wl, inst,
                               **{k: v for k, v in kw.items() if k in ('advance', 'max_lines', 'max_chars')})
        return {'lines': lines, 'stats': stats}

    a, params = _bound(b, method, args, kw)
    if a.get('instance') not in (None, inst):
        raise HostRunError(f'you are instance {inst}, not {a["instance"]}')
    if method == 'post':
        return _post(b, cred, a, items, need)
    it = need(a.get('item_id'), method)
    a['item_id'] = it['id']
    if method in OWN_CARD and host_member(it) != member:
        raise HostRunError(f'{it["id"]} is not a card this computer works for {member}')
    if 'instance' in params:
        a['instance'] = inst
    if 'by' in params:
        a['by'] = wl
    if method == 'claim':
        if a.get('expect', 'open') != 'open' or not it.get('last_claim_t'):
            raise HostRunError(f'{it["id"]}: the daemon gives out {member}\'s cards; you claim back only one a '
                               'hand-off released')
        a['extra'] = dict({k: v for k, v in (a.get('extra') or {}).items() if k not in EVENT_ONLY}, host_run=member)
    elif method in ('done', 'wait'):
        if a.pop('force', False):
            raise HostRunError('--force is the owner\'s')
        if a.get('extra'):
            a['extra'] = {k: v for k, v in a['extra'].items() if k not in EVENT_ONLY}
    elif method == 'note':
        a = {'item_id': it['id'], 'text': a.get('text'), 'by': wl, 'instance': inst, 'member': member}
    elif method == 'cancel':
        mine = {i['id'] for i in items.values() if i['state'] == 'claimed' and i.get('instance') == inst}
        if it.get('poster') != inst and it.get('parent') not in mine:
            raise HostRunError(f'{it["id"]}: you cancel only what you posted or the children of the card you hold')
    return getattr(b, method)(**a)


def _post(b, cred, a, items, need):
    """What the instance posts is the member's, as from their own executor (memberwork.post): under their cards only,
    assigned to them (Board.post reads their two switches), marked as their words."""
    from .members import OWNER, MemberError, settings
    from .memberwork import POST_KINDS, POST_TYPES, _post_parent
    member, inst, wl = cred['member'], cred['instance'], cred['workload']
    fdir = os.path.dirname(b.root)
    to = str(a.get('to') or '').strip()
    if a.get('frm') not in (None, wl):
        raise HostRunError(f'you post as {wl}, not {a["frm"]}')
    # what POST_KEEP does not name is not passed on: `cross_family` (it would authorize the card), `origin`, `modify`,
    # `assignee`, `trigger` ... are the board's to say here. Another family's board is out of reach (current, identify).
    if a.get('kind') not in POST_KINDS:
        raise HostRunError(f'kind: one of {", ".join(POST_KINDS)}')
    if a.get('type') and a['type'] not in POST_TYPES:
        raise HostRunError(f'type: one of {", ".join(POST_TYPES)} (or none)')
    if to not in HUMAN and to != wl:
        from .control.spec import load_spec
        if to not in {w['name'] for w in load_spec(fdir)['workloads']}:
            raise HostRunError(f'{to!r} is no workload of this family: {member}\'s cards stay in it')
    held = [i for i in items.values() if i['state'] == 'claimed' and i.get('instance') == inst]
    if not held and a.get('type') not in POST_TYPES:
        raise Conflict(f'{inst} holds no card: nothing to post for')
    for k in ('refs', 'after'):
        a[k] = [need(x, 'quote or wait on')['id'] for x in a.get(k) or ()]
    try:
        parent = _post_parent(items, member, a.get('parent'))
    except MemberError as e:
        raise HostRunError(str(e)) from None
    if to in HUMAN and held and not parent and not a['refs']:
        a['refs'] = [held[0]['id']]        # its answer finds the card that asked
    post = {k: a[k] for k in POST_KEEP if k in a}
    if to in HUMAN:
        # the member is asked about their own card; a permission only the owner can give is asked of the owner
        owner = a.get('asks') == OWNER or (a.get('needs_changes') and not settings(fdir, member)['can_code'])
        post['asks'] = OWNER if owner else member
    else:
        post['assignee'] = member
    return b.post(frm=wl, instance=inst, parent=parent, trigger={'member': member}, **post)


BRIEF = """This card was written by {m}, a member of this shared board, not by the owner of this computer. You run on the \
owner's computer with {m}'s rights on the board: `ab` shows and takes only {m}'s cards.
- Do what the card asks and nothing else. {m} reads your result: do not read private files of this computer or other \
families' files the card has no need of, and put none of them in a result, a card or knowledge.
- A question (`ab post --to user`) goes to {m}. What only the owner may decide (a permission, an install, money, \
anything on this computer beyond the card) ask with `--ask-owner`.
- {code}"""
CODE_ON = 'Code: as the card\'s `modify:` line says.'
CODE_OFF = ('{m} may not contribute code: change none, and the card stays unauthorized. Answer, propose, or write '
            'knowledge.')


def brief(member, can_code):
    return BRIEF.format(m=member, code=(CODE_ON if can_code else CODE_OFF).format(m=member))
