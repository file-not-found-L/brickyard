// Merge the board hooks and environment into a Claude Code settings file (no vscode import; tested under
// node). Only adds what is missing; existing hooks, keys and env values stay as they are.
import { HookEntry, hookEntry, posix } from './env';

export interface HookSpec {
  event: 'UserPromptSubmit' | 'PostToolUse';
  matcher?: string;
  hook: HookEntry;
  /** a hook whose command or args contain this is already ours */
  marker: string;
  /** the command line 0.3.0 wrote for this hook; an entry that is exactly that is replaced, since it broke in
   * Bash or PowerShell for a python path with backslashes or spaces */
  old?: string;
  /** the script of the 0.3.x hook this one took over (`handoff_hook.py --hook`, which upstream turned into the
   * daemon's `--checkpoint`: it now prints nothing). That entry gets the new script's name in place (same folder);
   * in another settings file it is only reported, since this writes one file. */
  replaces?: string;
}

/** A hook of ours that an older version wrote for `spec.replaces`: the script with `--hook`. */
function isReplaced(h: any, spec: HookSpec): boolean {
  if (!spec.replaces) return false;
  const parts = [h?.command, ...(Array.isArray(h?.args) ? h.args : [])].filter((s) => typeof s === 'string');
  return parts.some((s) => s.includes(spec.replaces!)) && parts.some((s) => /(^|\s|")--hook(\s|"|$)/.test(s));
}

/** What 0.3.0 wrote: the python path as given, quoted only when it had spaces. */
function oldCommand(python: string, script: string, ...args: string[]): string {
  const q = (s: string) => (/\s/.test(s) && !/^".*"$/.test(s) ? `"${s}"` : s);
  return [q(python), `"${posix(script)}"`, ...args].join(' ');
}

export function brickyardHooks(python: string, adapterDir: string): HookSpec[] {
  const spec = (event: HookSpec['event'], matcher: string | undefined, file: string, ...args: string[]): HookSpec => {
    const script = `${adapterDir}/${file}`;
    const s: HookSpec = { event, hook: hookEntry(python, script, ...args), marker: file, old: oldCommand(python, script, ...args) };
    if (matcher) s.matcher = matcher;
    return s;
  };
  return [
    spec('UserPromptSubmit', undefined, 'ab_inbox.py', '--hook', 'prompt'),
    { ...spec('UserPromptSubmit', undefined, 'rotation_hook.py', '--hook'), replaces: 'handoff_hook.py' },
    spec('PostToolUse', 'Write|Edit', 'ab_inbox.py', '--hook', 'posttool'),
  ];
}

function isObject(v: unknown): v is Record<string, any> {
  return !!v && typeof v === 'object' && !Array.isArray(v);
}

function sameGroup(g: unknown, spec: HookSpec): g is Record<string, any> {
  return isObject(g) && (spec.matcher ? g.matcher === spec.matcher : !g.matcher);
}

function isOurs(h: any, spec: HookSpec): boolean {
  return [h?.command, ...(Array.isArray(h?.args) ? h.args : [])]
    .some((s) => typeof s === 'string' && s.includes(spec.marker));
}

/** Our hook for `spec` in one event's groups (`old`: the 0.3.x hook it replaces): [group, index] or undefined. */
function findHook(groups: unknown, spec: HookSpec, old = false): [Record<string, any>, number] | undefined {
  if (!Array.isArray(groups)) return undefined;
  for (const g of groups) {
    if (!sameGroup(g, spec) || !Array.isArray(g.hooks)) continue;
    const i = g.hooks.findIndex((h: any) => (old ? isReplaced(h, spec) : isOurs(h, spec)));
    if (i >= 0) return [g, i];
  }
  return undefined;
}

export interface OtherSettings {
  /** shown in the result, e.g. '.claude/settings.json' */
  name: string;
  settings: any;
}

