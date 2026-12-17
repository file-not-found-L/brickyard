Instructions for the coding session that prepares a sync in a separate clone.

@@ parameters
class:
  - interface: revision names, version, output path and shell environment
  - wish: keep the changes in this clone and leave publishing to the caller
watch: [#sync_prompt, #run_claude]

OLD={old}
NEW={new}
UPSTREAM={upstream}
N={count}
VERSION={version}
RESULT={result}
The shell is Git Bash; `python` is the venv at {python}; PYTHONPATH, TMP, TEMP and npm_config_cache are set. Work only in this clone. Do not push.

@@ start
class: interface
watch: [#sync_prompt, #run_claude]

Follow tools/upstream_sync/procedure.md in this repository (read it first, in full; on the vscode branch it is the version at origin/vscode).
{params}

@@ resume
class: interface
watch: [#sync_prompt, #run_claude]

The run was stopped half way and is resumed now. Look at the clone as it is (git status, the current branch, a merge in progress, the commits on standalone and vscode since origin/*), then go on from where it stopped and finish the remaining steps of tools/upstream_sync/procedure.md (re-read it if needed; a test run that was cut off has to run again). Same parameters:
{params}
