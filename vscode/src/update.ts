// Updating Brickyard from the agentboard checkout it runs from (brickyard.repoPath). No vscode import (tested
// under node). status(): fetch the checkout's upstream branch and count commits each way. pull(): fast-forward
// (the caller checks first that no tracked file is changed). The checkout's vscode/package.json then names the
// version to run; when it is newer than the running extension, build() makes its .vsix (npm ci when there are no
// node_modules or the lock file changed, then npm run package) for the extension to install.
import * as crypto from 'crypto';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import { run } from './proc';

// a background check must never stop at a login prompt (git's own, or Git Credential Manager's window)
const GIT_ENV = { GIT_TERMINAL_PROMPT: '0', GCM_INTERACTIVE: 'never' };

export class UpdateError extends Error {}

/** A disabled checkout must have no scheduled Git work. Reconfigure on settings changes. */
export function scheduleUpdates(enabled: boolean, check: () => void): () => void {
  if (!enabled) return () => {};
  const first = setTimeout(check, 60_000);
  const hourly = setInterval(check, 3_600_000);
  return () => { clearTimeout(first); clearInterval(hourly); };
}

export interface Status {
  branch: string;
  upstream: string;
  ahead: number;    // local commits the upstream branch lacks
  behind: number;   // upstream commits not here yet
  dirty: boolean;   // a tracked file is changed
  head: string;
}

const last = (s: string, n: number) => s.trim().split('\n').slice(-n).join(' ');

async function git(repo: string, args: string[], timeoutMs = 60000): Promise<string> {
  const r = await run('git', args, { cwd: repo, timeoutMs, env: { ...process.env, ...GIT_ENV } });
  if (r.code !== 0) throw new UpdateError(`git ${args.join(' ')}: ${last(r.error || r.stderr || r.stdout, 2)}`);
  return r.stdout.trim();
}

export async function status(repo: string, fetch = true): Promise<Status> {
  const branch = await git(repo, ['rev-parse', '--abbrev-ref', 'HEAD']);
  let upstream: string;
  try {
    upstream = await git(repo, ['rev-parse', '--abbrev-ref', '--symbolic-full-name', '@{u}']);
  } catch {
    throw new UpdateError(`${repo}: the branch ${branch} follows no remote branch`);
  }
  if (fetch) await git(repo, ['fetch', '--quiet', upstream.split('/')[0]], 120000);
  const [ahead, behind] = (await git(repo, ['rev-list', '--left-right', '--count', 'HEAD...@{u}'])).split(/\s+/).map(Number);
  const dirty = (await git(repo, ['status', '--porcelain', '--untracked-files=no'])) !== '';
  return { branch, upstream, ahead, behind, dirty, head: await git(repo, ['rev-parse', 'HEAD']) };
}

/** Fast-forward to the upstream branch -> the files that changed (relative to the checkout). */
export async function pull(repo: string, from: Status): Promise<string[]> {
  await git(repo, ['merge', '--ff-only', '--quiet', '@{u}']);
  const out = await git(repo, ['diff', '--name-only', from.head, 'HEAD']);
  return out ? out.split('\n') : [];
}

export function repoVersion(repo: string): string | undefined {
  try {
    const v = JSON.parse(fs.readFileSync(path.join(repo, 'vscode', 'package.json'), 'utf-8')).version;
    return typeof v === 'string' ? v : undefined;
  } catch {
    return undefined;
  }
}

/** a > b for dotted versions (0.10.0 > 0.9.3). */
export function newer(a: string, b: string): boolean {
  const pa = a.split('.').map((x) => parseInt(x, 10) || 0);
  const pb = b.split('.').map((x) => parseInt(x, 10) || 0);
  for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
    const d = (pa[i] ?? 0) - (pb[i] ?? 0);
    if (d) return d > 0;
  }
  return false;
}

export const NPM = process.platform === 'win32' ? 'npm.cmd' : 'npm';

/** Build the checkout's extension -> the .vsix path. `ci`: install its dependencies first (also when it has
 * none yet); `cache`: npm's cache folder (empty: npm's own setting). */
export async function build(repo: string, ci: boolean, cache = '', npm = NPM): Promise<string> {
  const dir = path.join(repo, 'vscode');
  const env = { ...process.env, ...(cache ? { npm_config_cache: cache } : {}) };
  const step = async (args: string[], timeoutMs: number) => {
    const r = await run(npm, args, { cwd: dir, timeoutMs, env });
    if (r.code !== 0) throw new UpdateError(`npm ${args.join(' ')}: ${last(r.error || r.stderr || r.stdout, 3)}`);
  };
  if (ci || !fs.existsSync(path.join(dir, 'node_modules'))) await step(['ci', '--no-audit', '--no-fund'], 900000);
  await step(['run', 'package'], 600000);
  const vsix = path.join(dir, `brickyard-vscode-${repoVersion(repo)}.vsix`);
  if (!fs.existsSync(vsix)) throw new UpdateError(`npm run package made no ${path.basename(vsix)}`);
  return vsix;
}

/** One update at a time per checkout (every window with the extension may try): -> release(), or undefined
 * when another one holds it (a lock older than `staleMs` is taken over). */
export function lock(repo: string, staleMs = 20 * 60000, dir = os.tmpdir()): (() => void) | undefined {
  const id = crypto.createHash('sha1').update(path.resolve(repo).toLowerCase()).digest('hex').slice(0, 12);
  const file = path.join(dir, `brickyard-update-${id}.lock`);
  for (let i = 0; i < 2; i++) {
    try {
      fs.writeFileSync(file, String(process.pid), { flag: 'wx' });
      return () => fs.rmSync(file, { force: true });
    } catch {
      try {
        if (Date.now() - fs.statSync(file).mtimeMs < staleMs) return undefined;
        fs.rmSync(file, { force: true });
      } catch {
        /* gone meanwhile: try again */
      }
    }
  }
  return undefined;
}

/** Changed files that mean the running console has old code (its Python package or its page files). */
export function consoleCodeChanged(files: string[]): boolean {
  return files.some((f) => f.startsWith('src/brickyard/'));
}

/** The extension's dependency lists (vscode/package.json), to compare before and after a pull: a change means
 * `npm ci` before the build (a version bump alone does not). */
export function deps(repo: string): string {
  try {
    const p = JSON.parse(fs.readFileSync(path.join(repo, 'vscode', 'package.json'), 'utf-8'));
    const sorted = (o: any) => JSON.stringify(Object.entries(o ?? {}).sort());
    return sorted(p.dependencies) + sorted(p.devDependencies);
  } catch {
    return '';
  }
}

/** Is version `v` of the extension installed next to the running one (waiting for a reload)? */
export function installedBeside(extensionPath: string, id: string, v: string): boolean {
  return fs.existsSync(path.join(path.dirname(extensionPath), `${id}-${v}`));
}
