Interactive Claude Code rotation instructions and successor messages.

@@ background
class: interface
watch: [#background_line]

Background: long-lived workstream `{workload}` of plan family `{family}`, rotated because its previous session {if pct}reached {pct}% of its context window{end}{if no pct}neared the end of its context window{end}. All state is in the plan `{plan}`{if board} and the board `{board}` (hand-off notice, claims){end}.

@@ work
class: interface
watch: [#successor_brief]

Work in `{root}` (or in the worktree you were started in, if you were given one).

@@ board-setup
class: interface
watch: [#successor_brief]

The plan rules you need are in this brief and the coordination rules; do not load the planning skill as a routine step, and do not write progress.md (reconcile generates it).

@@ plan-brief
class: interface
watch: [#successor_brief]

You are the next instance of the long-lived workstream `{workload}`; your predecessor retired to keep its context small. You have no memory of its conversation: the plan files are the whole state.

1. {work}
2. Call Skill(planning-with-files) first, then arm the plan from the project root: `bash ~/.claude/scripts/pln_pointer_arm.sh "{name}"`. When you first write to progress.md, start a new `## Session` heading.
3. Read the plan: `{plan}` (task_plan.md, findings.md, progress.md; not the archives).
4. Continue from the plan's `## Next Step`.

@@ rotate
class:
  - interface: the workload and its context use
  - wish: finish only the current step, answer or pass on the user's message
watch: [#rotation_lines]

[handoff] Context is at {pct}% ({used}k of {window}k tokens). Rotate workload `{workload}` (plan `{name}`) to a fresh instance now: rolling replace. Finish the step you are on and start nothing new. If the user message above is quick, answer it first; otherwise pass it to the successor in the brief. Do these in order:

@@ board-flush
class: interface
watch: [#rotation_lines]

1. {flush} In a git worktree, commit your code afterwards.

@@ board-write
class: interface
watch: [#rotation_lines]

2. Write the hand-off; it releases your claims so the successor can take them at once: `{abx} handoff --board "{board}" --as {workload} write --plan-dir "{plan}" --doing "<what you were in the middle of>" --next "<the single next step>" --thread "<open thread>"` (repeat --thread per open thread; --note for anything else).

@@ plan-flush
class: interface
watch: [#rotation_lines]

1. Flush the plan: Skill(planning-with-files), then bring `{plan}/task_plan.md` (phase status, state zone, `## Next Step`), findings.md and progress.md up to date, as /pln-end step 3 describes. In a git worktree, commit afterwards.

@@ vscode-start
class: interface
watch: [#rotation_lines, #_host]

{n}. Do not start a session yourself and do not fork or continue this conversation for it. Ask the user to run the VS Code command "Brickyard: Start Successor Session" and pick `{workload}`: it opens a new Claude Code tab with the successor brief filled in.

@@ vscode-retire
class: wish
watch: [#rotation_lines]

{n}. Retire: tell the user that in one line, and stop working here. If you are woken again, reply in one line and do nothing else.

@@ start
class: interface
watch: [#rotation_lines, #_autostart]

{n}. Start the successor: start_session with context "fresh", initiation "{init}"{if no auto} (rotation is not pre-authorized here, so it shows as a card; tell the user to start it. Setting AB_HANDOFF_AUTOSTART=1 for this family pre-authorizes it.){end}, title "{family}/{workload} (rotated)", background = the Background below, prompt = the Brief below. In a plain checkout use use_worktree false (same folder). In a git worktree use use_worktree true with source_branch = your branch, after the commit in step 1 (detach_session refuses a session that shares your worktree). Then detach_session(<its id>). Do not use hand_off_to_session for this: it forks this conversation, so the successor would start near the threshold.

@@ retire
class:
  - interface: clearing the plan pointer
  - wish: tell the user once and stop here
watch: [#rotation_lines]

{n}. Retire: {if no board}`bash ~/.claude/scripts/pln_pointer_clear.sh`, {end}tell the user in one line that `{workload}` continues in the new session, and stop working here. If you are woken again, reply in one line and do nothing else.

@@ brief-title
class: interface
watch: [#rotation_lines]

Brief:

@@ not-rotating
class: interface
watch: [#render, #_ownership]

[handoff] Not rotating: `{workload}` {if other}is run by daemon instance {other}{end}{if no other}was already handed off by this session{end}. Do not start a successor and do not edit this plan; answer the user in one line and point them to the console.

@@ daemon-retire
class: interface
watch: [#render, #_ownership]

Then end your turn: the daemon sees your hand-off and starts the successor itself. Do not call start_session.

@@ received
class: interface
watch: [#successor_lines]

[handoff] your predecessor left hand-off {id} (next: {next}){if released}; released {released}{end}. Read it: `{handoff} show --latest`; take its claims back: `{handoff} reclaim --latest`.
