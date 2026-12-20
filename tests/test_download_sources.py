"""检查下载源共享流程、实际登记项和缓存隔离。"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication, QWidget

from src.utils.pages import builtin
from src.utils.pages.downloads.sources import _init, mindustryx
from src.utils.registry import registry


class SourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["test", "-platform", "offscreen"])
        builtin.install()

    def setUp(self):
        folder = TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(folder.cleanup)
        self.cache_path = Path(folder.name) / "cache.json"
        self.api = self.enterContext(patch.object(_init, "events")).githubAPI

    def source(self, cls):
        # 只运行来源的查询与缓存方法，不构造列表控件。
        source = cls.__new__(cls)
        QWidget.__init__(source)
        source.tmpPath = str(self.cache_path)
        source.fetch_intro = False
        source._search = lambda job, done: done(job(None))
        source._set_searching = Mock()
        source._on_data_changed = Mock()
        return source

    def test_full_search_requests_each_page_once_and_stops_at_short_page(self):
        class Example(_init.Template):
            releaseRepo = "example/game"

            def classify(self, release):
                return {"name": release["name"], "class": "v1"}

        source = self.source(Example)
        page = [{"name": str(i)} for i in range(100)]
        self.api.getRelease.side_effect = [(True, page), (True, [{"name": "last"}])]
        source.searchAll()
        self.assertEqual([call.args for call in self.api.getRelease.call_args_list],
                         [("example/game", 1, 100), ("example/game", 2, 100)])
        self.assertEqual(len(source.data["versions"]["v1"]), 101)
        self.assertEqual(len(page), 100)

    def test_mindustryx_beta_visible_but_not_cached(self):
        source = self.source(mindustryx.MindustryX)
        self.api.getRelease.return_value = True, [{"name": "X1"}, {"name": "B2"}]
        source.search()
        self.api.getRelease.assert_called_once_with(source.releaseRepo, 1, 100)
        self.assertEqual(list(source.data["versions"]), ["alpha", "beta"])
        self.assertEqual(list(source._read_cache()["versions"]), ["alpha"])

    def test_only_desktop_client_is_selected_by_builtin_sources(self):
        entries = registry.entries("core.download.sources")
        self.assertEqual({e.key for e in entries},
                         {"core/origin", "core/mindustryx", "core/mindustryarc"})
        for entry in entries:
            source = self.source(entry.init)
            assets = [{"name": name, "browser_download_url": "url/" + name}
                      for name in ("Mindustry.apk", "server-release.jar", "Desktop.zip")]
            release = {"name": "v7 Build 146", "assets": assets}
            self.assertIsNone(source.classify(release)["gameLinear"])
            assets.append({"name": "Desktop.jar", "browser_download_url": "client"})
            self.assertEqual(source.classify(release)["gameLinear"], "client")

    def test_invalid_cache_shape_recovers_to_empty_versions(self):
        self.cache_path.write_text(json.dumps({"versions": {"alpha": []}}), encoding="utf-8")
        self.assertEqual(self.source(mindustryx.MindustryX)._read_cache()["versions"], {})
