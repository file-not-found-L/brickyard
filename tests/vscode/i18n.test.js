// The console page in Chinese (vscode/src/i18n.ts) and its route through the local server (shared.ts), run
// against the compiled output: cd vscode && npm test
const assert = require('assert');
const fs = require('fs');
const http = require('http');
const path = require('path');
const { test } = require('node:test');

const EXT = path.join(__dirname, '..', '..', 'vscode');
const out = (m) => require(path.join(EXT, 'out', m));
const i18n = out('i18n.js');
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
const listen = (srv, port = 0) => new Promise((r) => srv.listen(port, '127.0.0.1', () => r(srv.address().port)));

const DICT = {
  text: { Done: '已完成', 'Needs you': '待处理', ago: '前', system: '跟随系统' },
  tpl: [['{0} ago', '{0}前'], ['{0} ago · {1}', '{0}前 · {1}'], ['Theme: {0}', '主题：{0}'], ['Rename {0}…', '重命名 {0}…'],
    ['{0}handed on', '{0}已转交'], ['id="{0}"', 'id="{0}"'], ['· since {0}', '· 始于 {0}前'], ['{0} tasks', '{0} 个任务'],
    ['by {0}', '由 {0} 发送'], ['plan{0} {1}', '套餐用量{0} {1}']],
  rules: [[String.raw`^in (\d+[smhd](?:\d+m)?)$`, '$1后']],
};

test('translator: whole texts, templates, and the text beside an element', () => {
  const tr = i18n.translator(DICT);
  assert.strictEqual(tr('Done'), '已完成');
  assert.strictEqual(tr('  Needs   you \n'), '  待处理 \n');   // spacing inside is the page's; around it is kept
  assert.strictEqual(tr('5m ago'), '5m前');
  assert.strictEqual(tr(' ago · Merged into master'), ' 前 · Merged into master');   // the 5m is an element of its own
  assert.strictEqual(tr('handed on'), '已转交');
  assert.strictEqual(tr('Theme: system'), '主题：跟随系统');   // a part is translated in turn
  assert.strictEqual(tr('Theme: Solarized'), '主题：Solarized');
  assert.strictEqual(tr('Rename brickyard…'), '重命名 brickyard…');
  assert.strictEqual(tr('in 1h05m'), '1h05m后');   // a time, by a rule
  assert.strictEqual(tr('in master'), undefined);
  // a {n} at an end that matched nothing is the element there: the Chinese beyond it is left out
  assert.strictEqual(tr(' · since '), ' · 始于 ');
  assert.strictEqual(tr('· since 3h'), '· 始于 3h前');
  assert.strictEqual(tr(' tasks'), ' 个任务');
  // one word and a {n}: only as "{0} word"
  assert.strictEqual(tr('by the way'), undefined);
  assert.strictEqual(tr('plan format (ab/v1)'), undefined);
  // no match inside a longer word; an entry that is the same in both is no entry; numbers alone are left
  for (const s of ['Chicago', 'id="x"', 'Nothing here', '42', '5m', '']) assert.strictEqual(tr(s), undefined, s);
});

test('dictionary: what the package carries is well formed', () => {
  const dict = i18n.readDict(path.join(EXT, 'i18n', 'zh-cn.json'));
  assert.ok(Object.keys(dict.text).length > 300 && dict.tpl.length > 50, 'a dictionary of the whole page');
  const holes = (s) => [...s.matchAll(/\{(\d+)\}/g)].map((m) => m[1]).sort().join(',');
  for (const [en, zh] of dict.tpl) assert.strictEqual(holes(zh), holes(en), `${en} -> ${zh}`);
  for (const [en, zh] of [...Object.entries(dict.text), ...dict.tpl]) {
    assert.ok(!/[\u2028\u2029]/.test(zh) && zh.trim(), en);
    assert.ok(!zh.includes('才'), `${en} -> ${zh}`);   // the house style for UI text
  }
  // a broken file: entries of the wrong shape are left out
  const tmp = path.join(require('os').tmpdir(), `byd-dict-${process.pid}.json`);
  fs.writeFileSync(tmp, JSON.stringify({ text: { a: 1, Ok: '好', '  ': 'x' }, tpl: [['{0} x', 2], 'y', ['{0} z', '{0} 字']],
    rules: [['^a$', 'b'], ['(', 'x'], [1, 2]] }));
  try {
    assert.deepStrictEqual(i18n.readDict(tmp), { text: { Ok: '好' }, tpl: [['{0} z', '{0} 字']], rules: [['^a$', 'b']] });
  } finally {
    fs.rmSync(tmp, { force: true });
  }
});

