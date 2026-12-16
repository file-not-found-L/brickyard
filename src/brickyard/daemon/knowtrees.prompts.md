The words knowtrees.py gives an instance: the knowledge-only cards, and the refusals of a member's hand-in. How this
file is written: prompttext.py.

@@ take.no-repo
class: interface
watch: [#take_member, brickyard:src/brickyard/memberwork.py#done]

this board has no knowledge repository to take knowledge into

@@ take.nothing
class: interface
watch: [#take_member, brickyard:src/brickyard/memberwork.py#done]

nothing

@@ take.not-at
class: interface
watch: [#take_member, brickyard:src/brickyard/memberwork.py#done]

the host has ab/{iid} of your knowledge clone at {got}, not {sha}: push it again (`ab done` does)

@@ take.branch-failed
class: interface
watch: [#take_member, brickyard:src/brickyard/memberwork.py#done]

git branch {br}: {out}

@@ take.commit-failed
class: interface
watch: [#take_member, brickyard:src/brickyard/memberwork.py#done]

commit in {path}: {out}

@@ conflict
class:
  - habit: 按两边的意思合好这些条目
  - wish: 只改知识，不碰代码
  - interface: the rest
watch: [#conflict_body, #land]

卡 {iid} 的知识分支 {br} 合进知识仓库 {repo} 时冲突（两张卡改了同一条知识）：{files}。已撤销这次合并，{iid} 的知识暂时没进主干。

在你自己的知识工作目录里（brief 里写的 knowledge/ 所在的文件夹）运行 `git -C <那个文件夹> merge {br}`，按两边的意思合好这些条目并提交。你的卡 done 后 daemon 把你的分支合进主干，{br} 随之合入并删除。只改知识，不碰代码。

@@ member-conflict
class:
  - habit: 按两边的意思合好冲突的条目
  - wish: 只改知识，不碰代码
  - interface: the rest
watch: [#member_conflict_body, #take_member]

成员交卡 {iid} 时推来的知识（知识仓库里的 {ref}）和主机上这张卡原有的知识分支 {br} 冲突，已撤销合并，成员的那份暂时没进 {br}。

在卡 {iid} 的知识工作目录（计划文件夹下 _runtime/kwt/{iid}）里运行 `git merge {ref}`，按两边的意思合好冲突的条目并提交；卡 {iid} 生效时 daemon 把 {br} 合进知识主干。只改知识，不碰代码。

@@ rejected
class:
  - wish: 只改知识，不碰代码
  - interface: the rest
watch: [#rejected_body, #land]

卡 {iid} 的知识分支 {br} 合进知识仓库 {repo} 时，仓库的提交检查拒收了它（技能文件的文件头读不出来，或知识条目不合规；R11968-3）。已撤销这次合并，{iid} 的知识暂时没进主干。检查报的问题：
{lines}

在你自己的知识工作目录里（brief 里写的 knowledge/ 所在的文件夹）运行 `git -C <那个文件夹> merge {br}`（同一个检查会再报一遍），改好这些文件再提交。你的卡 done 后 daemon 把你的分支合进主干，{br} 随之合入并删除。只改知识，不碰代码。
