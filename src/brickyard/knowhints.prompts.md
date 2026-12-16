The words knowhints.py gives an instance. How this file is written: prompttext.py.

@@ near.some
class:
  - habit: merge into one when it is on the same point: rewrite it with Edit, keep one entry per anchor
  - interface: the rest
watch: [#nearest_text, #nearest]

Closest existing entries (merge into one when it is on the same point: rewrite it with Edit, keep one entry per anchor):

@@ near.none
class: interface
watch: [#nearest_text, #nearest]

No existing entry is close: a new entry is the choice, if any.

@@ near.choose
class: interface
watch: [#nearest_text]

Choose one: merge into an entry above / add a new entry / no entry (`"knowledge": "none"`).
