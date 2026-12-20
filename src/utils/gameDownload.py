# -*- coding: utf-8 -*-
"""游戏下载的生命周期。首次下载、启动恢复和列表续传共用一套完成处理。"""

import json
import os
from pathlib import Path
import time

from PySide6.QtCore import QObject, Slot

from .QDownloader import QDownloader
from .settings import atomic_write_json
from .utils import mdt_dir_of_dest, t


# 弹窗在任务启动时就关闭。由这里保活，直到工作线程真正停止。
_active = set()


class _GameDownload(QObject):
    def __init__(self, root, dl, name):
        super().__init__()
        self.root = root
        self.dl = dl
        self.name = name
        self.folder = Path(dl.dest_path).parent
        dl.error.connect(self._error)
        dl.finished.connect(self._finished)
        # 取消时不会发 finished，且 cancelled 发出后分片可能仍在收尾。
        dl.thread().finished.connect(dl.deleteLater)
        dl.thread().finished.connect(self._stopped)

    @Slot(str)
    def _error(self, message):
        self.root.logger.error(f"[mdt-download:{self.name}] {message}")

    @Slot(bool)
    def _finished(self, ok):
        root = self.root
        if not ok:
            root.logger.error(t(root.langer.get("core.log.error.dlMdtFinishedFail"), self.name))
            return
        marker = self.folder / "downloading.json"
        try:
            info = json.loads(marker.read_text(encoding="utf-8"))
            if not root.mdtManager.isMdtFile(self.name):
                raise ValueError("mdt.jar 无效或缺少 version.properties")
            metadata = self.folder / "BML.json"
            data = json.loads(metadata.read_text(encoding="utf-8")) if metadata.exists() else {}
            data.setdefault("javaPath", root.mdtManager.FOLLOW)
            if info.get("icon_path"):
                data["icon_path"] = info["icon_path"]
            atomic_write_json(metadata, data)
            marker.unlink()
            root.mdtManager.invalidate_cache()
            root.logger.info(t(root.langer.get("core.log.info.dlMdtFinishedOk"), self.name))
        except Exception as exc:
            root.logger.error(t(root.langer.get("core.log.error.dlMdtFinishedCleanErr"),
                                self.name, repr(exc)))

    @Slot()
    def _stopped(self):
        _active.discard(self)
        self.deleteLater()

    def start(self, paused=False):
        _active.add(self)
        try:
            if paused:
                self.dl.pause()
            self.dl.start()
        except Exception:
            _active.discard(self)
            raise


def create_game_download(root, name, url, *, repo=None, icon_path=None, release_time=None):
    """独占新目录。名称校验与确认之间若出现同名实例，不写入已有目录。"""
    if not url or root.mdtManager.check_name(name):
        raise ValueError("下载地址或实例名无效")
    folder = Path(root.mdtManager.base_dir) / name
    dest = str(folder / "mdt.jar")
    info = {
        "id": QDownloader.task_id_for(dest)[:8], "name": name, "title": name,
        "url": url, "dest": dest, "repo": repo, "icon_path": icon_path,
        "time": release_time, "created_at": int(time.time()),
    }
    folder.mkdir(parents=True, exist_ok=False)
    try:
        atomic_write_json(folder / "downloading.json", info)
    except Exception:
        # 只尝试移除本次创建的空目录。
        try:
            folder.rmdir()
        except OSError:
            pass
        raise
    dl = QDownloader(url=url, dest_path=dest, num_threads=4, chunk_size_mb=4, title=name)
    _GameDownload(root, dl, name).start()


def resume_game_download(root, name, info, *, manual=False):
    """以当前实例目录为准，兼容搬家和旧记录的混合路径分隔符。"""
    if not isinstance(info, dict) or not isinstance(info.get("url"), str) or not info["url"]:
        raise ValueError("下载记录缺少 URL")
    folder = Path(root.mdtManager.base_dir) / name
    dest = str(folder / "mdt.jar")
    task_id = QDownloader.task_id_for(dest)
    if task_id in QDownloader.get_active_tasks():
        return False
    if info.get("dest") != dest or (manual and info.get("paused")):
        info = dict(info, dest=dest, id=task_id[:8], updated_at=int(time.time()))
        if manual:
            info["paused"] = False
        atomic_write_json(folder / "downloading.json", info)
    try:
        dl = QDownloader.continue_task(task_id, auto_start=False)
    except (FileNotFoundError, KeyError, ValueError):
        dl = QDownloader(url=info["url"], dest_path=dest, num_threads=4,
                         chunk_size_mb=4, title=info.get("title") or name)
    _GameDownload(root, dl, name).start(paused=bool(info.get("paused")))
    return True


def continue_pending(root, task_id):
    """列表中的 Java 等非游戏任务仍走下载器的通用续传。"""
    pending = QDownloader.get_pending_tasks().get(task_id, {})
    dest = pending.get("dest_path")
    folder = mdt_dir_of_dest(dest) if dest and os.path.basename(dest) == "mdt.jar" else ""
    if not folder:
        QDownloader.continue_task(task_id)
        return
    marker = Path(folder) / "downloading.json"
    info = json.loads(marker.read_text(encoding="utf-8"))
    resume_game_download(root, os.path.basename(folder), info, manual=True)
