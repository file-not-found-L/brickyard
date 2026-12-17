# Board rules for interactive Claude Code sessions

For a session a person is talking to (desktop, terminal or VS Code). This file exists only in this fork: upstream
removed the interactive mode (R1305). Headless daemon instances read no rules file: their start brief
(`src/brickyard/daemon/briefs.py`) is complete. The rule texts below are upstream's, in short form; the full text
of each moment's rule is one command away: `ab rules <topic>` (`ab rules` lists the topics), and
`ab <command> --help` shows each command's options. General rules and the reasons behind them: `docs/rules.md`.
Neutral protocols: `docs/ingress.md` (decision table), `docs/handoff.md` (hand-off).

`ABX` = `python "<repo>/adapters/claude_code/abx.py"` (works without `ab` on PATH; the hooks print the
full path). Board and workload come from the plan the hooks found (`session_resolve.py`: your armed plan, or
the workspace's; pass `--board "<root>/.planning/<family>/_board" --as <workload>` if you have none); you
never pass a session id.

**No session tools, or no planning-with-files.** Rotation uses the `start_session` / `detach_session` tools.
Without them (check your tool list; in the VS Code extension of the vscode branch, which sets
`AB_HANDOFF_HOST=vscode`, the hook says so): write the hand-off as the hook says, then ask the user to start a
new session whose first message is the output of
`python "<repo>/adapters/claude_code/rotation_hook.py" --successor-prompt <plan dir>` (in VS Code: the command
"Brickyard: Start Successor Session", which the hook names). Without the planning-with-files scripts
(`~/.claude/scripts/pln_*`), a board plan needs none of them: follow the hook's steps, keep the session tools
where you have them, and skip `Skill(planning-with-files)` and the `pln_pointer_*` scripts. A plan without a
board still needs planning-with-files.

## 0. Board rules
Commands (Bash tool): `ab inbox` · `ab list --mine` · `ab show <id>` · `ab claim <id>` · `ab note <id> --text "…"` ·
`ab done <id> --fields-file <path>` · `ab wait <id> --on <condition> --fields-file <path>` ·
`ab post --to <workload|user|*> [--kind request|decision|changed|report|notice|incident] --title "…" [--body "…"]
[--parent <id>] [--after <id>] [--touches <path,…>]` · `ab read <id>` · `ab release <id>` · `ab proc add|rm|list` ·
`ab code map [<repo>:<path>] [--grep <word>]` · `ab precheck` · `ab rules <topic>`.
- Handing in a result: write it as one JSON object to a file with your file-writing tool (no shell quoting),
  then `ab done <id> --fields-file <path>` (`wait` too). Required keys: `conclusion`, `explain`, `basis`,
  `knowledge` (the entry you wrote, or `"none"`). The keys are in `src/brickyard/result_schema.json`.
  See `src/brickyard/result_schema.prompts.md` for field descriptions. A refusal names the JSON path to fix.
- Code items: `ab code map` and `ab plan knowledge find` before reading code (R2802).
- User preferences come from `[user]` in `~/.config/brickyard/config.toml` (`userprefs.py`).
- Check the item's `modify:` line before acting. With `yes` or no line, work within scope. With `prompts`,
  edit only the named prompts and their tests. With `no`, leave maintained files unchanged and put any
  proposed changes in the result's `checklist`, with a `cause` for each to-do (`ab rules root-cause`,
  `ab rules checklist`). With `discuss`, submit a Plan with a `checklist` and put questions in `explain`.
  If an answer leaves Allow changes unchecked, keep unapproved changes on the checklist (R18157).
  Ask the user only about goals, scope, permissions, irreversible steps or money (R1446).
- Questions for the user: `ab post --to user --kind request --title "<one question>" --body "…"` with one
  `--option "KEY|label|why"` per alternative and `--recommend KEY`; `--needs-changes` when every answer means
  changing code (the console then asks for the Allow changes tick, R14079); its output says how to wait
  (`ab rules ask`).
- Acting on an answer: name the question id (`--ref <qid>` or in `explain`) or run `ab read <qid>`.
- `done` means live: the user can see it now (committed code too, once the merge queue lands it; a step after
  the merge: `--after-merge "<step>"`). Otherwise `ab wait <id> --on restart:<proc>|children|child:<id>|after:<id>|merges:<n>|user
  --fields-file <path>`; the board closes it when nothing is pending (R300). `user` is refused unless this claim
  posted a card to the user (R14066-1): wait on the question with `after:<qid>`. Under a daemon you do not merge
  or restart yourself (R397).
