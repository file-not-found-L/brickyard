"""The ⚙ drawer's My devices section (R16743): what it says for each answer of GET /api/own_devices. Renders the real
app.js devicesHtml under node (skipped without node)."""
import json
import shutil
import subprocess
import unittest

from test_inst_block_render import APP, RUNNER, text

RUN = RUNNER.replace('instBlock(inp.i, {})', 'devicesHtml(inp.i)')


def render(**kw):
    d = dict({'enabled': False, 'pending': False, 'state': 'off', 'address': 'https://h.ts.net', 'missing': None,
              'url': None, 'last': None}, **kw)
    r = subprocess.run(['node', '-e', RUN, APP], input=json.dumps({'i': d, 'now': 2000.0}), stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, text=True, encoding='utf-8')
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)['html']


@unittest.skipUnless(shutil.which('node'), 'node not installed')
class DevicesRenderTest(unittest.TestCase):
    def test_address_only_when_on_and_reachable(self):
        self.assertNotIn('https://h.ts.net', render())
        self.assertNotIn('checked', render())
        for state in ('lan', 'public'):
            self.assertIn('https://h.ts.net', render(enabled=True, state=state))
        h = render(enabled=True, state='off')
        self.assertNotIn('https://h.ts.net', h)
        self.assertIn('dev-retry', h)
        self.assertIn('is public now', text(render(enabled=True, state='public')))

    def test_pending_missing_and_failures(self):
        self.assertIn('Turning on', text(render(enabled=True, pending=True)))
        h = render(missing='没开 HTTPS', url='https://login.tailscale.com/admin/dns')
        self.assertIn('没开 HTTPS', h)
        self.assertIn('href="https://login.tailscale.com/admin/dns"', h)
        last = {'want': 'lan', 'was': 'public', 'ok': False, 'message': '公网入口没关掉', 't': 1990.0}
        self.assertIn('公网入口没关掉', render(enabled=True, state='public', last=last))


if __name__ == '__main__':
    unittest.main()