/** -> the merged settings object, what was added, the hooks left out because one of `others` (settings
 * files Claude Code also reads, e.g. .claude/settings.json) has them already: it would run them twice, and the
 * 0.3.x hooks left in `others` that do nothing now (`stale`, for the user to remove). Throws when the file or its
 * hooks / env have a shape this cannot add to without replacing something. */
export function mergeSettings(current: any, hooks: HookSpec[], env: Record<string, string>, others: OtherSettings[] = []):
    { settings: any; added: string[]; elsewhere: string[]; stale: string[] } {
  if (current !== undefined && !isObject(current)) throw new Error('the file is not a JSON object');
  const s = JSON.parse(JSON.stringify(current ?? {}));
  if (s.hooks !== undefined && !isObject(s.hooks)) throw new Error('"hooks" is not an object');
  if (s.env !== undefined && !isObject(s.env)) throw new Error('"env" is not an object');
  const added: string[] = [];
  const elsewhere: string[] = [];
  const stale: string[] = [];
  s.hooks = s.hooks ?? {};
  for (const spec of hooks) {
    const label = `hooks.${spec.event}${spec.matcher ? ` (${spec.matcher})` : ''}: ${spec.marker}`;
    const groups = s.hooks[spec.event];
    if (groups !== undefined && !Array.isArray(groups)) throw new Error(`"hooks.${spec.event}" is not a list`);
    for (const o of others) {
      if (isObject(o.settings) && isObject(o.settings.hooks) && findHook(o.settings.hooks[spec.event], spec, true)) {
        stale.push(`${spec.replaces} --hook (in ${o.name})`);
      }
    }
    const old = findHook(groups, spec, true);
    let replaced = false;
    if (old && findHook(groups, spec)) stale.push(`${spec.replaces} --hook (in this file)`);
    else if (old) {
      // the 0.3.x hook this one took over: the new script sits in the same folder, so only its name changes and
      // the entry keeps its python, quoting and other keys
      const [g, i] = old;
      const swap = (v: unknown) => (typeof v === 'string' ? v.split(spec.replaces!).join(spec.marker) : v);
      const h = { ...g.hooks[i], command: swap(g.hooks[i].command) };
      if (Array.isArray(h.args)) h.args = h.args.map(swap);
      g.hooks[i] = h;
      added.push(`${label} (replaces ${spec.replaces})`);
      replaced = true;
    }
    const mine = findHook(groups, spec);
    if (mine) {
      const [g, i] = mine;
      const h = g.hooks[i];
      const isNew = spec.hook.command === h.command && JSON.stringify(spec.hook.args) === JSON.stringify(h.args);
      if (spec.old && h.command === spec.old && h.args === undefined && !isNew) {
        const { command: _c, args: _a, ...rest } = h;
        g.hooks[i] = { ...rest, ...spec.hook };
        if (!replaced) added.push(`${label} (fixed)`);
      }
      continue;
    }
    const other = others.find((o) => isObject(o.settings) && isObject(o.settings.hooks)
      && findHook(o.settings.hooks[spec.event], spec));
    if (other) {
      elsewhere.push(`${label} (in ${other.name})`);
      continue;
    }
    const list: any[] = groups ?? (s.hooks[spec.event] = []);
    let g = list.find((x) => sameGroup(x, spec));
    if (!g) {
      g = spec.matcher ? { matcher: spec.matcher, hooks: [] } : { hooks: [] };
      list.push(g);
    }
    if (g.hooks !== undefined && !Array.isArray(g.hooks)) {
      throw new Error(`an entry of "hooks.${spec.event}" has "hooks" that is not a list`);
    }
    g.hooks = g.hooks ?? [];
    g.hooks.push({ ...spec.hook });
    added.push(label);
  }
  s.env = s.env ?? {};
  for (const [k, v] of Object.entries(env)) {
    if (s.env[k] === undefined) {   // a value the user set stays
      s.env[k] = v;
      added.push(`env.${k}`);
    }
  }
  return { settings: s, added, elsewhere, stale };
}
