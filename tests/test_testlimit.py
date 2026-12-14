"""R15025: the merge train's per-test limit (brickyard.testlimit, loaded by mergequeue.run_tests). A test that
never returns is stopped after the limit and named, instead of the whole run hanging to its 7200 s cap with no
test name (R14903).

Run: python -m pytest tests/test_testlimit.py   (from the repo root)
"""
import functools
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'src'))

from brickyard.daemon import mergequeue  # noqa: E402

HANGS = '''import threading


def test_ok():
    pass


def test_hang():
    threading.Event().wait()        # never set: the test never returns


def test_after():
    pass
'''

SETUP_HANGS = '''import threading
import unittest


class Svc(unittest.TestCase):
    def setUp(self):
        threading.Event().wait()    # R14903: the hang was in a setUp

    def test_x(self):
        pass
'''


class TestLimit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name
        with open(os.path.join(self.dir, 'test_hangs.py'), 'w', encoding='utf-8') as fh:
            fh.write(HANGS)
        with open(os.path.join(self.dir, 'test_setup_hangs.py'), 'w', encoding='utf-8') as fh:
            fh.write(SETUP_HANGS)
        # the per-test limit is what is under test (2 s); the whole-run cap (600 s) only guards a broken plugin
        self.tests = functools.partial(mergequeue.run_tests, limit=2)
        # the train's hidden-window, below-normal-priority start makes the stopped process's exit take ~30-50 s more
        # on Windows (measured here); what is tested is the naming, so the run starts plainly
        p = mock.patch('brickyard.winproc.quiet_kw', lambda **k: {})
        p.start()
        self.addCleanup(p.stop)

    def info(self, *extra):
        return {'test': [sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', *extra]}

    def test_serial_run_names_the_hung_test(self):
        """Without xdist the process stops at the hung test: its name comes from the plugin's own line."""
        r = mergequeue.suite(self.info('test_hangs.py'), self.dir, self.tests, 600)
        self.assertFalse(r['ok'], r)
        self.assertEqual(r['failed_names'], ['test_hangs.py::test_hang'], r)
        self.assertIn('test_hangs.py::test_hang', r['output'])

    def test_setup_hang_is_named(self):
        r = mergequeue.suite(self.info('test_setup_hangs.py'), self.dir, self.tests, 600)
        self.assertEqual(r['failed_names'], ['test_setup_hangs.py::Svc::test_x'], r)

    @unittest.skipUnless(mergequeue.has_xdist(), 'pytest-xdist not installed')
    def test_xdist_run_ends_and_names_it(self):
        """R15510/R15470: under xdist the stopped worker ends the whole run (no replacement worker running on to the
        whole-run cap) and the summary names the test. Holds for the train and the precheck alike: both run
        through mergequeue.run_tests. One worker runs the file in order, so test_after would run only on a
        replacement worker: it must not run."""
        r = mergequeue.suite(self.info('-n', '1', 'test_hangs.py'), self.dir, self.tests, 600)
        self.assertFalse(r['ok'], r)
        self.assertEqual(r['failed_names'], ['test_hangs.py::test_hang'], r)
        self.assertEqual((r['tests'] or {}).get('passed'), 1, r)

    @unittest.skipUnless(mergequeue.has_xdist(), 'pytest-xdist not installed')
    def test_xdist_run_ends_at_the_stopped_worker_and_names_it(self):
        """R15486: under the train's own xdist mode (--dist loadgroup) the first stopped worker ends the whole run,
        named. Before, xdist put the dead worker's group, the hung test with it, back on another worker and a
        replacement, and the run hung again until the whole-run cap (here 600 s)."""
        r = mergequeue.suite(self.info('-n', '4', '--dist', 'loadgroup', 'test_hangs.py'), self.dir, self.tests, 600)
        self.assertFalse(r['ok'], r)
        self.assertNotIn('timed out', r['output'])
        self.assertEqual(r['failed_names'], ['test_hangs.py::test_hang'], r)

    def test_only_pytest_commands_get_the_plugin(self):
        self.assertEqual(mergequeue.with_limit(['tox'], self.dir), ['tox'])
        self.assertIn('brickyard.testlimit', mergequeue.with_limit([sys.executable, '-m', 'pytest'], self.dir))

    def test_a_checkout_without_the_plugin_runs_without_it(self):
        """A worktree whose own src/brickyard lacks testlimit.py (it shadows the installed brickyard) cannot load it."""
        os.makedirs(os.path.join(self.dir, 'src', 'brickyard'))
        cmd = [sys.executable, '-m', 'pytest']
        self.assertEqual(mergequeue.with_limit(cmd, self.dir), cmd)

    def test_limit_names(self):
        out = ('x\n[test limit] tests\\test_a.py::T::test_b ran over 600s (setup, call and teardown together)\r\n'
               '[test limit] tests/test_a.py::T::test_b ran over 600s\n')
        self.assertEqual(mergequeue.limit_names(out), ['tests/test_a.py::T::test_b'])


if __name__ == '__main__':
    unittest.main()
