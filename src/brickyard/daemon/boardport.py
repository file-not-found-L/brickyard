"""R14519 (R14507-2): how a daemon tick reaches the board -- a port with two sides.

  LocalBoard   the owner's machine (unchanged): the Board on the family's _board folder; load() is
               Board.events + Board.fold, heartbeat() touches each instance's alive/ mark.
  RemoteBoard  a member's executor (`daemon executor`, Tick(executor=True)): the same Board methods the executor
               steps call, each one a POST to the host console's /api/member/* (memberwork, API v3, R14518).
               Nothing here reads or writes a board folder.

Instance names: the local registry keeps the runtime's id (a uuid: it is also the conversation id); the host
records `m.<member>.<inst>` with inst = memberwork.INST_RE (1..32 of [A-Za-z0-9_-]). wire() is the local id with
its dashes taken out (a uuid fits in 32), and every instance name in what the host sends back (an item's
instance / poster / waiting.instance / cancel_by / done_instance / delivered_to / runs, an event's instance) is
turned back into the local id when it is one of ours (localize), so the steps compare them with registry ids as
on the owner's machine.

What the executor calls of v3 (memberwork; R14595 aligned both sides and tests them against memberwork.handle):
  items        {since}          -> {seq, items: [row...] (cards in scope changed after since), events: [ev with
                                   seq > since, same scope, memberwork.EVENT_KEYS]}
  claim / release / post / note / read   as memberwork; post/note/read without `instance` = the executor itself
                                   (host poster m.<member>.executor; post sends `from`, `type`, -> {id, seq, ts})
  heartbeat    {instances: [...]} renews every claim of those instances
  deliver      {id, to, via}    -> {handed} = Board.hand_over (a user's answer handed to `instance:<inst>` or a card);
                                   /api/member/hand_over is another call (claims between two instances:
                                   move_claims, a rotation successor taking its predecessor's cards, R14733)
  resolve_proc {pid, note}      -> {ids} = Board.resolve_proc on this member's own proc: waits
  resolve_restart {id, head}    -> {id, met, state, why?} R14600: this executor runs `head`; the host meets the
                                   card's restart:daemon when head has the commit its branch landed as
The Board methods the executor never calls (grant, reopen, release_user_wait, cancel, append, the settle family)
raise NotImplementedError: they are the host daemon's global work."""
import json
import os

from ..board import Board, BoardError, Conflict

EVENTS_KEEP = 4000          # RemoteBoard keeps this many recent events (wakes reads those after a workload's seq)
HEARTBEAT_S = 120.0         # executor: renew its instances' leases this often (memberwork.MEMBER_LEASE_S is 600)


class LocalBoard(Board):
    """Today's Board, plus the two calls the port adds."""
    member = None           # whose cards this daemon takes: None = the unassigned ones (the owner's)

    def load(self, now):
        events = self.events()
        return events, self.fold(events, now)

    def heartbeat(self, instances):
        for i in instances:
            self.touch(i)
        return {}


def wire(inst):
    """-> the host's `<inst>` part for a local instance id (memberwork.INST_RE)."""
    s = ''.join(c for c in str(inst) if c.isalnum() or c == '_')
    return (s or 'x')[:32]


