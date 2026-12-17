// The parts of the VS Code extension that need no VS Code, run against its compiled output:
//   cd vscode && npm test        (compiles, then node --test ../tests/vscode/*.test.js)
const assert = require('assert');
const cp = require('child_process');
const fs = require('fs');
const http = require('http');
const net = require('net');
const os = require('os');
const path = require('path');
const { test } = require('node:test');

const EXT = path.join(__dirname, '..', '..', 'vscode');
const out = (m) => require(path.join(EXT, 'out', m));
const { cleanEnv, hookEntry, samePath } = out('env.js');
const files = out('files.js');
const model = out('model.js');
const page = out('page.js');
const proc = out('proc.js');
const { ConsoleClient } = out('client.js');
const { brickyardHooks, mergeSettings } = out('settingsFile.js');
const { withFallback } = out('settings.js');
const WIN = process.platform === 'win32';
const hasGit = cp.spawnSync('git', ['--version'], { windowsHide: true }).status === 0;

// a demo family's /api/state (python -m brickyard.ui.demo), local paths replaced
const state = JSON.parse(fs.readFileSync(path.join(__dirname, 'state.json'), 'utf-8'));

test("needs-you count: the console's Waiting items and the unrouted tasks", () => {
  const unrouted = state.tasks.tasks.filter((c) => c.unrouted).length;
  assert.ok(unrouted > 0);
  assert.strictEqual(model.needsYouCount(state), state.waiting.count + unrouted);
  assert.strictEqual(model.needsYouCount(undefined), 0);
});

test('waiting items and unrouted tasks map to nodes with the right context values', () => {
  const nodes = model.waitingNodes(state);
  const cards = state.tasks.tasks.filter((c) => c.unrouted);
  // upstream R9064: an unrouted task is a card in Tasks' Needs you, no longer a Waiting item
  assert.ok(cards.length && !state.waiting.items.some((i) => i.type === 'unrouted'));
  assert.strictEqual(nodes.length, state.waiting.items.length + cards.length);
  const ctx = (type) => nodes.filter((n) => n.item.type === type).map((n) => n.contextValue);
  assert.ok(ctx('question').length && ctx('question').every((c) => c === 'question'));
  assert.ok(ctx('proposal').every((c) => c === 'decidable'));
  assert.ok(ctx('alert').every((c) => c === 'alert'));
  const unrouted = nodes.filter((n) => n.contextValue === 'unrouted');
  assert.deepStrictEqual(unrouted.map((n) => n.item.id), cards.map((c) => c.id));
  // the route picker: the card's candidates first, then the other known workloads
  const { candidates, others } = model.routeChoices(unrouted[0].item, state);
  assert.deepStrictEqual(candidates, cards[0].route.candidates);
  assert.deepStrictEqual([...candidates, ...others].sort(), [...state.workloads.known].sort());
  assert.deepStrictEqual(model.routeChoices({ route: { candidates: ['b'] } }, { workloads: { known: ['a', 'b', 'c'] } }),
    { candidates: ['b'], others: ['a', 'c'] });
  // a console from before 0.4.0: the Waiting item carries both lists, and its card is not listed twice
  const old = { waiting: { count: 1, items: [{ type: 'unrouted', id: 'R4', title: 'x', candidates: ['a'], others: ['b'] }] },
    tasks: { tasks: [{ id: 'R4', state: 'open', unrouted: true }] } };
  assert.strictEqual(model.waitingNodes(old).length, 1);
  assert.strictEqual(model.needsYouCount(old), 1);
  assert.deepStrictEqual(model.routeChoices(old.waiting.items[0], old), { candidates: ['a'], others: ['b'] });
  // a routed or dropped card is not counted
  assert.strictEqual(model.needsYouCount({ tasks: { tasks: [{ id: 'R5', state: 'cancelled', unrouted: true }] } }), 0);
});

test('tasks are grouped by bucket, needs-you first', () => {
  const groups = model.taskNodes(state);
  assert.strictEqual(groups[0].id, 'bucket:needs_you');
  const all = groups.flatMap((g) => g.children || []);
  assert.strictEqual(all.length, state.tasks.tasks.length);
  assert.strictEqual(all.find((n) => n.item.id === 'R3').contextValue, 'task.unread');   // done, result unread
  const r1 = all.find((n) => n.item.id === 'R1');                                         // claimed
  assert.strictEqual(r1.contextValue, 'task.live');
  assert.match(r1.description, new RegExp(`context ${Math.round(r1.item.claim.context_pct)}%`));
  const r4 = all.find((n) => n.item.id === 'R4');                                         // unrouted
  assert.strictEqual(r4.contextValue, 'unrouted');
  assert.match(r4.description, /choose a workload/);
  // Cancel Task stays on an unrouted card in Tasks (Choose Workload has its own Drop)
  const menus = JSON.parse(fs.readFileSync(path.join(EXT, 'package.json'), 'utf-8')).contributes.menus['view/item/context'];
  assert.strictEqual(menus.find((m) => m.command === 'brickyard.cancelTask').when,
    'viewItem == task.live || view == brickyard.tasks && viewItem == unrouted');
});

test('sessions: the daemon first, then workloads with their instances', () => {
  const nodes = model.sessionNodes(state);
  assert.strictEqual(nodes[0].id, 'daemon');
  assert.deepStrictEqual(nodes.slice(1).map((n) => n.label), state.sessions.workloads.map((w) => w.name));
  const scripts = nodes.find((n) => n.label === 'scripts');
  assert.ok(scripts.children.length >= 1);
  // ready / claimed come as lists of card ids: counted, and an empty one is left out
  assert.match(scripts.description, / · 2 ready · 1 claimed$/);
  assert.ok(nodes.every((n) => !String(n.description ?? '').includes('{0}')));
  assert.ok(!nodes.find((n) => n.label === 'female').description.includes('ready'));
  // the demo's echo instances have no conversation to open
  assert.ok(scripts.children.every((c) => /^instance(\.stoppable)?$/.test(c.contextValue)));
});

test('Claude Code and Codex instances can be opened; the API backends cannot', () => {
  const uuid = '3cb73573-1111-4222-8333-444455556666';
  const n = model.instanceNode({ id: uuid, name: 'fam/w#1', state: 'active', stoppable: true, context_pct: 40.4 }, 'w');
  assert.strictEqual(n.contextValue, 'instance.conv.stoppable');
  assert.match(n.description, /^Claude Code · active · context 40%/);
  assert.strictEqual(model.instanceNode({ id: uuid, stoppable: true }, 'w', model.plain, 'codex').contextValue,
    'instance.conv.stoppable');
  const ds = model.instanceNode({ id: uuid, stoppable: false }, 'w', model.plain, 'deepseek');
  assert.strictEqual(ds.contextValue, 'instance');
  assert.match(ds.description, /^DeepSeek/);
  const acp = model.instanceNode({ id: uuid, stoppable: true }, 'w', model.plain, 'acp');
  assert.strictEqual(acp.contextValue, 'instance.stoppable');
  assert.match(acp.description, /^ACP/);
  const nodes = model.sessionNodes({ sessions: { daemon: {}, workloads: [{ name: 'w', instances: [{ id: uuid }] }] } },
    model.plain, { [uuid]: 'vertex' });
  assert.strictEqual(nodes[1].children[0].item.agent, 'vertex');
  assert.ok(files.isSessionId('3CB73573-1111-4222-8333-444455556666'));
  assert.ok(!files.isSessionId('echo-4ebc2ff1'));
});

test("the user's own live sessions get no Open Conversation; ended ones and daemon rows do", () => {
  const uuid = '3cb73573-1111-4222-8333-444455556666';
  const ctx = (i) => model.instanceNode({ id: uuid, ...i }, 'w').contextValue;
  assert.strictEqual(ctx({ source: 'daemon', state: 'active' }), 'instance.conv');
  assert.strictEqual(ctx({ source: 'status', state: 'running', live: true }), 'instance');
  assert.strictEqual(ctx({ source: 'status', state: 'idle', live: false }), 'instance.conv');
  assert.strictEqual(ctx({ source: 'procs', state: 'active' }), 'instance');
});

