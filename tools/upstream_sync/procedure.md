# 上游同步流程（给无人值守的 Claude Code 运行）

`sync.py` 发现上游分支有新提交时，在专用的同步克隆里用 `claude -p` 执行本文件。你在这个克隆里合并、修改、测试、提交，**不推送**：克隆的 `origin` 和 `upstream` 都禁止推送，`sync.py` 在你结束后独立检查，全部通过时由它推送。

提示里会给出：`OLD`（上次同步到的上游提交，即 `origin/main`）、`NEW`（上游分支 `UPSTREAM` 的最新提交，现为 `upstream/main`）、提交数 `N`、本次版本号 `VERSION`、结果文件路径 `RESULT`。

## 规则

- 不要 `git push`，不要改 remote，不要动 `origin/*` 的历史，不要删分支。只改本克隆里的文件，以及 `RESULT`。
- 提交身份已由环境变量设好。提交说明只写版本号（`git commit -m "VERSION"`），不加 `Co-Authored-By` 或 “Generated with” 一类的行。
- 新写的中文（CHANGELOG、README、文档、页面词典）用书面语，简短，不用“才”（写“…则…”“…后…”）。
- 本 fork 有意保留的设计，合并时都要留住（详见 README 的“这个 fork 的改动”）：交互模式（`ab_inbox.py`、`rotation_hook.py --hook`、`rules_interactive.md`，`handoff_hook.py` 与上游相同）；`adapter.json` 的 `api_key`、`login`；`python -m brickyard.ui --detach`；`/api/start` 的 `resume`；VS Code 标签页里的页面内对话框（`app.js` 里用 `ask` / `askText` / `tell`，不直接调用 `confirm` / `prompt` / `alert`）；测试和测量脚本在 `tests/` 下（上游的 `metrics/` 在本 fork 是 `tests/metrics/`）；中文 README 和 CHANGELOG。公开仓库为 `file-not-found-L/brickyard`，上游为 `ftttank/brickyard`。上游的知识库 `.brickyard/` 不进分支。
- 遇到需要用户拿主意的取舍（例如上游删掉了本 fork 依赖的功能，留住它要写大量新代码），不要自己定：停下，在 `RESULT` 里写 `ok: false` 和原因。

## 1. standalone

1. `git checkout -B standalone origin/standalone`，`git merge --no-ff --no-commit NEW`。
2. 解决冲突，按上面的规则保留本 fork 的改动。`README.md` 以本 fork 的中文版为准，改掉被上游改动变得不对的说法，分支表里 `main` 的提交号改成 `NEW` 的前 7 位。上游改了 `metrics/` 下的文件时，把改动搬到 `tests/metrics/`，不留 `metrics/`。
3. 看 `git log --oneline OLD..NEW` 和 `git diff --stat OLD NEW`，找出影响本 fork 改动的上游提交（`src/brickyard/ui/__main__.py`、`ui/static/app.js`、`members.py`、`daemon/console.py`、`adapters/claude_code/`、`docs/`），按需要调整本 fork 的代码和文档。`app.js` 里上游新写的 `confirm(` / `prompt(` / `alert(` 改成 `await ask(` / `await askText(` / `await tell(`（所在函数不是 async 时改成 async）。
4. `pyproject.toml` 的 `version` 改成 `VERSION`。
5. `CHANGELOG.md` 顶部（说明段之后）加 `## VERSION`：第一条“同步上游 `main`（`NEW 前 7 位`，比 `OLD 前 7 位` 多 N 个提交）。”，再写对使用者有影响的上游改动（带上游的 R 编号）、本 fork 为此做的调整，修复写成“修复：…”。照前几个版本的写法，每条一两句。
6. 跑完整测试：`python -m pytest tests -n auto --dist loadgroup -q -p no:cacheprovider`（`python` 已指向带依赖的 venv，`PYTHONPATH`、`TMP`、`TEMP` 已设好）。失败时找原因：本 fork 的代码要跟着上游改；上游测试自身对环境的假设（例如需要全局 git 身份）用最小的改动修，并在 CHANGELOG 里写一条“修复：”。不要为了通过而删测试或放宽断言。
7. `git add -A`，`git commit -m "VERSION"`。

## 2. vscode

1. `git checkout -B vscode origin/vscode`，`git merge --no-ff --no-commit standalone`。
2. 冲突一般在 `README.md`（vscode 版多了扩展和 `tests/vscode/` 的说明，以 vscode 版为底，加入 standalone 这次的修改）和 `CHANGELOG.md`（standalone 的新条目放最上面，下面接 vscode 原有的条目）。
3. `vscode/package.json` 的 `version` 和 `vscode/package-lock.json` 根部的两处 `version` 改成 `VERSION`。
4. 检查上游改动是否影响扩展用到的接口，按需修改 `vscode/src/`：启动和重启控制台（`python -m brickyard.ui --detach`、`_runtime/console.json`、`brickyard.daemon.console.restart`）；`/api/state` 的字段（`vscode/src/model.ts` 等读取的）；成员接口和页面从 `#token=` 读令牌（共享看板标签页靠它）；页面发给扩展的消息 `agentboard.open` / `agentboard.copy`；`?embed=vscode` 的对话框。用 `git diff OLD NEW -- src/brickyard/ui src/brickyard/members.py src/brickyard/daemon/console.py` 查。
5. 页面词典：运行 `node tools/upstream_sync/i18n_missing.js`，它列出页面上还没有中文的文字。逐条看 `src/brickyard/ui/static/app.js` 里的上下文再翻译，写进 `vscode/i18n/zh-cn.json`：`text` 是整段文字，`tpl` 是带 `{0}` 的模板。翻译按文本节点进行（见 `vscode/src/i18n.ts`），被 `<b>`、`<span>` 等元素隔开的句子要按片段分别写；`{0}` 处是元素时，模板首尾的占位可以为空。代码、键名、CSS 类、命令这类不该翻译的，加进 `tools/upstream_sync/i18n_skip.json` 对应的列表。最后这个命令必须以 0 退出。
6. 扩展的行为或限制变了时，更新 `docs/vscode.md`，并在 CHANGELOG 的 `## VERSION` 里加“VS Code 扩展：…”条目（词典补了哪些界面也写一条）。
7. 在 `vscode/` 里运行 `npm test` 和 `npm run package`（`vscode/package-lock.json` 有变化时先 `npm ci`）；回到仓库根目录跑完整的 pytest。全部通过。
8. 删掉 `npm run package` 生成的 `.vsix`（它不进仓库），`git add -A`，`git commit -m "VERSION"`。

## 3. 结果

把下面的 JSON 写进 `RESULT`：

```json
{"ok": true, "version": "VERSION", "summary_zh": "一两句话：上游这次的主要变化和本 fork 做的调整", "problems": []}
```

没完成时 `ok` 为 `false`，`problems` 里写清卡在哪里、需要用户决定什么。
