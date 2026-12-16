"""R17510: which git calls a shell command line makes, so that the modify guard can judge them by the folder they
act on (modifyguard.git_refusal) instead of one permission rule per repo, verb and shell.

`git_writes(command, powershell)` -> [(verb, dirs)]: each call whose verb is one of GIT_WRITE. Read as a permission
rule `git <verb>*` reads it: every command of a compound line on its own, the verb by its beginning (`merge*` is also
`merge-base`). Also seen, which a rule is not: quoted paths, options before the verb, `git.exe`, a command
substitution. Not seen: what a script, `bash -c "..."` or a variable holds.

Why not shlex: it knows no heredoc, here-string or PowerShell escape, and raises on the first lone apostrophe
(a commit message in a heredoc is the usual way to commit); bashlex does no PowerShell and is one more dependency.
The scanner never raises: an unclosed quote or bracket runs to the end of the line it is given.
"""
import re

GIT_WRITE = ('add', 'commit', 'checkout', 'restore', 'apply', 'stash', 'reset', 'switch', 'merge', 'rebase',
             'cherry-pick', 'revert', 'am', 'rm', 'mv')   # R3994: the verbs that change files, branch or history
# words that may stand before the program of a command
_LEAD = {'!', '{', 'then', 'do', 'else', 'elif', 'if', 'while', 'until', 'time', 'timeout', 'nice', 'nohup', 'env',
         'command', 'exec', 'stdbuf', 'xargs', 'sudo'}
_LEAD_RE = re.compile(r'-.*|\d+(\.\d+)?[smhd]?|[A-Za-z_]\w*\+?=.*', re.S)
_WITH_VALUE = {'-c', '--namespace', '--exec-path', '--config-env', '--super-prefix', '--attr-source'}
_DIR_OPTIONS = ('--git-dir', '--work-tree')


def commands(s, powershell=False):
    """-> the commands of a Bash (or PowerShell) command line, each a list of its words without their quotes."""
    out = []
    n = len(s)
    esc = '`' if powershell else '\\'

    def run(i, close):
        """Read commands from s[i] to the unquoted `close` (None: to the end) -> the index after it."""
        words, cur, heredocs = [], None, []

        def flush():
            nonlocal words, cur
            if cur is not None:
                words.append(cur)
            if words:
                out.append(words)
            words, cur = [], None

        while i < n:
            c = s[i]
            if c == close:
                flush()
                return i + 1
            if c == esc and i + 1 < n:
                if s[i + 1] == '\r' and s[i + 2:i + 3] == '\n':
                    i += 1
                elif s[i + 1] != '\n':          # an escaped line break joins the lines
                    cur = (cur or '') + s[i + 1]
                i += 2
            elif powershell and c == '@' and re.match(r'@[\'"]\r?\n', s[i:i + 4]):      # a here-string
                end = s.find('\n' + s[i + 1] + '@', i)
                cur = (cur or '') + '@'
                i = n if end < 0 else end + 3
            elif c == "'":
                end = s.find("'", i + 1)
                end = n if end < 0 else end
                cur = (cur or '') + s[i + 1:end]
                i = end + 1
            elif c == '"':
                cur = cur or ''
                i += 1
                while i < n and s[i] != '"':
                    if s[i] == esc and i + 1 < n and (powershell or s[i + 1] in '"\\$`\n'):
                        cur += s[i + 1]
                        i += 2
                    elif s.startswith('$(', i):
                        cur += '$()'
                        i = run(i + 2, ')')
                    elif s[i] == '`' and not powershell:
                        cur += '$()'
                        i = run(i + 1, '`')
                    else:
                        cur += s[i]
                        i += 1
                i += 1
            elif s.startswith('$(', i):
                cur = (cur or '') + '$()'
                i = run(i + 2, ')')
            elif c == '`':                      # Bash only: PowerShell's escape is taken above
                cur = (cur or '') + '$()'
                i = run(i + 1, '`')
            elif c == '#' and cur is None:
                end = s.find('\n', i)
                i = n if end < 0 else end
            elif not powershell and s.startswith('<<<', i):
                i += 3
            elif not powershell and s.startswith('<<', i):
                m = re.compile(r'<<-?[ \t]*(?:\'([^\'\n]*)\'|"([^"\n]*)"|\\?([^\s;&|<>()]+))').match(s, i)
                if m:
                    heredocs.append(next(g for g in m.groups() if g is not None))
                i = m.end() if m else i + 2
            elif c == '\n':
                flush()
                i += 1
                for word in heredocs:           # their bodies are text, not commands
                    m = re.compile(r'^[ \t]*' + re.escape(word) + r'[ \t]*\r?$', re.M).search(s, i)
                    i = m.end() if m else n
                heredocs = []
            elif c == '(':
                flush()
                i = run(i + 1, ')')
            elif c in ';&|)' or (powershell and c in '{}'):
                flush()
                i += 1
            elif c in ' \t\r':
                if cur is not None:
                    words.append(cur)
                    cur = None
                i += 1
            else:
                cur = (cur or '') + c
                i += 1
        flush()
        return i

    run(0, None)
    return out


def git_call(words):
    """-> (verb, dirs) of a command that runs git, else None. `dirs`: the folders its options name: the -C ones joined
    in order (one entry), --git-dir and --work-tree; [] = it acts on the current folder."""
    i = 0
    while i < len(words) and (words[i] in _LEAD or _LEAD_RE.fullmatch(words[i])):
        i += 1
    if i == len(words) or re.split(r'[\\/]', words[i])[-1].lower() not in ('git', 'git.exe'):
        return None
    cs, others = [], []
    i += 1
    while i < len(words) and words[i].startswith('-'):
        w = words[i]
        name, eq, value = w.partition('=')
        if w == '-C' or w in _DIR_OPTIONS:
            (cs if w == '-C' else others).extend(words[i + 1:i + 2])
            i += 1
        elif eq and name in _DIR_OPTIONS:
            others.append(value)
        elif w in _WITH_VALUE:
            i += 1
        i += 1
    if i >= len(words):
        return None
    return words[i], ([cs] if cs else []) + [[o] for o in others]


def git_writes(command, powershell=False):
    """-> [(verb, dirs)] of the git calls in `command` that change a repo; `dirs`: see git_call, each a list of path
    parts to join onto the current folder."""
    calls = [git_call(w) for w in commands(command or '', powershell)]
    return [c for c in calls if c and c[0].startswith(GIT_WRITE)]
