"""以真实的 QThread 和临时目录检查游戏首次下载及续传，HTTP 响应在内存中提供。"""
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from PySide6.QtWidgets import QApplication

from src.utils import QDownloader as network, gameDownload
from src.utils.mdtManager import mdtManager
from src.utils.on_start.game import resume_mdt_downloads


class GameDownloadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["test", "-platform", "offscreen"])

    def setUp(self):
        tmp = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name) / "实例"
        self.enterContext(patch.object(mdtManager, "base_dir", str(base)))
        self.enterContext(patch.object(network, "TMP_PATH", str(Path(tmp.name) / "temp")))
        self.enterContext(patch.object(network, "_detect_system_proxy", return_value=None))
        self.invalidate = self.enterContext(patch.object(mdtManager, "invalidate_cache"))
        self.root = SimpleNamespace(mdtManager=mdtManager, logger=Mock(), langer=Mock())
        self.root.langer.get.side_effect = lambda key: key
        self.url = "https://example.invalid/game.jar"
        self.folder = base / "甲"
        self.marker = self.folder / "downloading.json"
        self.jar = self.folder / "mdt.jar"
        buf = io.BytesIO()
        with ZipFile(buf, "w") as z:
            z.writestr("version.properties", "build=123")
        self.content = buf.getvalue()
        self.requests = []
        self.enterContext(patch.object(network, "_ssl_retry_request", side_effect=self.respond))
        self.addCleanup(self.stop_tasks)

    def respond(self, session, method, url, *, headers, **kwargs):
        first, last = map(int, headers["Range"].removeprefix("bytes=").split("-"))
        self.requests.append((first, last))
        return SimpleNamespace(
            status_code=206, headers={"content-range": f"bytes {first}-{last}/{len(self.content)}"},
            iter_content=lambda chunk_size: [self.content[first:last + 1]],
            close=lambda: None, raise_for_status=lambda: None)

    def stop_tasks(self):
        for dl in network.get_active_tasks().values():
            dl.cancel(timeout=2)
        self.app.processEvents()

    def wait_for_finish(self):
        deadline = time.monotonic() + 5
        while gameDownload._active and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertFalse(gameDownload._active)
        self.assertEqual(network.get_active_tasks(), {})

    def checkpoint(self):
        self.folder.mkdir(parents=True)
        info = dict(url=self.url, dest=self.jar.as_posix(), paused=True, icon_path="icon.png")
        self.marker.write_text(json.dumps(info), encoding="utf-8")
        dl = network.QDownloader(url=self.url, dest_path=self.jar)
        dl._prepare_temp_files()
        dl.total_size = dl.block_size = len(self.content)
        dl.block_count = 1
        dl._init_block_bytes()
        Path(dl.temp_dir, "block_0.tmp").write_bytes(self.content[:8])
        dl._save_download_json()
        dl.cancel(persist=False)
        return dl.task_id

    def assert_installed(self):
        self.wait_for_finish()
        self.assertFalse(self.marker.exists(), self.root.logger.mock_calls)
        self.assertEqual(self.jar.read_bytes(), self.content)
        data = json.loads((self.folder / "BML.json").read_text(encoding="utf-8"))
        self.assertEqual(data["icon_path"], "icon.png")
        self.assertEqual(data["javaPath"], mdtManager.FOLLOW)
        self.invalidate.assert_called_once()

    def test_new_download_does_not_depend_on_dialog(self):
        gameDownload.create_game_download(self.root, "甲", self.url, icon_path="icon.png")
        self.assert_installed()

    def test_duplicate_directory_never_becomes_download(self):
        self.folder.mkdir(parents=True)
        self.jar.write_bytes(b"original")
        with self.assertRaises(FileExistsError):
            gameDownload.create_game_download(self.root, "甲", self.url)
        self.assertEqual(self.jar.read_bytes(), b"original")
        self.assertFalse(self.marker.exists())

    def test_startup_resume_reuses_partial_and_applies_pause(self):
        task_id = self.checkpoint()
        bad = self.folder.parent / "坏记录"
        bad.mkdir()
        (bad / "downloading.json").write_text("[]", encoding="utf-8")
        resume_mdt_downloads(self.root)
        task = network.get_active_tasks()[task_id]
        self.assertTrue(task._is_paused)
        task.resume()
        self.assert_installed()
        self.assertIn((8, len(self.content) - 1), self.requests)
        self.root.logger.warning.assert_called_once()

    def test_manual_resume_finishes_metadata(self):
        gameDownload.continue_pending(self.root, self.checkpoint())
        self.assertFalse(json.loads(self.marker.read_text(encoding="utf-8"))["paused"])
        self.assert_installed()
        self.assertIn((8, len(self.content) - 1), self.requests)

    def test_invalid_payload_does_not_count_as_success(self):
        self.content = b"wrong asset"
        gameDownload.create_game_download(self.root, "甲", self.url)
        self.wait_for_finish()
        self.assertTrue(self.marker.exists())
        self.invalidate.assert_not_called()
        self.root.logger.error.assert_called_once()

    def test_cancellation_releases_job(self):
        task_id = self.checkpoint()
        resume_mdt_downloads(self.root)
        network.get_active_tasks()[task_id].cancel(timeout=2)
        self.wait_for_finish()
        self.invalidate.assert_not_called()
