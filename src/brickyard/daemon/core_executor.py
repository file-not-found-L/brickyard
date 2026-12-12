"""R14519 (R14507-2): the executor mode of a tick -- the working half of the daemon, for a member's machine.

Tick(executor=True, port=boardport.RemoteBoard(...)) runs only the steps that act on this machine's own instances
(clocks.EXECUTOR_STEPS): observe / status, heartbeats, starts, rotations and hand-offs, cancelled cards, stopping,
worktree release retries, wakes, authorizations, plan-limit resumes, kept processes, eta holds. Every board read
and write goes through the port (the host's /api/member/*). The global half stays with the host's daemon: reconcile
and its proposals, merges, knowledge cards, consoles, waits settling, compaction / archive, cloud sync -- and
lost_handovers / orphan_replies (they judge every workload's questions from the whole board's events, and the host
settles a stopped asker's answer for a member's card as for its own), denials (they commit to the plan repository,
which a member's machine does not write).

Starts (Q12 a, R14469): no reconcile proposal; each tick the ready cards of this member (assignee = the port's
member, deps done) are claimed for fresh instances while this machine's policy allows: max_concurrent_turns (its
turn slots, every family on this machine), usd_per_day, max_total, and no plan-limit hold (撞额度挂起: slots() is 0
until the window resets, so the card is not claimed again and again). One card per instance, as on the owner's
machine; a card is never claimed at post time.

Heartbeats: one call renews the leases of every live instance (HEARTBEAT_S apart, or at once after a start); when
the executor stops, the host's fold turns its claims back to open in the member's queue."""
from ..board import CLAIMABLE, HUMAN, deps_done
from ..control.reconcile import read_decisions
from . import clocks
from .boardport import HEARTBEAT_S


class ExecutorSteps:
    def run_executor(self):
        self.decisions = read_decisions(self.family_dir)
        if hasattr(self.board, 'local_ids'):      # RemoteBoard: host instance names -> this registry's ids
            self.board.local_ids = lambda: list(self.reg.instances)
            self.board.clock = lambda: self.now
        self.timed('board', self.refresh_board)
        self.view = {'workloads': [], 'human': list(HUMAN)}
        self.doc = {'proposals': []}
        self.wls = {}
        for wl in sorted({i['to'] for i in self.items.values() if i.get('to') and i['to'] not in HUMAN}
                         | {r['workload'] for r in self.reg.instances.values()}):
            self.wls[wl] = {'name': wl, 'kind': 'long', 'executor': 'ai', 'desired': 1, 'live': [],
                            'max': self.pol['max_total'] or 10 ** 6}
        self.live = {}
        for r in self.reg.active():
            if r['state'] != 'stopping':
                self.live.setdefault(r['workload'], set()).add(r['id'])
        self.timed('observe', self.observe)
        self.timed('statuses', self.write_statuses)
        for name in clocks.EXECUTOR_STEPS:
            self.timed(name, getattr(self, name))
        self.reg.prune_held(self.held_seen)
        self.reg.data['not_started'] = self.unstarted
        self.reg.data['last_tick'] = self.now
        self.timed('instance_status', self.note_statuses)
        self.timed('statuses', self.write_statuses)
        self.timed('save', self.save)
        return self.actions

    def heartbeats(self):
        """Renew the leases of every live instance of this executor in one call (the owner's daemon needs none:
        its instances touch alive/ themselves)."""
        if not self.executor or self.dry:
            return
        live = sorted(r['id'] for r in self.reg.active())
        last = self.reg.data.get('heartbeat_t') or 0
        if not live or (self.now - last < HEARTBEAT_S and set(live) <= set(self.reg.data.get('heartbeat_of') or ())):
            return
        try:
            self.board.heartbeat(live)
        except Exception as e:      # the host is unreachable: the next tick tries again (the lease is 10 min)
            self.log('heartbeat', ok=False, instances=live, reason=repr(e)[:200])
            return
        self.reg.data['heartbeat_t'] = self.now
        self.reg.data['heartbeat_of'] = live

    def executor_starts(self):
        """Claim this member's ready cards for fresh instances while this machine's policy allows (module doc)."""
        if not self.executor:
            return
        wls = sorted({i['to'] for i in self.items.values() if i['kind'] in CLAIMABLE and i['state'] == 'open'
                      and (i.get('assignee') or None) == self.assignee and deps_done(i, self.items)})
        for wl in wls:
            for _ in range(len(self.ready(wl))):
                if not self.ready(wl):
                    break
                why = self.no_slot()
                if not why and self.over_budget():
                    why = (f'spend_over_budget: ${self.spent_today():.2f} spent today >= usd_per_day '
                           f'{self.pol["usd_per_day"]:.2f}')
                cap = self.pol['max_total']
                if not why and cap is not None and self.total_live() >= cap:
                    why = f'over_cap: {self.total_live()} live >= max_total {cap}'
                if why:
                    self.no_start(wl, why)
                    return
                if self.start_instance(wl, self.wls[wl], reason='executor') is None:
                    break
        if self.executor and not self.dry:
            self.heartbeats()   # a new instance's lease from its first minute (no-op when nothing new)
