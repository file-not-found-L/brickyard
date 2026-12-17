# 在 VS Code 中使用

`vscode/` 里是一个 VS Code 扩展（Brickyard）。它把控制台放进编辑器标签页，在侧边栏列出任务、提问和实例，并替 Claude Code 扩展里的交互会话装好看板 hook。看板、守护进程和控制台本身没有变，扩展只调用控制台的 HTTP 接口和 brickyard（上游改名前叫 agentboard）的命令行。

## 需要什么

- 一份 Brickyard 仓库（`git clone -b vscode https://github.com/file-not-found-L/brickyard.git`）。hook 和命令都从这里运行，在设置 `brickyard.repoPath` 中填写它的路径；当前窗口打开的就是这个仓库时可以不填。扩展 0.4.0 需要 0.4.0 或更高版本的仓库（有 `src/brickyard`），更早的检出先 `git pull`。
- Python 3.11 或更高（设置 `brickyard.python`，默认 `python`）。
- Claude Code 扩展（`anthropic.claude-code`）。不装也能用侧边栏和控制台；在 Claude Code 标签页中打开实例的会话、启动接手会话需要它。没装时，“打开会话”改在终端里启动 Claude Code CLI，接手简报放进剪贴板。
- 用 Codex 后端时，需要 `codex` CLI（用 npm 安装的 `codex.cmd` 也可以）。PATH 上没有时，扩展会使用 VS Code 中 Codex 扩展（`openai.chatgpt`）自带的 CLI。

## 安装扩展

在仓库的 `vscode/` 目录中本地构建，再安装生成的 .vsix（需要 Node.js 22 或更高）：

```
cd vscode
npm ci
npm run package
code --install-extension brickyard-vscode-<版本>.vsix
```

0.5.0 起扩展改名为 Brickyard（扩展 ID `file-not-found-l.brickyard-vscode`），装过 AgentBoard（0.4.0 及更早）的先卸载它。命令和设置改成了 `brickyard.*`；只在旧名字 `agentboard.*` 下设过的值仍然有效。

从 0.8.6 或更早版本升级时，请同时更新仓库和扩展，然后重新加载 VS Code 窗口。新版控制台要求本机令牌（R16741）。旧版侧边栏可能会显示无法连接。扩展会在请求时读取家族目录中的 `_runtime/owner.token`，请勿将它复制到项目设置或提交到 Git。中文控制台仅允许本机标签页通过同源校验后领取本机令牌。共享标签页使用成员自己的令牌。

### 更新

扩展从 `brickyard.repoPath` 指向的仓库更新自己。默认只在手动运行更新命令时检查。开启 `brickyard.autoUpdate` 后，扩展在启动或启用一分钟后检查一次，之后每小时检查一次。关闭设置时立即取消后续定时检查。仓库当前分支跟踪的远端分支有新提交时，先快进拉取；`vscode/package.json` 的版本比正在运行的扩展新时，构建并安装新的 .vsix（依赖有变化或还没有 `node_modules` 时先运行 `npm ci`），然后提示重新加载窗口；控制台代码（`src/brickyard/`）有变化时，重启正在运行的控制台。仓库有未提交的修改，或有远端分支没有的提交时，不拉取，只写日志。

手动更新可运行“Brickyard: 更新 Brickyard”（会话视图标题栏的“…”菜单中），或在命令行触发：

```
code --open-url "vscode://file-not-found-l.brickyard-vscode/update?reload=1"
```

带 `reload=1` 时，装好新版本后直接重新加载窗口。构建需要 Node.js 22 或更高，npm 的缓存目录可用 `brickyard.npmCache` 指定。

本地构建需要 Node.js 22 或更高。npm 10.9 及以上版本会按 `vscode/package.json` 的 `devEngines` 检查 Node 版本，不符时直接报错：

```
cd vscode
npm install
npm test            # 编译并运行单元测试
npm run package     # 生成 .vsix
```

## 设置一个项目

在项目窗口中运行“Brickyard: 设置工作区”（英文界面为 Set Up Workspace），填写家族名称；新建计划时还要填一句话目标。它会写入以下位置：

