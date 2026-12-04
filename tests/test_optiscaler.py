"""OptiScaler preview against an isolated Steam library."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / 'scripts/luna.py'


class OptiScalerPreviewTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.env = dict(os.environ, HOME=str(self.home))
        self.steam = self.home / '.local/share/Steam'
        self.library = self.home / 'Steam library'
        self.exe = self.library / 'steamapps/common/Test Game/bin/Game.exe'
        self.exe.parent.mkdir(parents=True)
        self.exe.write_bytes(b'MZ fixture')
        (self.steam / 'steamapps').mkdir(parents=True)
        (self.steam / 'steamapps/libraryfolders.vdf').write_text(
            '"libraryfolders" { "1" { "path" "%s" } }' % self.library)
        self.manifest = self.library / 'steamapps/appmanifest_42.acf'
        self.manifest.write_text('"AppState" { "appid" "42" "installdir" "Test Game" }')

    def preview(self, executable='bin/Game.exe', loader='dxgi.dll'):
        return subprocess.run(
            [sys.executable, str(CLI), 'optiscaler', 'preview', '42', '--exe=' + executable,
             '--loader=' + loader], env=self.env, capture_output=True, text=True, timeout=10)

    def test_lists_exact_targets_without_writing(self):
        result = self.preview()
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        self.assertEqual(plan['target'], str(self.exe.parent))
        self.assertEqual(plan['files'], [
            {'name': 'dxgi.dll', 'existing': []},
            {'name': 'OptiScaler.ini', 'existing': []},
        ])
        self.assertEqual(list(self.exe.parent.iterdir()), [self.exe])

    def test_existing_names_are_reported_case_insensitively(self):
        (self.exe.parent / 'DXGI.dll').write_bytes(b'other mod')
        (self.exe.parent / 'OptiScaler.ini').write_bytes(b'user config')
        result = self.preview()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([f['existing'] for f in json.loads(result.stdout)['files']],
                         [['DXGI.dll'], ['OptiScaler.ini']])
        self.assertEqual((self.exe.parent / 'DXGI.dll').read_bytes(), b'other mod')

    def test_unproven_game_executable_and_loader_are_refused(self):
        outside = self.home / 'Other.exe'
        outside.write_bytes(b'MZ')
        (self.exe.parent / 'Link.exe').symlink_to(outside)
        for path in ('../Other.exe', str(outside), 'bin/Link.exe', 'missing.exe'):
            with self.subTest(path=path):
                self.assertEqual(self.preview(path).returncode, 2)
        self.assertNotEqual(self.preview(loader='untrusted.dll').returncode, 0)
        self.manifest.write_text('"AppState" { "appid" "42" "installdir" ".." }')
        self.assertEqual(self.preview().returncode, 2)

    def test_duplicate_app_manifests_never_choose_a_library(self):
        (self.steam / 'steamapps/appmanifest_42.acf').write_bytes(self.manifest.read_bytes())
        result = self.preview()
        self.assertEqual(result.returncode, 2)
        self.assertIn('multiple', result.stderr)
