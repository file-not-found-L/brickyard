The words modifyguard.py refuses a file write with. How this file is written: prompttext.py.

@@ reference
class:
  - wish: a Reference repo stays whole as upstream has it, nobody writes into it
  - habit: Do not get around it with a shell command or a script
  - interface: the rest
watch: [#reference_refusal, #reference_repos]

[brickyard modify guard] this write to {path} is refused: it is inside the Reference repo {ref}, which is kept whole as upstream has it, read-only for every instance (authorized or not). Do not get around it with a shell command or a script. Put the change in your own code outside it; to change the Reference itself the user must register it as Code first.

@@ prompts.users-own
class:
  - wish: only the user decides on these files
  - interface: the rest
watch: [#prompt_refusal]

it is a config or the preferences only the user decides on (propose the change in a question card)

@@ prompts.kept
class: interface
watch: [#prompt_refusal, #maintained_paths]

it is {kept}: another family's skills, or the policy file

@@ prompts.other-code
class: interface
watch: [#prompt_refusal, "brickyard:src/brickyard/promptscope.py"]

it changes other code in {root}

@@ refusal.prompts
class:
  - wish: what goes beyond the prompts needs the user's Allow changes
  - habit: Do not get around it with a shell command or a script
  - interface: the rest
watch: [#refusal, "brickyard:src/brickyard/promptscope.py", "brickyard:src/brickyard/board.py#Board.grant"]

[brickyard modify guard] {ids} may change only prompts (`modify: prompts`: this plan's skills/; in the brickyard code {files} and {program}), so this write to {path} is refused: {where}. Do not get around it with a shell command or a script. If the prompt cannot be right without it, ask the user (`ab post --to user --kind request --needs-changes …`: the file, what, why); an answer with Allow changes lifts this limit.

@@ refusal.where-kept
class: interface
watch: [#refusal, #maintained_paths]

it is {kept}, which a family maintains (skills, policy)

@@ refusal.where-code
class: interface
watch: [#refusal, #all_code_repos, #worktree_checkout]

it is inside the code repo {repo}

@@ refusal
class:
  - wish: what a family maintains changes only with the user's authorization
  - habit: Do not get around it with a shell command or a script
  - interface: the rest
watch: [#refusal, "brickyard:src/brickyard/promptscope.py", "brickyard:src/brickyard/board.py#Board.grant"]

[brickyard modify guard] {ids} is not authorized to modify what this family maintains (its code, runbooks, skills, policy), so this write to {path} is refused: {where}. Outside the families' code repos, skills and policy files you may write. Do not get around it with a shell command or a script. Put the change you would make (file, what, why) in your explain or in a question to the user; the user authorizes it by ticking Allow changes with the answer (or on a Quote), and an authorized worker then makes it.
