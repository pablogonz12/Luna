"""Bundle updates must not replace a newer installed Luna or its runtime."""
import hashlib
import json
import shutil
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

    def install_newer_partial(self):
        """Create a coherent newer fixture release that changes only graphics."""
        newer = self.fixture.temp / 'luna-newer-partial.tar.gz'
        shutil.copy2(self.bundle, newer)

        def newer_payload(root):
            plugin_rel = 'addons/luna/plugin/plugin.json'
            graphics_rel = 'addons/graphics/plugin/backend/main.lua'
            vendor_rel = 'vendor/MANIFEST.json'
            plugin = root / plugin_rel
            value = json.loads(plugin.read_text())
            value['version'] = '999.0.0'
            plugin.write_text(json.dumps(value))
            graphics = root / graphics_rel
            graphics.write_bytes(graphics.read_bytes() + b'\n-- newer graphics fixture\n')
            vendor = root / vendor_rel
            pins = json.loads(vendor.read_text())
            luna = pins['addons']['luna']
            luna['plugin_version'] = '999.0.0'
            luna['files']['plugin.json']['sha256'] = hashlib.sha256(plugin.read_bytes()).hexdigest()
            pins['addons']['graphics']['files']['backend/main.lua']['sha256'] = (
                hashlib.sha256(graphics.read_bytes()).hexdigest())
            vendor.write_text(json.dumps(pins))
            listing = root / 'BUNDLE-FILES.json'
            listed = json.loads(listing.read_text())
            for rel in (plugin_rel, graphics_rel, vendor_rel):
                listed['files'][rel] = hashlib.sha256((root / rel).read_bytes()).hexdigest()
            listing.write_text(json.dumps(listed))

        self.fixture._repack(newer, newer_payload)
        original = self.plugin.read_bytes()
        result = self.fixture.luna('update', '--bundle', str(newer), '--only', 'graphics')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.plugin.read_bytes(), original)
        self.assertIn(b'newer graphics fixture',
                      (self.fixture.addons / 'graphics/backend/main.lua').read_bytes())
        return original

    def test_partial_install_sets_floor_even_with_old_or_missing_core(self):
        original = self.install_newer_partial()
        older = self.fixture.luna('update', '--latest', env=self.env)
        self.assertEqual(older.returncode, 2, older.stdout + older.stderr)
        self.assertIn('installed Luna 999.0.0', older.stderr)
        self.assertEqual(self.plugin.read_bytes(), original)
        self.plugin.unlink()
        older = self.fixture.luna('update', '--bundle', str(self.bundle))
        self.assertEqual(older.returncode, 2, older.stdout + older.stderr)
        self.assertIn('installed Luna 999.0.0', older.stderr)
        self.assertFalse(self.plugin.exists())

    def test_missing_core_and_unverifiable_runtime_do_not_look_fresh(self):
        self.plugin.unlink()
        tools = self.fixture.home / '.local/share/Lumen/sls-luna'
        (tools / 'runtime/RUNTIME.json').unlink()
        result = self.fixture.luna('update', '--bundle', str(self.bundle))
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('cannot verify the installed Luna runtime version', result.stderr)
        self.assertTrue((self.fixture.addons / 'luna-manifest.json').is_file())
        self.assertFalse(self.plugin.exists())

    def test_same_version_bundle_can_repair_drift(self):
        path = self.fixture.addons / 'graphics/backend/main.lua'
        expected = path.read_bytes()
        path.write_text('-- local drift in test fixture')
        result = self.fixture.luna('update', '--bundle', str(self.bundle))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(path.read_bytes(), expected)
