// Settings under `brickyard.*` (0.5.0 on), with the name before that, `agentboard.*`, as a fallback
// (no vscode import; tested under node).

/** The part of vscode.WorkspaceConfiguration used here. */
export interface ConfigLike {
  get<T>(key: string, defaultValue?: T): T | undefined;
  inspect<T>(key: string): { globalValue?: T; workspaceValue?: T; workspaceFolderValue?: T } | undefined;
  update(key: string, value: unknown, target?: any): PromiseLike<void>;
}

export interface Settings {
  get<T>(key: string, defaultValue: T): T;
  update(key: string, value: unknown, target?: any): PromiseLike<void>;
}

function isSet(c: ConfigLike, key: string): boolean {
  const i = c.inspect(key);
  return !!i && [i.globalValue, i.workspaceValue, i.workspaceFolderValue].some((v) => v !== undefined);
}

/** `now.<key>`; when only the old name has a value the user set, that value. Writes go to the new name. */
export function withFallback(now: ConfigLike, old: ConfigLike): Settings {
  return {
    get<T>(key: string, defaultValue: T): T {
      if (!isSet(now, key) && isSet(old, key)) return old.get<T>(key) as T;
      return now.get<T>(key, defaultValue) as T;
    },
    update: (key, value, target) => now.update(key, value, target),
  };
}