test('the menu and the command use one list of conversation backends', () => {
  const uuid = '3cb73573-1111-4222-8333-444455556666';
  assert.strictEqual(model.instanceNode({ id: uuid }, 'w', model.plain, 'newcli').contextValue, 'instance');
  files.CONVERSATION_AGENTS.push('newcli');
  try {
    assert.strictEqual(model.instanceNode({ id: uuid }, 'w', model.plain, 'newcli').contextValue, 'instance.conv');
  } finally {
    files.CONVERSATION_AGENTS.pop();
  }
  assert.strictEqual(model.isSessionId, undefined);   // one copy, in files.ts
});

test('rotating and ending instances show as live', () => {
  for (const s of ['rotating', 'ending', 'active']) assert.strictEqual(model.instanceNode({ id: 'x', state: s }, 'w').icon, 'vm-running', s);
  assert.strictEqual(model.instanceNode({ id: 'x', state: 'stopped' }, 'w').icon, 'vm-outline');
});

test('daemon state and Start replies are read from the right fields', () => {
  assert.ok(model.daemonDown(undefined));
  assert.ok(model.daemonDown({ sessions: { daemon: { last_tick: null } } }));
  assert.ok(model.daemonDown({ sessions: { daemon: { last_tick: 5, terminated: true } } }));
  assert.ok(!model.daemonDown({ sessions: { daemon: { last_tick: 5, late: true } } }));
  // died without Terminate: run.lock is free
  assert.ok(model.daemonDown({ sessions: { daemon: { last_tick: 5, late: true, running: false } } }));
  // Start was just used: power is 'running' before the first tick
  assert.ok(!model.daemonDown({ sessions: { daemon: { last_tick: null, running: true } }, power: { can_start: false } }));
  assert.ok(model.daemonDown({ sessions: { daemon: { last_tick: null } }, power: { can_start: true } }));
  // Start on a paused family whose daemon is up: nothing spawned, the work resumed
  assert.strictEqual(model.startOutcome({ ok: true, started: false, running: true, resumed: true, watchdog_task: true }), 'resumed');
  assert.strictEqual(model.startOutcome({ ok: true, started: false, running: true, resumed: false }), 'failed');
  assert.strictEqual(model.startOutcome({ ok: true, started: false, running: false, resumed: true }), 'failed');
  // Start after Terminate while the daemon still ran: the marker is gone, the daemon works again
  assert.strictEqual(model.startOutcome({ started: false, running: true, resumed: false, cleared_shutdown: true }), 'resumed');
  assert.strictEqual(model.startOutcome({ started: false, running: true, resumed: true, watchdog_task: false }), 'resumed-no-watchdog');
  // only single `tick`s ran: no run.lock (running null) although it has ticked
  assert.ok(model.daemonDown({ sessions: { daemon: { last_tick: 5, running: null } }, power: { can_start: false } }));
  const died = model.daemonNode({ sessions: { daemon: { has_policy: true, last_tick: 5, age: 3600, running: false, late: true } } });
  assert.match(died.description, /^not running · /);
  // a title-menu command receives the focused tree node; Start Daemon must not take it as `down`
  const ext = fs.readFileSync(path.join(EXT, 'src', 'extension.ts'), 'utf-8');
  assert.match(ext, /reg\('brickyard\.startDaemon', \(\) => startDaemon\(\)\)/);
  // `down` and `resume` come from the state client() has just refreshed, not from the last poll
  assert.match(ext, /const cl = await client\(\);[\s\S]{0,200}const isDown = down \?\? model\.daemonDown\(c\.state\);\s*resume = resume && power\?\.can_start !== false;/);
  const ticked = model.daemonNode({ sessions: { daemon: { has_policy: true, last_tick: 5, age: 1, running: null } } });
  assert.match(ticked.description, /^not running · /);
  // the console no longer sends `age`: it is the state's `now` minus `last_tick`
  const noAge = model.daemonNode({ now: 3605, sessions: { daemon: { has_policy: true, last_tick: 5, running: true } } });
  assert.match(noAge.description, /^running · last tick 60m ago/);
  assert.match(model.daemonNode(state).description, /last tick \d+s ago/);
  assert.match(ext, /startDaemon\(true, false\)/);   // Open Conversation leaves paused workloads paused
  // the console sets ok on every reply; power.start's outcome is in started / watchdog_task
  assert.strictEqual(model.startOutcome({ ok: true, started: false, watchdog_task: false, message: 'x' }), 'failed');
  assert.strictEqual(model.startOutcome({ ok: true, started: true, watchdog_task: true }), 'started');
  assert.strictEqual(model.startOutcome({ ok: true, started: true, watchdog_task: null }), 'started');
  assert.strictEqual(model.startOutcome({ ok: true, started: true, watchdog_task: false }), 'no-watchdog');
  assert.strictEqual(model.startOutcome(null), 'failed');
});

test('the backend and conversation id of a registry record', () => {
  const uuid = '3cb73573-1111-4222-8333-444455556666';
  assert.strictEqual(files.agentOf({ id: uuid }), 'claude');
  assert.strictEqual(files.sessionOf({ id: uuid }), uuid);
  const cx = { id: uuid, handle: { agent: 'codex', session: '0199a213-81c0-7800-8aa1-bbab2a035a53' } };
  assert.strictEqual(files.agentOf(cx), 'codex');
  assert.strictEqual(files.sessionOf(cx), '0199a213-81c0-7800-8aa1-bbab2a035a53');
  assert.strictEqual(files.sessionOf({ id: uuid, handle: { agent: 'codex', session: uuid } }), undefined);  // turn 1 not read yet
  assert.strictEqual(files.agentOf({ id: 'echo-1' }), undefined);
  assert.strictEqual(files.agentOf({ id: uuid, handle: { agent: 'deepseek' } }), 'deepseek');
  assert.strictEqual(files.sessionOf({ id: uuid, handle: { agent: 'deepseek' } }), undefined);
});

