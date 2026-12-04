"""Bundle updates must not replace a newer installed Luna or its runtime."""
import json
import unittest

import test_luna


class BundleVersionFloorTestCase(unittest.TestCase):
    def setUp(self):
        self.fixture = test_luna.LunaTestCase()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        result = self.fixture.luna('install')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.bundle, self.env = self.fixture.bundle_and_env()
        self.plugin = self.fixture.addons / 'luna/plugin.json'

    def set_installed_version(self, version):
        value = json.loads(self.plugin.read_text())
        value['version'] = version
        self.plugin.write_text(json.dumps(value))
        return self.plugin.read_bytes()

    def test_latest_release_cannot_downgrade_newer_installed_luna(self):
        original = self.set_installed_version('999.0.0')
        result = self.fixture.luna('update', '--latest', env=self.env)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('refusing to downgrade', result.stderr)
        self.assertEqual(self.plugin.read_bytes(), original)

    def test_queued_release_cannot_downgrade_newer_installed_luna(self):
        original = self.set_installed_version('999.0.0')
        tools = self.fixture.home / '.local/share/Lumen/sls-luna'
        pending = tools / 'pending.json'
        pending.write_text(json.dumps({'tag':self.env['LUNA_TEST_TAG']}))
        result = self.fixture.luna('autoupdate', '--verbose', env=self.env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('refusing to downgrade', result.stderr)
        receipt = json.loads((tools / 'autoupdate.json').read_text())
        self.assertEqual((receipt['result'],receipt['exit']), ('failed',2))
        self.assertEqual(self.plugin.read_bytes(), original)
        self.assertTrue(pending.is_file())

    def test_unknown_installed_version_fails_closed_even_for_partial_bundle(self):
        original = self.set_installed_version('unknown')
        result = self.fixture.luna('update', '--bundle', str(self.bundle), '--only', 'graphics')
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('invalid installed Luna version', result.stderr)
        self.assertEqual(self.plugin.read_bytes(), original)

    def test_same_version_bundle_can_repair_drift(self):
        path = self.fixture.addons / 'graphics/backend/main.lua'
        expected = path.read_bytes()
        path.write_text('-- local drift in test fixture')
        result = self.fixture.luna('update', '--bundle', str(self.bundle))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(path.read_bytes(), expected)
