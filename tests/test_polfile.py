"""R15962: the test helper that writes a family's policy never writes the user's real ~/.config/brickyard/policy.json,
also when the tests run without conftest (`python -m unittest ...`), where AB_GLOBAL_POLICY is unset."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), 'src')
sys.path.insert(0, HERE)
sys.path.insert(0, SRC)

import polfile  # noqa: E402
from brickyard import confdir  # noqa: E402

WRITE = ('import sys; sys.path[:0] = [{here!r}, {src!r}]; import polfile; '
         "print(polfile.write_policy({fam!r}, {{'max_total': 3}}))")


class PolfileTest(unittest.TestCase):
    def test_unset_variable_does_not_reach_the_real_file(self):
        """A process without AB_GLOBAL_POLICY (no conftest) and a fake home: the helper writes elsewhere."""
        with tempfile.TemporaryDirectory() as home:
            env = {k: v for k, v in os.environ.items() if k != 'AB_GLOBAL_POLICY'}
            env.update(HOME=home, USERPROFILE=home)
            fam = os.path.join(home, 'proj', '.planning', 'fam')
            code = WRITE.format(here=HERE, src=SRC, fam=fam)
            out = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True,
                                 stdin=subprocess.DEVNULL)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertFalse(os.path.exists(confdir.config_path('policy.json', home=home)), out.stdout)

    def test_refuses_the_real_file_when_named(self):
        with tempfile.TemporaryDirectory() as home:
            real = confdir.config_path('policy.json', home=home)
            with mock.patch.dict(os.environ, {'HOME': home, 'USERPROFILE': home, 'AB_GLOBAL_POLICY': real}):
                with self.assertRaises(AssertionError):
                    polfile.write_policy(os.path.join(home, 'fam'), {'max_total': 3})
            self.assertFalse(os.path.exists(real))


if __name__ == '__main__':
    unittest.main()
