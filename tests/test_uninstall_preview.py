"""Standalone preview coverage with only synthetic local inventory."""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'luna.py'
SPEC = importlib.util.spec_from_file_location('luna_uninstall_preview_fixture', SCRIPT)
luna = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(luna)


@unittest.skipUnless(hasattr(os, 'O_PATH'), 'standalone preview uses Linux descriptor inspection')
class UninstallPreviewTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.home = self.root / 'Luna'
        self.tokens = {path: ('fixture: ' + path).encode() for _, path in luna.ADDON_FILES['luna']}
        self.pins = self.root / 'MANIFEST.json'
        files = {path: {'sha256': hashlib.sha256(data).hexdigest()} for path, data in self.tokens.items()}
        self.pins.write_text(json.dumps({'addons': {'luna': {'files': files}}}))
        self.addon = self.home / 'addons' / 'luna'

    def install_fixture(self):
        for relative, contents in self.tokens.items():
            path = self.addon / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents)

    def preview(self):
        out = io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(mock.patch.object(luna, 'luna_home', return_value=self.home))
            stack.enter_context(mock.patch.object(luna, 'MANIFEST_PATH', self.pins))
            for forbidden in ('cmd_uninstall_locked', 'run_locked', 'refuse_reasons', 'active_host',
                              'addons_dir', 'patcher', 'systemctl_user', 'write_json_file',
                              'undo_standalone_setup', 'retire_lumen_hook'):
                stack.enter_context(mock.patch.object(
                    luna, forbidden, side_effect=AssertionError('preview called ' + forbidden)))
            readable = luna._uninstall_preview_read
            with mock.patch.object(luna, '_uninstall_preview_read', wraps=readable) as reads:
                rc = luna.main(['uninstall', '--preview', '--only', 'luna'])
            self.assertNotIn('foreign.txt', [c.args[1] for c in reads.call_args_list])
        self.assertIn('Selected add-ons: luna', out.getvalue())
        self.assertIn('neither proves ownership nor authorizes deletion', out.getvalue())
        self.assertIn('ordinary standalone uninstall still removes selected add-on folders in full',
                      out.getvalue().lower())
        self.assertIn('does not preview Lumen, CEF, service, settings, or shared cleanup', out.getvalue())
        return rc, out.getvalue()

    def test_explicit_absent_and_matching_outcomes_do_not_claim_ownership(self):
        rc, output = self.preview()
        self.assertEqual(rc, luna.EXIT_OK)
        self.assertIn('luna: not present', output)
        self.assertFalse(self.home.exists())
        self.install_fixture()
        rc, output = self.preview()
        self.assertEqual(rc, luna.EXIT_OK)
        self.assertIn('matches bundled payload; ownership is unproven', output)

    def test_complete_unexpected_or_modified_inventory_is_not_green(self):
        self.install_fixture()
        foreign = self.addon / 'foreign.txt'
        foreign.write_bytes(b'foreign fixture')
        target = self.addon / 'backend/main.lua'
        target.write_bytes(b'modified fixture')
        rc, output = self.preview()
        self.assertEqual(rc, luna.EXIT_MODIFIED)
        self.assertIn('luna: unexpected or modified entries', output)
        self.assertIn("'foreign.txt': unexpected entry; contents not read", output)
        self.assertIn("'backend/main.lua': differs from bundled payload", output)
        self.assertNotIn('incomplete preview', output)
        self.assertEqual(foreign.read_bytes(), b'foreign fixture')
        self.assertEqual(target.read_bytes(), b'modified fixture')

    def test_foreign_modified_missing_and_unreadable_entries_are_not_cleanup(self):
        self.install_fixture()
        foreign = self.addon / 'foreign.txt'
        foreign.write_bytes(b'foreign fixture')
        target = self.addon / 'backend/main.lua'
        target.write_bytes(b'modified fixture')
        unused_path = self.addon / 'public/agent.js'
        unused_path.rename(self.root / 'outside.js')
        (self.addon / 'public/agent.js').symlink_to(self.root / 'outside.js')
        (self.addon / 'public/panel.js').rename(self.root / 'missing-panel.js')
        rc, output = self.preview()
        self.assertEqual(rc, luna.EXIT_REFUSED)
        self.assertIn('luna: incomplete preview', output)
        self.assertIn("'foreign.txt': unexpected entry; contents not read", output)
        self.assertIn("'backend/main.lua': differs from bundled payload", output)
        self.assertIn("'public/agent.js': expected file could not be verified", output)
        self.assertIn("'public/panel.js': expected file is missing", output)
        self.assertEqual(foreign.read_bytes(), b'foreign fixture')
        self.assertEqual(target.read_bytes(), b'modified fixture')
        self.assertEqual((self.root / 'outside.js').read_bytes(), self.tokens['public/agent.js'])

    def test_symlink_addon_root_is_incomplete_not_absent(self):
        outside = self.root / 'outside'
        outside.mkdir()
        self.addon.parent.mkdir(parents=True)
        self.addon.symlink_to(outside, target_is_directory=True)
        rc, output = self.preview()
        self.assertEqual(rc, luna.EXIT_REFUSED)
        self.assertIn('luna: preview incomplete', output)
        self.assertNotIn('not present', output)

    def test_ordinary_command_retains_original_legacy_dispatch(self):
        with mock.patch.object(luna, 'cmd_uninstall_preview',
                               side_effect=AssertionError('ordinary uninstall entered preview')), \
             mock.patch.object(luna, 'cmd_uninstall_locked', return_value=29) as legacy:
            self.assertEqual(luna.main(['uninstall', '--only', 'luna']), 29)
        legacy.assert_called_once()
        self.assertFalse(legacy.call_args.args[0].preview)