| 位置 | 内容 |
|---|---|
| `.planning/<family>/` | 没有 `task_plan.md` 时，用 `ab plan init` 新建计划和空看板；已有 `task_plan.md` 但没有看板时，用 `ab plan adopt` 补上看板；两者都有时不改动。工作线为暂停状态，不启动守护进程 |
| `.claude/settings.local.json` | 三条 hook（`ab_inbox.py --hook prompt`、`rotation_hook.py --hook`、写文件后的 `ab_inbox.py --hook posttool`）和两个环境变量 `AB_DEFAULT_PLAN_DIR`、`AB_HANDOFF_HOST=vscode` |
| `<git 目录>/info/exclude` | 一行 `/.claude/settings.local.json`（项目在仓库的子目录里时，前面加上该子目录），让 git 忽略这个文件。只在项目是 git 工作树、而 git 还没有忽略它时添加，不改动受版本控制的文件 |

已有的设置和 hook 保持不变，只添加缺少的项；`.claude/settings.json` 或 `~/.claude/settings.json` 里已有的看板 hook 不会重复添加。`settings.local.json` 中 `hooks` 或 `env` 的结构不对时，命令报错，不写任何文件。命令结束后没有生成看板时，它报错并请你查看 Brickyard 日志。`settings.local.json` 不进 git，所以守护进程为实例建的 worktree 里没有这些 hook，在 worktree 里运行的 headless 实例只按守护进程的简报和唤醒消息工作。

hook 命令里的 Python 路径写成正斜杠，例如 `C:/…/python.exe "<repo>/adapters/claude_code/ab_inbox.py" --hook prompt`，Git Bash 和 PowerShell 都能运行。`brickyard.python` 的路径需要加引号（含空格、引号、`$` 或反引号）时，改用 Claude Code 的 exec 形式 `{"type": "command", "command": "<python>", "args": ["<脚本>", "--hook", "prompt"]}`，这需要支持 hook `args` 的 Claude Code 版本（2.1.330 支持）。0.3.0 写入的 hook 保留 Python 路径里的反斜杠，含空格时只加引号，这样的命令在 Git Bash 或 PowerShell 中无法运行；再运行一次这个命令会改写这些条目，日志里标为 `(fixed)`。

0.3.x 写入的 `handoff_hook.py --hook` 从 0.4.0 起不再起作用：上游把 `handoff_hook.py` 改成了守护进程专用的 `--checkpoint`，交互会话的轮换移到了 `rotation_hook.py`。再运行一次这个命令，`.claude/settings.local.json` 里的这一条只换脚本名，改成 `rotation_hook.py --hook`，日志里标为 `(replaces handoff_hook.py)`；在 `.claude/settings.json` 或 `~/.claude/settings.json` 里的，命令只给出提示，需要你手动删除。

之后在这个文件夹里新开的 Claude Code 会话，每次提问时都会看到看板收件箱；第一次还会收到规则文件和命令的路径。会话用 `abx.py ab inbox|claim|done|post …` 处理任务。

hook 按下面的顺序找计划（`adapters/claude_code/session_resolve.py`）。先看 `$AB_PLAN_DIR`。装了 planning-with-files 时只用它的解析结果：没有挂载计划的会话就没有计划，hook 不输出，和上游相同。没装时，依次看 `$AB_DEFAULT_PLAN_DIR` 和从当前目录往上找到的唯一一个带看板的家族；如果会话 id 是守护进程登记过的实例（`<家族>/_runtime/instances.json`，或归档的 `instances_history.jsonl`），就改用该实例自己工作线的计划 `.planning/<家族>--<工作线>`，这个目录不存在时 hook 不输出。`abx.py` 用同样的顺序。实例 id 就是 Claude Code 的会话 id。

所以没装 planning-with-files 时，你自己开的会话属于工作线 `<family>`（家族的顶层计划），收件箱里是寄给 `<family>` 的任务。要以其他工作线的身份工作，给命令加 `--as <工作线>`（例如 `abx.py ab --as scripts inbox`），或者在设置了 `AB_PLAN_DIR=<项目>/.planning/<family>--<工作线>` 的终端里启动 `claude`。

## 侧边栏

活动栏的 Brickyard 图标下有三个视图。扩展保持对正在运行的控制台的变化流（`GET /api/events`）的连接，不定时读取（上游 R14211）。控制台通知看板有变化时，侧边栏可见就立即重新读取控制台状态，不可见就等下次打开时读取。流断开时立即重连一次；控制台重启后，约 30 秒内持续重连。控制台不在时，侧边栏打开或 VS Code 窗口获得焦点时再查找。视图不监视看板文件，也不为读取而启动控制台。

