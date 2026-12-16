"""R16901 (R16888-7; the user's R13323, authorized in R16896): what a card with `modify: prompts` may change.

A review (control/knowstale.py, control/memreview.py) that finds a prompt wrong has it corrected or deleted by an
instance, with no tick of the user's. So reconcile posts the review with `modify` = PROMPTS, between False and True,
and the cards it posts inherit it (board_base._inherit_modify). It opens the prompts' text, their triggers (in the
same file's front matter) and the tests, nothing else: other code, the goal, the preferences and the two configs
stay the user's (R16888-4). Anything more is asked for, and an answer with Allow changes makes it True (Board.grant).

Two places hold a card to it: the file-write hook (modifyguard.prompt_refusal) and, for what a shell command wrote,
`ab done` / `ab wait` (outside, over the files of the card's commits).

PROMPT_FILES are the files that hold nothing but prompts. R16904: the prompts among the program's code
(promptscan.py) are open too, by their words: `change` (a file's text before and after) tells whether only those change."""
import fnmatch
import os

from . import promptscan, prompttext

PROMPTS = 'prompts'                              # the card's `modify` value
RULES_DIR = 'src/brickyard/actionrules'          # the rules every family shares
PROMPT_FILES = (RULES_DIR + '/*/*/RULE.md',      # text and trigger are one file
                '*' + prompttext.EXT,            # R17242: the program's words (prompttext.py)
                promptscan.INDEX)                # which texts of the program are prompts, the code each depends on
PROGRAM = 'the words of the prompts in the program\'s code (`ab plan prompts <plan>` lists them)'
TEST_FILES = ('tests/*',)


def is_engine(root):
    """Is `root` a checkout of the repository that holds the shared rules?"""
    return bool(root) and os.path.isdir(os.path.join(root, *RULES_DIR.split('/')))


def in_scope(rel):
    """May a `modify: prompts` card change `rel` (a path in the engine's repository)? Case does not count: the
    guard's paths are case-folded on Windows."""
    rel = rel.replace('\\', '/').lower()
    return any(fnmatch.fnmatchcase(rel, p.lower()) for p in PROMPT_FILES + TEST_FILES)


def outside(root, files, change=None):
    """-> those of `files` (paths in the checkout `root`) such a card may not change. change(file) -> (its text
    before, after), None for a side it does not exist on: then a program file passes when only its prompts' words do."""
    if not is_engine(root):
        return list(files)
    return [f for f in files if not in_scope(f) and not (change and promptscan.prompt_edit(root, f, *change(f)))]
