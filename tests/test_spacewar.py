"""Real game names for games that run as Spacewar (app 480).

Temp HOME only: a fake Steam library and a fake SLSsteam config.yaml.
"""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('LUNA_NO_NOTIFY', '1')

SPEC = importlib.util.spec_from_file_location(
    'luna_spacewar_test', Path(__file__).resolve().parents[1] / 'scripts/luna.py')
luna = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(luna)

CONFIG = """#Override game titles. Only works with owned appIds!
GameTitles:

#Override purchase time stamps
SubscriptionTimestamps:
"""


class SpacewarTestCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='luna-spacewar-')
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        env = mock.patch.dict(os.environ, {'HOME': str(self.home), 'LUNA_HOME': str(self.home / 'luna'),
                                           'XDG_CONFIG_HOME': str(self.home / '.config')})
        env.start()
        self.addCleanup(env.stop)
        self.steam = self.home / '.local/share/Steam'
        (self.steam / 'steamapps').mkdir(parents=True)
        self.other = self.home / 'games'
        (self.other / 'steamapps').mkdir(parents=True)
        (self.steam / 'steamapps/libraryfolders.vdf').write_text(
            '"libraryfolders"\n{\n "0" { "path" "%s" }\n "1" { "path" "%s" }\n}\n' % (self.steam, self.other))
        self.config = self.home / '.config/SLSsteam/config.yaml'
        self.config.parent.mkdir(parents=True)
        self.config.write_text(CONFIG)

    def game(self, appid, name, appid_txt=None, library=None, nested=False):
        library = library or self.other
        (library / ('steamapps/appmanifest_%s.acf' % appid)).write_text(
            '"AppState"\n{\n\t"appid"\t\t"%s"\n\t"name"\t\t"%s"\n\t"installdir"\t\t"%s"\n}\n'
            % (appid, name, name))
        folder = library / 'steamapps/common' / name
        if nested:
            folder = folder / 'bin'
        folder.mkdir(parents=True)
        if appid_txt is not None:
            (folder / 'steam_appid.txt').write_text(appid_txt)

    def entry(self):
        return luna.game_titles_480(self.config.read_text().split('\n'))[2]

    def test_detects_root_and_nested_480_files_only(self):
        self.game('413150', 'Stardew Valley', '480')
        self.game('1', 'Nested', '480\n', nested=True)
        self.game('2', 'Own Id', '2')
        self.game('3', 'No File')
        names = sorted(game['name'] for game in luna.spacewar_games())
        self.assertEqual(names, ['Nested', 'Stardew Valley'])

    def test_one_game_sets_the_title_and_keeps_the_rest_of_the_file(self):
        self.game('413150', 'Stardew Valley', '480', library=self.steam)
        status, _ = luna.sync_spacewar_title()
        self.assertEqual(status, 'set')
        self.assertEqual(self.entry(), 'Stardew Valley')
        text = self.config.read_text()
        self.assertEqual(text.replace('  480: "Stardew Valley"\n', ''), CONFIG)
        state = json.loads(luna.spacewar_state_path().read_text())
        self.assertEqual((state['owned'], state['name']), (True, 'Stardew Valley'))

    def test_unchanged_title_is_not_rewritten(self):
        self.game('413150', 'Stardew Valley', '480')
        luna.sync_spacewar_title()
        before = self.config.stat().st_mtime_ns
        with mock.patch.object(luna, '_write_text_atomic') as write:
            self.assertEqual(luna.sync_spacewar_title()[0], 'ok')
            write.assert_not_called()
        self.assertEqual(self.config.stat().st_mtime_ns, before)

    def test_a_user_title_is_never_touched(self):
        self.game('413150', 'Stardew Valley', '480')
        self.config.write_text(CONFIG.replace('GameTitles:\n', 'GameTitles:\n  480: "My Spacewar"\n'))
        before = self.config.read_text()
        self.assertEqual(luna.sync_spacewar_title()[0], 'user-set')
        self.assertEqual(self.config.read_text(), before)

    def test_a_title_the_user_edited_after_luna_is_theirs(self):
        self.game('413150', 'Stardew Valley', '480')
        luna.sync_spacewar_title()
        self.config.write_text(self.config.read_text().replace('"Stardew Valley"', '"Farm time"'))
        (self.other / 'steamapps/appmanifest_413150.acf').unlink()
        before = self.config.read_text()
        self.assertEqual(luna.sync_spacewar_title()[0], 'none')
        self.assertEqual(self.config.read_text(), before)

    def test_uninstalling_the_game_removes_only_lunas_line(self):
        self.game('413150', 'Stardew Valley', '480')
        luna.sync_spacewar_title()
        (self.other / 'steamapps/appmanifest_413150.acf').unlink()
        self.assertEqual(luna.sync_spacewar_title()[0], 'removed')
        self.assertEqual(self.config.read_text(), CONFIG)

    def test_several_games_leave_no_guessed_title(self):
        self.game('413150', 'Stardew Valley', '480')
        self.game('1', 'Other Coop', '480')
        status, detail = luna.sync_spacewar_title()
        self.assertEqual(status, 'several')
        self.assertIn('2 games', detail)
        self.assertIsNone(self.entry())

    def test_turning_it_off_removes_lunas_line_and_stays_off(self):
        self.game('413150', 'Stardew Valley', '480')
        luna.sync_spacewar_title()
        self.assertEqual(luna.sync_spacewar_title(enabled=False)[0], 'removed')
        self.assertEqual(self.config.read_text(), CONFIG)
        self.assertEqual(luna.sync_spacewar_title()[0], 'off')
        self.assertIsNone(self.entry())
        self.assertEqual(luna.sync_spacewar_title(enabled=True)[0], 'set')

    def test_missing_header_is_left_alone(self):
        self.game('413150', 'Stardew Valley', '480')
        self.config.write_text('Notifications: yes\n')
        self.assertEqual(luna.sync_spacewar_title()[0], 'inline')
        self.assertEqual(self.config.read_text(), 'Notifications: yes\n')

    def test_ambiguous_yaml_is_never_modified(self):
        self.game('413150', 'Stardew Valley', '480')
        for text in ('GameTitles:\n\n  480: "User"\n',
                     'GameTitles:\n  "480": User\n',
                     'GameTitles:\n  480: User\n  480: Other\n',
                     'GameTitles:\n  123:\n    480: Nested\n',
                     'GameTitles: &titles {}\n',
                     'GameTitles:\nGameTitles:\n'):
            with self.subTest(text=text):
                self.config.write_text(text)
                before = self.config.read_text()
                luna.sync_spacewar_title()
                self.assertEqual(self.config.read_text(), before)

    def test_owned_line_modified_by_user_is_not_removed(self):
        self.game('413150', 'Stardew Valley', '480')
        luna.sync_spacewar_title()
        self.config.write_text(self.config.read_text().replace(
            '  480: "Stardew Valley"', '  480: "Stardew Valley" # user note'))
        before = self.config.read_text()
        luna.sync_spacewar_title(enabled=False)
        self.assertEqual(self.config.read_text(), before)

    def test_remote_display_is_not_claimed(self):
        self.game('413150', 'Stardew Valley', '480')
        self.assertIn('unverified', luna.sync_spacewar_title()[1])
        self.assertIn('unverified', luna.sync_spacewar_title()[1])

    def test_inline_map_and_missing_config_are_left_alone(self):
        self.game('413150', 'Stardew Valley', '480')
        self.config.write_text('GameTitles: {}\n')
        self.assertEqual(luna.sync_spacewar_title()[0], 'inline')
        self.assertEqual(self.config.read_text(), 'GameTitles: {}\n')
        self.config.unlink()
        self.assertEqual(luna.sync_spacewar_title()[0], 'no-config')

    def test_names_are_quoted_safely(self):
        self.game('5', "Fight: Round #1 'Deluxe'", '480')
        luna.sync_spacewar_title()
        self.assertEqual(self.entry(), "Fight: Round #1 'Deluxe'")

    def test_status_writes_nothing(self):
        self.game('413150', 'Stardew Valley', '480')
        self.assertEqual(luna.sync_spacewar_title(apply=False)[0], 'set')
        self.assertEqual(self.config.read_text(), CONFIG)
        self.assertFalse(luna.spacewar_state_path().exists())


if __name__ == '__main__':
    unittest.main()
