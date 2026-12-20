"""宿主设置迁移、插件命名空间和事件订阅的回归用例。"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PySide6.QtCore import Signal

from src.utils.events import EventBus
from src.utils.settings import Settings


class SettingsTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(dir=".")
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.path = self.folder / "settings.json"

    def load(self):
        return Settings(path=self.path, backup_dir=str(self.folder / "backup")).load()

    def test_legacy_and_current_groups_round_trip(self):
        groups = {"<:|default|:>": ["原版"], "联机": ["A", "B"], "空组": []}
        self.path.write_text(json.dumps({"gameList": groups, "obsolete": 1}), encoding="utf-8")
        settings = self.load()
        self.assertEqual(settings["gameList"], groups)
        self.assertNotIn("obsolete", settings.core)
        self.assertTrue(settings.save())
        self.assertEqual(self.load()["gameList"], groups)

    def test_recover_valid_members_and_back_up_bad_groups(self):
        groups = {"<:|default|:>": ["A", None], "联机": ["B", {}, "C"], "坏组": 2}
        self.path.write_text(json.dumps({"core": {"gameList": groups}}), encoding="utf-8")
        loaded = self.load()
        self.assertEqual(loaded["gameList"], {"<:|default|:>": ["A"], "联机": ["B", "C"]})
        self.assertEqual(len(list((self.folder / "backup").glob("*.json"))), 1)

    def test_plugin_cannot_shadow_core_setting(self):
        settings = self.load()
        settings.bucket("theme", create=True)["colour"] = "red"
        settings["theme"] = 1
        self.assertEqual(settings["theme"], 1)
        self.assertTrue(settings.save())
        settings = self.load()
        self.assertEqual(settings["theme"], 1)
        del settings["theme"]
        self.assertEqual(settings.bucket("theme"), {"colour": "red"})
        self.assertNotIn("theme", settings.core)


class EventTests(unittest.TestCase):
    def setUp(self):
        self.bus = EventBus()
        self.calls = []

    def test_only_implicit_signals_upgrade(self):
        self.bus.register("explicit", Signal(int))
        self.bus.on("explicit", self.calls.append)
        self.bus.register("explicit", Signal())
        self.bus.emit("explicit", 3)
        self.assertEqual(self.calls, [3])
        self.bus.on("implicit", self.calls.append)
        self.bus.emit("implicit", "changed")
        self.assertEqual(self.calls, [3, "changed"])

    def test_unsubscribe_before_declaration_does_not_revive_listener(self):
        self.bus.on("ready", self.calls.append, owner="first")
        self.bus.off("ready")
        self.bus.register("ready", Signal(str))
        self.bus.emit("ready", "old")
        self.assertEqual(self.calls, [])

    def test_unsubscribe_filters_by_owner_and_event(self):
        for event in ("a", "b"):
            self.bus.on(event, lambda: self.calls.append("core"))
            self.bus.on(event, lambda: self.calls.append("plug"), owner="plug")
        self.bus.off(owner="plug")
        self.bus.emit("a")
        self.bus.emit("b")
        self.assertEqual(self.calls, ["core", "core"])

    def test_shared_callback_keeps_other_registration_after_upgrade(self):
        callback = self.calls.append
        self.bus.on("a", callback, owner="one")
        self.bus.on("a", callback, owner="two")
        self.bus.register("a", Signal(int))
        self.bus.off("a", callback, owner="two")
        self.bus.emit("a", 3)
        self.assertEqual(self.calls, [3])
        self.assertEqual(self.bus.off_owner("one"), 1)
        self.bus.emit("a", 4)
        self.assertEqual(self.calls, [3])