- 待处理：问你的问题（点击即可回答，有选项时从列表中选；一道题有多行时，一次选择回答全部行）、等你批准的提议、还没分配工作线的任务、告警。在这里回答不授予修改权限，与控制台里不勾“允许修改”相同；提问时标明每个回答都要改代码的问题（`ab post --needs-changes`，上游 R14079）例外，选好回答后会再问一次“允许修改”还是“只回答”。
- 任务：按“待处理 / 进行中 / 已完成”分组，可以标为已读或取消。上游在 R9064 把还没分配工作线的任务移进了“待处理”组，在这里也能分配；扩展的待处理视图和状态栏的数量仍然包括它们。
- 会话：守护进程状态，各工作线及其实例（标明后端），可以停止实例或打开实例的会话。视图标题栏的“…”菜单里有“启动接手会话”“启动守护进程”“暂停家族”“终止家族”和“选择 agent 后端”。

状态栏和视图的角标显示待处理的数量。控制台把这个数量和守护进程状态作为变化流的第一条消息推送，之后只在其中一项变化时再推送。

## 控制台

“Brickyard: 打开控制台”在标签页里嵌入原来的网页控制台。没有控制台在运行时，扩展会用 `python -m brickyard.ui --family-dir <家族> --port <端口> --detach` 启动一个。这个进程由 WMI 创建，不属于 VS Code 的进程树，重新加载窗口或关闭 VS Code 后它仍在运行；它把端口写进 `<家族>/_runtime/console.json`，扩展从那里找到它。同一个 `.planning` 文件夹里的兄弟家族共用一个控制台。

VS Code 的 webview 不显示浏览器自带的确认框和输入框，所以标签页里的控制台（地址带 `?embed=vscode`）在页面内画出这些对话框，Pause、Terminate、停止、取消、回退、家族改名和删除等操作都在页面内确认。控制台里的 http(s) 链接在外部浏览器中打开，VS Code 可能先询问是否信任该网站；复制路径失败时改用编辑器的剪贴板。“Brickyard: 在浏览器中打开控制台”（任务视图标题栏的“…”菜单中）在浏览器里打开同一个控制台。

标签页标题栏的刷新按钮（“Brickyard: 重新加载页面”）重新加载页面。

页面打开时读取一次看板，并保持控制台的变化流，收到变化通知时再读取（[ui.md](ui.md)）。

### 界面语言

控制台和共享看板的页面右上角有“中/EN”按钮，点一下在中文和英文之间切换，两个标签页一起切换，选择会记住。没选过时跟随 VS Code 的显示语言。翻译在页面里进行：扩展在本机 127.0.0.1 上开一个转发服务器，给页面加一段脚本，按词典 `vscode/i18n/zh-cn.json` 替换按钮、标题、提示和状态等界面文字。任务标题、任务正文、消息、表格和代码保持原样；词典里没有的文字（例如上游新加的界面文字、控制台服务器生成的说明）仍显示英文。页面自己的脚本读到的仍是英文，行为不受影响。

需要关闭时，在任务管理器里结束这个 `python -m brickyard.ui` 进程即可，看板数据不受影响。

## 共享看板

本家族加入别人的看板后（在控制台里点“协作”，再选“加入共享看板”），“Brickyard: 打开共享看板”在标签页里打开那个看板。控制台的家族列表里也有“<家族> · shared”，由本机控制台用自己版本的页面显示。

标签页显示看板主人自己的页面，地址和控制台标签页一样带 `?embed=vscode`，所以对话框画在页面内，链接和复制交给扩展处理。扩展在本机 127.0.0.1 上开一个转发服务器，把每个请求原样转给主人，变化流不设超时，并在页面里加上界面语言的脚本。这样页面有自己的地址（草稿归它自己），在远程窗口里也能用。成员令牌放在页面地址的 `#` 之后，由页面自己发给主人。页面打开时读取一次看板，之后只在主人的变化流通知有变化时再读取（上游 R14217、R14225）。“Brickyard: 在浏览器中打开共享看板”经本机控制台打开（`?family=shared:<家族>`），地址里没有令牌。

成员收到的状态里带有主人的模型列表（上游 R10228），新任务框里的模型和思考强度按主人的模型列出。这个选择只在主人的守护进程运行这张卡时起作用；成员机器上的实例总用成员自己的模型和思考强度（上游 R12888、R14570）。

## 守护进程

“Brickyard: 启动守护进程”调用控制台的 Start，和网页上的按钮相同：去掉停止标记，把暂停的工作线改回运行（提交到 `task_plan.md`），启动守护进程，并把该家族的看门狗注册为 Windows 计划任务。守护进程会按 `policy.json` 开实例、消耗 token，所以命令会先确认。家族没有暂停或终止、守护进程也在运行时，命令只说明这一点；家族已暂停而守护进程仍在运行时，命令确认后恢复暂停的工作线，不另起守护进程。守护进程未经终止就退出，或只用 `tick` 运行过时，命令照常启动它，但不改动暂停的工作线（控制台的 Start 在这种状态下不可用），会话视图中这一行显示“未运行”。启动失败时，命令显示控制台给出的原因；看门狗计划任务没有注册时，命令给出警告。

