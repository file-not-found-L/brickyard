The words result_schema.py gives an instance. How this file is written: prompttext.py.

@@ check.the-file
class: interface
watch: [#_check]

(the file)

@@ check.type
class: interface
watch: [#_check]

must be a JSON {type}, not {given}

@@ check.missing
class: interface
watch: [#_check, #validate]

is missing

@@ check.no-field
class: interface
watch: [#_check]

is no field of the result (fields: {fields})

@@ check.too-few
class: interface
watch: [#_check]

has {n} item(s), at least {least}

@@ check.too-many
class: interface
watch: [#_check]

has {n} items, at most {most}

@@ check.empty
class: interface
watch: [#_check]

is empty

@@ check.too-long
class: interface
watch: [#_check]

is {n} characters long, at most {most}

@@ check.pattern
class: interface
watch: [#_check]

"{given}" does not match {pattern}

@@ checklist.twice
class: interface
watch: [#validate]

{i} is listed twice

@@ checklist.after-no-todo
class: interface
watch: [#validate]

{i} is not a to-do of this checklist

@@ tree.only-todo
class: interface
watch: [#_tree]

goes only on a to-do; {i} is of kind {kind}

@@ tree.no-words
class:
  - wish: the frame holds what the user said or is asked
  - interface: the rest
watch: [#_tree]

{i} has neither `decided` (the user's own words, with their card) nor `open` (the question to the user): the frame holds what the user said or is asked

@@ tree.no-card
class: interface
watch: [#_tree]

names no card where the user said it, e.g. `(R413)`

@@ tree.not-on-todo
class:
  - wish: what the user settled or is asked is part of the frame
  - interface: the rest
watch: [#_tree]

goes on an acceptance or a limit, not on a to-do: what the user settled or is asked is part of the frame

@@ tree.no-under
class: interface
watch: [#_tree]

is missing: the acceptance this to-do serves, or "shared"

@@ tree.shared-for-none
class: interface
watch: [#_tree]

is "shared", but the list has no acceptance it prepares

@@ tree.under-unknown
class: interface
watch: [#_tree]

{under} is not an acceptance of this checklist

@@ tree.also-unknown
class: interface
watch: [#_tree]

{i} is not another acceptance of this checklist

@@ tree.also-on-shared
class: interface
watch: [#_tree]

a shared to-do serves every acceptance already

@@ files.same
class:
  - wish: make them one to-do
  - interface: the rest
watch: [#_one_todo_per_file, brickyard:src/brickyard/board_overlap.py#same_file]

{i} changes the same file as {other} ({paths}): make them one to-do

@@ read.cannot
class: interface
watch: [#read]

cannot read {path}: {why}

@@ read.not-json
class: interface
watch: [#read]

{path} is not JSON: {why} at line {line} column {column}
