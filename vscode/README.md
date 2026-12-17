# Brickyard

[Brickyard](https://github.com/file-not-found-L/brickyard/tree/vscode) 的 VS Code 扩展（0.4.0 及更早叫 AgentBoard）。上游 brickyard 让几个长时间运行的编码 agent 会话（Claude Code、Codex、DeepSeek、Gemini）通过共享看板协作，不需要一个负责转发的主会话。

- 侧边栏有三个视图：待处理（问你的问题、等你批准的提议、未分配的任务、告警）、任务、会话（守护进程、工作线和实例）。
- 控制台在编辑器标签页中打开，也可以在浏览器中打开。
- 命令“设置工作区”为项目建立看板，并给 Claude Code 装上看板 hook。
- 可以启动、暂停和终止家族的守护进程。
- 用“选择 agent 后端”在 Claude Code、Codex、DeepSeek 和 ACP（Gemini CLI 等）之间切换，缺少 DeepSeek 的 API key 或 Codex 未登录时会提示。
- 可以打开 Claude Code 和 Codex 实例的会话；上下文快满时，用“启动接手会话”在新的 Claude Code 标签页中继续。

使用前需要一份 Brickyard 仓库（`git clone -b vscode https://github.com/file-not-found-L/brickyard.git`，路径填在设置 `brickyard.repoPath` 中）和 Python 3.11 或更高。完整说明见仓库中的 [docs/vscode.md](https://github.com/file-not-found-L/brickyard/blob/vscode/docs/vscode.md)。
