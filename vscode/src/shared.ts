// A shared board (one someone else hosts, which this family joined) in a VS Code tab (no vscode import; tested
// under node). A server on 127.0.0.1 passes every request on to the host as it comes, so the tab's page has an
// address of its own (its storage, as drafts, belongs to it) and works through asExternalUri in a remote window.
// The page is the host's own console page, opened with embed=vscode like the local console's tab (page.ts): it
// draws its own dialogs and posts links and copies to the extension. It learns of changes from the host's
// /api/events stream (R14211), passed on here without a timeout; nothing here reads the board on its own.
// The same server also carries this machine's console into its tab, so both pages get the language script
// (i18n.ts) and its 中/EN button: the page itself is the only answer changed here.
// The page sends the member token itself (Authorization: Bearer, read from the link's #token=...); this server
// neither reads nor keeps it.
import * as fs from 'fs';
import * as http from 'http';
import * as https from 'https';
import * as path from 'path';
import { isLang, Lang, LANG_PATH } from './i18n';

export interface Joined {
  url: string;      // the host's address
  token: string;    // this member's token
  family?: string;  // the board's family name on the host
}

/** The board a family folder joined (`_runtime/coordinator.json`, written by brickyard.members), else undefined. */
export function joinedBoard(familyDir: string): Joined | undefined {
  try {
    const c = JSON.parse(fs.readFileSync(path.join(familyDir, '_runtime', 'coordinator.json'), 'utf-8'));
    if (c?.joining?.state !== 'joined' || typeof c.url !== 'string' || typeof c.token !== 'string' || !c.token) return undefined;
    return { url: c.url.replace(/\/+$/, ''), token: c.token, family: typeof c.joining.family === 'string' ? c.joining.family : undefined };
  } catch {
    return undefined;
  }
}

/** Is `link` the joined board's own link (the host's origin, with #token=...)? */
export function isBoardLink(link: string, board: Joined | undefined): boolean {
  if (!board) return false;
  try {
    const u = new URL(link);
    return u.origin === new URL(board.url).origin && /^#(.*&)?token=/.test(u.hash);
  } catch {
    return false;
  }
}

/** The board's link on the host itself (members.join_link), for a browser. */
export function hostLink(board: Joined): string {
  return `${board.url}/${board.family ? `?family=${encodeURIComponent(board.family)}` : ''}#token=${encodeURIComponent(board.token)}`;
}

// ------------------------------------------------------------------ the language script added to the page
const I18N_PATH = '/__brickyard/i18n.js';

/** The page with the language script first in <head>. */
export function withLangScript(html: string): string {
  const tag = `<script src="${I18N_PATH}"></script>`;
  const m = /<head[^>]*>/i.exec(html);
  return m ? html.slice(0, m.index + m[0].length) + tag + html.slice(m.index + m[0].length) : tag + html;
}

// not passed on: hop-by-hop headers, and the browser's origin / referer (they name this local server, not the host)
const DROP = new Set(['connection', 'keep-alive', 'proxy-connection', 'transfer-encoding', 'upgrade', 'te', 'trailer',
  'host', 'origin', 'referer']);

export function passHeaders(h: http.IncomingHttpHeaders): http.OutgoingHttpHeaders {
  const out: http.OutgoingHttpHeaders = {};
  for (const [k, v] of Object.entries(h)) if (v !== undefined && !DROP.has(k.toLowerCase())) out[k] = v;
  return out;
}

/** A JSON body. A page of another origin cannot send one without a CORS preflight, and neither this server nor
 * the console grants one. */
function isJson(req: http.IncomingMessage): boolean {
  return /^application\/json\s*(;|$)/i.test(String(req.headers['content-type'] ?? ''));
}

/** The change stream (R14211): quiet while the board is, so it is never cut for being idle. */
export const STREAM_PATH = '/api/events';

/** The page's language: the script (i18n.ts) with the language now picked, and the 中/EN button's pick. */
export interface PageLang {
  script: () => string | undefined;
  setLang: (l: Lang) => void;
}

