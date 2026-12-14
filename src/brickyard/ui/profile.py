"""`python -m brickyard.ui.profile --family-dir <dir>`: where a /api/state build spends its time (R15792).

Builds, in this process and read-only, the two legs /api/state runs side by side, `--runs` times each under cProfile:
  local   the console's own part (ui/server.App.state without the board fetch): snapshot from the board service's
          mirror, sessions (process table, runtime.alive), overview, attach, ...; asks the running board service
  board   the board service's state view (boardview.FamilyViews.build_state): the cards folded from the board files
Prints each run's parts (the Server-Timing names) and the top functions by cumulative time of the last run. The
runtime adapter is loaded as the console loads it (policy.json), so runtime.alive costs what it costs live."""
import argparse
import cProfile
import io
import os
import pstats
import sys
import time


def _parts(took):
    return ', '.join(f'{k}={v * 1000:.0f}ms' for k, v in took.items())


def local_leg(app, took):
    """App.state's local part, timed as App.state times it (boardview.Laps), without the board fetch."""
    from .. import boardview, members
    from . import views
    lap = boardview.Laps(took)
    snap = lap('snap', app.snap)
    lap('sessions', views.sessions, snap, app.runtime)
    lap('overview', views.overview, snap, app.runtime)
    lap('attach', views.attachable, snap, app.runtime)
    lap('reflect', views.reflect, snap)
    lap('manual', views.manual, snap)
    lap('cooperate', members.cooperate_brief, app.fdir)


def _repeat(fn, runs, out, name):
    prof = None
    for i in range(runs):
        prof = cProfile.Profile()
        took = {}
        t0 = time.perf_counter()
        prof.enable()
        try:
            fn(took)
        finally:
            prof.disable()
        print(f'{name} run {i + 1}: {(time.perf_counter() - t0) * 1000:.0f}ms (profiled)  {_parts(took)}', file=out)
    return prof


def run(fdir, legs, runs, top, out=None):
    out = out or sys.stdout
    from .__main__ import load_runtime_for
    rt, why = load_runtime_for(fdir)
    print(f'runtime: {getattr(rt, "name", None) or (type(rt).__name__ if rt else None)} {why or ""}', file=out)
    stats = {}
    if 'local' in legs:
        from .server import App
        app = App(fdir, rt, why)
        app.conn().mirror().load()   # the first load fetches every card; the console's warm state is what counts
        stats['local'] = _repeat(lambda took: local_leg(app, took), runs, out, 'local')
    if 'board' in legs:
        from ..boardview import FamilyViews
        fam = FamilyViews(fdir, runtime=rt)
        stats['board'] = _repeat(lambda took: fam.build_state(None, took), runs, out, 'board')
    for name, prof in stats.items():
        buf = io.StringIO()
        pstats.Stats(prof, stream=buf).sort_stats('cumulative').print_stats(top)
        print(f'\n===== {name}: last run, top {top} by cumulative time =====', file=out)
        print(buf.getvalue(), file=out)


def main(argv=None):
    p = argparse.ArgumentParser(prog='python -m brickyard.ui.profile',
                                description='Profile the two legs of a /api/state build (R15792).')
    p.add_argument('--family-dir', required=True)
    p.add_argument('--leg', choices=('local', 'board', 'both'), default='both')
    p.add_argument('--runs', type=int, default=3)
    p.add_argument('--top', type=int, default=40)
    a = p.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    legs = ('local', 'board') if a.leg == 'both' else (a.leg,)
    run(os.path.abspath(a.family_dir), legs, a.runs, a.top)
    return 0


if __name__ == '__main__':
    sys.exit(main())
