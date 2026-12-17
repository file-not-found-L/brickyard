// Running CLIs (Codex, git) for a command. No vscode import (tested under node).
import { execFile } from 'child_process';
import * as fs from 'fs';
import * as path from 'path';

/** execFile arguments for `exe args`. Node refuses to spawn a Windows .cmd / .bat (npm's codex.cmd shim)
 * without a shell, so such a file runs through cmd.exe, the line quoted the way Node's own shell option does. */
export function spawnArgs(exe: string, args: string[], win = process.platform === 'win32',
                          comspec = process.env.ComSpec || 'cmd.exe'): { file: string; args: string[]; verbatim: boolean } {
  if (!win || !/\.(cmd|bat)$/i.test(exe)) return { file: exe, args, verbatim: false };
  const q = (s: string) => (/[\s"&|<>^()%!,;=]/.test(s) || !s ? `"${s.replace(/"/g, '""')}"` : s);
  return { file: comspec, args: ['/d', '/s', '/c', `"${[`"${exe}"`, ...args.map(q)].join(' ')}"`], verbatim: true };
}

export interface RunResult {
  /** exit code; null when it was killed (timeout) */
  code: number | null;
  stdout: string;
  stderr: string;
  /** set when the program could not be started at all */
  error?: string;
}

export function run(exe: string, args: string[],
                    opts: { cwd?: string; timeoutMs?: number; env?: NodeJS.ProcessEnv } = {}): Promise<RunResult> {
  return new Promise((resolve) => {
    const s = spawnArgs(exe, args);
    try {
      execFile(s.file, s.args, { cwd: opts.cwd, env: opts.env, windowsHide: true, timeout: opts.timeoutMs ?? 30000,
                                 windowsVerbatimArguments: s.verbatim, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024 },
        (err, stdout, stderr) => {
          const code = (err as any)?.code;
          if (err && typeof code === 'string') {
            resolve({ code: null, stdout: stdout ?? '', stderr: stderr ?? '', error: err.message });
          } else {
            resolve({ code: err ? (typeof code === 'number' ? code : null) : 0, stdout: stdout ?? '', stderr: stderr ?? '' });
          }
        });
    } catch (e: any) {   // spawn can throw at once (EINVAL, a bad path)
      resolve({ code: null, stdout: '', stderr: '', error: String(e?.message ?? e) });
    }
  });
}

/** Where to add `rel` (a path under the work tree folder `root`) so git ignores it: the repository's
 * info/exclude (no tracked change; `git rev-parse --git-path` finds it for linked worktrees too) and the
 * pattern. undefined when `root` is not in a git work tree, git is missing, or git ignores it already. */
export async function gitExcludeTarget(root: string, rel: string, git = 'git'):
    Promise<{ exclude: string; pattern: string } | undefined> {
  const r = await run(git, ['check-ignore', '-q', '--', rel], { cwd: root });
  if (r.code !== 1) return undefined;   // 0 ignored, 128 no repository, null no git
  const [gp, prefix] = await Promise.all([
    run(git, ['rev-parse', '--git-path', 'info/exclude'], { cwd: root }),
    run(git, ['rev-parse', '--show-prefix'], { cwd: root }),
  ]);
  if (gp.code !== 0 || prefix.code !== 0 || !gp.stdout.trim()) return undefined;
  return { exclude: path.resolve(root, gp.stdout.trim()), pattern: '/' + prefix.stdout.trim() + rel.replace(/\\/g, '/') };
}

/** Append one pattern line to an exclude file (creating it and its folder). */
export function appendExclude(exclude: string, pattern: string): void {
  fs.mkdirSync(path.dirname(exclude), { recursive: true });
  let text = '';
  try {
    text = fs.readFileSync(exclude, 'utf-8');
  } catch {
    /* new file */
  }
  fs.appendFileSync(exclude, (text && !text.endsWith('\n') ? '\n' : '') + pattern + '\n', 'utf-8');
}