test('the Codex CLI is found on PATH or inside the newest Codex VS Code extension', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'abvs-codex-'));
  try {
    for (const ver of ['26.1001.1', '26.1117.41037']) {
      const d = path.join(root, '.vscode', 'extensions', `openai.chatgpt-${ver}-win32-x64`, 'bin', 'windows-x86_64');
      fs.mkdirSync(d, { recursive: true });
      fs.writeFileSync(path.join(d, 'codex.exe'), '');
    }
    const got = files.findCodex({ PATH: path.join(root, 'nothing') }, root, true);
    assert.ok(got.includes('openai.chatgpt-26.1117.41037'), got);
    assert.strictEqual(files.findCodex({ AB_CODEX_EXE: 'C:\\x\\codex.exe' }, root, true), 'C:\\x\\codex.exe');
    const bin = path.join(root, 'bin');
    fs.mkdirSync(bin);
    fs.writeFileSync(path.join(bin, 'codex.cmd'), '');
    assert.strictEqual(files.findCodex({ Path: bin }, root, true), path.join(bin, 'codex.cmd'));
    assert.strictEqual(files.findCodex({ PATH: '' }, path.join(root, 'none'), true), undefined);
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test('a .cmd shim (npm install of codex) runs through cmd.exe; a spawn failure is reported, not thrown', async () => {
  assert.deepStrictEqual(proc.spawnArgs('/usr/bin/codex', ['login', 'status'], false),
    { file: '/usr/bin/codex', args: ['login', 'status'], verbatim: false });
  const s = proc.spawnArgs('C:\\a b\\codex.cmd', ['login', 'x y'], true, 'cmd.exe');
  assert.deepStrictEqual(s, { file: 'cmd.exe', args: ['/d', '/s', '/c', '""C:\\a b\\codex.cmd" login "x y""'], verbatim: true });
  const missing = await proc.run(path.join(os.tmpdir(), 'no-such-dir', 'codex.exe'), ['login', 'status']);
  assert.strictEqual(missing.code, null);
  assert.ok(missing.error);
  if (!WIN) return;
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'abvs cmd '));
  try {
    const shim = path.join(root, 'codex.cmd');
    fs.writeFileSync(shim, '@echo off\r\nif "%1 %2"=="login status" (echo signed in& exit /b 0)\r\nexit /b 3\r\n');
    const ok = await proc.run(shim, ['login', 'status']);
    assert.deepStrictEqual([ok.code, ok.stdout.trim(), ok.error], [0, 'signed in', undefined]);
    assert.strictEqual((await proc.run(shim, ['other'])).code, 3);
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test('the Claude Code CLI: AB_CLAUDE_EXE, PATH, the desktop CLI, then the extension bundle', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'abvs-claude-'));
  try {
    const mk = (rel) => {
      const p = path.join(root, rel);
      fs.mkdirSync(path.dirname(p), { recursive: true });
      fs.writeFileSync(p, '');
      return p;
    };
    const none = { PATH: path.join(root, 'nothing'), LOCALAPPDATA: path.join(root, 'nolocal') };
    assert.strictEqual(files.findClaude(none, root, true), undefined);
    const old = mk('.vscode/extensions/anthropic.claude-code-2.1.9-win32-x64/resources/native-binary/claude.exe');
    const newer = mk('.vscode/extensions/anthropic.claude-code-2.1.330-win32-x64/resources/native-binary/claude.exe');
    assert.strictEqual(files.findClaude(none, root, true), newer);
    // the installed extension (vscode.extensions) wins over the folder scan
    assert.strictEqual(files.findClaude(none, root, true, path.dirname(path.dirname(path.dirname(old)))), old);
    const arch = mk('ext/resources/native-binaries/win32-arm64/claude.exe');
    assert.strictEqual(files.claudeInExtension(path.join(root, 'ext'), 'win32', 'arm64'), arch);
    const desk = mk('local/Claude-Data/claude_1/claude-code/2.1.5/win32-x64/claude.exe');
    mk('local/Claude-Data/claude_1/claude-code/2.0.77/win32-x64/claude.exe');
    assert.strictEqual(files.findClaude({ ...none, LOCALAPPDATA: path.join(root, 'local') }, root, true), desk);
    const bin = mk('bin/claude.cmd');
    assert.strictEqual(files.findClaude({ Path: path.dirname(bin), LOCALAPPDATA: path.join(root, 'local') }, root, true), bin);
    // npm's shim: the native CLI of the package beside it
    const native = mk('bin/node_modules/@anthropic-ai/claude-code/bin/claude.exe');
    assert.strictEqual(files.findClaude({ Path: path.dirname(bin), LOCALAPPDATA: path.join(root, 'local') }, root, true), native);
    assert.strictEqual(files.findClaude({ AB_CLAUDE_EXE: 'C:\\c\\claude.exe' }, root, true), 'C:\\c\\claude.exe');
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test('a terminal for an instance gets its board identity and brickyard on PYTHONPATH', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'abvs-env-'));
  try {
    const fam = files.familyOf(path.join(root, '.planning', 'fam'));
    fs.mkdirSync(path.join(root, '.planning', 'fam--scripts'), { recursive: true });
    const env = files.boardEnv(fam, { id: 'i-1', workload: 'scripts' }, path.join(root, 'repo'), { PythonPath: 'old' });
    assert.deepStrictEqual(env, {
      AB_BOARD: path.join(fam.dir, '_board'), AB_INSTANCE: 'i-1', AB_WORKLOAD: 'scripts',
      AB_PLAN_DIR: path.join(root, '.planning', 'fam--scripts'),
      PythonPath: `${path.join(root, 'repo', 'src')}${path.delimiter}old`,
    });
    assert.deepStrictEqual(Object.keys(files.boardEnv(fam, { id: 'i-2' }, undefined, {})), ['AB_BOARD', 'AB_INSTANCE']);
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test('Set Up Workspace: init a new plan, adopt a plan without a board, else nothing', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'abvs-plan-'));
  try {
    assert.strictEqual(files.planStep(root), 'init');
    fs.writeFileSync(path.join(root, 'task_plan.md'), '# plan\n');
    assert.strictEqual(files.planStep(root), 'adopt');
    fs.mkdirSync(path.join(root, '_board'));
    fs.writeFileSync(path.join(root, '_board', 'board.jsonl'), '');
    assert.strictEqual(files.planStep(root), 'none');
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test('settings.local.json is added to info/exclude when git does not ignore it yet', { skip: !hasGit && 'no git' }, async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'abvs-git-'));
  // no global or system git config here: a global excludes file may list .claude/settings.local.json already
  const saved = ['GIT_CONFIG_GLOBAL', 'GIT_CONFIG_NOSYSTEM', 'XDG_CONFIG_HOME'].map((k) => [k, process.env[k]]);
  Object.assign(process.env, { GIT_CONFIG_GLOBAL: path.join(root, 'none.gitconfig'), GIT_CONFIG_NOSYSTEM: '1',
    XDG_CONFIG_HOME: path.join(root, 'xdg') });
  try {
    assert.strictEqual(await proc.gitExcludeTarget(root, '.claude/settings.local.json'), undefined);   // no repository
    const git = (...a) => cp.execFileSync('git', a, { cwd: root, windowsHide: true, stdio: 'pipe' });
    git('init', '-q');
    const sub = path.join(root, 'sub dir');
    fs.mkdirSync(sub);
    const got = await proc.gitExcludeTarget(sub, '.claude/settings.local.json');
    assert.ok(samePath(got.exclude, path.join(root, '.git', 'info', 'exclude')), got.exclude);
    assert.strictEqual(got.pattern, '/sub dir/.claude/settings.local.json');
    fs.writeFileSync(got.exclude, '# git ls-files --others --exclude-from=.git/info/exclude');   // no newline at the end
    proc.appendExclude(got.exclude, got.pattern);
    assert.match(fs.readFileSync(got.exclude, 'utf-8'), /exclude\n\/sub dir\/\.claude\/settings\.local\.json\n$/);
    assert.strictEqual(await proc.gitExcludeTarget(sub, '.claude/settings.local.json'), undefined);   // ignored now
  } finally {
    for (const [k, v] of saved) {
      if (v === undefined) delete process.env[k];
      else process.env[k] = v;
    }
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test('API key status: a variable, else the key file; writeKey creates it', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'abvs-key-'));
  try {
    const spec = { env: ['DEEPSEEK_API_KEY'], file: '~/.config/brickyard/deepseek_api_key' };
    const file = path.join(root, '.config', 'brickyard', 'deepseek_api_key');
    assert.deepStrictEqual(files.keyStatus(spec, {}, root), { present: false, file });
    assert.deepStrictEqual(files.keyStatus(spec, { DEEPSEEK_API_KEY: 'sk' }, root), { present: true, source: 'DEEPSEEK_API_KEY' });
    files.writeKey(file, ' sk-file ');
    assert.strictEqual(fs.readFileSync(file, 'utf-8'), 'sk-file\n');
    assert.strictEqual(files.keyStatus(spec, {}, root).present, true);
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test('every manifest with an api_key or login entry has what the extension reads', () => {
  const repo = path.join(EXT, '..');
  const found = fs.readdirSync(path.join(repo, 'adapters')).filter((d) => files.manifest(repo, d)?.api_key);
  assert.deepStrictEqual(found, ['deepseek']);   // gemini and vertex: removed upstream (R12838)
  for (const folder of found) {
    const k = files.manifest(repo, folder).api_key;
    assert.ok(k.env.length && k.file.startsWith('~/') && k.label && k.url, folder);
  }
  assert.deepStrictEqual(files.manifest(repo, 'codex').login, { check: ['login', 'status'], command: ['login'] });
});

test('translations are applied with {0} placeholders', () => {
  const t = (m, ...a) => model.plain(m === 'context {0}%' ? '上下文 {0}%' : m, ...a);
  assert.match(model.instanceNode({ id: 'x', context_pct: 12 }, 'w', t).description, /上下文 12%/);
});

test('editor variables are not passed on; PYTHONPATH gets the repo src', () => {
  const env = cleanEnv({
    PATH: 'p', VSCODE_GIT_IPC_HANDLE: 'x', ELECTRON_RUN_AS_NODE: '1', CLAUDE_CODE_SSE_PORT: '1',
    GIT_ASKPASS: 'C:\\VS Code\\resources\\app\\extensions\\git\\dist\\askpass.sh', TERM_PROGRAM: 'vscode',
    PYTHONPATH: 'old',
  }, path.join('R', 'repo'));
  assert.deepStrictEqual(Object.keys(env).sort(), ['PATH', 'PYTHONIOENCODING', 'PYTHONPATH']);
  assert.strictEqual(env.PYTHONPATH, `${path.join('R', 'repo', 'src')}${path.delimiter}old`);
  assert.strictEqual(cleanEnv({ GIT_ASKPASS: 'C:\\mine.exe' }).GIT_ASKPASS, 'C:\\mine.exe');
});

test('hook commands work in Bash and PowerShell: forward slashes, a bare python, else the exec form', () => {
  assert.deepStrictEqual(hookEntry('python', 'C:\\a b\\ab_inbox.py', '--hook', 'prompt'),
    { type: 'command', command: 'python "C:/a b/ab_inbox.py" --hook prompt' });
  // Bash drops unquoted backslashes; forward slashes work unquoted in both shells
  assert.deepStrictEqual(hookEntry('C:\\Users\\me\\Python311\\python.exe', 'D:/ab/x.py', '--hook'),
    { type: 'command', command: 'C:/Users/me/Python311/python.exe "D:/ab/x.py" --hook' });
  // PowerShell rejects a quoted first word, Bash needs one for a space: no shell, then
  assert.deepStrictEqual(hookEntry('C:\\Program Files\\Py\\python.exe', 'D:\\ab\\x.py', '--hook', 'prompt'),
    { type: 'command', command: 'C:/Program Files/Py/python.exe', args: ['D:/ab/x.py', '--hook', 'prompt'] });
  assert.ok(hookEntry('python', 'D:/a$b/x.py').args);
  assert.ok(samePath('C:\\A\\b\\', 'c:/a/b', true));
});

test("settings merge adds the hooks once and keeps the user's own", () => {
  const mine = { hooks: { UserPromptSubmit: [{ hooks: [{ type: 'command', command: 'echo mine' }] }] }, model: 'x' };
  const hooks = brickyardHooks('python', 'C:/ab/adapters/claude_code');
  const first = mergeSettings(mine, hooks, { AB_DEFAULT_PLAN_DIR: 'C:/p/.planning/fam' });
  assert.strictEqual(first.settings.model, 'x');
  const ups = first.settings.hooks.UserPromptSubmit;
  assert.strictEqual(ups.length, 1);
  assert.deepStrictEqual(ups[0].hooks.map((h) => h.command.split(' ')[1]),
    ['mine', '"C:/ab/adapters/claude_code/ab_inbox.py"', '"C:/ab/adapters/claude_code/rotation_hook.py"']);
  assert.strictEqual(first.settings.hooks.PostToolUse[0].matcher, 'Write|Edit');
  assert.strictEqual(first.added.length, 4);
  const again = mergeSettings(first.settings, hooks, { AB_DEFAULT_PLAN_DIR: 'C:/p/.planning/other' });
  assert.deepStrictEqual(again.added, []);
  assert.deepStrictEqual(again.settings, first.settings);   // the value already there is kept
  assert.throws(() => mergeSettings([], hooks, {}));
  // exec-form hooks are found by their args
  const spaced = brickyardHooks('C:\\Program Files\\Py\\python.exe', 'C:/ab/adapters/claude_code');
  const ex = mergeSettings(undefined, spaced, {});
  assert.deepStrictEqual(ex.settings.hooks.PostToolUse[0].hooks[0],
    { type: 'command', command: 'C:/Program Files/Py/python.exe', args: ['C:/ab/adapters/claude_code/ab_inbox.py', '--hook', 'posttool'] });
  assert.deepStrictEqual(mergeSettings(ex.settings, spaced, {}).added, []);
});

test('hooks 0.3.0 wrote for a backslash or spaced python are rewritten; other hooks of ours stay', () => {
  const py = 'C:\\Py311\\python.exe';
  const old = { hooks: {
    UserPromptSubmit: [{ hooks: [
      { type: 'command', command: 'C:\\Py311\\python.exe "C:/ab/ab_inbox.py" --hook prompt', timeout: 9 },
      { type: 'command', command: 'py -3 C:/ab/handoff_hook.py --hook', timeout: 5 },   // the user's own form
    ] }],
  } };
  const r = mergeSettings(old, brickyardHooks(py, 'C:/ab'), {});
  // the 0.3.x handoff_hook.py --hook does nothing since 0.4.0: only the script name changes
  assert.deepStrictEqual(r.settings.hooks.UserPromptSubmit[0].hooks, [
    { type: 'command', timeout: 9, command: 'C:/Py311/python.exe "C:/ab/ab_inbox.py" --hook prompt' },
    { type: 'command', timeout: 5, command: 'py -3 C:/ab/rotation_hook.py --hook' },
  ]);
  assert.deepStrictEqual(r.added, ['hooks.UserPromptSubmit: ab_inbox.py (fixed)',
    'hooks.UserPromptSubmit: rotation_hook.py (replaces handoff_hook.py)', 'hooks.PostToolUse (Write|Edit): ab_inbox.py']);
  assert.deepStrictEqual(r.stale, []);
  assert.deepStrictEqual(mergeSettings(r.settings, brickyardHooks(py, 'C:/ab'), {}).added, []);
  // the exec form, and a 0.3.0 command line: one label, the new form
  const exec = { hooks: { UserPromptSubmit: [{ hooks: [{ type: 'command', command: 'C:/Program Files/Py/python.exe',
    args: ['C:/ab/handoff_hook.py', '--hook'] }] }] } };
  const e = mergeSettings(exec, brickyardHooks('C:\\Program Files\\Py\\python.exe', 'C:/ab'), {});
  assert.deepStrictEqual(e.settings.hooks.UserPromptSubmit[0].hooks[0].args, ['C:/ab/rotation_hook.py', '--hook']);
  const o30 = { hooks: { UserPromptSubmit: [{ hooks: [{ type: 'command', command: 'C:\\Py311\\python.exe "C:/ab/handoff_hook.py" --hook' }] }] } };
  const f = mergeSettings(o30, brickyardHooks(py, 'C:/ab'), {});
  assert.deepStrictEqual(f.settings.hooks.UserPromptSubmit[0].hooks[0], { type: 'command', command: 'C:/Py311/python.exe "C:/ab/rotation_hook.py" --hook' });
  assert.ok(f.added.includes('hooks.UserPromptSubmit: rotation_hook.py (replaces handoff_hook.py)'));
  assert.ok(!f.added.some((a) => a.startsWith('hooks.UserPromptSubmit: rotation_hook.py (fixed)')));
});

test('a 0.3.x handoff_hook.py --hook left elsewhere or beside the new hook is reported; --checkpoint is not ours', () => {
  const hooks = brickyardHooks('python', 'C:/ab');
  const user = { hooks: { UserPromptSubmit: [{ hooks: [{ type: 'command', command: 'python "C:/x/handoff_hook.py" --hook' }] }] } };
  const r = mergeSettings(undefined, hooks, {}, [{ name: '~/.claude/settings.json', settings: user }]);
  assert.deepStrictEqual(r.stale, ['handoff_hook.py --hook (in ~/.claude/settings.json)']);
  assert.ok(r.added.includes('hooks.UserPromptSubmit: rotation_hook.py'));
  const both = { hooks: { UserPromptSubmit: [{ hooks: [{ type: 'command', command: 'python "C:/ab/handoff_hook.py" --hook' },
    { type: 'command', command: 'python "C:/ab/rotation_hook.py" --hook' }] }] } };
  const b = mergeSettings(both, hooks, {});
  assert.deepStrictEqual(b.stale, ['handoff_hook.py --hook (in this file)']);
  assert.deepStrictEqual(b.settings.hooks.UserPromptSubmit[0].hooks.map((h) => h.command), ['python "C:/ab/handoff_hook.py" --hook',
    'python "C:/ab/rotation_hook.py" --hook', 'python "C:/ab/ab_inbox.py" --hook prompt']);   // reported, not removed
  const cp = { hooks: { UserPromptSubmit: [{ hooks: [{ type: 'command', command: 'python C:/ab/handoff_hook.py --checkpoint' }] }] } };
  const c = mergeSettings(cp, hooks, {});
  assert.deepStrictEqual(c.stale, []);
  assert.strictEqual(c.settings.hooks.UserPromptSubmit[0].hooks[0].command, 'python C:/ab/handoff_hook.py --checkpoint');
});

test('hooks already in .claude/settings.json or ~/.claude/settings.json are not added again', () => {
  const hooks = brickyardHooks('python', 'C:/ab');
  const project = { hooks: { UserPromptSubmit: [{ hooks: [{ type: 'command', command: 'python "C:/x/ab_inbox.py" --hook prompt' }] }] } };
  const user = { hooks: { PostToolUse: [{ matcher: 'Write|Edit', hooks: [{ type: 'command', command: 'python', args: ['C:/x/ab_inbox.py'] }] }] } };
  const r = mergeSettings(undefined, hooks, {}, [{ name: '.claude/settings.json', settings: project },
    { name: '~/.claude/settings.json', settings: user }, { name: 'broken', settings: { hooks: 'x' } }]);
  assert.deepStrictEqual(r.added, ['hooks.UserPromptSubmit: rotation_hook.py']);
  assert.deepStrictEqual(r.elsewhere, ['hooks.UserPromptSubmit: ab_inbox.py (in .claude/settings.json)',
    'hooks.PostToolUse (Write|Edit): ab_inbox.py (in ~/.claude/settings.json)']);
  assert.strictEqual(r.settings.hooks.PostToolUse, undefined);
});

test('a hooks / env value of the wrong shape is refused, not replaced', () => {
  const hooks = brickyardHooks('python', 'C:/ab');
  for (const bad of [{ hooks: [] }, { hooks: 'x' }, { hooks: null }, { env: 'x' }, { env: ['A'] },
    { hooks: { UserPromptSubmit: { not: 'a list' } } }, { hooks: { PostToolUse: 'x' } },
    { hooks: { UserPromptSubmit: [{ hooks: 'echo' }] } }]) {
    assert.throws(() => mergeSettings(bad, hooks, { A: '1' }), /not/, JSON.stringify(bad));
  }
  // a group that is not an object is left alone; ours goes into a new group
  const odd = mergeSettings({ hooks: { UserPromptSubmit: ['x'] } }, hooks, {});
  assert.deepStrictEqual(odd.settings.hooks.UserPromptSubmit[0], 'x');
  assert.strictEqual(odd.settings.hooks.UserPromptSubmit[1].hooks.length, 2);
});

test('a reply cut off mid-body rejects instead of hanging', async () => {
  const srv = net.createServer((sock) => sock.on('error', () => {}).once('data', () => {
    sock.end('HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 1000\r\n\r\n{"partial":');   // FIN mid-body
  }));
  await new Promise((r) => srv.listen(0, '127.0.0.1', r));
  try {
    const c = new ConsoleClient(`http://127.0.0.1:${srv.address().port}/`);
    await assert.rejects(c.get('/api/state', {}, 5000), /connection closed/);
  } finally {
    srv.close();
  }
  const slow = net.createServer((sock) => sock.on('error', () => {})
    .once('data', () => sock.write('HTTP/1.1 200 OK\r\nContent-Length: 10\r\n\r\n{')));
  await new Promise((r) => slow.listen(0, '127.0.0.1', r));
  try {
    const c = new ConsoleClient(`http://127.0.0.1:${slow.address().port}/`);
    const t0 = Date.now();
    await assert.rejects(c.get('/api/state', {}, 400), /timed out/);
    assert.ok(Date.now() - t0 < 3000);
  } finally {
    slow.close();
    slow.unref();
  }
  const ok = http.createServer((req, res) => res.end(JSON.stringify({ family: 'fam' })));
  await new Promise((r) => ok.listen(0, '127.0.0.1', r));
  try {
    assert.deepStrictEqual(await new ConsoleClient(`http://127.0.0.1:${ok.address().port}/`).get('/api/state'), { family: 'fam' });
  } finally {
    ok.close();
    ok.closeAllConnections();
  }
});

test('the console tab: dialogs drawn in the page, http(s) links and copies handed to the extension', () => {
  const html = page.consoleHtml('http://127.0.0.1:8799/?embed=vscode', 'http://127.0.0.1:8799', 'N0nce');
  assert.match(html, /<iframe src="http:\/\/127\.0\.0\.1:8799\/\?embed=vscode" [^>]*allow="clipboard-read; clipboard-write"/);
  assert.match(html, /script-src 'nonce-N0nce'/);
  assert.match(html, /<script nonce="N0nce">[\s\S]*e\.source === frame\.contentWindow[\s\S]*TYPES\.includes\(d\.type\)\) vscode\.postMessage/);
  // the extension's word that the page language changed goes into the frame
  assert.match(html, /d\.type === 'brickyard\.lang'\) \{[\s\S]*frame\.contentWindow\.postMessage\(\{ type: 'brickyard\.lang', lang: String\(d\.lang\) \}, '\*'\)/);
  assert.deepStrictEqual(page.MESSAGE_TYPES, ['brickyard.open', 'brickyard.copy']);
  // only the frame's own origin counts
  assert.match(html, /const ORIGIN = "http:\/\/127\.0\.0\.1:8799";[\s\S]*e\.origin === ORIGIN && TYPES\.includes\(d\.type\)/);
  assert.ok(page.isWebUrl('https://example.com/a?b=1') && page.isWebUrl('http://127.0.0.1:1/'));
  for (const u of ['javascript:alert(1)', 'file:///C:/x', 'command:workbench.action.quit', 'vscode://x', '', 'nope', null]) {
    assert.ok(!page.isWebUrl(u), String(u));
  }
  // the console page: no browser dialog outside the embed-aware wrappers, which the webview sandbox would block
  const staticDir = path.join(EXT, '..', 'src', 'brickyard', 'ui', 'static');
  const js = fs.readFileSync(path.join(staticDir, 'app.js'), 'utf-8');
  const bare = js.split('\n').filter((l) => /\b(confirm|prompt|alert)\(/.test(l) && !/^\s*\/\//.test(l)
    && !/^function (ask|askText|tell)\(/.test(l));
  assert.deepStrictEqual(bare, []);
  assert.match(js, /const EMBED = PARENT && new URLSearchParams\(location\.search\)\.get\('embed'\)/);
  // embed mode and messages only for a VS Code webview parent, never to '*'
  assert.match(js, /\/\^vscode-webview:\\\/\\\/\/\.test\(a\[0\]\)/);
  assert.match(js, /function toFrame\(msg\) \{ if \(PARENT\) window\.parent\.postMessage\(msg, PARENT\); \}/);
  assert.ok(!/postMessage\([^)]*'\*'\)/.test(js));
  assert.match(js, /toFrame\(\{ type: 'brickyard\.open', url: a\.href \}\)/);
  assert.match(js, /toFrame\(\{ type: 'brickyard\.copy', text: path \}\)/);
  assert.match(fs.readFileSync(path.join(staticDir, 'index.html'), 'utf-8'), /<dialog id="ask-dlg"[\s\S]*id="ask-input"[\s\S]*id="ask-ok"/);
  // OK / Cancel settle the dialog themselves; a late close event must not cancel the next one
  assert.match(js, /\$\('#ask-ok'\)\.addEventListener\('click', \(\) => closeAsk\(true\)\)/);
  assert.match(js, /addEventListener\('close', \(\) => \{ if \(!\$\('#ask-dlg'\)\.open\) closeAsk\(false\); \}\)/);
});

test('npm test needs Node 22 (node --test with a glob)', () => {
  const pkg = JSON.parse(fs.readFileSync(path.join(EXT, 'package.json'), 'utf-8'));
  assert.deepStrictEqual(pkg.devEngines.runtime, { name: 'node', version: '>=22', onFail: 'error' });
  assert.ok(Number(process.versions.node.split('.')[0]) >= 22);
});

test('families: only board folders, not workload plans or the trash', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'abvs-'));
  try {
    const mk = (rel) => fs.mkdirSync(path.join(root, rel), { recursive: true });
    const board = (fam) => {
      mk(`.planning/${fam}/_board`);
      fs.writeFileSync(path.join(root, '.planning', fam, '_board', 'board.jsonl'), '');
    };
    board('fam');
    board('other');
    mk('.planning/fam--scripts');
    mk('.planning/_trash/old/_board');
    mk('.planning/noboard');
    const fams = files.familiesIn(path.join(root, '.planning'));
    assert.deepStrictEqual(fams.map((f) => f.name), ['fam', 'other']);
    assert.deepStrictEqual(files.planDirs(fams[0]).map((d) => path.basename(d)), ['fam', 'fam--scripts']);
    assert.strictEqual(files.workloadOf(path.join(root, '.planning', 'fam--scripts')), 'scripts');
    fs.mkdirSync(path.join(root, '.planning', 'other', '_runtime'));
    fs.writeFileSync(path.join(root, '.planning', 'other', '_runtime', 'console.json'), JSON.stringify({ pid: 1, port: 8799 }));
    const cands = files.consoleCandidates(fams[0]);
    assert.strictEqual(cands.length, 1);
    assert.strictEqual(cands[0].home.name, 'other');
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

// ---------------------------------------------------------------- translations
function literals(file) {
  const src = fs.readFileSync(path.join(EXT, 'src', file), 'utf-8');
  return [...src.matchAll(/\bt\(('(?:[^'\\]|\\.)*')/g)].map((m) => Function(`return ${m[1]}`)());
}

// model.ts passes these through t() as values (task stages, buckets, registry and spec states)
const DYNAMIC = ['Needs you', 'In progress', 'Done', 'working', 'waiting', 'queued', 'active', 'idle', 'starting',
  'rotating', 'stopping', 'ending', 'stopped', 'failed', 'paused', 'running', 'cancelled'];

test('zh-cn bundle covers every runtime string and holds nothing stale', () => {
  const used = new Set([...['controller.ts', 'extension.ts', 'model.ts'].flatMap(literals), ...DYNAMIC]);
  const bundle = JSON.parse(fs.readFileSync(path.join(EXT, 'l10n', 'bundle.l10n.zh-cn.json'), 'utf-8'));
  assert.deepStrictEqual([...used].filter((k) => !(k in bundle)), []);
  assert.deepStrictEqual(Object.keys(bundle).filter((k) => !used.has(k)), []);
});

test('package.nls files have the same keys, and package.json uses only those', () => {
  const read = (f) => JSON.parse(fs.readFileSync(path.join(EXT, f), 'utf-8'));
  const en = Object.keys(read('package.nls.json')).sort();
  assert.deepStrictEqual(Object.keys(read('package.nls.zh-cn.json')).sort(), en);
  const pkg = fs.readFileSync(path.join(EXT, 'package.json'), 'utf-8');
  assert.deepStrictEqual([...pkg.matchAll(/"%([^%"]+)%"/g)].map((m) => m[1]).filter((r) => !en.includes(r)), []);
});

test('settings: brickyard.* first; a value set only under the old agentboard.* name still counts', async () => {
  const cfg = (vals, writes) => ({
    get: (k, d) => (k in vals ? vals[k] : d),
    inspect: (k) => (k in vals ? { globalValue: vals[k] } : {}),
    update: async (k, v) => { writes?.push([k, v]); },
  });
  const writes = [];
  const s = withFallback(cfg({ python: 'py-new' }, writes), cfg({ python: 'py-old', repoPath: 'old-repo' }));
  assert.strictEqual(s.get('python', ''), 'py-new');
  assert.strictEqual(s.get('repoPath', ''), 'old-repo');
  assert.strictEqual(s.get('familyDir', 'default'), 'default');
  await s.update('python', 'x');
  assert.deepStrictEqual(writes, [['python', 'x']]);
});

const shared = out('shared.js');

function httpReq(port, method, p, headers = {}, body) {
  return new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', port, method, path: p, headers }, (res) => {
      let data = '';
      res.setEncoding('utf-8');
      res.on('data', (d) => (data += d));
      res.on('end', () => resolve({ status: res.statusCode, headers: res.headers, body: data }));
    });
    req.on('error', reject);
    req.end(body);
  });
}

test('shared board: the joined board comes from coordinator.json; only its own #token link opens in a tab', () => {
  const fam = fs.mkdtempSync(path.join(os.tmpdir(), 'byd-'));
  try {
    assert.strictEqual(shared.joinedBoard(fam), undefined);
    fs.mkdirSync(path.join(fam, '_runtime'));
    const write = (o) => fs.writeFileSync(path.join(fam, '_runtime', 'coordinator.json'), JSON.stringify(o));
    write({ joining: { state: 'pending', url: 'https://h.example', family: 'fam' } });
    assert.strictEqual(shared.joinedBoard(fam), undefined);
    write({ joining: { state: 'joined', family: 'fam' }, url: 'https://h.example/', token: 'abm_x-1' });
    const b = shared.joinedBoard(fam);
    assert.deepStrictEqual(b, { url: 'https://h.example', token: 'abm_x-1', family: 'fam' });
    assert.ok(shared.isBoardLink('https://h.example/?family=fam#token=abm_x-1', b));
    assert.ok(!shared.isBoardLink('https://h.example/?family=fam', b));
    assert.ok(!shared.isBoardLink('https://other.example/#token=abm_x-1', b));
    assert.ok(!shared.isBoardLink('https://h.example/#token=abm_x-1', undefined));
    assert.strictEqual(shared.hostLink(b), 'https://h.example/?family=fam#token=abm_x-1');
  } finally {
    fs.rmSync(fam, { recursive: true, force: true });
  }
});

const update = out('update.js');

const listen = (srv, port = 0) => new Promise((r) => srv.listen(port, '127.0.0.1', () => r(srv.address().port)));

test('only a same-origin local console page may ask for the owner token through the translation proxy', async () => {
  const seen = [];
  const host = http.createServer((req, res) => {
    seen.push([req.method, req.url, req.headers.host, req.headers.origin, req.headers['x-ab-ui']]);
    res.end('{}');
  });
  const addr = '127.0.0.1:' + await listen(host);
  const local = new shared.SharedBoardServer('http://' + addr, { localConsole: true });
  const joined = new shared.SharedBoardServer('http://' + addr);
  const route = '/api/local_token';
  try {
    const port = await local.start();
    const valid = { Origin: 'http://127.0.0.1:' + port, 'X-AB-UI': '1' };
    for (const headers of [valid, { ...valid, 'Sec-Fetch-Site': 'same-origin' }]) {
      assert.equal((await httpReq(port, 'POST', route, headers)).status, 200);
      assert.deepEqual(seen.pop(), ['POST', route, addr, 'http://' + addr, '1']);
    }
    for (const headers of [
      { 'X-AB-UI': '1' }, { Origin: valid.Origin }, { ...valid, Origin: 'http://' + addr },
      { ...valid, Origin: 'null' }, { ...valid, 'Sec-Fetch-Site': 'cross-site' },
      { ...valid, Host: 'other.invalid', Origin: 'http://other.invalid' },
    ]) {
      assert.equal((await httpReq(port, 'POST', route, headers)).status, 403);
    }
    assert.equal((await httpReq(port, 'GET', route, valid)).status, 403);
    const other = await joined.start();
    assert.equal((await httpReq(other, 'POST', route, { ...valid, Origin: 'http://127.0.0.1:' + other })).status, 403);
    assert.deepEqual(seen, []);
    await httpReq(port, 'POST', '/api/submit', valid);
    assert.equal(seen.pop()[3], undefined);
  } finally {
    local.close();
    joined.close();
    host.close();
  }
});

test('shared board server: every request passes on as it is, the page included (no shim, no dialogs here)', async () => {
  const seen = [];
  const host = http.createServer((req, res) => {
    let body = '';
    req.on('data', (d) => (body += d));
    req.on('end', () => {
      seen.push({ method: req.method, url: req.url, host: req.headers.host, auth: req.headers.authorization,
        ui: req.headers['x-ab-ui'], origin: req.headers.origin, enc: req.headers['accept-encoding'], body });
      if (req.url === '/' || req.url.startsWith('/?')) {
        res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', ETag: '"p1"', 'Cache-Control': 'max-age=60' });
        return res.end('<!doctype html><html><head><title>x</title></head><body>ü</body></html>');
      }
      res.writeHead(201, { 'Content-Type': 'application/json', ETag: '"e1"' });
      res.end('{"ok":true}');
    });
  });
  const hostAddr = `127.0.0.1:${await listen(host)}`;
  const s = new shared.SharedBoardServer(`http://${hostAddr}`, { timeoutMs: 5000 });
  const down = new shared.SharedBoardServer('http://127.0.0.1:1', { timeoutMs: 5000 });
  try {
    const port = await s.start();
    // the host's own page, told it is in VS Code (it draws its own dialogs, as the local console's tab)
    assert.strictEqual(s.pageUrl({ url: 'x', token: 'abm_1', family: 'fam' }),
      `http://127.0.0.1:${port}/?embed=vscode&family=fam#token=abm_1`);
    const pg = await httpReq(port, 'GET', '/?embed=vscode&family=fam', { 'Accept-Encoding': 'gzip' });
    assert.strictEqual(pg.status, 200);
    assert.strictEqual(pg.body, '<!doctype html><html><head><title>x</title></head><body>ü</body></html>');
    assert.deepStrictEqual([pg.headers.etag, pg.headers['cache-control']], ['"p1"', 'max-age=60']);
    assert.strictEqual(seen[0].enc, 'gzip');
    for (const p of ['/__brickyard/shim.js', '/__brickyard/picker.js', '/__brickyard/models']) {
      assert.strictEqual((await httpReq(port, 'GET', p)).status, 201);   // nothing answered here: the host's answer
    }
    // no language script given: none is served here, and the 中/EN pick is refused (i18n.test.js has the rest)
    assert.strictEqual((await httpReq(port, 'GET', '/__brickyard/i18n.js')).status, 404);
    assert.strictEqual((await httpReq(port, 'POST', '/__brickyard/lang', { 'Content-Type': 'application/json' }, '{"lang":"zh"}')).status, 400);
    assert.strictEqual((await httpReq(port, 'POST', '/__brickyard/lang', {}, '{"lang":"zh"}')).status, 415);   // JSON only
    seen.splice(1);
    const r = await httpReq(port, 'POST', '/api/read?family=fam', {
      Authorization: 'Bearer abm_1', 'X-AB-UI': '1', 'Content-Type': 'application/json', Origin: `http://127.0.0.1:${port}`,
    }, '{"id":"R1"}');
    assert.deepStrictEqual([r.status, r.body, r.headers.etag], [201, '{"ok":true}', '"e1"']);
    assert.deepStrictEqual(seen[1], { method: 'POST', url: '/api/read?family=fam', host: hostAddr, auth: 'Bearer abm_1',
      ui: '1', origin: undefined, enc: undefined, body: '{"id":"R1"}' });
    // DNS-rebinding guard: a request addressed to another name is refused
    assert.strictEqual((await httpReq(port, 'GET', '/api/state', { Host: `evil.example:${port}` })).status, 403);
    const dport = await down.start();
    for (const p of ['/api/state', '/']) {
      const bad = await httpReq(dport, 'GET', p);
      assert.strictEqual(bad.status, 502);
      assert.match(JSON.parse(bad.body).error, /^cannot reach http:\/\/127\.0\.0\.1:1/);
    }
  } finally {
    s.close();
    down.close();
    host.close();
  }
});

test('shared board server: state, posts and the change stream pass through; the stream has no timeout', async () => {
  const seen = [];
  const STATE = '{"member":"me","sessions":{"daemon":{"models":["claude-opus-5-5"]}}}';
  let events;
  const host = http.createServer((req, res) => {
    let body = '';
    req.on('data', (d) => (body += d));
    req.on('end', () => {
      seen.push({ method: req.method, url: req.url, body });
      if (req.url.startsWith('/api/events')) {
        res.writeHead(200, { 'Content-Type': 'text/event-stream' });
        res.write('data: {"hello":1}\n\n');
        events = res;
        return;
      }
      if (req.url.startsWith('/api/state')) {
        if (req.headers['if-none-match'] === '"s1"') { res.writeHead(304, { ETag: '"s1"' }); return res.end(); }
        res.writeHead(200, { 'Content-Type': 'application/json', ETag: '"s1"' });
        return res.end(STATE);
      }
      res.writeHead(400, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ error: "unknown model 'x'" }));
    });
  });
  const port0 = await listen(host);
  const s = new shared.SharedBoardServer(`http://127.0.0.1:${port0}`, { timeoutMs: 300 });
  let stream;
  try {
    const port = await s.start();
    // the change stream: still open and passing on after the request timeout has gone by
    const got = [];
    stream = await new Promise((resolve, reject) => {
      const rq = http.get({ host: '127.0.0.1', port, path: '/api/events?family=fam' }, (res) => {
        res.setEncoding('utf8');
        res.on('data', (d) => { got.push(d); if (got.length === 1) resolve(rq); });
      });
      rq.on('error', reject);
    });
    assert.strictEqual(got.join(''), 'data: {"hello":1}\n\n');
    await new Promise((r) => setTimeout(r, 600));
    events.write('data: {"changed":1}\n\n');
    for (let i = 0; i < 50 && got.length < 2; i++) await new Promise((r) => setTimeout(r, 20));
    assert.strictEqual(got.join(''), 'data: {"hello":1}\n\ndata: {"changed":1}\n\n');
    // the state is the host's, ETag and 304 included
    const st = await httpReq(port, 'GET', '/api/state?family=fam');
    assert.deepStrictEqual([st.status, st.headers.etag, st.body], [200, '"s1"', STATE]);
    assert.strictEqual((await httpReq(port, 'GET', '/api/state?family=fam', { 'If-None-Match': '"s1"' })).status, 304);
    // a post goes once, as it is, and the host's answer comes back
    const r = await httpReq(port, 'POST', '/api/submit?family=fam', { 'Content-Type': 'application/json', 'X-AB-UI': '1' }, '{"text":"a","model":"x"}');
    assert.deepStrictEqual([r.status, JSON.parse(r.body)], [400, { error: "unknown model 'x'" }]);
    assert.deepStrictEqual(seen.filter((x) => x.method === 'POST').map((x) => x.body), ['{"text":"a","model":"x"}']);
  } finally {
    stream?.destroy();
    events?.end();
    s.close();
    host.closeAllConnections?.();
    host.close();
  }
});

