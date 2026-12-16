The words userprefs.py gives an instance. How this file is written: prompttext.py.

@@ ask.scope
class: wish
watch: [#ASK_TEXT, #ask_user_text]

it changes the goal or scope

@@ ask.permissions
class: wish
watch: [#ASK_TEXT, #ask_user_text]

widens permissions or touches hooks / home config

@@ ask.irreversible
class: wish
watch: [#ASK_TEXT, #ask_user_text]

is irreversible (deleting data or history, publishing, sending)

@@ ask.money
class: wish
watch: [#ASK_TEXT, #ask_user_text]

spends money

@@ ask.nothing
class: wish
watch: [#ask_user_text]

nothing: decide everything yourself and write the reason

@@ language.item
class: wish
watch: [#language_text]

write results and questions in the item's language (a Chinese item gets a Chinese answer, even when the material is English)

@@ language.fixed
class: wish
watch: [#language_text]

write results and questions in {language}, whatever the language of the material

@@ explain.file
class: wish
watch: [#explain_text]

longer explanations and summaries may go in a file; name it in explain

@@ explain.result
class: wish
watch: [#explain_text]

explanations and summaries go in explain, not in a new .md file, unless a file is asked for