停止用“Brickyard: 暂停家族”或“Brickyard: 终止家族”，两者都先确认，效果和控制台的 Pause、Terminate 相同。暂停把所有工作线设为暂停，守护进程停掉正在运行的实例，之后可以用“启动守护进程”恢复。终止让守护进程退出并删除看门狗计划任务，直到再次运行“启动守护进程”。

## 选择 agent 后端

“Brickyard: 选择 agent 后端”列出 `adapters/` 下的全部后端（Claude Code、Codex、DeepSeek、ACP），选中的写进全局 `~/.config/brickyard/policy.json` 中这个家族的条目（`families.<计划文件夹名>.runtime`），守护进程重启后，新开的实例使用它。各后端需要的条件见 README 的“接入的 agent”一节。选择时扩展会检查：

- DeepSeek：环境变量和 key 文件里都没有 API key 时，请你输入，保存到 `~/.config/brickyard/deepseek_api_key`（仓库之外）。守护进程启动实例时从这里读取。DeepSeek 实例由 Claude Code CLI 运行，所以还需要 `claude`。
- Codex：运行 `codex login status`（`codex.cmd` 经 cmd.exe 运行）。未登录且没有 `CODEX_API_KEY` 时，可以在终端里运行 `codex login` 登录。CLI 无法启动时，扩展显示原因。
- ACP（默认 Gemini CLI）：扩展不检查登录。请先安装 `gemini`，并用它自己的方式登录一次，或设置 `GEMINI_API_KEY`。

上游在 R12838 删除了 Gemini 和 Vertex 两个后端。之前选用它们的家族，请用这个命令改选 ACP 或其他后端。

## 打开实例的会话

Claude Code 和 Codex 的实例可以打开成交互会话；DeepSeek 和 ACP 的实例不能，要给它们发消息，请用控制台的 Attach。DeepSeek 实例虽然由 Claude Code CLI 运行，但打开后会改用你自己的 Claude 登录，所以扩展不提供这个操作。你自己正在运行的交互会话不提供“打开会话”，等它结束后再提供。

Claude Code 扩展没有给其他扩展用的接口，只有命令 `claude-vscode.editor.open(会话 id, 提示)` 和 URI `vscode://anthropic.claude-code/open?session=<id>&prompt=<文本>`。提示只会填进输入框，要你按发送，所以扩展不能替你发起回合，守护进程的自动回合仍由 headless 的 `claude -p` 完成。

“打开会话”的流程：

1. 实例还在运行时，先请守护进程停止它（守护进程会等当前回合结束，持有任务的实例会先写交接记录），扩展等到登记表里的状态变成 stopped。同一个会话不能由两个进程同时驱动。守护进程没有运行（已终止、未经终止就退出、还没有 tick 过，或只用 `tick` 运行过）时，扩展先说明只有守护进程能停止实例，并提供“启动守护进程…”；这样启动时，暂停的工作线保持暂停。等待超时或你取消时，扩展说明实例当前的状态，等守护进程结束它之后再运行一次“打开会话”即可。
2. Claude Code 实例：工作目录就是当前工作区文件夹时，在 Claude Code 标签页中打开；没装 planning-with-files 时，hook 按登记表找到该实例自己工作线的计划。在独立 worktree 里的实例，Claude Code 标签页找不到它的会话；没装 Claude Code 扩展时也一样。这时扩展在该目录打开终端，直接启动 Claude Code CLI 并恢复会话（`--resume <id>`）。CLI 按 `AB_CLAUDE_EXE`、PATH 上的 `claude`（用 npm 安装时，取 `claude.cmd` 对应的 `claude.exe`）、Claude 桌面版自带的 CLI、Claude Code 扩展自带的 CLI 的顺序查找，都找不到时扩展提示安装 CLI 或设置 `AB_CLAUDE_EXE`。
3. Codex 实例：在它的工作目录打开终端运行 `codex resume <会话 id>`。会话 id 是 Codex 在第一回合分配的，扩展从守护进程的登记表读取。

第 2、3 步打开的终端带有该实例的看板身份：`AB_BOARD`、`AB_WORKLOAD`、`AB_INSTANCE`（看板的实例 id）、`AB_PLAN_DIR`（工作线有计划目录时），以及把本仓库 `src` 放在最前的 `PYTHONPATH`。

