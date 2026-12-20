"""导入和导出回归测试。临时实例均在项目的 tests 目录下，禁用后台扫描。"""

import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QObject

from src.utils import instanceExport, instanceSanitize, jarImport
from src.utils.mdtManager import _settings_decode, _settings_encode, mdtManager


class OfflineManager(mdtManager):
    def __init__(self):
        QObject.__init__(self)
        self.settings = {"gameList": {}}


class InstanceTransferTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.instances = self.root / ".Mindustrys"
        self.enterContext(patch.object(OfflineManager, "base_dir", str(self.instances)))
        self.manager = OfflineManager()
        self.source = self.root / "source"
        self.source.mkdir()
        self.package = self.root / "export.zip"
        self.jar = self.source / "mdt.jar"
        with zipfile.ZipFile(self.jar, "w") as zf:
            zf.writestr("version.properties", "build=160.5\n")
            zf.writestr("META-INF/MANIFEST.MF", "Main-Class: example.Main\n")

    def export(self, **options):
        ok, code, stats = instanceExport.export_instance(self.source, self.package, **options)
        self.assertTrue(ok, code)
        return stats

    def test_client_only_excludes_data_regardless_of_case(self):
        data = self.source / "DaTa" / "Mindustry"
        data.mkdir(parents=True)
        (data / "settings.bin").write_bytes(b"unreadable")
        (data / "save.msav").write_bytes(b"save")
        for sanitize in (True, False):
            with self.subTest(sanitize=sanitize):
                self.export(include_data=False, sanitize=sanitize)
                with zipfile.ZipFile(self.package) as zf:
                    self.assertEqual(set(zf.namelist()), {"mdt.jar", jarImport.MANIFEST_NAME})

    def test_unparseable_metadata_is_excluded_only_when_sanitizing(self):
        bml = self.source / "BML.json"
        for raw in (b'{"mdtData":{"uuid":"sample"}', b'[{"uuid":"sample"}]'):
            with self.subTest(raw=raw):
                bml.write_bytes(raw)
                self.export()
                with zipfile.ZipFile(self.package) as zf:
                    self.assertNotIn("BML.json", zf.namelist())
                self.export(sanitize=False)
                with zipfile.ZipFile(self.package) as zf:
                    self.assertEqual(zf.read("BML.json"), raw)
                self.assertEqual(bml.read_bytes(), raw)

    def test_sanitized_export_uses_checked_bytes_when_the_game_saves_again(self):
        folder = self.source / "data" / "Mindustry"
        folder.mkdir(parents=True)
        settings = folder / "settings.bin"
        initial = _settings_encode({"musicvol": 42})
        settings.write_bytes(initial)
        bml = self.source / "BML.json"
        bml.write_text(json.dumps({"javaPath": self.manager.FOLLOW}), encoding="utf-8")

        def save_after_check(root, include_data):
            plan = instanceSanitize.build_plan(root, include_data)
            settings.write_bytes(_settings_encode({"usid-example": "sample"}))
            bml.write_text('{"mdtData":{"uuid":"sample"}}', encoding="utf-8")
            (folder / "settings_backup.bin").write_bytes(b"sample")
            return plan

        with patch.object(instanceExport, "build_plan", save_after_check):
            self.export()
        with zipfile.ZipFile(self.package) as zf:
            self.assertEqual(zf.read("data/Mindustry/settings.bin"), initial)
            self.assertNotIn("mdtData", json.loads(zf.read("BML.json")))
            self.assertNotIn("data/Mindustry/settings_backup.bin", zf.namelist())

    def test_round_trip_preserves_mod_data_and_resets_personal_metadata(self):
        folder = self.source / "data" / "Mindustry"
        mod = folder / "mods" / "example"
        mod.mkdir(parents=True)
        (mod / "settings.bin").write_bytes(b"mod file")
        raw = _settings_encode({"uuid": "sample", "usid-example": "sample", "musicvol": 42})
        (folder / "settings.bin").write_bytes(raw)
        meta = {"name": "old", "javaPath": "local/java", "mdtData": {"uuid": "sample"},
                "custom": {"key": 1}}
        (self.source / "BML.json").write_text(json.dumps(meta), encoding="utf-8")
        stats = self.export()
        self.assertEqual(stats["removed"], 2)
        progress = []
        self.assertEqual(self.manager.importJar(self.package, "新副本", progress.append),
                         (True, None, "新副本"))
        self.assertEqual(progress[-1], 1.0)
        target = self.instances / "新副本"
        self.assertFalse((target / jarImport.MANIFEST_NAME).exists())
        data = json.loads((target / "BML.json").read_text(encoding="utf-8"))
        self.assertEqual(data["name"], "新副本")
        self.assertEqual(data["javaPath"], self.manager.FOLLOW)
        self.assertEqual(data["custom"], meta["custom"])
        self.assertNotIn("mdtData", data)
        game = target / "data" / "Mindustry"
        self.assertEqual(_settings_decode((game / "settings.bin").read_bytes()), {"musicvol": 42})
        self.assertEqual((game / "mods" / "example" / "settings.bin").read_bytes(), b"mod file")
        self.assertEqual((folder / "settings.bin").read_bytes(), raw)

    def test_competing_import_at_commit_keeps_both_instances(self):
        self.export(sanitize=False)
        rename = os.rename
        for source, name in ((self.jar, "client"), (self.package, "bundle")):
            with self.subTest(source=source):
                target = self.instances / name

                def compete(src, dst):
                    if Path(dst) == target:
                        target.mkdir()
                        (target / "mdt.jar").write_bytes(b"other")
                    return rename(src, dst)

                with patch.object(os, "rename", compete):
                    result = self.manager.importJar(source, name)
                self.assertEqual(result, (True, None, name + "(1)"))
                self.assertEqual((target / "mdt.jar").read_bytes(), b"other")
                created = self.instances / result[2]
                self.assertEqual((created / "mdt.jar").read_bytes(), self.jar.read_bytes())
                meta = json.loads((created / "BML.json").read_text(encoding="utf-8"))
                self.assertEqual(meta["name"], result[2])
                self.assertFalse(list((self.root / ".tmp").iterdir()))

    def test_copy_failure_never_removes_a_competing_directory(self):
        target = self.instances / "same"

        def fail_during_copy(*_):
            target.mkdir(exist_ok=True)
            (target / "save.msav").write_bytes(b"keep")
            raise OSError("disk full")

        with patch("src.utils.mdtManager.copy_jar", fail_during_copy), \
                self.assertLogs("Main.MdtManager", level="ERROR"):
            result = self.manager.importJar(self.jar, "same")
        self.assertEqual(result, (False, "ioError", None))
        self.assertEqual((target / "save.msav").read_bytes(), b"keep")
        self.assertFalse(list((self.root / ".tmp").iterdir()))

    def test_insufficient_disk_space_returns_io_error(self):
        self.export()
        with patch.object(jarImport.shutil, "disk_usage", return_value=SimpleNamespace(free=0)):
            self.assertEqual(jarImport.extract_package(self.package, self.root / "work"),
                             (False, "ioError"))
            self.assertEqual(self.manager.importJar(self.package, "sample"),
                             (False, "ioError", None))
        self.assertFalse(list(self.instances.iterdir()))
        self.assertFalse(list((self.root / ".tmp").iterdir()))

    def test_bad_nested_jar_leaves_no_instance(self):
        self.jar.write_bytes(b"not a zip")
        self.export()
        self.assertEqual(self.manager.importJar(self.package, "sample"), (False, "notZip", None))
        self.assertFalse(list(self.instances.iterdir()))
        self.assertFalse(list((self.root / ".tmp").iterdir()))


if __name__ == "__main__":
    unittest.main()
