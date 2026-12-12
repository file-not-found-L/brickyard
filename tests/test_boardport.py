"""R14519 (R14507-2): the daemon's board port and its executor mode (daemon/boardport.py, daemon/core_executor.py).

The executor ticks against a fake host: an in-process stand-in for the console's /api/member/* v3 (R14518's card)
over a real Board, so what the executor's steps write lands on a board the test reads, under the host's
`m.<member>.<inst>` names. FakeRuntime plays the agent; no process starts."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'src'))
sys.path.insert(0, HERE)

from brickyard.board import Board, BoardError, Conflict  # noqa: E402
from brickyard.daemon import tick  # noqa: E402
from brickyard.daemon.boardport import HEARTBEAT_S, LocalBoard, RemoteBoard, wire  # noqa: E402
from brickyard.daemon.registry import Registry  # noqa: E402
from brickyard.remote import RemoteError  # noqa: E402
from brickyard.runtime import FakeRuntime  # noqa: E402
from polfile import write_policy  # noqa: E402

T0 = 1_800_000_000.0
SPEC = """# fam

## Workloads
| Workload | Kind | Executor | Desired | Max | Owns | Notes |
|---|---|---|---|---|---|---|
| scripts | long | ai | running | 3 | | |
"""


class FakeHost:
    """/api/member/* v3 as boardport assumes it, over `board`, for member `member`."""

    def __init__(self, board, member):
        self.board, self.member, self.calls = board, member, []

    def __call__(self, path, body):
        self.calls.append((path, body))
        try:
            return getattr(self, path.rsplit('/', 1)[1])(body)
        except Conflict as e:
            raise RemoteError(str(e), 3)
        except BoardError as e:
            raise RemoteError(str(e), 4)

    def inst(self, x):
        return f'm.{self.member}.{x}' if x else None

    def scope(self, items):
        pre = f'm.{self.member}.'
        ids = {i for i, it in items.items() if it.get('assignee') == self.member
               or str(it.get('instance') or '').startswith(pre) or str(it.get('poster') or '').startswith(pre)}
        return ids | {i for i, it in items.items() if it.get('parent') in ids or set(it.get('refs') or ()) & ids}

    def items(self, body):
        evs = self.board.events()
        items = self.board.fold(evs)
        sc = self.scope(items)
        return {'seq': self.board.last_seq(evs), 'items': [items[i] for i in sorted(sc)],
                'events': [e for e in evs if e['seq'] > (body.get('since') or 0) and e.get('id') in sc]}

    def claim(self, body):
        it = self.board.fold()[body['id']]
        self.board.claim(it['id'], it['to'], self.inst(body['instance']), 600, extra={'member': self.member})
        self.board.touch(self.inst(body['instance']))
        return {'id': it['id']}

    def release(self, body):
        self.board.release(body['id'], self.inst(body['instance']))
        return {'id': body['id']}

    def heartbeat(self, body):
        for i in body['instances']:
            self.board.touch(self.inst(i))
        return {'held': []}

    def post(self, body):
        inst = self.inst(body.get('instance'))
        held = [i for i in self.board.fold().values() if i['state'] == 'claimed' and i.get('instance') == inst]
        frm = held[0]['to'] if held else 'daemon'
        ev = self.board.post(body['kind'], body['to'], frm, body['title'], body.get('body') or '',
                             body.get('after') or (), body.get('refs') or (), inst, type=body.get('type'),
                             options=body.get('options') or (), recommend=body.get('recommend'),
                             parent=body.get('parent'))
        return {'id': ev['id'], 'seq': ev['seq'], 'ts': ev['ts']}

    def note(self, body):
        ev = self.board.note(body['id'], body['text'], instance=self.inst(body.get('instance')) or 'daemon')
        return {'seq': ev['seq']}

    def resolve_proc(self, body):
        return {'ids': self.board.resolve_proc(body['pid'], body.get('note'))}


class ExecutorBase(unittest.TestCase):
    policy = {'max_total': 3, 'usd_per_day': 10.0, 'max_concurrent_turns': 2}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = T0
        root = os.path.join(self.tmp.name, 'proj')
        self.fam = os.path.join(root, '.planning', 'fam')          # the member's local family folder
        os.makedirs(self.fam)
        os.makedirs(os.path.join(root, '.planning', 'fam--scripts'))
        with open(os.path.join(self.fam, 'task_plan.md'), 'w', encoding='utf-8') as fh:
            fh.write(SPEC)
        write_policy(self.fam, dict({'scale_by_backlog': True}, **self.policy))
        self.host = Board(os.path.join(self.tmp.name, 'host', '_board'), clock=lambda: self.now)   # the owner's
        self.host.ensure()
        self.api = FakeHost(self.host, 'ann')
        self.port = RemoteBoard({'url': 'https://host', 'family': 'fam', 'token': 't', 'member': 'ann'},
                                clock=lambda: self.now, call=self.api)
        self.rt = FakeRuntime()

    def tearDown(self):
        self.tmp.cleanup()

    def tick(self, advance=60.0):
        self.now += advance
        return tick(self.fam, self.rt, now=self.now, port=self.port, executor=True)

    def card(self, title='work', assignee='ann', **kw):
        return self.host.post('request', 'scripts', 'user', title, assignee=assignee, **kw)['id']

    def on_host(self, inst):
        return f'm.ann.{wire(inst)}'

    def reg(self):
        return Registry(self.fam)


class ExecutorStartTests(ExecutorBase):
    def test_claims_only_its_members_ready_cards_and_starts_one_instance_each(self):
        mine = self.card()
        other = self.card('owner card', assignee=None)
        bob = self.card('bob card', assignee='bob')
        acts = self.tick()
        self.assertEqual([a['action'] for a in acts if a['action'] == 'start'], ['start'])
        items = self.host.fold()
        self.assertEqual(items[mine]['state'], 'claimed')
        self.assertEqual(items[mine]['instance'], self.on_host('fake-1'))
        self.assertEqual(items[other]['state'], 'open')
        self.assertEqual(items[bob]['state'], 'open')
        self.assertIn(wire('fake-1'), [b['instances'] for p, b in self.api.calls if p.endswith('/heartbeat')][0])
        self.assertNotIn('/api/member/proposals', [p for p, _ in self.api.calls])
        self.assertEqual(self.reg().instances['fake-1']['preclaimed'], mine)

    def test_turn_slots_of_this_machine_limit_the_claims(self):
        ids = [self.card(f'w{n}') for n in range(3)]
        self.tick()
        items = self.host.fold()
        self.assertEqual(sorted(items[i]['state'] for i in ids), ['claimed', 'claimed', 'open'])
        self.assertIn('turn slots busy', self.reg().data['not_started']['scripts'])

    def test_host_names_map_back_to_registry_ids(self):
        rid = self.card()
        self.tick()
        self.rt.finish('fake-1')                 # its turn ends while it still holds the card: it stays idle
        self.tick()
        rec = self.reg().instances['fake-1']
        self.assertEqual(rec['state'], 'active')  # holds_claims saw the host's m.ann.<id> claim as its own
        self.assertEqual(self.host.fold()[rid]['instance'], self.on_host('fake-1'))


class ExecutorGapTests(ExecutorBase):
    """R14443's member gaps the executor closes: cancel stops, plan limit holds, hand-over, kept processes."""

    def test_a_card_cancelled_on_the_host_stops_its_instance(self):
        rid = self.card()
        self.tick()
        self.host.cancel(rid, 'user', 'not needed')
        self.tick()
        rec = self.reg().instances['fake-1']
        self.assertEqual(rec['state'], 'stopped')
        self.assertIn('cancelled', rec['stop_reason'])

    def test_a_plan_limit_holds_new_claims_until_the_window_resets(self):
        self.card('first')
        self.tick()
        self.rt.turns['fake-1']['running'] = False      # a refused turn (FakeRuntime.finish always sets ok)
        self.rt.turns['fake-1']['tele'] = {'ended': True, 'ok': False, 'error': "You've hit your limit",
                                           'session': 'sess-fake-1', 'plan_usage_pct': 100.0,
                                           'plan_usage_resets_t': self.now + 3600}
        second = self.card('second')
        third = self.card('third')
        self.tick()
        self.tick()
        items = self.host.fold()
        self.assertEqual((items[second]['state'], items[third]['state']), ('open', 'open'))
        self.assertIn('plan usage limit', self.reg().data['not_started']['scripts'])
        self.assertEqual(len([c for c in self.rt.calls if c['op'] == 'start']), 1)

    def test_heartbeats_renew_live_instances_and_stop_with_them(self):
        self.card()
        self.tick()
        n = len([p for p, _ in self.api.calls if p.endswith('/heartbeat')])
        self.tick(advance=10)
        self.assertEqual(len([p for p, _ in self.api.calls if p.endswith('/heartbeat')]), n)   # not due yet
        self.tick(advance=HEARTBEAT_S)
        self.assertEqual(len([p for p, _ in self.api.calls if p.endswith('/heartbeat')]), n + 1)

    def test_an_authorized_card_is_handed_to_a_successor_with_a_handoff_on_the_host(self):
        rid = self.card(modify=False)
        self.tick()
        self.assertEqual(self.reg().instances['fake-1'].get('unauthorized'), rid)
        self.rt.finish('fake-1')
        self.host.grant(rid, 'user')
        self.tick()
        items = self.host.fold()
        ho = [i for i in items.values() if i.get('type') == 'handoff']
        self.assertEqual(len(ho), 1)
        self.assertEqual(ho[0]['poster'], self.on_host('fake-1'))
        starts = [c for c in self.rt.calls if c['op'] == 'start']
        self.assertEqual([c['instance'] for c in starts], ['fake-1', 'fake-2'])
        self.assertEqual(self.reg().instances['fake-2']['predecessor'], 'fake-1')

    def test_a_card_waiting_on_a_gone_process_is_met_through_the_host(self):
        rid = self.card()
        self.tick()
        self.host.wait(rid, self.on_host('fake-1'), ['proc:999999'], 'ran the job')
        self.rt.finish('fake-1')
        self.tick()
        it = self.host.fold()[rid]
        self.assertNotEqual(it['state'], 'claimed')
        self.assertIn(('/api/member/resolve_proc', {'pid': 999999, 'note': unittest.mock.ANY}),
                      [(p, b) for p, b in self.api.calls])


class ExecutorPickTests(ExecutorBase):
    """R14570 (R14531-2): this machine's own model / effort, never the card's; a refused one is left out next time."""

    def setUp(self):
        super().setUp()
        acc = os.path.join(self.tmp.name, 'accounts.json')
        with open(acc, 'w', encoding='utf-8') as fh:
            fh.write('{"current": null, "accounts": {}, "model": "m-own"}')
        p = unittest.mock.patch.dict(os.environ, {'AB_ACCOUNTS': acc})
        p.start()
        self.addCleanup(p.stop)

    def refuse(self, inst, **flag):
        self.rt.turns[inst]['running'] = False
        self.rt.turns[inst]['tele'] = dict({'ended': True, 'ok': False, 'session': 's', 'cost_usd': 0.0,
                                            'error': 'refused'}, **flag)

    def starts(self):
        return [c for c in self.rt.calls if c['op'] == 'start']

    def test_starts_on_this_machines_defaults_not_the_cards_picks(self):
        self.card(model='m-owner', effort='max')
        self.tick()
        (c,) = self.starts()
        self.assertEqual((c['env'].get('AB_MODEL'), c['env'].get('AB_EFFORT')), ('m-own', 'medium'))
        self.assertNotIn('Note from this machine', c['brief'])

    def test_a_refused_model_starts_again_without_it_and_the_instance_is_told(self):
        rid = self.card()
        self.tick()
        self.refuse('fake-1', model_unavailable=True)
        acts = self.tick()
        self.assertIn('model_blocked', [a['action'] for a in acts])
        self.assertEqual(self.reg().instances['fake-1']['state'], 'stopped')
        for _ in range(2):
            self.tick()
        c = self.starts()[-1]
        self.assertEqual(c['instance'], 'fake-2')
        self.assertEqual(self.host.fold()[rid]['instance'], self.on_host('fake-2'))
        from brickyard.accounts import CLI_DEFAULT_MODEL
        self.assertEqual(c['env'].get('AB_MODEL'), CLI_DEFAULT_MODEL)   # not accounts.json's again
        self.assertIn('default model m-own was refused', c['brief'])
        self.assertIn('explain', c['brief'])
        self.assertTrue(self.reg().instances['fake-2'].get('model_cli'))

    def test_a_refused_effort_starts_again_without_effort(self):
        self.card()
        self.tick()
        self.refuse('fake-1', effort_unavailable=True)
        self.tick()
        for _ in range(2):
            self.tick()
        c = self.starts()[-1]
        self.assertEqual(c['instance'], 'fake-2')
        self.assertNotIn('AB_EFFORT', c['env'])
        self.assertEqual(c['env'].get('AB_MODEL'), 'm-own')
        self.assertIn('default effort medium was refused', c['brief'])


class PortTests(unittest.TestCase):
    def test_wire_names_fit_the_hosts_instance_rule(self):
        from brickyard.memberwork import INST_RE
        self.assertTrue(INST_RE.fullmatch(wire('0b6c1f8e-3c2a-4d7e-9a51-1234567890ab')))

    def test_a_refusal_becomes_a_conflict_and_host_only_calls_refuse(self):
        def call(path, body):
            raise RemoteError('refused', 3)
        port = RemoteBoard({'member': 'ann'}, clock=lambda: 0, call=call)
        with self.assertRaises(Conflict):
            port.claim('R1', 'scripts', 'fake-1')
        with self.assertRaises(NotImplementedError):
            port.grant('R1', 'daemon')

    def test_local_board_is_todays_board(self):
        with tempfile.TemporaryDirectory() as d:
            b = LocalBoard(os.path.join(d, '_board'), clock=lambda: T0)
            b.ensure()
            rid = b.post('request', 'scripts', 'user', 'x')['id']
            evs, items = b.load(T0)
            self.assertEqual((len(evs), items[rid]['state'], b.member), (1, 'open', None))


import unittest.mock  # noqa: E402,F401

if __name__ == '__main__':
    unittest.main()