- More than one turn of work, or parts another worker could start now: post each part with
  `ab post --to <your workload> --parent <id>`, then `ab wait <id> --on children` (R913; `ab post` prints the rest).
- `--touches <path,…>` names the repo files a posted card will change (`-` = no code; default: the code paths its
  text names): a live card of the same workload that changes one of them takes the new one in, or holds it until
  that one lands (R13205).
- A card of another family is written `<family>:<id>`; a bare id is a card of this board (R13077).
- Commit and tests: `ab rules commit` (one commit per task, `R<id>: ` in the subject; only the tests for what you
  changed; `ab done` runs the precheck). Plan files: `ab rules plan`. Background processes: `ab rules proc`.
  Knowledge entries: `ab rules knowledge`.
- Items of `type: plan-trim` and `[merge] …` carry their own how-to in their body.

## 1. New instructions while you work (ingress)
New user messages that arrive while you work show up between your steps. Start anything that takes more
than a minute or two with `run_in_background` so they can. The branches are `docs/ingress.md`'s:

| Branch | Tool calls |
|---|---|
| 1 tiny | none now; answer after the current step, then resume |
| 2 touches your files or needs your result | `ABX ab post --to <your workload> --title "…" --body "…" [--after <current id>]`; tell the user the id |
| 3 another workload with a live instance | `ABX ab post --to <workload> --title "…" --body "…"` (add `--wait` only if you need the result to continue) |
| 4 independent | `ABX ab post --to <workload> --title "…" --body "…"` with everything it needs (the instance that takes it has never seen your conversation); the daemon starts an instance for it when the cap allows, else it stays queued |

Upstream removed Jobs (R2108): there is no `jobs` command and no separate session per job any more.

## 2. Rotation at 85% (long-lived workloads)
Hooks don't get the context %; `rotation_hook.py` derives it from the transcript (same method as
`context_guard.py`) and, the first prompt at or past the threshold, prints the exact steps. They are:
1. Flush the plan: `Skill(planning-with-files)`, then update task_plan.md (phase status, state zone,
   `## Next Step`), findings.md, progress.md as `/pln-end` step 3 says (`/pln-end` itself is user-only).
   In a git worktree, commit. A daemon-managed plan (task_plan has `## Workloads`) has no Next Step and
   its progress.md is generated: there, flush = `knowledge/<slug>.md` + plan lint +
   `git -C <plan> commit … -- knowledge/<file>` (findings.md when the plan has no knowledge/) plus
   `ab note` on your items, and leave task_plan.md / progress.md alone.
2. `ABX handoff --board "<board>" --as <workload> write --plan-dir "<plan>" --doing "…" --next "…"
   --thread "…"` — releases your claims.
3. `start_session`: `context: "fresh"` (a fork would carry this whole context into the successor, which
   is also why `hand_off_to_session` is not used for rotation); `prompt`: the printed Brief (add the
   user's last message if you didn't get to it); `background`: the printed Background (≥80 chars);
   `initiation`: `"user_asked"` only when rotation is pre-authorized (`AB_HANDOFF_AUTOSTART=1`),
   otherwise `"own_initiative"`, which shows a card the user starts, so say so in your reply; checkout:
   plain folder → `use_worktree: false`; git worktree → `use_worktree: true`, `source_branch: <your
   branch>` after committing (the successor's plan copy is then its own worktree's).
4. `detach_session(<new session id>)` so you are not continued at each of its turn ends.
5. `bash ~/.claude/scripts/pln_pointer_clear.sh`; one line to the user; stop. If woken again, reply in
   one line and do nothing.

The successor's brief makes it arm the same plan (`bash ~/.claude/scripts/pln_pointer_arm.sh "<plan>"`
from the project root, after `Skill(planning-with-files)`; the brief never says "run /pln-open", a slash
command in a prompt is not a keystroke), read the plan, `ABX handoff … show --latest`,
`ABX handoff … reclaim --latest`, `ABX ab … inbox --all`, and continue from the next step.

The hook prints once per crossing (state in `%TEMP%\brickyard-rotation\<session>.json`). If the user says
"keep going here", keep going; it will not nag again unless context drops below and crosses again or a
second level is configured (`AB_HANDOFF_PCT=85,95`).

## 3. Messaging other sessions, plan notices
- Don't use `send_message` / `SendMessage` for requests, results, FYI, status or acks: `ab post` / `ab done`.
- Use a direct message only when the target must act **now** (something live is going wrong, the user is
  blocked on it), and also `ab post` the same content.
- `/pln-open` and `/pln-end` notices to collaborators become `ab post --kind notice --to <workload>`,
  not messages.