test('hidden board tabs disconnect active streams and never forward retries until visible', { timeout: 8000 }, async () => {
  const seen = [];
  let closed;
  const disconnected = new Promise((resolve) => { closed = resolve; });
  const host = http.createServer((req, res) => {
    seen.push(req.url);
    res.once('close', closed);
    res.writeHead(200, { 'Content-Type': 'text/event-stream' });
    res.write('data: {"hello":1}\n\n');
  });
  const server = new shared.SharedBoardServer(`http://127.0.0.1:${await listen(host)}`);
  const route = '/api/events?family=test';
  try {
    const port = await server.start();
    const connect = () => new Promise((resolve, reject) => {
      http.get(`http://127.0.0.1:${port}${route}`, (r) => {
        r.on('error', (e) => { if (e.code !== 'ECONNRESET') reject(e); });
        r.once('data', (chunk) => resolve(chunk.toString()));
      }).on('error', reject);
    });
    assert.match(await connect(), /hello/);
    server.setVisible(false);
    await disconnected;
    for (const path of [route, '/api/state?family=test']) {
      assert.strictEqual((await httpReq(port, 'GET', path)).status, 503);
    }
    assert.deepStrictEqual(seen, [route]);
    server.setVisible(true);
    assert.match(await connect(), /hello/);
    assert.deepStrictEqual(seen, [route, route]);
  } finally {
    server.close();
    host.closeAllConnections();
    host.close();
  }
});

