# 更新记录

标有“VS Code 扩展：”的条目只适用于 `vscode` 分支，其余条目两个分支都适用。

## 0.8.7

- VS Code 扩展：默认手动更新。控制台或共享看板标签页隐藏时，代理会断开该标签页的事件流，停止转发状态查询，保留页面和输入草稿。

- 独立版和中文 VS Code 版迁至 [file-not-found-L/brickyard](https://github.com/file-not-found-L/brickyard)，分别使用 `standalone` 与 `vscode` 分支。`main` 保持与公开上游一致。

- 同步上游 `main`（`66922a1`，比 `72a9c07` 多 256 个提交）。
- 守护进程调度任务并合并结果，默认启动本机执行器管理实例。将策略 `owner_executor` 设为 `false` 可恢复原来的执行方式（R14811、R15612）。
- 计划分支默认开启。子任务先合入 `plan/<计划卡>`，计划完成后整体合入基线。依赖这些结果的外部任务等待基线更新（R16253、R16674）。
- 计划清单逐项记录验收条件、限制和验证证据。没有获得修改许可时，建议的改动及原因写入清单（R16513、R16517、R18157）。交互会话的规则同步说明各类修改权限和结果字段的位置。
- 本机控制台和侧边栏改用令牌认证（R16741）。旧版扩展需要重新打包安装。新增“我的设备”，可经 Tailscale 私网访问自己的看板，也可将控制台添加到手机主屏幕（R16742、R16743、R16618-2）。
- 看板主人可分别授权成员在主机执行任务、提交代码，两项默认关闭。每个执行器有独立的机器令牌，已有的 `runner.json` 在第一次运行时自动补齐（R16744、R16747）。
- 合并测试和预检轮流运行，单项测试超时会结束本轮测试（R15510、R15512）。提示文字移入模块旁的 `*.prompts.md`，构建 Python 包时一并收录（R17242）。
- 修复了 Windows 上等待测试锁后立即取得锁时，队列日志可能遗漏等待记录的问题。保留的 Claude Code 交互 hook 也改用独立的提示文件。
- VS Code 扩展：侧边栏读取本机令牌，中文控制台代理仅为通过同源检查的本机标签页转发令牌请求。共享看板使用独立的成员令牌。
- VS Code 扩展：补齐设备注册、协作权限、任务执行位置、计划验收、重连和主屏幕安装等界面的中文翻译。
- VS Code 扩展：同步工具的指令移入独立文件。检查新译文时区分本项目的改动和上游原文。

## 0.8.6

- 同步上游 `main`（`72a9c07`，比 `a90e133` 多 37 个提交）。
- 上游合入本 fork 的 PR #1（R14205）：VS Code 扩展 `vscode/`、`--detach`、`/api/start` 的 `resume`、`adapter.json` 的 `api_key` 和 `login`、VS Code 标签页里的页面内对话框，随后删去其中的中文翻译（R14216）。`standalone` 现在带上游的英文版扩展（`vscode/`、`docs/vscode.md`、`tests/vscode/`），与上游相同；本 fork 的扩展仍在 `vscode` 分支。
- 控制台改为推送（R14211、R14225）：页面保持一个 `GET /api/events` 连接，看板、守护进程、控制台操作或本机执行器有变化时由控制台通知，页面再读取状态；连接断开后显示“Reconnect”，回到页面时自动重连。0.8.5 的“Refresh”“Auto off”按钮、页面隐藏时的暂停和 `GET /api/summary` 随之删除，共享看板的待办数和运行状态改由主机的推送带来。
- 守护进程改由本地 socket 唤醒（R14207）：看板写入、回合结束和实例进程退出时立即 tick。策略 `interval` 的默认值改为 1h，只作兜底；`poke_poll` 只在 socket 打不开时使用。
- 成员的机器改为运行守护进程的执行模式 `python -m brickyard.daemon executor --member`，读原来的 `runner.json`，`python -m brickyard.runner run` 改为启动它；runner 原来的工作循环和 `adapter.json` 的 `runner_agent`、`runner_pick` 已删除（R14519、R14531、R14574）。
- 成员的实例有和主人相同的 hook、修改守卫和原因检查，`ab wait`、备注和 `ab proc` 的等待经主人的 API 进行（R14520、R14595）；每张卡有自己的 worktree（R14569）；用本机的模型和 effort，本机不接受的下次不再用（R14570）；执行器随主机的代码自动更新（R14574）；实例按 `rotate_at_tokens` 轮换，交接时卡片留给接手的实例（R14733）。成员自己的控制台显示执行器的实例和进行中的回合（R14736）。
- 控制台：每张卡写明实例用的模型和 effort，`ab show` 也显示（R14213）；New task 和 Quote 合用一个输入框（R14492），Effort 改为滑块（R14308）；`?` 帮助补充如何把已有项目变成计划家族、如何与他人协作（R14562）。
- 上游新增的测量脚本 `tools/ab_bench.py`（R14770，`ab` 常用命令的冷启动耗时）在本 fork 放在 `tests/metrics/ab_bench.py`。
- README 的限制一节改写成员端的说法（原来的“成员端还没做完”已不对），分支表写明 `standalone` 带上游的扩展。
- VS Code 扩展：侧边栏改为推送（与上游相同）：保持控制台的 `GET /api/events` 连接，控制台通知有变化时，侧边栏可见就重新读取，不可见就等下次打开时读取；状态栏和角标的待处理数量由推送带来。0.8.5 的 `brickyard.autoRefresh`、`brickyard.refreshSeconds` 两个设置和“刷新”命令随之删除。
- VS Code 扩展：共享看板标签页改为显示主机自己的页面（`?embed=vscode`，与控制台标签页相同），本地服务把请求原样转给主机，变化流不设超时（R14217、R14225）。0.8.5 随扩展打包的页面、对 `/api/summary` 的限制和标签页隐藏时的暂停随之删除；本地服务仍给页面加上界面语言的脚本。
- VS Code 扩展：删除共享看板的模型菜单、`<家族>/_runtime/model_picks.json` 和 `adapters/claude_code/agent_pick.py`。上游删除了扩展的模型菜单和取模型列表的请求（R14225），成员机器上的实例总用本机的模型和 effort（R14570），runner 的 `agent` 命令也不再使用（R14574），这几项已不起作用。新任务框的 Model 和 Effort 由页面自己按主人的模型列表显示。
- VS Code 扩展：页面发给扩展的消息改名为 `brickyard.open`、`brickyard.copy`（与上游相同），标签页只转发来自页面所在地址的消息。
- VS Code 扩展：页面词典补上上游新增的界面文字：连接断开和控制台重启时的提示及“Reconnect”、`?` 帮助按钮和对话框标题、成员控制台的“你的实例”一栏及说明、卡片上实例所用模型和 effort 的一行、新任务框的提交和思考强度提示；删去 0.8.5 刷新按钮的词条。

## 0.8.5

- 控制台不再每秒轮询。顶栏新增“Refresh”和“Auto off”两个按钮：页面打开时读取一次，之后点“Refresh”手动重新加载；点“Auto off”可为当前标签页开启 5 分钟定时刷新，页面隐藏时暂停，关闭或重新载入后恢复为关闭。加入请求、本机 runner 状态和实例对话的定时请求一并取消，改为随刷新更新。
- 成员的控制台不再每 30 秒向共享看板的主机请求完整状态来更新家族列表里的待办数。待办数和运行状态只在打开共享看板或请求摘要时更新。
- 新增 `GET /api/summary`：只返回当前读者的待办数和运行状态（`needs_you`、`power`），不生成完整状态，成员凭自己的令牌即可请求。共享看板开启定时刷新后只请求这个接口；主机没有这个接口、返回异常、重定向或响应超过 4 KiB 时，定时刷新自动关闭，不会改为下载完整看板。
- VS Code 扩展：侧边栏默认不再定时刷新，也不再监视看板文件，打开时读取一次，之后用“刷新”手动读取。新设置 `brickyard.autoRefresh`（默认关闭）打开后，仅在侧边栏可见且窗口在前台时按 `brickyard.refreshSeconds` 刷新；间隔默认 300 秒，旧设置低于 300 秒时按 300 秒处理。
- VS Code 扩展：标签页隐藏或窗口失去焦点时，本地服务中断进行中的读取，并拒绝新的 `/api/` 读取，页面的定时器同时暂停。
- VS Code 扩展：共享看板标签页改用扩展自带的控制台页面，只向主机请求数据，主机仍在用旧版每秒刷新的页面也不受影响。“在浏览器中打开共享看板”改为经本机控制台转发，地址里不再带令牌。
- VS Code 扩展：读取状态和模型菜单时不再启动 Claude Code CLI 取模型列表，改为打开共享看板时取一次。

## 0.8.4

- VS Code 扩展：共享看板标签页和控制台标签页背后的本地服务，其对话框接口和语言接口只接受 JSON 请求，其他类型一律返回 415（与上游 PR #1 相同）。别的网站的页面要发 JSON 请求必须先过 CORS 预检，本地服务和控制台都不放行，因此这类页面无法借这两个接口弹出 VS Code 对话框或改页面语言。

## 0.8.3

- 同步上游 `main`（`a90e133`，比 `23346ae` 多 2 个提交）。
- `ab wait --on user` 在这次领取期间没有向用户发过卡片时被拒绝（R14077、R14066-1）：这样的等待没有可显示、可回答的内容，卡片会一直停在领取状态。问用户时先发问题卡，再 `ab wait <卡片> --on after:<问题卡>`；只有用户能做的步骤用 `ab post --to user --type unblock --parent <卡片>` 交出，再 `--on children`。合并队列发给实例的说明随之改写。
- 新增 `ab post --needs-changes`（R14079）：每个回答都要改代码的问题卡带上它后，控制台在回答框上方提示勾选 Allow changes，不勾则回答不授权任何修改。还不能改代码的实例发问题卡而没带它时，`ab post` 的输出会提示。
- `rules_interactive.md` 随之写明：`--on user` 只在这次领取发过卡片后可用，否则用 `after:<问题卡>`；每个回答都要改代码的问题加 `--needs-changes`。
- VS Code 扩展：侧边栏回答带 `--needs-changes` 的问题时，选好回答后再问“允许修改”还是“只回答”。侧边栏原来的回答从不授予修改权限，这类问题这样回答等于没有授权。
- VS Code 扩展：页面词典补上回答框的“需要允许修改”提示及其说明。
- VS Code 扩展：安装说明改为本地构建 .vsix（本 fork 已停用 GitHub Actions，不再生成工件）。

## 0.8.2

- 同步上游 `main`（`23346ae`，比 `9f9b2a2` 多 15 个提交）。
- 守护进程改为一张卡一个实例（R13896、R13913）：删除冷唤醒，空闲实例收到回答或备注时一律接着原来的会话，不论空闲多久，策略里的 `cold_wake_idle_s`、`cold_wake_tokens` 会被忽略；给某张卡的备注不再转给同一工作线的其他空闲实例，没有实例持有这张卡时，由接手它的新实例读到。reconcile 的 `unblock` 提议只作提示，卡由新实例领取；`stale` 提议（持有者像是失联）一律先问你，批准后卡放回队列，持有者是守护进程的实例时先停掉它。
- 知识库（R13998、R13889、R14001、R14004）：启动简报和读文件时的提示里，有过期标记的条目标出 `(stale)`，读过相关代码的实例核对后重新盖章或改写；`git log` 失败时结果记为未知，已有的过期标记保留；锚点的仓库名不分大小写；日期形式的 `as_of` 从当天零点算起；锚点 `文件#类.方法` 只跟踪这个方法；`ab plan lint` 从计划文件夹读仓库映射。
- 控制台切换账号后，所有家族的守护进程立即 tick，不再等到下一个间隔（R13901）。
- 提交规则改为识别命令链中任意位置的 `git commit`，包括 `cd <目录> && git commit`（R13893）；`ab precheck` 和合并队列把 `tests/` 子目录里的测试文件也算进去（R13895）。
- 修复：到期的等待放出卡片前再核对一次卡片仍在同一个等待中；看板日志末尾有写了一半的行时，新事件另起一行，不再接在它后面而丢失（R13890）。重启等待在判定后改指向别的提交时，不再沿用旧提交的判定（R14002）。
- 上游的 README 改写了设计说明（R13899、R13887）。本 fork 的 README 和 `docs/setup-claude-code.md` 随之改为“一轮 = 一张卡”的说法，限制一节写明其他人可以作为成员通过 Cooperate 加入（原来的“单用户、单机”已不对）。
- `tests/metrics/xsession_daily.py` 改为只在直接运行时执行：合并队列现在把 `tests/` 下所有 `.py` 文件交给 pytest（R13895），导入时读取命令行参数会造成收集错误。

## 0.8.1

- 同步上游 `main`（`9f9b2a2`，比 `8be53c4` 多 67 个提交）。
- 上游删除 `gemini` 和 `vertex` 适配器（R12838），新增 `acp` 适配器（R12788）：它驱动支持 Agent Client Protocol 的 agent CLI，默认 Gemini CLI（`gemini --acp`），可以用 CLI 自己的登录、`GEMINI_API_KEY` 或 `AB_GEMINI_SA_FILE`。`policy.json` 里仍选用 `gemini` 或 `vertex` 的家族请改选 `acp`；key 文件 `~/.config/brickyard/gemini_api_key` 不再使用，`pip install` 的 `[gemini]` 可选依赖一并删除。
- 上游把 `deepseek` 改为由 Claude Code 连接 DeepSeek 的 Anthropic 兼容接口（R12789），需要 `claude` CLI，key 的设置方法不变。原来的工具循环和 `brickyard.llm` 已删除，`max_usd` 等旧选项会被忽略，不再有累计花费上限。
- Codex 适配器（R12787、R12962）：默认使用你自己的 Codex 目录，关闭 memories；只把允许名单里的环境变量传给 Codex；读取套餐用量，失败时说明原因（额度、登录、证书、网络、模型）。
- 控制台：设置里新增 Memory 一节，可以新增、修改、删除这个计划的知识条目、skill、`task_plan.md`、`guardrails.json` 和 `approval.json`（R13384、R13724）；用户偏好改为表单（R13679），`style` 改为默认为空的补充说明（R13678）；卡片抽屉与 Tasks 中展开的卡片显示相同（R13079）；家族菜单里的数字改为 Needs you 与 Alerts 之和（R13527）；其他家族的卡片写作 `<家族>:<编号>`，可以直接打开（R13077）。
- Playbooks 菜单新增 Audit，默认对所有家族显示（R13016、R13232）。它调用上游作者本机的审查工具 `D:/expert/review/run.py`，这个工具不在仓库里，没有它时请不要使用这个按钮。
- 守护进程：修改同一文件的卡片自动合并，或排在已开始的那张之后，`ab post --touches` 可以写明文件（R13205）；引用刚完成的卡片一律由新实例处理，策略 `quote_resume_hot` 已删除（R12617）；取消的任务留下的未提交修改先存为 `_runtime/patches/` 下的补丁，再删除 worktree，补丁保留 30 天（R12436）；家族自己的审批类别写在 `<计划文件夹>/.brickyard/approval.json`（R12959）。
- 知识库：取消 `knowledge/archive/` 和条目的大小、数量上限，改为由审查卡逐条决定保留、改写或删除（R13382、R13568）；提交结果时，改动涉及 Goal 或 Direction 的内容会提示核对一次（R13580）。
- 共享看板的成员用自己机器上的默认模型和 effort，不再使用看板主人在卡片上的选择（R12888）。
- 上游新增 Electron 桌面程序 `desktop/` 和 `python -m brickyard.ui --ensure`（R12785）；创建快捷方式的 `--make-shortcut` 已删除（R13038）。`--detach` 启动的控制台在重启时同样去掉 `--ensure`。
- `adapter.json` 的 `api_key`（DeepSeek）和 `login`（Codex）保留。`rules_interactive.md` 补充 `--touches` 和其他家族卡片的写法。
- 控制台在 VS Code 标签页中删除 Memory 条目的确认改用页面内对话框（上游新增的这段代码用了原生 `confirm()`）。
- DeepSeek 实例的登记信息里写明 `agent: "deepseek"`，与 Codex、ACP 的实例一致。它的会话编号与 Claude 实例格式相同，没有这一项会被当成 Claude 实例。
- 修复：Windows 上用 npm 安装的 Claude Code，PATH 上只有 `claude.cmd`，cmd.exe 会把 `--settings` 里的 `|` 当成管道，后台实例无法启动。现在直接运行 npm 包里的 `claude.exe`。
- 修复：上游的两个测试依赖运行环境：`test_backend_is_listed_and_loads_without_credentials` 要求仓库文件夹名含 `brickyard`，现在改为核对仓库的实际路径；`test_a_folder_outside_any_repo_is_quietly_not_tracked` 在临时目录位于其他用户的 git 仓库内时失败，现在不再向上查找仓库。
- VS Code 扩展：“选择 agent 后端”随上游改为 Claude Code、Codex、DeepSeek 和 ACP，只有 DeepSeek 会询问 API key。会话视图把 ACP 的实例标为“ACP”，DeepSeek 和 ACP 的实例不提供“打开会话”。
- VS Code 扩展：上游的成员 runner 现在总是带上本机的默认模型和 effort（R12888），`agent_pick.py` 改为用你在共享看板标签页里的选择替换它们，否则选择会失效。主机不再把卡片上的选择发给成员，所以去掉了向主机查询的步骤。
- VS Code 扩展：共享看板的模型菜单中，“默认”改为显示 runner 实际使用的默认模型和思考强度。
- VS Code 扩展：页面词典补上上游新增的文字：设置里的“记忆”一节（条目的新建、编辑、删除和提示）、用户偏好表单、家族菜单的“待处理 + 警报”计数、卡片抽屉的“它指向的任务卡”、其他家族卡片的编号格式，以及合并失败的说明。
- 修复：VS Code 扩展：用 npm 安装的 Claude Code（`claude.cmd`）取不到共享看板的模型列表，因为 Node 不能直接启动 `.cmd`。现在改用 npm 包里的 `claude.exe`。

## 0.8.0

- 上游改在公开仓库 [ftttank/brickyard](https://github.com/ftttank/brickyard) 直接开发（2026-12-08 起），本 fork 改为跟随它：`main` 等于公开仓库的 `main`（`8be53c4`），`standalone` 和 `vscode` 在它上面重建，本 fork 的改动保持不变。较早的版本记录仅作历史参考。
- 同步上游到 `8be53c4`，比 0.7.0 用的 `1114c88` 多约 50 个提交。主要改动：守护进程的 `core.py` 拆成多个 `core_*.py`（R11632）；卡片第一次改代码之前要先记下原因（causegate，R12158）；主机把家族的代码仓库和知识库作为 git 远程提供给成员，成员的交付经主机进入合并队列（R12043、R12044、R12075）；知识库提交检查（R11988）；每日护栏指标（R12178）；删除公开镜像功能（R11474）；成员 runner 提示 git 邮箱缺失或不是 GitHub noreply 地址（R12041）。
- 修复：上游测试 `test_cooperate_off_and_merge_queue_stopped_are_shown` 在没有全局 git `user.email` 的机器上（包括 CI）失败：runner 的身份提示（R12041）取决于本机的 git 配置。测试最后一轮改用固定的 noreply 地址。
- 去掉 0.7.0 对 `test_commit_loaded_by_content_when_rebased` 的修复：上游在 `tests/conftest.py` 里给所有测试设置了 git 身份（R12080）。
- VS Code 扩展：页面词典补上上游新增的文字：卡片根因的五个字段和“不是修复”（R12159），重启等待的“无法判断”状态（R12137），Daemon 卡片摘要里下一轮合并的新写法。
- `tools/upstream_sync/` 改为跟随公开仓库：配置新增 `upstream_branch`（默认 `main`），`sync.example.json` 的 `upstream` 改为 `https://github.com/ftttank/brickyard.git`。

## 0.7.1

- 新增 `tools/upstream_sync/`（只在 `vscode` 分支）：自动同步上游。`sync.py run` 发现上游 `master` 有新提交时，在单独的克隆里用 `claude -p` 按 `procedure.md` 合并到 `standalone` 和 `vscode`，补 VS Code 扩展和页面词典，写 CHANGELOG 并提交；随后脚本自己检查（历史、版本号、提交标题、冲突标记、原生对话框、页面词典、完整测试），全部通过则推送 `main`、`standalone`、`vscode`，失败时不推送并弹出通知。`sync.py install` 注册每天运行的计划任务。`sync.py stop` 中途停止，下次 `run` 从停下的阶段继续（`claude -p` 接着原会话，检查和测试重新跑），`run --fresh` 放弃这次同步重新开始。pytest 卡住超过 20 分钟就结束整个进程树；失败或卡住的测试重跑一次，两次都失败则判为失败。
- `tools/upstream_sync/i18n_missing.js` 列出控制台页面上还没有中文的文字；有意保留英文的写在 `i18n_skip.json` 里。
- VS Code 扩展：`package.json` 的许可证改为 Apache-2.0，与打包进扩展的 `LICENSE` 一致（上游在 0.7.0 改了许可证）。

## 0.7.0

- 同步上游 `master`（`1114c88`，比 `c2d3f7a` 多 213 个提交）。
- 上游去掉了旧名兼容和改名脚本（R11347）：不再读取 `~/.config/agentboard`、环境变量 `AGENTBOARD_REPO`，也不能再 `import agentboard`。许可证由 MIT 改为 Apache-2.0。
- 上游的其他改动：知识库移出代码仓库，放在 `<计划文件夹>/.brickyard`，是单独的 git 仓库，每张卡在自己的 `card/<id>` 分支上写知识（R11254、R11191）；守护进程、控制台和成员 runner 都由一个小启动器运行，换新代码时由它重启（R10306）；成员自己的控制台可以在家族菜单里打开加入的共享看板，令牌不进链接，“Open shared board”按钮和 `#token=` 加入链接已删除（R10564、R10588）；“是否已合并”只按内容判断（R11185）；控制台的会话栏显示每个实例当前的步骤和用时，Daemon 卡片显示合并队列和当前摘要（R11164、R11161、R11444）。
- `ui --detach` 与上游的启动器一起使用：分离出来的进程就是控制台的启动器，重启时同样去掉 `--detach`、`--open` 和 `--window`。
- 控制台在 VS Code 标签页中“删除 worktree”的确认改用页面内对话框（上游新增的这段代码用了原生 `confirm()`）。
- 文档、hook 提示和适配器说明里的扩展名从 AgentBoard 改为 Brickyard，命令名改为“Brickyard: Start Successor Session”“Brickyard: Set Up Workspace”。
- 修复：上游新增的测试 `test_commit_loaded_by_content_when_rebased` 在没有全局 git 身份的机器上失败（提交时缺 `user.name`），现在由测试自己设置。
- VS Code 扩展：页面词典补上上游新增的文字：Daemon 卡片的摘要行、合并队列和关机提示，会话栏的步骤用时，成员 runner 卡片，共享看板的加入提示和“我的/全部”切换，删除 worktree 的确认。
- VS Code 扩展：上游删除了控制台的 Open shared board 按钮，共享看板改用命令“Brickyard: 打开共享看板”打开；控制台家族列表里的“<家族> · shared”也能看，显示的是本机版本的页面。

## 0.6.1

- VS Code 扩展：VS Code 启动后即激活，自动更新按时检查。此前只在打开 Brickyard 侧栏或运行它的命令时激活。

## 0.6.0

- VS Code 扩展：共享看板在 VS Code 的标签页里打开（控制台的 Open shared board 和命令“打开共享看板”），显示对方当前版本的页面；页面的确认框、输入框和提示框改用 VS Code 的对话框。“在浏览器中打开共享看板”仍可用浏览器打开。
- VS Code 扩展：共享看板的新任务框和引用框可以选模型和思考强度。模型列表用本机的 Claude Code CLI 动态获取（不消耗额度），思考强度用滑块调整；选择随任务发给对方，并按任务号记在 `<家族>/_runtime/model_picks.json`。新增 `adapters/claude_code/agent_pick.py`：作为 runner 的 agent 命令时，按任务号加上 `--model` 和 `--effort`。
- VS Code 扩展：控制台和共享看板的标签页标题栏有刷新按钮（“重新加载页面”）。
- VS Code 扩展：控制台和共享看板的页面可以显示中文。页面右上角的“中/EN”按钮一键切换，两个标签页一起切换，选择会记住；没选过时跟随 VS Code 的显示语言。任务标题、正文、消息和代码保持原样，词典里没有的文字显示英文。控制台标签页因此也经由本机的转发服务器打开，页面地址变了，之前在标签页里没发出的新任务草稿不会带过来。
- VS Code 扩展：修正侧边栏工作线一行的“{0} ready”，现在显示就绪和已领取的任务数。
- VS Code 扩展：自动更新。启动一分钟后和之后每小时，从 `brickyard.repoPath` 的仓库快进拉取，版本更新时构建并安装新的扩展，然后提示重新加载窗口；控制台代码变了就重启控制台。也可以运行“更新 Brickyard”，或用 `vscode://file-not-found-l.brickyard-vscode/update?reload=1` 触发。新设置 `brickyard.autoUpdate`、`brickyard.npmCache`。

## 0.5.0

- 删除基准测试 `tests/bench`（上游在 R4632 删除的模拟器和评分脚本）、`tests/test_sim.py`，以及只为基准测试服务的测量脚本（`calibrate_transcripts.py`、`calibrate_v0.py`、`provenance.py`、`report_tier2.py`）。`tests/test_llm.py` 换回上游的版本。
- 修复：Python 3.11 上，`test_restart_a_real_console` 在日志文件尚未释放时也会重试删除临时目录，不再偶尔失败。
- VS Code 扩展：改名为 Brickyard，扩展 ID 改为 `file-not-found-l.brickyard-vscode`，命令、视图和设置都改用 `brickyard.*`。只在旧名字 `agentboard.*` 下设过的设置仍然有效。装过 AgentBoard 的，先卸载它再装 Brickyard。

## 0.4.0

- 同步上游 `master`（`c2d3f7a`，比 `200484a` 多约 580 个提交）。`main` 分支改为跟随上游的 `master`。
- 上游改名为 brickyard（R8721）：Python 包 `brickyard`，命令 `brickyard` 和 `ab`，配置目录 `~/.config/brickyard`（第一次使用时复制旧的 `~/.config/agentboard`），环境变量 `BRICKYARD_REPO`（没有它时仍读 `AGENTBOARD_REPO`）。本 fork 的代码、文档和测试都改用新名字；仓库名和 VS Code 扩展的名字不变。
- 上游的其他大改动：家族不再有自己的 `policy.json`，设置都在 `~/.config/brickyard/policy.json` 里（`families.<计划文件夹名>`，R4805）；`ab done` 和 `ab wait` 用 `--fields-file` 提交结果（R9109）；看板类型 `change` 改名为 `changed`（R3954）；删除了 Jobs（R2108）、Wiki（R8245）、按内容分流（R2837）和模拟器（R4632）；新增 Cooperate/Join 等功能。
- 交互会话的轮换从 `handoff_hook.py --hook` 移到新的 `rotation_hook.py --hook`；`handoff_hook.py` 与上游相同，只用于守护进程的 `--checkpoint`。0.3.x 写入的 `handoff_hook.py --hook` 不再输出任何内容，请换成 `rotation_hook.py --hook`。
- `rules_interactive.md` 按上游现在的命令重写：结果用 `ab done <id> --fields-file <文件>` 提交，类型写 `changed`，各环节的完整规则用 `ab rules <主题>` 查看。Jobs 一节已删除，交互会话的独立任务改为发到看板，由守护进程开实例。
- 保留：`tests/bench`（上游删除的模拟器和基准测试）、`tests/metrics`、`--detach`、`/api/start` 的 `resume`。基准测试也把 `change` 改成了 `changed`。
- 不再包含上游的知识库 `.brickyard/`（上游的公开镜像里也没有）。
- 修复：`session_resolve.py` 调用 planning-with-files 的脚本时不再弹出控制台窗口（上游新增的测试要求每个子进程都隐藏窗口）。
- VS Code 扩展：用 `python -m brickyard.ui` 启动控制台，用 `rotation_hook.py` 生成后继会话的第一条消息；“设置工作区”写入 `rotation_hook.py --hook`，并把 0.3.x 写入的 `handoff_hook.py --hook` 换成它；这条旧 hook 在 `.claude/settings.json` 或 `~/.claude/settings.json` 里时，只提示你删除。
- VS Code 扩展：上游把还没分配工作线的任务从 Waiting 移进了任务的“待处理”组（R9064）。任务视图里也能分配或取消它们；待处理视图和状态栏的数量仍然包括它们。
- VS Code 扩展：只接受改名后的仓库（含 `src/brickyard/board.py`）；`agentboard.repoPath` 指向改名前的旧版本时，提示先更新仓库。
- VS Code 扩展：会话视图中守护进程的“上次 tick”改由 `last_tick` 计算（上游的状态里不再有 `age`）。

## 0.3.2

- 同步上游 `200484a`。上游已从 PR #1 接入三个后端、CI、`editor_env` 和 VS Code 自带 CLI 的查找，并做了修改；本 fork 改用上游的版本。
- 修复：Codex 执行的命令不再拿到 DeepSeek、Gemini、Vertex 的 API key（上游 R1574）。
- 修复：CI 和测试命令加上 `--dist loadgroup`，`conftest.py` 标记为 `serial` 的测试不再并行运行。CI 测试 Python 3.11 和 3.14，不再跳过 `test_brief_stays_short`。
- 修复：控制台在 VS Code 标签页中切换设置范围时，“放弃未保存的修改”改用页面内对话框（上游新增的这段代码用了原生 `confirm()`）。
- 修复：控制台拒绝 POST（缺 `X-AB-UI` 头或 Host 不对）时先读完请求体再回复 403。之前 Windows 上客户端有时收到连接重置（WinError 10053），`test_ui.py` 中的 `*_needs_*header` 测试因此偶发失败。
- 保留：上游删除的交互模式（`ab_inbox.py`、`handoff_hook.py --hook`、`rules_interactive.md`）、`adapter.json` 的 `api_key` 和 `login` 字段、`--detach`、`tests/` 目录结构。`--detach` 可以和上游新增的 `--window` 一起使用。

## 0.3.1

- 新功能：VS Code 扩展：新增命令“暂停家族”“终止家族”（确认后调用控制台的 Pause、Terminate）和“在浏览器中打开控制台”。
- 修复：装了 planning-with-files 时，hook 和 `abx.py` 只采用它的解析结果；没有挂载计划的会话不再收到看板消息和轮换提示，与上游一致。
- 修复：在 Claude Code 标签页中恢复的守护进程实例，hook 和 `abx.py` 改用该实例自己工作线的计划（按 `_runtime/instances.json` 查找）；该工作线没有计划目录时 hook 不输出。
- 修复：`python -m agentboard.ui --detach --open` 等控制台写好 `_runtime/console.json` 后打开页面，最多等 20 秒，超时则在 stderr 说明；`--det` 等缩写参数不再让控制台反复 detach。
- 修复：Claude Code 适配器也在 Claude Code 扩展的 `resources/native-binaries/<平台>-<架构>/` 中查找 CLI；版本号改从扩展文件夹名读取，用户目录含 `\resources` 时不再选错版本。
- 修复：Codex、DeepSeek、Gemini 和 Vertex 的实例同样去掉 VS Code 和上层 Claude Code、Codex 会话的环境变量，各后端共用 `agentboard.runtime.editor_env`；VS Code 的 git 提交信息编辑器 `GIT_EDITOR` 改为 `true`，用户自己设置的保持不变。
- 修复：DeepSeek、Gemini 和 Vertex 的 bash 工具不再拿到 `DEEPSEEK_API_KEY`、`GEMINI_API_KEY`、`GOOGLE_API_KEY`、`AB_GEMINI_SA_FILE` 和 `AB_GEMINI_SECRETS`，这些变量只留给工作进程。
- 修复：DeepSeek、Gemini 和 Vertex 使用控制台为任务选的模型（`AB_MODEL`），前提是该后端有这个模型的价格，其他值被忽略。
- 修复：`max_usd` 和 `AB_GEMINI_MAX_INFLIGHT`、`AB_DEEPSEEK_MAX_INFLIGHT` 对所有工作进程共同生效：预留额度记在账本旁的 `<账本>.reserved` 中，并发名额由 `<temp>/agentboard-slots` 中的锁文件限定（核心新增 `agentboard.llm.Slots`）。看到同一个临时目录（TEMP、TMPDIR）的进程共用名额，每个进程最多占 n 个；POSIX 上目录名带用户 uid，并检查目录的所有者和权限；锁文件都无法使用时，只在单个进程内限制，不会一直等待。
- 修复：DeepSeek、Gemini 和 Vertex 不再重复使用回合编号，第一步之前失败的回合和被结束的工作进程也占用编号；回合文件写完整后才出现；`turn_history` 不再把每个回合列两次。
- 修复：Vertex 后端对没有 `auth` 的旧 `policy.json` 也只用服务账号，不再改用 `GEMINI_API_KEY`；`project` 选项只在服务账号认证时改写请求地址。
- 修复：Codex 的 `profile` 选项在后续回合中可用，`-p` 和 `extra_args` 改放在 `resume` 之前。
- 修复：Codex 先发出 `error` 事件（如流重连）再正常结束的回合不再记为失败，该错误作为回合中的一条备注保留。
- 修复：DeepSeek、Gemini、Vertex 的工作进程和 Codex 的回合进程在允许时脱离调用者的 Windows 作业对象，与常驻 supervisor 一致。
- 修复：VS Code 扩展：`AB_HANDOFF_HOST=vscode` 时，没有看板的计划不再收到轮换提示，提示中也不再出现 planning-with-files 的脚本。
- 修复：VS Code 扩展：控制台标签页中的确认框和输入框改在页面内显示，Pause、Terminate、停止、取消等需要确认的操作恢复可用；http(s) 链接用外部浏览器打开，复制失败时改用编辑器的剪贴板。这个页面内模式只在父页面是 VS Code webview 时启用，消息也只发给它。
- 修复：VS Code 扩展：hook 命令中的 Python 路径改用正斜杠，Git Bash 和 PowerShell 都能运行；路径需要加引号时改用 Claude Code 的 exec 形式（`command` 加 `args`）。重新运行“设置工作区”会改写 0.3.0 写入的这类条目。
- 修复：VS Code 扩展：“设置工作区”遇到已有 `task_plan.md` 但没有看板的计划时运行 `ab plan adopt`；最后没有生成看板时报错，不再提示设置成功。
- 修复：VS Code 扩展：“设置工作区”不再重复写入 `.claude/settings.json` 或 `~/.claude/settings.json` 中已有的看板 hook；`hooks` 或 `env` 结构不对的设置文件不再被替换，命令报错并请你修正。
- 修复：VS Code 扩展：git 尚未忽略 `.claude/settings.local.json` 时，“设置工作区”把它写进仓库的 `info/exclude`。
- 修复：VS Code 扩展：用 npm 安装的 Codex（`codex.cmd`）也能通过“选择 agent 后端”的登录检查；CLI 无法启动时给出提示。
- 修复：VS Code 扩展：“启动守护进程”按控制台返回的 `started`、`running`、`resumed` 和 `cleared_shutdown` 判断结果，启动失败时不再报告成功；守护进程仍在运行时用它恢复暂停的家族，报告“已恢复”；看门狗计划任务没有注册时给出警告。守护进程未经终止就退出、或只用 `tick` 运行过时，它不再误报“已在运行”，只重新启动守护进程，不改动暂停的工作线，会话视图显示“未运行”；在会话视图中选中一行后从标题栏菜单运行、或控制台刚刚启动时，也会先按最新状态检查守护进程是否已在运行。确认框说明暂停的工作线是否会恢复运行。
- 改进：控制台的 `/api/start` 回复新增 `running`（之后有守护进程在运行）、`resumed`（暂停的工作线已恢复）和 `cleared_shutdown`（已删除停止标记）；请求体 `{"resume": false}` 只启动守护进程，暂停的工作线保持暂停。停止标记删不掉时，`running` 为 false，消息中会说明。
- 修复：VS Code 扩展：守护进程未运行时（包括未经终止就退出、或只用 `tick` 运行过的情况），“打开会话”先说明只有守护进程能停止实例，并可直接启动守护进程，这时暂停的工作线保持暂停；等待超时或取消时说明实例的当前状态。
- 修复：VS Code 扩展：“打开会话”在工作区之外（如 worktree）打开 Claude Code 实例时，按 `AB_CLAUDE_EXE`、PATH、桌面版自带的 CLI、Claude Code 扩展自带的 CLI 的顺序查找并直接启动 CLI。
- 修复：VS Code 扩展：“打开会话”打开的终端带有实例的 `AB_BOARD`、`AB_WORKLOAD`、`AB_INSTANCE`、`AB_PLAN_DIR` 和指向本仓库 `src` 的 `PYTHONPATH`，会话里可以直接运行 `python -m agentboard inbox`。
- 修复：VS Code 扩展：你自己正在运行的会话不再提供“打开会话”，结束后才提供。
- 修复：VS Code 扩展：控制台的回复中途断开时，请求会报错结束，侧边栏不再停止刷新。
- 修复：VS Code 扩展：状态 `rotating`（轮换中）和 `ending`（结束中）有了中文翻译，并显示为运行中。
- 改进：DeepSeek、Gemini 和 Vertex 的回合结束后删除 `turn-<n>.job.json`，工作进程退出后删除空的 `turn-<n>.err.txt`。
- 改进：`rules_interactive.md` 新增一段：没有 `start_session` / `detach_session` 工具时（如在 VS Code 扩展中）如何轮换和启动 Job；没有 planning-with-files 时，看板计划不需要它的脚本。
- 改进：`session_resolve.py` 删除未使用的命令行入口。
- 改进：`agentboard.lock.FileLock` 新增 `strict` 选项：不是因为文件被占用而失败的加锁错误直接抛出，`Slots` 用它判断锁文件是否可用。默认行为不变。
- 改进：DeepSeek 后端的两个测试在机器负载高时不再偶尔失败。
- 改进：`docs/setup-claude-code.md` 说明自动查找计划只在最近的 `.planning` 里只有一个带看板的家族时有效，以及有多个时怎么指定。
- 改进：README 说明 Codex 只有设置了 `prices` 才记录花费，`usd_per_day` 才对它生效。
- 修复：VS Code 扩展：CI 的 Release 改为推送版本标签 `v<版本>` 时发布。原来只在 `main` 上触发，而 `main` 保持上游原版，所以从未运行。工作流默认只有读权限，只有 Release 一步可写。
- 改进：VS Code 扩展：`docs/vscode.md` 说明从 Actions 下载的是 zip，需要先解压出 `.vsix`。
- 改进：上游测试 `tests/test_procs.py` 的 `OwnershipTest` 用固定的假 pid 构造进程表。测试进程的真实 pid 恰好等于其中一个时（Windows 的 pid 是较小的 4 的倍数），这组测试改为跳过并说明原因，不再偶尔失败。
- 改进：基准测试改用 `python -m tests.bench.run --scenario …`，在 PowerShell、cmd 和 bash 中写法相同（替代上游的 `python -m agentboard.sim.run`）。
- 改进：`.gitignore` 忽略 `pip install -e .` 生成的 `*.egg-info/` 和 `build/`。
- 改进：README 列出三个分支（`main` 为上游原版，`standalone` 不含 VS Code 扩展，`vscode` 含扩展），文档中的 clone 命令都指定分支。
- 改进：更正文档中 `init-policy` 模板的默认值、Gemini 和 Vertex 的依赖与凭据和 `ab adapter use` 的写法；`docs/adapters.md` 补充清单字段 `api_key`、`login`、`models`、`accounts` 和 `account_help`。
- 改进：VS Code 扩展：`docs/vscode.md` 更正恢复会话后释放旧认领的方法。
- 改进：VS Code 扩展：一次回答多行的问题时，“回答”的标题注明这一点。
- 改进：VS Code 扩展：`vscode/package.json` 用 `devEngines` 要求 Node.js 22 或更高，npm 10.9 及以上版本在版本不符时直接报错。

## 0.3.0

- 新功能：Codex 后端（`adapters/codex`）。每回合一个 `codex exec --json` 进程，之后的回合用 `codex exec resume` 接着同一个会话；默认 `workspace-write` 沙箱、不请求批准；PATH 上没有 `codex` 时，使用 VS Code 中 Codex 扩展自带的 CLI。
- 新功能：DeepSeek 后端（`adapters/deepseek`），模型 `deepseek-flash` 和 `deepseek-v4-pro`。只用标准库；带工具调用时按 DeepSeek 的要求传回 `reasoning_content`；花费按高峰和低峰价格计算。
- 新功能：Gemini 后端（`adapters/gemini`），使用 Google AI Studio 的 API key。原有的 `vertex` 后端固定使用服务账号。
- 改进：DeepSeek、Gemini 和 Vertex 的回合改为在独立的工作进程中运行。守护进程重启、一次性 `tick` 和控制台的 Attach 都不再中断或误判回合；停止实例时，回合在当前这一步结束后停下。
- 新功能：VS Code 扩展：新增“选择 agent 后端”，缺少 API key 时请你输入并保存到 `~/.config/agentboard/`，Codex 未登录时可在终端中登录；“打开会话”同时支持 Claude Code 和 Codex 的实例，会话视图标明每个实例的后端。

## 0.2.0

- 新功能：VS Code 扩展：AgentBoard（`vscode/`）。侧边栏显示待处理、任务和会话，控制台在标签页中打开；可以回答提问、批准或拒绝提议、分配工作线、标为已读、取消任务、停止实例，并在 Claude Code 中打开实例。界面提供中文。
- 新功能：VS Code 扩展：命令“设置工作区”用 `ab plan init` 建立计划和看板，并把看板 hook 写入 `.claude/settings.local.json`。
- 新功能：VS Code 扩展：设置 `AB_HANDOFF_HOST=vscode` 后，上下文到 85% 时由命令“启动接手会话”在新的 Claude Code 标签页中继续。
- 新功能：`handoff_hook.py --successor-prompt <计划目录>` 输出手动启动的接手会话的第一条消息。
- 新功能：`python -m agentboard.ui --detach` 在调用者的进程树之外启动控制台。
- 改进：没有 planning-with-files 时，hook 和 `abx.py` 自己确定计划和实例 id（`adapters/claude_code/session_resolve.py`）。
- 改进：Claude Code 适配器启动实例时去掉 VS Code 的环境变量；PATH 上没有 `claude` 时，使用 VS Code 中 Claude Code 扩展自带的 CLI。
- 改进：测试和调试用的内容统一放在 `tests/`：基准测试移到 `tests/bench/`（原 `src/agentboard/sim/`、`tests/scenarios/` 和 Gemini 评分脚本），测量脚本移到 `tests/metrics/`。
- 改进：精简说明文件。README 改为中文；中文安装步骤移到 `docs/setup-claude-code.md`；删除 planning-with-files 的手动安装说明（INSTALL.md、INSTALL_handoff.md），装了 planning-with-files 时 hook 会自动使用它的脚本。
- 改进：VS Code 扩展：新增 `docs/vscode.md`，扩展的测试放在 `tests/vscode/`。
- 新功能：CI 在 Windows 上运行 Python 测试。
- 新功能：VS Code 扩展：CI 运行扩展测试并打包 `.vsix`。
