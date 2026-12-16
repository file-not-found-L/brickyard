The words the pre-receive hook of gitserve.py refuses a member's push with. How this file is written: prompttext.py.
`$ref` is the shell variable of the hook: the ref the member pushed. Any other `$`, quote or backtick is plain text.

@@ hook.not-held
class: interface
watch: [#HOOK, #hooks_dir, #held_refs]

brickyard: you may push only refs/heads/ab/<id> of a card your runner holds now, not $ref

@@ hook.delete
class: interface
watch: [#HOOK, #hooks_dir]

brickyard: deleting $ref is not allowed