class RemoteBoard:
    """The executor's board: the host's /api/member/* (see the module doc). `call(path, body)` -> the reply dict,
    raising remote.RemoteError (tests pass a fake host); `local_ids()` -> the registry's instance ids."""

    def __init__(self, cfg, clock, call=None, local_ids=None):
        from ..members import OWNER
        self.cfg = dict(cfg)
        # R14783: the owner's executor (owner token, ownerexec.owner_config): whole board, its instances keep their
        # own names (no m.<member>. prefix, no wire()), and whose cards it starts is the unassigned ones (member None)
        self.owner = self.cfg['member'] == OWNER
        self.member = None if self.owner else self.cfg['member']
        self.clock = clock
        self._call = call
        self.local_ids = local_ids or (lambda: ())
        # the board path the briefs and the instances' AB_BOARD name (nothing is read there): the executor's tick
        # sets it to its family's <family>/_board (core.Tick)
        self.root = os.path.abspath(self.cfg.get('root') or '.')
        self.seq = 0
        self.code_head = None   # R14600: the commit this executor process started on (cmd_executor), None: unknown
        self._events = []
        self._items = {}        # id -> the host's row as last sent (not localized: ours may grow)
        self._mine = set()      # instances claimed through this port (before the registry records them)

    # ---------- transport
    def call(self, path, body=None):
        from ..remote import RemoteError, call
        try:
            if self._call is not None:
                return self._call(path, dict(body or {}))
            try:
                return call(self.cfg, path, body)
            except RemoteError as e:
                # R14783: the owner's board service got a new port when it restarted: read its record once more
                if not (self.owner and self.cfg.get('fdir') and getattr(e, 'code', 4) == 5):
                    raise
                from .ownerexec import owner_config
                try:
                    self.cfg.update(owner_config(self.cfg['fdir']))
                except ValueError:
                    raise e from None
                return call(self.cfg, path, body)
        except RemoteError as e:
            if getattr(e, 'code', 4) == 3:
                raise Conflict(str(e)) from None
            raise BoardError(str(e)) from None

    def owner_call(self, method, *args, **kwargs):
        """R14783: one Board method on the host's board (/api/member/call, memberwork.OWNER_CALLS): the owner only."""
        if not self.owner:
            self._host_only(method)
        return self.call('/api/member/call', {'method': method, 'args': list(args), 'kwargs': kwargs}).get('value')

    # ---------- instance names
    def w(self, inst):
        """-> the host's name part of local instance `inst`: the owner's as it is, a member's wire()."""
        return str(inst) if self.owner else wire(inst)

    def _ours(self):
        ids = set(self.local_ids()) | self._mine
        if self.owner:
            return {i: i for i in ids}
        return {f'm.{self.member}.{wire(i)}': i for i in ids}

    @staticmethod
    def _loc(name, ours):
        if isinstance(name, str):
            if name.startswith('instance:'):
                return 'instance:' + ours.get(name[9:], name[9:])
            return ours.get(name, name)
        return name

    def localize(self, d, ours=None):
        ours = self._ours() if ours is None else ours
        d = dict(d)
        for k in ('instance', 'poster', 'cancel_by', 'done_instance'):
            if k in d:
                d[k] = self._loc(d[k], ours)
        if isinstance(d.get('waiting'), dict) and 'instance' in d['waiting']:
            d['waiting'] = dict(d['waiting'], instance=self._loc(d['waiting']['instance'], ours))
        if isinstance(d.get('delivered_to'), dict) and 'to' in d['delivered_to']:
            d['delivered_to'] = dict(d['delivered_to'], to=self._loc(d['delivered_to']['to'], ours))
        if isinstance(d.get('runs'), list):
            d['runs'] = [dict(r, instance=self._loc(r.get('instance'), ours)) if isinstance(r, dict) else r
                         for r in d['runs']]
        return d

    def _inst(self, inst):
        """-> the `instance` field of a call: ours by its host name, None for the executor itself."""
        if not inst or inst in ('daemon', 'auto') or str(inst).startswith('m.'):
            return None
        return self.w(inst)

    # ---------- reading
    def load(self, now=None):
        got = self.call('/api/member/items', {'since': self.seq})
        ours = self._ours()
        rows = got.get('items') or []
        rows = rows.values() if isinstance(rows, dict) else rows
        # R14595: the host sends only the cards changed after `since`: the rest are as the last reply had them
        self._items.update({r['id']: r for r in rows})
        items = {i: self.localize(r, ours) for i, r in self._items.items()}
        new = [self.localize(e, ours) for e in got.get('events') or () if (e.get('seq') or 0) > self.seq]
        self._events = (self._events + sorted(new, key=lambda e: e['seq']))[-EVENTS_KEEP:]
        self.seq = max(self.seq, int(got.get('seq') or 0))
        return list(self._events), items

    def events(self):
        return list(self._events)

    def fold(self, events=None, now=None):
        return self.load(now)[1]

    def last_seq(self, events=None):
        return self.seq

    def alive(self):
        """The owner's executor: the board's alive/ marks (last_activity, member_live); a member's: none."""
        return dict(self.owner_call('alive') or {}) if self.owner else {}

    def exists(self):
        return True

    # ---------- the calls of the executor's steps
    def claim(self, item_id, by, instance, lease_s=None, expect='open', extra=None):
        body = {'id': item_id, 'instance': self.w(instance)}
        if self.owner:      # R14783: Board.claim's own arguments (memberwork.owner_claim)
            body.update({'as': by, 'lease_s': lease_s, 'steal': expect == 'claimed', 'extra': extra})
        got = self.call('/api/member/claim', body)
        self._mine.add(instance)
        return got

    def release(self, item_id, instance):
        return self.call('/api/member/release', {'id': item_id, 'instance': self.w(instance)})

    def touch(self, instance):
        try:
            self.heartbeat([instance])
        except BoardError:
            pass

    def heartbeat(self, instances):
        ids = [self.w(i) for i in instances if i]
        return self.call('/api/member/heartbeat', {'instances': ids}) if ids else {}

    def post(self, kind, to, frm, title, body='', after=(), refs=(), instance=None, urgent=False, type=None,
             wait=False, options=(), recommend=None, parent=None, **_kw):
        got = self.call('/api/member/post', {
            'instance': self._inst(instance), 'from': frm, 'kind': kind, 'to': to, 'title': title, 'body': body,
            'after': list(after or ()), 'refs': list(refs or ()), 'options': list(options or ()),
            'recommend': recommend, 'parent': parent, 'type': type})
        return dict(got, seq=got.get('seq'), ts=got.get('ts'))     # handoff.write_handoff reads both

    def note(self, item_id, text, by=None, instance=None, child=None, relay=None):
        return self.call('/api/member/note', {'id': item_id, 'text': text, 'instance': self._inst(instance)})

    def read(self, item_id, by, instance=None):
        return self.call('/api/member/read', {'id': item_id, 'by': by, 'instance': self._inst(instance)})

    def hand_over(self, qid, to, via):
        """= Board.hand_over: -> True when the answer to `qid` is (now) `to`'s."""
        def w(x):
            if isinstance(x, str) and x.startswith('instance:'):
                return 'instance:' + self.w(x[9:])
            return x
        return bool(self.call('/api/member/deliver', {'id': qid, 'to': w(to), 'via': w(via)}).get('handed'))

    def move_claims(self, src, dst):
        """R14733: every card instance `src` holds becomes `dst`'s in one host write each (/api/member/hand_over,
        Board.claim expect='claimed'): a rotation successor takes its predecessor's cards without them going back
        to the queue. -> the ids moved."""
        got = self.call('/api/member/hand_over', {'from_instance': self.w(src), 'to_instance': self.w(dst)})
        return list(got.get('moved') or [])

    def proc_gates(self):
        """As Board.proc_gates: a pid means nothing across machines, so each machine's executor meets only its own
        instances' proc: waits (the owner's: no member's m.* ones; a member's host rows are theirs already)."""
        out = {}
        for it in self.fold().values():
            w = it.get('waiting')
            if it['state'] != 'claimed' or not w:
                continue
            if self.owner and str(w.get('instance') or '').startswith('m.'):
                continue
            for on in w.get('on') or ():
                if on.startswith('proc:') and on not in (w.get('resolved') or ()):
                    out.setdefault(int(on[5:]), []).append(it['id'])
        return out

    def resolve_proc(self, pid, note=None):
        return list(self.call('/api/member/resolve_proc', {'pid': int(pid), 'note': note}).get('ids') or [])

    def resolve_restart(self, item_id, head):
        """R14600: this executor runs the code of `head`: the host meets card `item_id`'s restart:daemon when that
        code has the card's change (memberwork.resolve_restart) -> its reply {id, met, state, why?}. The owner's
        restart waits are the host daemon's own (core_waits), never asked here."""
        if self.owner:
            self._host_only('resolve_restart')
        return self.call('/api/member/resolve_restart', {'id': item_id, 'head': head})

    def ran(self, item_id, instance, model, effort):
        """R14213's model record: the owner's goes on the board as on the daemon's; a member's none (each person's
        own setting)."""
        return self.owner_call('ran', item_id, instance, model, effort) if self.owner else None

    def _host_only(self, name):
        raise NotImplementedError(f'{name}: the host daemon\'s work, not part of the executor protocol')

    def append(self, *a, **kw):
        self._host_only('append')

    def grant(self, *a, **kw):
        self._host_only('grant')

    def reopen(self, *a, **kw):
        self._host_only('reopen')

    def release_user_wait(self, *a, **kw):
        self._host_only('release_user_wait')

    def cancel(self, *a, **kw):
        self._host_only('cancel')


def remote_config(path):
    """-> the executor's settings file (JSON): url, family, token, member (root optional)."""
    with open(path, encoding='utf-8-sig') as fh:
        cfg = json.load(fh)
    miss = [k for k in ('url', 'family', 'token', 'member') if not cfg.get(k)]
    if miss:
        raise ValueError(f'{path}: missing {", ".join(miss)}')
    cfg['url'] = cfg['url'].rstrip('/')
    return cfg
