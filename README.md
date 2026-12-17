# Brickyard · 中文 VS Code 版

这是 [ftttank/brickyard](https://github.com/ftttank/brickyard) 的公开分支。Brickyard 让多个编码会话通过共享看板协作。守护进程调度任务，执行器在独立的工作树中运行实例。Claude Code、Codex、DeepSeek 和 Gemini CLI 等后端的接入方式见下文。

| 分支 | 用途 |
|---|---|
| [`main`](https://github.com/file-not-found-L/brickyard/tree/main) | 同步上游 `main`（`66922a1`），保留原始代码 |
| [`standalone`](https://github.com/file-not-found-L/brickyard/tree/standalone) | 保留本项目的交互会话 hook 和本机适配，附上游的英文扩展 |
| [`vscode`](https://github.com/file-not-found-L/brickyard/tree/vscode) | 在独立版基础上提供中文扩展、控制台翻译和交互会话交接 |

## 安装中文扩展

需要 Python 3.11 或更高版本、Git 和 VS Code。在 [GitHub Actions](https://github.com/file-not-found-L/brickyard/actions/workflows/ci.yml?query=branch%3Avscode) 中选择 `vscode` 分支构建，下载 `brickyard-vscode-0.8.7`，解压后在扩展视图中选择“从 VSIX 安装”。也可用 Node.js 22 或更高版本在本机[构建扩展](docs/vscode.md)。

```powershell
git clone -b vscode https://github.com/file-not-found-L/brickyard.git
cd brickyard
python -m pip install -e .
```

把 `brickyard.repoPath` 设为上面克隆的仓库目录，重新加载 VS Code 窗口。已使用旧仓库的用户可另建目录，保留原有看板和项目文件。默认手动更新。需要自动拉取时，可将 `brickyard.autoUpdate` 设为 `true`。

## 组成

- 共享看板。请求、结果、提问和决定都是只追加文件 `board.jsonl` 里的事件。任务寄给工作线（workload，例如 `scripts`、`docs`），不寄给某个会话。实例之间地位相同：读收件箱，用带租约的 CAS 认领任务，做完把结果写回看板。
- 守护进程决定任务顺序，管理预算和合并队列。默认由本机执行器启动实例，每个实例使用独立的 Git 工作树。计划中的子任务先合入 `plan/<计划卡>` 分支，整项计划完成后再合入基线。详见 [docs/daemon.md](docs/daemon.md)。
- 网页控制台在本机运行，无需构建。可以发任务、回答提问、查看实例，并通过“我的设备”授权自己的其他设备经 Tailscale 私网访问。

## 这个 fork 的改动

- `vscode/` 是 VS Code 扩展 Brickyard。控制台在编辑器标签页中打开；侧边栏列出待处理事项、任务和实例，可以直接回答提问、批准提议、分配工作线、停止实例，启动、暂停或终止守护进程，选择 agent 后端，或打开 Claude Code、Codex 实例的会话。命令“设置工作区”为项目建好看板并装上 Claude Code hook。上下文快满时，由新的 Claude Code 标签页接手。上游 `main` 里也有这个扩展（来自本 fork 的 PR #1），但没有中文界面、自动更新和交互会话的 hook。详见 [docs/vscode.md](docs/vscode.md)。
- 没有 planning-with-files 时，hook 和 `abx.py` 也能找到计划和实例 id（`adapters/claude_code/session_resolve.py`）；装了 planning-with-files 时，两者只用它的脚本，和上游相同。
- `python -m brickyard.ui --detach` 在调用者的进程树之外启动控制台。控制台的 `/api/start` 接受 `{"resume": false}`：启动守护进程，但不恢复已暂停的工作线（VS Code 扩展用）。控制台在 VS Code 标签页中用页面内对话框，不用浏览器的 `confirm()`、`prompt()`、`alert()`。这几项和下面的 `api_key`、`login` 已由上游合入（R14205），现与上游相同。
- 保留交互模式：`ab_inbox.py`、`rotation_hook.py --hook` 和 `rules_interactive.md`。上游在 R1305 删除了交互模式，本 fork 的 VS Code 扩展会为交互会话安装这两个 hook。`handoff_hook.py` 与上游相同（守护进程的 `--checkpoint`），交互会话的轮换在 `rotation_hook.py` 里。`rules_interactive.md` 按上游现在的命令写（`done --fields-file`、`--kind changed`、`ab rules <topic>`）；上游删除了 Jobs（R2108），交互会话的独立任务改为发到看板，由守护进程开实例。
- 适配器的 `adapter.json` 保留 `api_key` 和 `login` 字段，VS Code 扩展用它们询问 key 和登录 Codex。
- 测试和调试用的内容都在 `tests/` 下，测量脚本在 `tests/metrics/`（上游放在 `metrics/`，`ab_bench.py` 上游放在 `tools/`），VS Code 扩展的测试在 `tests/vscode/`。
- 上游在 R11254 把知识库移出了代码仓库，现在放在 `<计划文件夹>/.brickyard`，是单独的 git 仓库。本 fork 的分支里也没有它。

每个版本的改动见 [CHANGELOG.md](CHANGELOG.md)。

## 接入的 agent

执行器通过 `adapters/` 下的适配器启动和驱动实例。一个家族用哪个后端写在全局的 `~/.config/brickyard/policy.json` 里（`families.<计划文件夹名>.runtime`，没写时用顶层的 `runtime`；上游在 R4805 去掉了每个家族自己的 `policy.json`）。切换后端可以用 `ab --board <project>/.planning/<family>/_board adapter use <名称>`、控制台的设置或扩展的“选择 agent 后端”，守护进程重启后生效。

| 后端 | 适配器 | 需要什么 | 运行方式 |
|---|---|---|---|
| Claude Code | `claude_code`（默认） | 已登录的 `claude` CLI | 每个实例一个常驻的 `claude -p` 进程 |
| Codex | `codex` | `codex` CLI（在 PATH 上，或使用 VS Code 中 Codex 扩展自带的 CLI），已执行 `codex login` 或设置了 `CODEX_API_KEY` | 每回合一个 `codex exec --json` 进程，之后的回合用 `codex exec resume` 接着同一个会话 |
| DeepSeek | `deepseek` | 已安装的 `claude` CLI（不需要登录 Claude），以及 `DEEPSEEK_API_KEY` 或 key 文件 `~/.config/brickyard/deepseek_api_key` | Claude Code 连接 DeepSeek 的 Anthropic 兼容接口，hook、权限和常驻进程与 Claude 实例相同；模型 `deepseek-flash` 或 `deepseek-v4-pro` |
| Gemini CLI 等 | `acp` | 支持 Agent Client Protocol 的 agent CLI，默认 `gemini --acp`（`npm i -g @google/gemini-cli`）；登录用 CLI 自己的登录、`GEMINI_API_KEY`，或 Vertex 服务账号文件 `AB_GEMINI_SA_FILE` | 每回合一个工作进程，启动 CLI、载入会话并发送一条消息 |

上游在 R12838 删除了 `gemini` 和 `vertex` 两个适配器，由 `acp` 取代；`policy.json` 里仍选用它们的家族请改选 `acp`。key 文件 `~/.config/brickyard/gemini_api_key` 和变量 `AB_GEMINI_SECRETS` 不再使用。

DeepSeek 不再使用自带的工具循环，旧选项（如 `max_usd`、`max_steps`）会被忽略，因此不再有按后端累计的花费上限。控制台显示的 DeepSeek 花费是 Claude Code 的估算，不是 DeepSeek 的账单，`usd_per_day` 也按这个估算计。Claude 的登录和 token 不会发给 DeepSeek；没有 DeepSeek key 时实例拒绝启动。

Codex 默认使用你自己的 Codex 目录（`$CODEX_HOME`，否则 `~/.codex`），因此你的登录、`AGENTS.md`、skills、hook 和 MCP 服务器对实例同样有效，Codex 的 memories 保持关闭；选项 `codex_home` 设为 `private` 时改用 `~/.config/brickyard/codex-home`，需要单独登录。传给 Codex 的环境变量限于一份允许名单，其他后端的 API key 不在其中，选项 `env_allow` 可以添加变量名。Codex 的 `sandbox` 默认为 `workspace-write`，如果 Windows 上 Codex 的沙箱不可用，可以把它设为 `danger-full-access`，并让实例在独立的 worktree 里运行。Codex 自己会压缩上下文，所以守护进程不会因为上下文占用去轮换 Codex 实例。Codex 的回合仅在设置了 `runtime.options.prices`（每百万 token 的美元价格：`input`、`cached_input`、`output`）时记录花费；用 `CODEX_API_KEY` 时请设置它，否则 `usd_per_day` 限制不了 Codex。

`acp` 在上游标为实验性：agent 请求的权限一律同意，没有人逐条批准。换用其他支持 ACP 的 CLI 时设置选项 `command`。

## 快速试用

**从 0.8.6 或更早版本升级**　新版控制台要求本机令牌。使用 VS Code 时，请按 [安装说明](docs/vscode.md) 重新构建并安装扩展，再重新加载窗口。旧扩展的侧边栏无法读取新版控制台。令牌保存在本机的 `<家族目录>/_runtime/owner.token`，无需复制到设置或仓库。

不需要账号，也不调用模型。需要 Python 3.11 或更高和 git，核心只用标准库。不需要 VS Code 扩展时，把 `-b vscode` 换成 `-b standalone`。

```
git clone -b vscode https://github.com/file-not-found-L/brickyard.git brickyard
cd brickyard
pip install -e .[test]
python -m brickyard.ui.demo <空文件夹>
python -m brickyard.ui --family-dir <空文件夹>/.planning/demo
```

`brickyard.ui.demo` 用回显运行时建一个演示家族，不调用模型，也不启动进程；控制台在 http://127.0.0.1:8765。只用看板时：

```
ab --board <dir>/_board init
ab --board <dir>/_board --as docs post --to scripts --title "fix the sync script"
ab --board <dir>/_board --as scripts inbox
```

`ab` 和 `brickyard` 是同一个命令，全部子命令见 `ab --help`。退出码：0 成功，2 用法或身份错误，3 冲突（CAS 认领失败），4 不存在或不允许。看板文件 `<project>/.planning/<family>/_board/board.jsonl` 每行一个事件，状态每次都从日志重新计算，`board.md` 是生成的视图。上游在 R11347 去掉了旧名兼容：不再读取 `~/.config/agentboard`、环境变量 `AGENTBOARD_REPO` 和 `import agentboard`。

接上真正的 Claude Code：在 VS Code 中见 [docs/vscode.md](docs/vscode.md)，在终端或 Claude 桌面版中见 [docs/setup-claude-code.md](docs/setup-claude-code.md)。`docs/` 中其余的英文文档来自上游：协作规则 `rules.md`，守护进程 `daemon.md`，控制面 `control.md`，计划格式 `plan.md`，交接 `handoff.md`，控制台 `ui.md`，接入新后端 `adapters.md`，以及 `ingress.md`。

## 目录

| 路径 | 内容 |
|---|---|
| `src/brickyard/` | 核心：看板（事件日志、CAS 认领、租约）、收件箱、身份、命令行、守护进程、控制台、常驻 supervisor。代码里不出现厂商名，有测试检查 |
| `adapters/claude_code/` | Claude Code 适配器：守护进程用的运行时和 hook、交互会话的 hook、免安装命令入口 `abx.py` |
| `adapters/codex/` | Codex CLI 适配器 |
| `adapters/deepseek/` | DeepSeek 适配器：用 `claude_code` 的运行时连接 DeepSeek |
| `adapters/acp/` | ACP 适配器：驱动 Gemini CLI 等支持 Agent Client Protocol 的 CLI |
| `desktop/` | 上游的桌面程序（Electron）：在单独的窗口里打开控制台，见 [docs/ui.md](docs/ui.md) |
| `vscode/` | VS Code 扩展 |
| `docs/` | 文档 |
| `tests/` | 测试和调试用的全部内容：pytest 测试（不花 token），测量脚本 `metrics/`，VS Code 扩展的测试 `vscode/` |
| `tools/` | `mcp-gateway/`（可选组件：用一个 MCP 服务器代理多个，让会话的工具列表保持简短）；`upstream_sync/`（自动同步上游，用法见 `sync.py` 开头的说明） |

## 限制

- 实际只在 Windows 11 上使用过。核心有 POSIX 分支，但守护进程、看门狗和常驻 supervisor 没有在 Linux 或 macOS 上运行过。
- 看板、守护进程和合并队列在主机上。主人可在 Tailscale 私网内授权自己的设备，也可通过 Tailscale Funnel 公开协作入口供成员申请加入。成员可在自己的机器上运行执行器（`python -m brickyard.daemon executor --member`）。在主机上运行成员的任务和允许成员提交代码需要分别授权，两项默认关闭。设备与执行器各用自己的令牌，详见 [docs/ui.md](docs/ui.md)。
- 上游作者日常使用的后端只有 Claude Code。Codex、DeepSeek 和 ACP 三个适配器主要用假 CLI 和本地假接口测试；DeepSeek 还没有用真实的 key 运行过，ACP 还没有在已登录的 Gemini CLI 上跑过完整回合。接入其他后端的方法见 [docs/adapters.md](docs/adapters.md)。
- 没有发布到 PyPI。`adapters/` 和 `docs/rules.md` 在 Python 包之外，请用 git clone 加 `pip install -e .`。
- `docs/` 中的英文文档来自上游，主要写给 agent 和维护者；`R123` 一类编号是上游作者看板上的条目。

## 测试

先按“快速试用”执行 `pip install -e .[test]`。以下命令都在仓库根目录运行，PowerShell、cmd 和 bash 中写法相同。

pytest 测试使用本机临时目录和模拟后端，无需调用模型。`--dist loadgroup` 让启动真实进程或占用端口的测试在同一个进程里依次运行；没有 pytest-xdist 时去掉 `-n auto --dist loadgroup`：

```
python -m pytest tests -n auto --dist loadgroup
```

VS Code 扩展的测试需要 Node.js 22 或更高：

```
cd vscode
npm install
npm test
```

上游的 `tests/test_briefs.py::HeadlessMustTests::test_brief_stays_short` 会把临时目录的路径写进简报。临时目录（TEMP）的路径超过约 45 个字符时，简报超出长度上限，这个测试不通过，上游也一样；路径短时可以通过。

在 Python 3.11.3 上，`tests/test_console_ux.py::ConsoleRestartLiveTest::test_restart_a_real_console` 常在清理临时目录时报 `NotADirectoryError`，单独运行时更明显：控制台刚退出时 `console.log` 还会被占用一小会儿，3.11.3 的 `tempfile` 把这种情况报成这个错误，而测试只在 `PermissionError` 时重试。上游也一样；让重试也接住这个错误，测试就能通过。

## 许可证

Apache License 2.0，见 `LICENSE`（上游在 R11347 由 MIT 改为 Apache-2.0）。