test('shared board server: the next start asks for the same port and gets it when it is free', async () => {
  const host = http.createServer((req, res) => res.end('x'));
  const target = `http://127.0.0.1:${await listen(host)}`;
  const s = new shared.SharedBoardServer(target, { port: 0 });
  const busy = http.createServer();
  let again;
  try {
    const port = await s.start();
    s.close();
    await new Promise((r) => setTimeout(r, 50));
    again = new shared.SharedBoardServer(target, { port });
    assert.strictEqual(await again.start(), port);
    again.close();
    await new Promise((r) => setTimeout(r, 50));
    await listen(busy, port);
    again = new shared.SharedBoardServer(target, { port });
    const other = await again.start();
    assert.ok(other > 0 && other !== port);
  } finally {
    s.close();
    again?.close();
    busy.close();
    host.close();
  }
});

test('Git updates are opt-in and disabling them cancels both timers', (t) => {
  const cfg = require(path.join(EXT, 'package.json')).contributes.configuration.properties;
  assert.strictEqual(cfg['brickyard.autoUpdate'].default, false);
  t.mock.timers.enable({ apis: ['setTimeout', 'setInterval'] });
  let checks = 0;
  const check = () => { checks++; };
  const off = update.scheduleUpdates(false, check);
  t.mock.timers.tick(7_200_000);
  assert.strictEqual(checks, 0);
  off();
  const stopEarly = update.scheduleUpdates(true, check);
  stopEarly();
  t.mock.timers.tick(60_000);
  assert.strictEqual(checks, 0);
  const stop = update.scheduleUpdates(true, check);
  t.mock.timers.tick(60_000);
  assert.strictEqual(checks, 1);
  t.mock.timers.tick(3_540_000);
  assert.strictEqual(checks, 2);
  stop();
  t.mock.timers.tick(7_200_000);
  assert.strictEqual(checks, 2);
});

