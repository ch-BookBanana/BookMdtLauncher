"""Offline checks for plugin registration, rollback and unloading."""

import unittest
from unittest.mock import Mock, patch

from src.BMLCore import Plugin, btypes
from src.utils import pluginLoader, registry
from src.utils.registry import Registry, RegistryError


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.reg = Registry()
        self.reg.declare("core/pages", fields=("title", "icon"), required=("title",),
                         built=("main", "btn"))
        self.reg.add("core/pages", "core/start", title="host")
        self.reg.bind("core/pages", "core/start", main="host page")

    def test_invalid_writes_leave_no_empty_entries(self):
        for action in (self.reg.add, self.reg.set, self.reg.update):
            with self.subTest(action=action.__name__):
                with self.assertRaises(RegistryError):
                    action("core/pages", "bad/key", unknown=True)
                self.assertEqual([e.title for e in self.reg.entries("core/pages")], ["host"])
                self.assertEqual(self.reg.validate(), [])
                self.assertEqual(self.reg.owners(), ["core"])

        token = self.reg.begin("demo")
        with self.assertRaises(RegistryError):
            self.reg.add("core/pages", "bad")
        self.reg.add("core/pages", "ok", title="good")
        self.assertEqual(self.reg.commit(token), 1)
        self.assertEqual(self.reg.get("core/pages", "demo/ok").title, "good")

    def test_set_requires_a_complete_layer_but_update_can_be_partial(self):
        with self.assertRaises(RegistryError):
            self.reg.set("core/pages", "core/start", by="demo", icon="X")
        self.reg.update("core/pages", "core/start", icon="Y")
        entry = self.reg.get("core/pages", "core/start")
        self.assertEqual((entry.title, entry.icon, entry.main), ("host", "Y", "host page"))

    def test_runtime_override_obeys_contract_and_unloads(self):
        self.reg.declare("core/locked", override=False)
        self.reg.add("core/locked", "core/item")
        with self.assertRaises(RegistryError):
            self.reg.set("core/locked", "core/item", by="demo")
        self.reg.set("core.pages", "core.start", by="demo", title="new")
        self.assertEqual([e.title for e in self.reg.owned("core/pages", "demo")], ["new"])
        self.reg.remove_namespace("demo")
        self.assertEqual(self.reg.get("core/pages", "core/start").title, "host")

    def test_bind_follows_highest_sequence_and_preserves_lower_layers(self):
        # 登记先后和桶的顺序不一致，不能直接取第一个或最后一个桶。
        self.reg.set_meta("second", name="second")
        for name in ("first", "second"):
            token = self.reg.begin(name)
            self.reg.set("core/pages", "core/start", by="core", title=name)
            self.reg.commit(token)
            bound = self.reg.bind("core.pages", "core.start", main=name, btn=name)
            self.assertEqual(bound.title, name)
            self.assertEqual(self.reg.get("core/pages", "core/start").main, name)
        self.assertEqual(self.reg.unbind("core/pages", "core/start", "btn"), 1)
        self.assertFalse(self.reg.get("core/pages", "core/start").get("btn"))
        self.reg.remove_namespace("second")
        self.assertEqual(self.reg.get("core/pages", "core/start").btn, "first")
        self.reg.remove_namespace("first")
        self.assertEqual(self.reg.get("core/pages", "core/start").main, "host page")

    def test_aborted_bind_does_not_change_host(self):
        token = self.reg.begin("demo")
        self.reg.set("core/pages", "core/start", title="demo")
        self.reg.bind("core/pages", "core/start", main="demo page")
        self.reg.abort(token)
        self.assertEqual(self.reg.get("core/pages", "core/start").main, "host page")


class PluginApiTests(unittest.TestCase):
    def test_exports_are_defined(self):
        for module in (registry, pluginLoader):
            with self.subTest(module=module.__name__):
                self.assertEqual([k for k in module.__all__ if not hasattr(module, k)], [])

    @patch("src.utils.qthtimer.QThTimer")
    def test_timer_helpers_use_the_same_scheduler(self, timer):
        plugin = Plugin()
        plugin.id = "demo"
        job = Mock()
        periodic = plugin.every(100, job)
        task = plugin.task(0, job)
        timer.assert_called_once_with(100, owner="demo")
        timer.task.assert_called_once_with(0, job, events=None, result_callback=None,
                                           owner="demo")
        plugin.cleanup()
        periodic.cancel.assert_called_once_with()
        task.cancel.assert_called_once_with()


class TypeSessionTests(unittest.TestCase):
    def setUp(self):
        self.owner = "test_registry_plugin"
        self.token = btypes.begin(self.owner)
        self.addCleanup(btypes.unload, self.owner)
        self.addCleanup(btypes.abort, self.token)

    def test_decorator_subscription_is_disconnected_once(self):
        signal = btypes.BSignal()
        callback = Mock()
        btypes._connect_silent(signal, callback, owner=self.owner)
        btypes.commit(self.token)
        signal.emit(1)
        with patch.object(btypes, "_silent_disconnect", wraps=btypes._silent_disconnect) as off:
            btypes.unload(self.owner)
            off.assert_called_once()
        signal.emit(2)
        callback.assert_called_once_with(1)

    def test_commit_does_not_queue_remove_again(self):
        point = btypes.BPoint()
        point.add("temporary")
        point.remove("temporary")
        # 保护测试进程，避免回归后 commit 一直向正在遍历的列表追加操作。
        with patch.object(btypes, "_stage", side_effect=AssertionError("re-staging")):
            btypes.commit(self.token)
        self.assertFalse(point.has("temporary"))

    def test_custom_types_can_be_registered_again_after_rollback_and_unload(self):
        # 类型名与插件 id 可以不同，见 examples/types。
        key = "test_types/counter"
        btypes.BTypes.new(key)(type("Counter", (btypes.BType,), {}))
        btypes.abort(self.token)
        self.assertNotIn(key, btypes.BTypes.names())
        token = btypes.begin(self.owner)
        self.addCleanup(btypes.abort, token)
        cls = btypes.BTypes.add(key)(type("Counter", (btypes.BType,), {}))
        btypes.commit(token)
        self.assertIs(btypes.BTypes.get(key), cls)
        btypes.unload(self.owner)
        self.assertNotIn(key, btypes.BTypes.names())
        self.assertIs(btypes.BTypes.get("core/type"), btypes.BType)