export interface BoardOptions {
  /** Only the extension's own console tab may request this computer's token. */
  localConsole?: boolean;
  timeoutMs?: number;
  /** The language script and the 中/EN button; without it the page goes through unchanged. */
  lang?: PageLang;
  /** The port to listen on when it is free (the page's own storage, as drafts, belongs to its address). */
  port?: number;
}

export class SharedBoardServer {
  private server?: http.Server;
  private visible = true;
  private streams = new Set<http.ServerResponse>();
  port = 0;

  /** Retain the iframe and its drafts, but cut event subscriptions while the tab is hidden. */
  setVisible(visible: boolean) {
    this.visible = visible;
    if (!visible) {
      for (const stream of this.streams) stream.destroy();
      this.streams.clear();
    }
  }

  /** `target`: the host's address (or this machine's console). */
  constructor(readonly target: string, readonly opts: BoardOptions = {}) {}

  async start(): Promise<number> {
    if (this.server) return this.port;
    const want = this.opts.port;
    let s: http.Server | undefined;
    if (want && want > 0 && want < 65536) s = await this.listen(want).catch(() => undefined);
    s ??= await this.listen(0);
    this.server = s;
    this.port = (s.address() as { port: number }).port;
    return this.port;
  }

  private listen(port: number): Promise<http.Server> {
    const s = http.createServer((req, res) => this.handle(req, res));
    return new Promise((resolve, reject) => {
      s.once('error', reject);
      s.listen(port, '127.0.0.1', () => resolve(s));
    });
  }

  /** The page's address here: embed=vscode (the page's own dialogs), the board's family, and the token in the
   * #fragment (never sent). */
  pageUrl(board: Joined): string {
    const q = new URLSearchParams({ embed: 'vscode' });
    if (board.family) q.set('family', board.family);
    return `http://127.0.0.1:${this.port}/?${q.toString()}#token=${encodeURIComponent(board.token)}`;
  }

  close() {
    this.server?.closeAllConnections?.();
    this.server?.close();
    this.server = undefined;
  }

  private handle(req: http.IncomingMessage, res: http.ServerResponse) {
    // DNS-rebinding guard, as the console's own: only requests addressed to this server
    const host = (req.headers.host ?? '').toLowerCase();
    if (host !== `127.0.0.1:${this.port}` && host !== `localhost:${this.port}`) return this.reply(res, 403, 'forbidden');
    const p = new URL(req.url ?? '/', 'http://local').pathname;
    const get = req.method === 'GET';
    if (p === I18N_PATH && get) {
      const js = this.opts.lang?.script();
      return js ? this.reply(res, 200, js, 'text/javascript; charset=utf-8') : this.reply(res, 404, 'no language script');
    }
    if (p === LANG_PATH && req.method === 'POST') return isJson(req) ? void this.setLang(req, res) : this.reply(res, 415, 'JSON only');
    if ((p === '/' || p === '/index.html') && get && this.opts.lang) return void this.page(req, res);
    this.forward(req, res);
  }

  private reply(res: http.ServerResponse, code: number, body: string | Buffer, type = 'text/plain; charset=utf-8') {
    res.writeHead(code, { 'Content-Type': type, 'Cache-Control': 'no-store' });
    res.end(body);
  }

  private fail(res: http.ServerResponse, msg: string) {
    if (res.headersSent) return void res.destroy();
    this.reply(res, 502, JSON.stringify({ error: `cannot reach ${new URL(this.target).origin}: ${msg}` }), 'application/json; charset=utf-8');
  }

  private async setLang(req: http.IncomingMessage, res: http.ServerResponse) {
    try {
      const l = JSON.parse((await this.readBody(req, 4096)).toString('utf-8'))?.lang;
      if (!isLang(l) || !this.opts.lang) return this.reply(res, 400, 'no such language');
      this.opts.lang.setLang(l);
      this.reply(res, 200, JSON.stringify({ lang: l }), 'application/json; charset=utf-8');
    } catch {
      this.reply(res, 400, 'bad request');
    }
  }