## 上下文快满时的交接

Claude 桌面版的交接靠 `start_session` / `detach_session` 两个工具，VS Code 里没有这两个工具。设置了 `AB_HANDOFF_HOST=vscode` 后，`rotation_hook.py` 在上下文达到 85% 时让模型先整理计划、写交接记录，然后请你运行“Brickyard: 启动接手会话”；计划没有看板时不输出这段提示。这个命令用 `rotation_hook.py --successor-prompt <计划目录>` 生成接手简报，填进一个新的 Claude Code 标签页，你发送后新会话从交接记录继续。

## 后台实例的环境

从 VS Code 启动的守护进程会继承编辑器的环境变量。所有后端（Claude Code、Codex、DeepSeek、ACP）启动实例时都会去掉这些变量：`VSCODE_*`（编辑器的 IPC 句柄）、指向 VS Code 的 `GIT_ASKPASS`、`ELECTRON_RUN_AS_NODE`、`ENABLE_IDE_INTEGRATION`，以及 `TERM_PROGRAM=vscode` 和 `TERM_PROGRAM_VERSION`（CLI 看到它可能会去连接编辑器）。VS Code 的 git 提交信息编辑器 `GIT_EDITOR` 改为 `true`；你自己设置的 `GIT_ASKPASS` 和 `GIT_EDITOR` 保持不变。上层 Claude Code 或 Codex 会话的变量（如 `CLAUDECODE`、`CODEX_THREAD_ID`）同样不会传给实例。这些句柄在 VS Code 关闭后就失效了，而守护进程和实例会继续运行。过滤规则在 `brickyard.runtime.editor_env`。扩展自己启动的 Python 进程也不带这些编辑器变量。

## 设置项

| 设置 | 默认 | 说明 |
|---|---|---|
| `brickyard.repoPath` | 空 | Brickyard 仓库路径 |
| `brickyard.python` | `python` | 运行 brickyard 的 Python |
| `brickyard.familyDir` | 空 | 指定家族目录，可用 `${workspaceFolder}`；为空时自动查找 |
| `brickyard.consolePort` | 0 | 扩展启动控制台时的端口，0 为自动选择 |
| `brickyard.autoStartConsole` | 关闭 | 打开带看板的工作区时自动启动控制台 |
| `brickyard.autoUpdate` | 关闭 | 启动一分钟后和之后每小时，从仓库拉取新提交并安装新版本（见“更新”） |
| `brickyard.npmCache` | 空 | 更新时构建扩展用的 npm 缓存目录；为空时用 npm 自己的设置 |

## 已知限制

- 没有 planning-with-files 的会话链脚本时，实例 id 就是会话 id。如果某次恢复会话后 id 变了，之前认领的任务要等租约到期（默认 4 小时），或者在新会话里用 `python "<REPO>/adapters/claude_code/abx.py" ab claim <任务 id> --steal` 接过来。也可以用 `abx.py ab --instance <旧 id> release <任务 id>` 释放，旧 id 会出现在冲突提示里。
- 只在 Windows 上测试过，和 brickyard 本身一样。
- 交互会话的看板 hook 只有 Claude Code 有，Codex 的交互会话要手动查看收件箱。用“打开会话”打开的 Codex 会话带有上面列出的变量，在会话里运行 `python -m brickyard inbox` 即可。在其他地方要写全：`python -m brickyard --board <项目>/.planning/<家族>/_board --as <工作线> --instance <实例 id> inbox`。实例 id 是看板的 id（会话视图中实例的悬停提示第一行），不是 Codex 的线程 id；brickyard 还要能导入（`pip install -e <REPO>`，或设置 `PYTHONPATH=<REPO>/src`）。
- 侧边栏的内容全部来自控制台，控制台未运行时侧边栏只显示启动按钮。
- 界面翻译按词典逐条替换，词典没有收录的文字显示英文。

## 卸载

1. 在 `.claude/settings.local.json` 中删除三条 hook 和两个 `AB_` 环境变量。hook 条目可能是一行命令，也可能是 `command` 加 `args` 的形式。“设置工作区”在 `info/exclude` 中加的那一行也可以删掉。
2. 用“Brickyard: 终止家族”（或控制台的 Terminate）停止守护进程，然后关闭控制台进程。
3. 卸载扩展。`.planning/<family>/` 留作记录，或按 [setup-claude-code.md](setup-claude-code.md) 第 7 步处理。
