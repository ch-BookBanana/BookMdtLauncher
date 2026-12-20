"""用内存响应运行真实分块、断点恢复及工作线程，不访问网络。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from src.utils import QDownloader as module

QDownloader = module.QDownloader
URL = "https://example.invalid/game.jar"


class Response:
    def __init__(self, data, start, end, size, status=206):
        self.status_code = status
        self.headers = {"content-range": f"bytes {start}-{end}/{size}"}
        self.data = data

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size):
        yield self.data

    def close(self):
        pass


class DownloaderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["test", "-platform", "offscreen"])

    def setUp(self):
        folder = TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(folder.cleanup)
        self.dest = Path(folder.name) / "游戏" / "mdt.jar"
        self.enterContext(patch.object(module, "TMP_PATH", folder.name))
        self.enterContext(patch.object(module, "_detect_system_proxy", return_value=None))
        self.enterContext(patch.object(module, "_interruptible_sleep"))
        self.request = self.enterContext(patch.object(module, "_ssl_retry_request"))
        self.payload = b"abcdefghij"
        self.ranges = []
        self.request.side_effect = self.respond

    def respond(self, session, method, url, *, headers, **kwargs):
        start, end = map(int, headers["Range"].removeprefix("bytes=").split("-"))
        self.ranges.append((start, end))
        return Response(self.payload[start:end+1], start, end, len(self.payload))

    def task(self, threads=1):
        dl = QDownloader(url=URL, dest_path=self.dest, num_threads=threads)
        dl.chunk_size = 4  # 用字节级小分块覆盖尾块、重试和非默认块大小
        return dl

    def run_task(self, dl, expected=True):
        results = []
        errors = []
        dl.finished.connect(results.append, Qt.DirectConnection)
        dl.cancelled.connect(lambda: results.append("cancelled"), Qt.DirectConnection)
        dl.error.connect(errors.append, Qt.DirectConnection)
        dl.start()
        self.assertTrue(dl.wait_thread(5000), "下载线程未退出")
        self.assertEqual(results, [expected], errors)
        self.assertNotIn(dl.task_id, QDownloader.get_active_tasks())
        if expected is True:
            self.assertEqual(self.dest.read_bytes(), self.payload)
        else:
            self.assertFalse(self.dest.exists())

    def test_retry_appends_only_missing_bytes(self):
        def interrupted(*args, **kwargs):
            response = self.respond(*args, **kwargs)
            if self.ranges[-1] == (0, 3):
                response.data = response.data[:2]
            return response

        self.request.side_effect = interrupted
        self.run_task(self.task())
        self.assertEqual(self.ranges, [(0, 0), (0, 3), (2, 3), (4, 7), (8, 9)])

    def checkpoint(self, *, snapshot_only=False):
        dl = self.task()
        dl._prepare_temp_files()
        dl.block_size, dl.block_count, dl.total_size = 4, 3, len(self.payload)
        Path(dl.temp_dir, "block_0.tmp").write_bytes(self.payload[:4])
        Path(dl.temp_dir, "block_1.tmp").write_bytes(self.payload[4:6])
        dl.completed_blocks = {0}
        dl._init_block_bytes()
        dl._save_download_json()
        if not snapshot_only:
            dl._save_state()
        dl.cancel(persist=False)
        return dl.task_id

    def test_continue_preserves_block_boundaries(self):
        for snapshot_only in (True, False):
            with self.subTest(snapshot_only=snapshot_only):
                self.ranges.clear()
                task_id = self.checkpoint(snapshot_only=snapshot_only)
                dl = QDownloader.continue_task(task_id, num_threads=1, auto_start=False)
                self.assertEqual(self.ranges, [])
                self.run_task(dl)
                self.assertEqual(self.ranges, [(0, 0), (6, 7), (8, 9)])
                self.dest.unlink()

    def test_invalid_record_rejected_before_registration(self):
        task_id = self.checkpoint()
        folder = Path(module.TMP_PATH, task_id)
        state = folder / "state.json"
        snapshot = folder / "download.json"
        original = json.loads(state.read_text(encoding="utf-8"))
        snapshot.unlink()
        for change in ({"dest_path": str(self.dest.with_name("other.jar"))},
                       {"url": ""}, {"url": "bad URL"}, {"block_size": 0}):
            with self.subTest(change=change):
                state.write_text(json.dumps(original | change, ensure_ascii=False), encoding="utf-8")
                with self.assertRaises(ValueError):
                    QDownloader.continue_task(task_id, auto_start=False)
                self.assertEqual(QDownloader.get_active_tasks(), {})

    def test_changed_remote_size_discards_incompatible_blocks(self):
        task_id = self.checkpoint()
        self.payload = b"abcdefghij".upper() + b"!"
        self.run_task(QDownloader.continue_task(task_id, auto_start=False))
        self.assertIn((0, 3), self.ranges)
        self.assertIn((4, 7), self.ranges)

    def test_oversized_local_block_is_replaced(self):
        self.checkpoint()
        dl = self.task()
        Path(dl.temp_dir, "block_0.tmp").write_bytes(b"wrong")
        self.run_task(dl)
        self.assertIn((0, 3), self.ranges)

    def test_invalid_partial_responses_are_not_published(self):
        for fault in ("full", "offset", "overflow"):
            with self.subTest(fault=fault):
                def broken(*args, **kwargs):
                    response = self.respond(*args, **kwargs)
                    if self.ranges[-1] != (0, 0):
                        if fault == "full":
                            response.status_code, response.data = 200, self.payload
                        if fault == "offset":
                            response.headers["content-range"] = "bytes 1-4/10"
                        if fault == "overflow":
                            response.data += b"!"
                    return response

                self.request.side_effect = broken
                dl = self.task()
                self.run_task(dl, expected=False)
                dl.cancel()

    def test_paths_with_mixed_separators_resolve_to_same_task(self):
        dl = self.task()
        self.addCleanup(dl.cancel)
        self.assertEqual(dl.task_id, QDownloader.task_id_for(self.dest.as_posix()))

    def test_cancel_as_last_block_completes_exits_thread(self):
        dl = self.task()
        dl.chunk_size = len(self.payload)

        wait = module.wait

        def cancel_after_wait(*args, **kwargs):
            result = wait(*args, **kwargs)
            # QThread 刚拿到最后一块的结果，此时另一个线程发出取消请求。
            caller = Thread(target=dl.cancel, kwargs={"timeout": 0})
            caller.start()
            caller.join()
            return result

        with patch.object(module, "wait", cancel_after_wait):
            self.run_task(dl, expected="cancelled")

    def test_failure_stops_other_workers_before_finished(self):
        dl = self.task(threads=2)
        dl.chunk_size = 5
        started, stopped = Event(), Event()

        def worker(session, index):
            if index == 0:
                started.wait(2)
                raise ValueError("模拟分块失败")
            started.set()
            if dl._cancel_event.wait(3):
                stopped.set()
            return False

        states = []
        dl.finished.connect(lambda ok: states.append(stopped.is_set()), Qt.DirectConnection)
        with patch.object(dl, "_download_block", worker):
            self.run_task(dl, expected=False)
        self.assertEqual(states, [True])

    def test_single_block_allows_whole_file_response(self):
        dl = self.task()
        dl.chunk_size = len(self.payload)

        def complete(*args, **kwargs):
            response = self.respond(*args, **kwargs)
            if self.ranges[-1] == (0, len(self.payload) - 1):
                response.status_code = 200
            return response

        self.request.side_effect = complete
        self.run_task(dl)
