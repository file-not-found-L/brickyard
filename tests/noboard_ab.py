"""R14784: `ab` with its board folder unreadable: `python tests/noboard_ab.py <board dir> <ab argv...>`.

An audit hook (sys.addaudithook) refuses every open, listdir and scandir under <board dir> with PermissionError,
in any OS (a folder's read bit cannot be taken away on Windows), then runs brickyard.cli.main. Each refused attempt is
written to stderr as `NOBOARD <event> <path>`, so a test sees what tried even where the caller swallowed the error.
"""
import os
import sys

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src')
BOARD = ''           # set in __main__ (the module is also imported when pytest is handed this file)
EVENTS = ('open', 'os.listdir', 'os.scandir')


def _under(p):
    if not BOARD or isinstance(p, int) or p is None:
        return False
    try:
        p = os.path.normcase(os.path.abspath(os.fsdecode(p)))
    except (TypeError, ValueError):
        return False
    return p == BOARD or p.startswith(BOARD.rstrip('\\/') + os.sep)


def _hook(event, args):
    if event in EVENTS and args and _under(args[0]):
        sys.stderr.write(f'NOBOARD {event} {args[0]}\n')
        raise PermissionError(13, 'board folder unreadable (tests/noboard_ab.py)', str(args[0]))


if __name__ == '__main__':
    BOARD = os.path.normcase(os.path.abspath(sys.argv[1]))
    sys.path.insert(0, SRC)
    from brickyard import cli
    sys.addaudithook(_hook)
    sys.exit(cli.main(sys.argv[2:]))