test('the page script parses, starts in the language given, and carries its button', () => {
  for (const lang of ['zh', 'en']) {
    const js = i18n.i18nScript(DICT, lang);
    new Function(js);
    assert.ok(js.includes(`, "${lang}", "/__brickyard/lang", `));
  }
  const js = i18n.i18nScript(DICT, 'zh');
  assert.match(js, /id = 'byi-lang'/);
  assert.match(js, /Object\.defineProperty\(Node\.prototype, 'textContent'/);   // the page's code reads its English
  assert.match(js, /\.title,\.body,\.text,/);   // card titles and messages are left alone
  assert.ok(i18n.isLang('zh') && i18n.isLang('en') && !i18n.isLang('fr') && !i18n.isLang(undefined));
});

test('local server: the language script first, the 中/EN pick reported, a port kept when it is free', async () => {
  const host = http.createServer((req, res) => {
    res.writeHead(200, { 'Content-Type': 'text/html' });
    res.end('<html><head><title>c</title></head><body></body></html>');
  });
  const target = `http://127.0.0.1:${await listen(host)}`;
  const picked = [];
  let lang = 'zh';
  const opts = { port: 0, lang: { script: () => i18n.i18nScript(DICT, lang), setLang: (l) => picked.push(l) } };
  const s = new shared.SharedBoardServer(target, opts);
  const busy = http.createServer();
  let again;
  try {
    const port = await s.start();
    const pg = await httpReq(port, 'GET', '/?embed=vscode');
    assert.strictEqual(pg.body, '<html><head><script src="/__brickyard/i18n.js"></script><title>c</title></head><body></body></html>');
    assert.strictEqual(pg.headers['cache-control'], 'no-store');
    let js = await httpReq(port, 'GET', '/__brickyard/i18n.js');
    assert.deepStrictEqual([js.status, js.headers['cache-control']], [200, 'no-store']);
    assert.ok(js.body.includes(', "zh", '));
    lang = 'en';   // asked at each load: the language picked last
    js = await httpReq(port, 'GET', '/__brickyard/i18n.js');
    assert.ok(js.body.includes(', "en", '));
    const post = (b) => httpReq(port, 'POST', '/__brickyard/lang', { 'Content-Type': 'application/json' }, b);
    assert.deepStrictEqual([(await post('{"lang":"en"}')).status, (await post('{"lang":"fr"}')).status, (await post('nope')).status], [200, 400, 400]);
    // JSON only: another origin's page cannot send that without a CORS preflight
    assert.strictEqual((await httpReq(port, 'POST', '/__brickyard/lang', { 'Content-Type': 'text/plain' }, '{"lang":"zh"}')).status, 415);
    assert.deepStrictEqual(picked, ['en']);
    // the next start asks for the same port: it gets it when free, another one when not
    s.close();
    await new Promise((r) => setTimeout(r, 50));
    again = new shared.SharedBoardServer(target, { ...opts, port });
    assert.strictEqual(await again.start(), port);
    again.close();
    await new Promise((r) => setTimeout(r, 50));
    await listen(busy, port);
    again = new shared.SharedBoardServer(target, { ...opts, port });
    const other = await again.start();
    assert.ok(other > 0 && other !== port);
  } finally {
    s.close();
    again?.close();
    busy.close();
    host.close();
  }
});