  private readBody(req: http.IncomingMessage, max: number): Promise<Buffer> {
    return new Promise((resolve, reject) => {
      const chunks: Buffer[] = [];
      let n = 0;
      req.on('data', (c: Buffer) => {
        n += c.length;
        if (n > max) {
          req.destroy();
          reject(new Error('body too large'));
        } else chunks.push(c);
      });
      req.on('end', () => resolve(Buffer.concat(chunks)));
      req.on('error', reject);
    });
  }

  /** The page itself, with the language script. Asked uncompressed; a page sent compressed anyway, or anything
   * but a 200 HTML page, is passed on as it came. */
  private page(req: http.IncomingMessage, res: http.ServerResponse) {
    const t = new URL(this.target);
    const mod = t.protocol === 'https:' ? https : http;
    const up = mod.request({
      protocol: t.protocol, hostname: t.hostname, port: t.port || undefined, method: 'GET', path: req.url,
      headers: { ...passHeaders(req.headers), host: t.host, 'accept-encoding': 'identity' }, timeout: this.opts.timeoutMs ?? 60000,
    }, (r) => {
      const chunks: Buffer[] = [];
      r.on('data', (c: Buffer) => chunks.push(c));
      r.on('error', (e) => this.fail(res, e.message));
      r.on('end', () => {
        const body = Buffer.concat(chunks);
        const out = passHeaders(r.headers);
        const enc = String(r.headers['content-encoding'] ?? 'identity').toLowerCase();
        const html = /text\/html/i.test(String(r.headers['content-type'] ?? ''));
        delete out['content-length'];
        if (r.statusCode !== 200 || !html || (enc !== 'identity' && enc !== '')) {
          res.writeHead(r.statusCode ?? 502, { ...out, 'content-length': body.length });
          return void res.end(body);
        }
        const page = Buffer.from(withLangScript(body.toString('utf-8')), 'utf-8');
        delete out.etag;
        res.writeHead(200, { ...out, 'content-length': page.length, 'cache-control': 'no-store' });
        res.end(page);
      });
    });
    res.once('close', () => { if (!res.writableEnded) up.destroy(); });
    up.on('timeout', () => up.destroy(new Error('no answer in time')));
    up.on('error', (e) => this.fail(res, e.message));
    up.end();
  }

  /** Every other request: passed on as it comes, the answer piped back. */
  private forward(req: http.IncomingMessage, res: http.ServerResponse) {
    const t = new URL(this.target);
    const mod = t.protocol === 'https:' ? https : http;
    const route = new URL(req.url ?? '/', 'http://local').pathname;
    const stream = route === STREAM_PATH;
    if (!this.visible && (stream || (req.method === 'GET' && route === '/api/state'))) {
      return this.reply(res, 503, 'board tab hidden');
    }
    const headers: http.OutgoingHttpHeaders = { ...passHeaders(req.headers), host: t.host };
    if (route === '/api/local_token') {
      // R16741: check the browser's origin against this proxy before translating
      // it for the console. Shared boards (including local tunnels) never qualify.
      const site = req.headers['sec-fetch-site'];
      if (!this.opts.localConsole || t.protocol !== 'http:' || t.hostname !== '127.0.0.1' ||
          req.method !== 'POST' || req.headers['x-ab-ui'] !== '1' ||
          req.headers.origin !== 'http://' + req.headers.host ||
          (site !== undefined && site !== 'same-origin')) {
        return this.reply(res, 403, 'forbidden');
      }
      headers.origin = t.origin;
    }
    const up = mod.request({
      protocol: t.protocol, hostname: t.hostname, port: t.port || undefined, method: req.method, path: req.url,
      headers, timeout: stream ? 0 : this.opts.timeoutMs ?? 60000,
    }, (r) => {
      res.writeHead(r.statusCode ?? 502, passHeaders(r.headers));
      if (stream) res.flushHeaders();
      r.pipe(res);
    });
    if (stream) {
      this.streams.add(res);
      res.once('close', () => this.streams.delete(res));
    }
    res.once('close', () => { if (!res.writableEnded) up.destroy(); });
    up.on('timeout', () => up.destroy(new Error('no answer in time')));
    up.on('error', (e) => this.fail(res, e.message));
    req.pipe(up);
  }
}
