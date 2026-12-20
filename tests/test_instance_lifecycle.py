"""无需启动游戏进程，检验实例扫描、改名和运行锁的边界。"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication

from src.utils.mdtLauncher import mdtLauncher
from src.utils.mdtManager import mdtManager
from src.utils.settings import Settings


class InstanceLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["test", "-platform", "offscreen"])

    def setUp(self):
        folder = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.enterContext(patch.object(mdtManager, "base_dir", str(self.base)))
        self.enterContext(patch.object(mdtManager, "_icon_check_keys", {}))
        self.scanner = mdtManager.__new__(mdtManager)
        QObject.__init__(self.scanner)
        self.scanner.settings = Settings()
        self.scanner.settings["defaultGame"] = "原版"
        self.groups = self.scanner.settings["gameList"]
        self.groups["联机"] = ["原版"]
        self.changes = []
        self.scanner.on_game_changed.connect(self.changes.append)

    def install(self, directory, info):
        folder = self.base / directory
        folder.mkdir()
        metadata = folder / "BML.json"
        metadata.write_text(json.dumps(info), encoding="utf-8")
        return metadata

    def test_copy_does_not_steal_original_group_or_default(self):
        info = {"name": "原版", "icon_path": mdtManager.DEFAULT_ICON}
        self.install("原版", info)
        copy = self.install("副本", info)
        self.scanner.getMdts = lambda: ["副本", "原版"]
        self.scanner._checkGame()
        self.scanner._checkGame()
        self.assertEqual(self.groups["联机"], ["原版"])
        self.assertEqual(self.groups[mdtManager.DEFAULT_GROUP], ["副本"])
        self.assertEqual(self.scanner.settings["defaultGame"], "原版")
        self.assertEqual(json.loads(copy.read_text(encoding="utf-8"))["name"], "副本")
        self.assertEqual(self.changes, [{"type": "newGame", "game": "副本"}])

    def test_external_rename_preserves_group_and_extra_fields(self):
        path = self.install("已改名", {"name": "原版", "custom": 1})
        self.scanner.getMdts = lambda: ["已改名"]
        self.scanner._checkGame()
        self.assertEqual(self.groups["联机"], ["已改名"])
        self.assertEqual(self.scanner.settings["defaultGame"], "已改名")
        self.assertEqual(self.changes[0]["type"], "nameChanged")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["custom"], 1)

    def test_bad_metadata_does_not_stop_next_instance_or_overwrite_original(self):
        path = self.install("损坏", ["wrong shape"])
        self.install("原版", {"name": "原版"})
        self.install("新增", {"icon_path": 123})
        self.scanner.getMdts = lambda: ["损坏", "原版", "新增"]
        self.scanner._checkGame()
        self.assertIn("新增", self.groups[mdtManager.DEFAULT_GROUP])
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), ["wrong shape"])

    def test_duplicate_launch_keeps_current_process_connected_and_locked(self):
        launcher = mdtLauncher()
        launcher._locker = Mock()
        launcher._disconnect_signals = Mock()
        finished = []
        launcher.lifecycle_finished.connect(finished.append)
        for state in (1, 2):
            launcher.going = state
            launcher._mods_restart_attempts = 1
            launcher.run("副本")
            self.assertEqual(launcher.going, state)
            self.assertEqual(launcher._mods_restart_attempts, 1)
        launcher._locker.unlock.assert_not_called()
        launcher._disconnect_signals.assert_not_called()
        self.assertEqual(finished, [])