test('update: versions, dependency lists, console code, installed versions, the lock', () => {
  assert.ok(update.newer('0.10.0', '0.9.3'));
  assert.ok(update.newer('1.0', '0.99.9'));
  assert.ok(!update.newer('0.6.0', '0.6.0'));
  assert.ok(!update.newer('0.5.9', '0.6'));
  assert.ok(update.consoleCodeChanged(['vscode/src/a.ts', 'src/brickyard/ui/static/app.js']));
  assert.ok(!update.consoleCodeChanged(['vscode/src/a.ts', 'docs/src/brickyard.md']));
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'byd-'));
  try {
    const repo = path.join(root, 'repo');
    fs.mkdirSync(path.join(repo, 'vscode'), { recursive: true });
    const pj = (o) => fs.writeFileSync(path.join(repo, 'vscode', 'package.json'), JSON.stringify(o));
    assert.deepStrictEqual([update.repoVersion(repo), update.deps(repo)], [undefined, '']);
    pj({ version: '0.6.0', devDependencies: { b: '1', a: '2' } });
    const d1 = update.deps(repo);
    assert.strictEqual(update.repoVersion(repo), '0.6.0');
    pj({ version: '0.6.1', devDependencies: { a: '2', b: '1' } });
    assert.strictEqual(update.deps(repo), d1);   // a version bump (or another key order): no npm ci
    pj({ version: '0.6.1', devDependencies: { a: '3', b: '1' } });
    assert.notStrictEqual(update.deps(repo), d1);
    const exts = path.join(root, 'extensions');
    for (const v of ['0.6.0', '0.7.0']) fs.mkdirSync(path.join(exts, `pub.ext-${v}`), { recursive: true });
    assert.ok(update.installedBeside(path.join(exts, 'pub.ext-0.6.0'), 'pub.ext', '0.7.0'));
    assert.ok(!update.installedBeside(path.join(exts, 'pub.ext-0.6.0'), 'pub.ext', '0.8.0'));
    const locks = path.join(root, 'locks');
    fs.mkdirSync(locks);
    const release = update.lock(repo, 60000, locks);
    assert.ok(release);
    assert.strictEqual(update.lock(repo, 60000, locks), undefined);   // held by another window
    release();
    const again = update.lock(repo, 60000, locks);
    assert.ok(again);
    const hourAgo = new Date(Date.now() - 3600e3);
    for (const f of fs.readdirSync(locks)) fs.utimesSync(path.join(locks, f), hourAgo, hourAgo);
    assert.ok(update.lock(repo, 60000, locks));   // a stale lock is taken over
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test('update: status and fast-forward against a clone', { skip: !hasGit && 'no git' }, async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'byd-git-'));
  const saved = ['GIT_CONFIG_GLOBAL', 'GIT_CONFIG_NOSYSTEM', 'XDG_CONFIG_HOME'].map((k) => [k, process.env[k]]);
  Object.assign(process.env, { GIT_CONFIG_GLOBAL: path.join(root, 'none.gitconfig'), GIT_CONFIG_NOSYSTEM: '1',
    XDG_CONFIG_HOME: path.join(root, 'xdg') });
  try {
    const git = (cwd, ...a) => cp.execFileSync('git', ['-c', 'user.name=t', '-c', 'user.email=t@example.invalid', ...a],
      { cwd, windowsHide: true, stdio: 'pipe', encoding: 'utf-8' }).trim();
    const origin = path.join(root, 'origin.git');
    git(root, 'init', '-q', '--bare', '-b', 'main', origin);
    const a = path.join(root, 'a');
    git(root, 'clone', '-q', origin, a);
    const commit = (file, text) => {
      fs.mkdirSync(path.dirname(path.join(a, file)), { recursive: true });
      fs.writeFileSync(path.join(a, file), text);
      git(a, 'add', '-A');
      git(a, 'commit', '-q', '-m', file);
      git(a, 'push', '-q', 'origin', 'HEAD:main');
    };
    commit('f.txt', '1');
    const b = path.join(root, 'b');
    git(root, 'clone', '-q', origin, b);
    let st = await update.status(b);
    assert.deepStrictEqual([st.branch, st.upstream, st.ahead, st.behind, st.dirty], ['main', 'origin/main', 0, 0, false]);
    commit('src/brickyard/x.py', 'x');
    st = await update.status(b);
    assert.deepStrictEqual([st.ahead, st.behind, st.dirty], [0, 1, false]);
    fs.writeFileSync(path.join(b, 'f.txt'), 'changed');
    assert.strictEqual((await update.status(b, false)).dirty, true);
    git(b, 'checkout', '-q', '--', 'f.txt');
    const changed = await update.pull(b, st);
    assert.deepStrictEqual(changed, ['src/brickyard/x.py']);
    assert.deepStrictEqual([(await update.status(b, false)).behind, fs.readFileSync(path.join(b, 'src', 'brickyard', 'x.py'), 'utf-8')], [0, 'x']);
    git(b, 'checkout', '-q', '-b', 'loose');
    await assert.rejects(update.status(b, false), /follows no remote branch/);
  } finally {
    for (const [k, v] of saved) {
      if (v === undefined) delete process.env[k];
      else process.env[k] = v;
    }
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test('the console is asked with this computer\'s token, read again for each call (R16741)', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ab-token-'));
  const fam = { name: 'fam', dir };
  const seen = [];
  const srv = http.createServer((req, res) => { seen.push(req.headers.authorization); res.end('{}'); });
  await new Promise((r) => srv.listen(0, '127.0.0.1', r));
  try {
    const c = new ConsoleClient(`http://127.0.0.1:${srv.address().port}/`, undefined, () => files.ownerToken(fam));
    await c.get('/api/state');
    fs.mkdirSync(path.join(dir, '_runtime'));
    fs.writeFileSync(path.join(dir, '_runtime', 'owner.token'), 'abo_x\n');
    await c.get('/api/state');
    await c.post('/api/read', { id: 'R1' });
    await new Promise((r) => c.listen(() => {}, r));
    assert.deepStrictEqual(seen, [undefined, 'Bearer abo_x', 'Bearer abo_x', 'Bearer abo_x']);
  } finally {
    srv.close();
    srv.closeAllConnections();
    fs.rmSync(dir, { recursive: true });
  }
});
