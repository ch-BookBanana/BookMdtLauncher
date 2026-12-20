"""验证设置读写和模组编辑。文件仅写入项目内的隔离实例。"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.utils import modManager
from src.utils.mdtManager import (
    _settings_decode, _settings_decode_typed, _settings_decode_utf,
    _settings_encode, _settings_encode_typed, _settings_encode_utf, mdtManager,
)


class ModifiedUtfTests(unittest.TestCase):
    def test_mixed_characters_round_trip(self):
        for text in ("é🍀", "Δ🍀", "é\x00", "玩家𠀀\0Жß", "\u07ff\x00\u0800"):
            with self.subTest(text=text):
                self.assertEqual(_settings_decode_utf(_settings_encode_utf(text)), text)
                values = {text: text}
                self.assertEqual(_settings_decode(_settings_encode(values)), values)

    def test_unpaired_surrogates_are_replaced(self):
        for raw in (b"\xed\xa0\x80", b"\xed\xb0\x80"):
            self.assertEqual(_settings_decode_utf(raw), "\ufffd")


class ModSettingsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        instances = root / "BML" / ".Mindustrys"
        self.enterContext(patch.object(mdtManager, "base_dir", str(instances)))
        self.enterContext(patch("src.utils.mdtManager.getPath", lambda path: str(root / path)))
        self.backup = self.enterContext(patch.object(mdtManager, "_backup_bad_settings"))
        self.game = "example"
        instance = instances / self.game
        self.data = instance / "data" / "Mindustry"
        mods = self.data / "mods"
        mods.mkdir(parents=True)
        self.meta = instance / "BML.json"
        self.meta.write_text("{}", encoding="utf-8")
        self.settings = self.data / "settings.bin"
        self.mod_file = mods / "example.jar"
        self.mod_file.write_bytes(b"keep")
        self.mod = modManager.ModInfo(name="example", path=str(self.mod_file),
                                      file_name=self.mod_file.name)

    def assert_updates_blocked(self):
        self.assertEqual(mdtManager.getSettings(self.game), {})
        self.assertIsNone(mdtManager.getSettings(self.game, for_update=True))
        with patch.object(mdtManager, "setSettings") as write:
            self.assertFalse(modManager.set_enabled(self.game, self.mod.name, False))
            self.assertFalse(modManager.delete_mods(self.game, [self.mod]))
            write.assert_not_called()

    def test_corrupt_settings_block_toggle_and_delete(self):
        self.settings.write_bytes(b"broken")
        with self.assertLogs("Main.MdtManager", level="WARNING"):
            self.assert_updates_blocked()
        self.assertEqual(self.settings.read_bytes(), b"broken")
        self.assertEqual(self.mod_file.read_bytes(), b"keep")
        self.backup.assert_called_with(str(self.settings))

    def test_read_error_does_not_reset_settings(self):
        raw = _settings_encode({"volume": 64})
        self.settings.write_bytes(raw)
        with patch("builtins.open", side_effect=PermissionError("locked")):
            self.assert_updates_blocked()
        self.assertEqual(self.settings.read_bytes(), raw)
        self.assertEqual(self.mod_file.read_bytes(), b"keep")
        self.backup.assert_not_called()

    def test_unavailable_current_settings_do_not_fall_back_to_old_copy(self):
        legacy = self.data.parent / "settings.bin"
        legacy.write_bytes(_settings_encode({"volume": 3}))
        self.settings.mkdir()
        self.assert_updates_blocked()
        self.assertTrue(self.settings.is_dir())
        self.assertEqual(self.mod_file.read_bytes(), b"keep")

    def test_first_launch_can_initialize_mod_preferences(self):
        self.assertTrue(modManager.set_enabled(self.game, self.mod.name, False))
        self.assertEqual(_settings_decode(self.settings.read_bytes()),
                         {"mod-example-enabled": False})

    def test_toggle_preserves_legacy_values_and_numeric_types(self):
        legacy = self.data.parent / "settings.bin"
        typed = {"volume": (1, 45), "counter": (2, 1), "name": (4, "é🍀Δ")}
        original = _settings_encode_typed(typed)
        legacy.write_bytes(original)
        self.assertTrue(modManager.set_enabled(self.game, self.mod.name, False))
        self.assertEqual(legacy.read_bytes(), original)
        self.assertEqual(_settings_decode_typed(self.settings.read_bytes()),
                         {**typed, "mod-example-enabled": (0, False)})

    def test_failed_batch_delete_restores_earlier_files(self):
        second = self.mod_file.with_name("missing.jar")
        missing = modManager.ModInfo(name="missing", path=str(second), file_name=second.name)
        with self.assertLogs(modManager._log, "WARNING"):
            self.assertFalse(modManager.delete_mods(self.game, [self.mod, missing]))
        self.assertEqual(self.mod_file.read_bytes(), b"keep")
        self.assertFalse(self.settings.exists())
        self.assertEqual(list(self.data.glob(".bml-delete-*")), [])

    def test_failed_settings_write_restores_all_files(self):
        with patch.object(mdtManager, "setSettings", return_value=False):
            self.assertFalse(modManager.delete_mods(self.game, [self.mod]))
        self.assertEqual(self.mod_file.read_bytes(), b"keep")
        self.assertEqual(list(self.data.glob(".bml-delete-*")), [])

    def test_delete_removes_only_the_selected_mod_and_its_keys(self):
        keep = {"volume": 43, "mod-other-enabled": False}
        values = {**keep, "mod-example-enabled": False, "mod-example-failed": True,
                  "mod-example-repo": "repo"}
        self.settings.write_bytes(_settings_encode(values))
        self.assertTrue(modManager.delete_mods(self.game, iter([self.mod])))
        self.assertFalse(self.mod_file.exists())
        self.assertEqual(_settings_decode(self.settings.read_bytes()), keep)


if __name__ == "__main__":
    unittest.main()
