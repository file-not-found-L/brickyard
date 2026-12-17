# 接上 Claude Code：完整步骤（试用）

在 VS Code 里使用见 `vscode` 分支的 [docs/vscode.md](https://github.com/file-not-found-L/brickyard/blob/vscode/docs/vscode.md)。没有 planning-with-files 时，hook 和 `abx.py` 会自己找计划和实例 id（`adapters/claude_code/session_resolve.py`），下面第 3 步的 hook 照样可用。装了 planning-with-files 时，两者只用它的脚本，和上游相同：没有挂载计划的会话没有计划，hook 不输出。

**它怎么干活**：会话之间不互发消息，请求和结果都发到共享看板、按 workload 名字寄送。一轮 = 一张卡：
守护进程（daemon）为一张卡起一个实例，实例手里没有卡了就被停掉（一卡一实例，没有一直开着的 worker）；
某个 workload 积压独立的卡时并行多开实例；请求方标了 `--wait`，做事方完成后会叫醒它。
默认全自动：起实例、上下文到 15 万 token（`rotate_at_tokens`）时交接给新实例接着做同一张卡、扩缩、暂停/恢复都由守护进程按你设的策略执行，超出策略的动作会先问你。

## 1. 安装
```
git clone -b standalone https://github.com/file-not-found-L/brickyard.git brickyard   # 中文 VS Code 扩展请用 -b vscode；下文 <REPO> = 它的绝对路径
pip install -e <REPO>[test]                 # Python ≥ 3.11，核心只用标准库
```
上游已改名为 brickyard（R8721）：Python 包是 `brickyard`，命令 `brickyard` 和 `ab` 相同，配置目录是 `~/.config/brickyard`。上游在 R11347 去掉了旧名兼容，旧的 `~/.config/agentboard` 不再被读取，需要时请手动复制。
用 Gemini 时走 ACP 适配器（`adapters/acp`）：装好 Gemini CLI（`npm i -g @google/gemini-cli`），用它自己登录一次，或设置 `GEMINI_API_KEY`；已设 `AB_GEMINI_SA_FILE`（Vertex 服务账号）时，Gemini CLI 用它走 Vertex。
用 DeepSeek 时由 Claude Code 连接 DeepSeek 的接口：需要 `claude` CLI，以及 `DEEPSEEK_API_KEY` 或 `~/.config/brickyard/deepseek_api_key`。
想在 Git Bash 里直接输入 `ab`，可以把 `adapters/claude_code/ab` 链接到 PATH 上的目录（复制过去时设 `BRICKYARD_REPO`）；它靠 planning-with-files 找计划，没装时用 `abx.py ab …`。

## 2. 选一个项目和计划
项目用 planning-with-files 的布局：家族顶层计划 `<project>/.planning/<family>/`，各工作线 `<project>/.planning/<family>--<workload>/`。
```
python -m brickyard --board <project>/.planning/<family>/_board init      # 建看板（只新建这个目录）
```
在 `<family>/task_plan.md` 里加一张规格表（reconcile 和守护进程都读它）：
```
## Workloads
| Workload | Kind | Executor | Desired | Max | Owns | Notes |
|---|---|---|---|---|---|---|
| scripts | long | ai | running | 2 | scripts/ | 共享脚本 |
| docs    | long | ai | running | 1 |  |  |
```

## 3. 交互会话的 hook（可选，只在这个项目里装，不动全局 ~/.claude）
守护进程启动的实例自带规则和 hook（只加在那个进程上），不需要这一步。上游的交互会话不接看板（R1305）；本 fork 保留了交互模式：想让你自己开的会话看到收件箱、上下文到 85% 时提示轮换，就在 `<project>/.claude/settings.json` 里加 hooks（已有文件就合并进 `hooks`）：
```json
{"hooks": {
  "UserPromptSubmit": [{"hooks": [
    {"type": "command", "command": "python \"<REPO>/adapters/claude_code/ab_inbox.py\" --hook prompt"},
    {"type": "command", "command": "python \"<REPO>/adapters/claude_code/rotation_hook.py\" --hook"}]}],
  "PostToolUse": [{"matcher": "Write|Edit", "hooks": [
    {"type": "command", "command": "python \"<REPO>/adapters/claude_code/ab_inbox.py\" --hook posttool"}]}]
}}
```
0.3.x 写的是 `handoff_hook.py --hook`；上游把 `handoff_hook.py` 改成了守护进程的 `--checkpoint`，交互轮换现在在 `rotation_hook.py` 里，请把这一条换掉。
把 `python` 换成完整路径时请用正斜杠，且路径不加引号（Git Bash 会去掉反斜杠，PowerShell 不接受加了引号的第一个词）；路径含空格时改用 Claude Code 的 exec 形式 `{"type": "command", "command": "<python 完整路径>", "args": ["<REPO>/adapters/claude_code/ab_inbox.py", "--hook", "prompt"]}`，这需要支持 hook `args` 的 Claude Code 版本（2.1.330 支持）。
`<project>/CLAUDE.md` 加一段，让会话知道规则和命令：
```
本项目用 brickyard 看板协作：规则见 <REPO>/docs/rules.md、
<REPO>/adapters/claude_code/rules_interactive.md。命令：python "<REPO>/adapters/claude_code/abx.py" ab inbox|claim|done|post …
```
`ab_inbox.py` 在没有看板的计划里不输出。`rotation_hook.py` 在没有看板的计划里仍按 planning-with-files 的方式提示轮换，设置了 `AB_HANDOFF_HOST=vscode` 时不输出。两个 hook 出错都不阻塞。
没装 planning-with-files 时，在项目里打开的会话属于工作线 `<family>`（家族的顶层计划），看到的是寄给 `<family>` 的任务。要以其他工作线的身份工作，给命令加 `--as <workload>`（例如 `abx.py ab --as scripts inbox`），或者在设置了 `AB_PLAN_DIR=<project>/.planning/<family>--<workload>` 的环境里启动会话。自动查找要求离工作目录最近的 `.planning` 里只有一个带看板的家族；有多个时 hook 不输出，请在 `.claude/settings.json` 的 `env` 里设置 `AB_DEFAULT_PLAN_DIR=<project>/.planning/<family>`，或者用 `AB_PLAN_DIR` 启动会话。

## 4. 启动守护进程
```
python -m brickyard.daemon --family-dir <project>/.planning/<family> init-policy     # 写 ~/.config/brickyard/policy.json 模板（已有则不动），然后改
python -m brickyard.daemon --family-dir <project>/.planning/<family> tick --dry-run   # 只打印它会做什么
python -m brickyard.daemon --family-dir <project>/.planning/<family> run             # 一直运行；Ctrl-C 停
```
`init-policy` 写进去的默认运行时是 **resident**：每个实例是一个 `claude -p --input-format stream-json`
进程，从起实例开着，到它手里的卡结束、实例被停为止（中间等子卡或等你回答时进程留着，回来接着同一个会话），由一个小 supervisor 托管，监听自己的 `127.0.0.1` 端口
（默认 47200–47299，像每个实例一个 uvicorn worker）。守护进程只往端口发回合、读 `/health`；
守护进程或控制台重启不影响它们，重启后按 `_runtime/instances.json` 里记的端口和 pid 重新接上，不会重复启动；
supervisor 或 claude 进程死了，实例记为 failed，再按原规则补一个新实例。
权限默认 `acceptEdits` + 需要询问的一律拒绝，只放行看板命令（`abx.py` shim）；skill 和斜杠命令关掉。
- 资源：每个开着的实例约 200–400 MB 内存（claude 进程，外加你设置里的 MCP 服务器）+ 约 30 MB（supervisor），
  空闲时不调用模型、几乎不占 CPU；6 个实例约 1.5–4.5 GB。
- 花费上限：守护进程照旧在当天预算用完后不再发回合；但 resident 模式的进程没法按回合设 `--max-budget-usd`
  （那是整个进程寿命的上限），需要的话设 `runtime.options.max_process_usd`。
- 想回到“每回合一个 `claude -p --resume` 进程”：`policy.json` 里 `runtime.options.mode` 改成 `per_turn`。
- 在终端里接着某个实例聊：先停掉它的进程（spec 里 Desired 改成 `paused` 等下一次 tick，或
  `python -m brickyard.resident stop --port <端口>`），再 `cd <workdir> && claude --resume <实例 id>`。
  同一个会话不要让两个进程同时开着。

## 5. 默认策略（`~/.config/brickyard/policy.json`，你设一次）
所有计划共用这一个文件：顶层对所有计划生效，`families.<计划文件夹名>` 里写只给某个计划的设置。计划文件夹里不再有自己的 `policy.json`（R4805），有也不读；`ab adapter use` 和控制台的设置也写在这里。
| 键 | `init-policy` 模板 | 7 个 workload 的建议值 | 含义 |
|---|---|---|---|
| `max_total` | 6 | 6 | 整个家族同时存在的实例（你自己的会话也算） |
| `max_concurrent_turns` | 6 | 3 | 同时在跑的回合（花额度的是回合） |
| `usd_per_day` | 不设（没有每日上限） | 30 | 失控刹车；订阅下这个数是估算 |
| `require_approval` | spend_over_budget, over_cap, irreversible, direction, install | 同左 | 这些动作永远先问你；只给这个家族加的类别写在 `<计划文件夹>/.brickyard/approval.json`（R12959），两处合并 |
| `rotate_at_tokens` / `autostart_handoff` | 150000 / true | 150000 / true | 上下文到 15 万 token 时交接，交接后自动起新实例（不看模型窗口多大） |

`run` 之前请在 `policy.json` 里设好 `usd_per_day`，并按需要调低上面两个上限。

## 6. 看状态
```
python -m brickyard.control reconcile --family-dir <project>/.planning/<family>   # 生成 <family>/dashboard.md
python -m brickyard.daemon --family-dir <project>/.planning/<family> status       # 实例（含 resident 端口）、花费、等你处理的、最近动作
```
`dashboard.md` 顶部"Waiting on you"就是要你批的；批：`python -m brickyard.daemon ... approve <id>`。

## 7. 卸载 / 回滚
1. 停守护进程（Ctrl-C）。各实例的 claude 进程不随它退出：先把 spec 里各 workload 的 Desired 改成 `paused`
   再跑一次 `tick`（会先交接再停），或逐个 `python -m brickyard.resident stop --port <端口>`（端口见 `status`）。
2. 装过第 3 步的 hook 时，删掉 `<project>/.claude/settings.json` 里那三条 hook 和 `CLAUDE.md` 里那段。守护进程启动的实例的 hook 只加在它自己的进程上，不用删。
3. 把 `<family>/_board` 改名（看板 hook 立刻静默）；`_runtime/`、`decisions.jsonl` 留作记录。
项目文件和计划文件本身不会被这些步骤改动。
