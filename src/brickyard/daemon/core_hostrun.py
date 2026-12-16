"""Daemon tick steps (R16744): the cards this machine works for a member, and the owner's two switches per member
(members.settings host_runs / can_code). What such an instance may do on the board: brickyard.hostrun.
A mixin of core.Tick sharing its state; helpers and constants from core_lib, never from core."""
from .. import hostrun, members
from ..board import AUTO, Conflict, merge_tracked
from ..board_base import host_member
from .registry import TERMINAL


class HostRunSteps:
    def host_upkeep(self):
        """Before anything starts: a member's card waiting for its first start here goes back to their own executor
        once the owner turned the switch off or revoked them (Board.host_off); one already started is finished here.
        Judged on the daemon's side, so a revoke from the command line counts as one from the console."""
        self.sweep_hostrun()
        if self.dry or self.member_exec:
            return
        on, moved = {}, []
        for it in list(self.items.values()):
            m = host_member(it)
            if not m or it['state'] != 'open' or it.get('last_claim_t'):
                continue
            if m not in on:
                on[m] = members.settings(self.family_dir, m)['host_runs']
            if on[m]:
                continue
            try:
                self.board.host_off(it['id'])
            except Conflict:        # started, closed or given back meanwhile
                continue
            moved.append(it['id'])
            self.log('host_off', workload=it['to'], item=it['id'], member=m,
                     reason=f'{m} is not run by this computer any more')
        if moved:
            self.refresh_board()

    def sweep_hostrun(self):
        """The credential of an instance that is not live goes."""
        if not self.dry:
            hostrun.sweep(self.family_dir, [r['id'] for r in self.reg.instances.values()
                                            if r['state'] not in TERMINAL], self.now)

    def member_barred(self, member):
        """-> True when `member`'s code is not taken: the owner has not turned "may contribute code" on."""
        return bool(member) and not members.settings(self.family_dir, member)['can_code']

    def code_barred(self, rec):
        """-> True when instance `rec`'s branch holds work for such a member: it was run for them, or it repairs the
        failed merge of a card of theirs."""
        if self.member_barred(rec.get('host_run')):
            return True
        for i in (self.items.get(rec.get('preclaimed') or '') or {}).get('repairs') or ():
            it = self.items.get(i) or {}
            if self.member_barred((it.get('delivery') or {}).get('member') or it.get('assignee')):
                return True
        return False

    def drop_barred_merges(self):
        """A card handed in while the switch was on and not merged when the owner turned it off: its branch does not
        land, and the card says why instead of waiting for a merge that never comes."""
        if self.dry:
            return
        for it in list(self.items.values()):
            m = it.get('merge') or {}
            who = (it.get('delivery') or {}).get('member') or it.get('assignee')
            if m.get('state') not in ('pending', 'failed') or not merge_tracked(it) or not self.member_barred(who):
                continue
            try:
                self.board.drop_merge(it['id'], f'主人没有给 {who} 开“可贡献代码”，这个分支的代码不合并', 'daemon', AUTO)
            except Conflict:
                continue
            self.changed = True
            self.log('merge_barred', workload=it.get('to'), item=it['id'], member=who, branch=m.get('branch'))
