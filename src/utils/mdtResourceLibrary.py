# -*- coding: utf-8 -*-
"""BML-MdtResourceLibrary 数据源小模块。

只负责：拉根索引、校验/缓存 mdtCore/index.json、按需下载数据文件，
并通过 Qt Signal / 回调通知订阅者。界面不需要自己起定时器。

    lib = resourceLibrary
    token = lib.subscribe("origin.json", cache_path, on_data)
    lib.attach_window(self.window())
    lib.request_sync()

``on_data(filename, payload, changed)`` 在主线程调用。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import time
from pathlib import Path

import requests
from PySide6.QtCore import QEvent, QObject, QTimer, Signal

from src.utils.events import events
from src.utils.path_utils import getPath
from src.utils.qthtimer import QThTimer

ROOT_INDEX = (
    "https://raw.githubusercontent.com/"
    "ch-TinyBook/BML-MdtResourceLibrary/main/index.json"
)
TIMEOUT = 20
CACHE_DIR = Path(getPath("BML/cache/BMLLib"))
TMP_DIR = Path(getPath("BML/.tmp/BMLLib"))

# 全局信号：其他页面/插件不需要拿 resourceLibrary 实例也能订阅。
events.register("resourceLibraryUpdated", Signal(str, object))
events.register("resourceLibrarySynced", Signal())


def _candidates(url: str):
    if url.startswith(("https://raw.githubusercontent.com/", "https://github.com/")):
        yield "https://gh-proxy.com/" + url
    yield url


def _cache_bust(url: str) -> str:
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}t={int(time.time() // 60)}"


def _get_bytes(session: requests.Session, url: str) -> bytes:
    last = None
    for candidate in _candidates(url):
        try:
            resp = session.get(_cache_bust(candidate), timeout=TIMEOUT)
            resp.raise_for_status()
            return resp.content
        except Exception as exc:
            last = exc
    raise last if last is not None else RuntimeError("no url")


def _get_json(session: requests.Session, url: str) -> dict:
    data = json.loads(_get_bytes(session, url).decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("resource index is not an object")
    return data


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def _safe_rel(value: str) -> Path:
    rel = Path(str(value).replace("\\", "/"))
    parts = [p for p in rel.parts if p not in ("", ".", "..", "/")]
    return Path(*parts) if parts else Path()


def _default_path(folder: Path, filename: str) -> Path:
    # 保持 BMLLib/<folder>/<filename> 的结构。
    return CACHE_DIR / folder / _safe_rel(filename)


def _index_entries(data: dict) -> list[dict]:
    """兼容新 entries 格式和旧 folders/files 格式。"""
    entries = data.get("entries")
    if isinstance(entries, list):
        return [e for e in entries if isinstance(e, dict)]

    result = []
    folders = data.get("folders")
    if isinstance(folders, dict):
        for name, item in folders.items():
            if isinstance(name, str) and isinstance(item, dict):
                result.append({
                    "name": name,
                    "type": "index",
                    "url": item.get("index_url"),
                    "sha256": item.get("sha256"),
                    "size": item.get("size"),
                })
    files = data.get("files")
    if isinstance(files, dict):
        for name, item in files.items():
            if isinstance(name, str) and isinstance(item, dict):
                result.append({
                    "name": name,
                    "type": "file",
                    "url": item.get("url"),
                    "sha256": item.get("sha256"),
                    "size": item.get("size"),
                })
    return result


def _read_index(session: requests.Session, url: str, rel: Path,
                expected: str | None, root: bool = False):
    """返回 (index_data, changed)。changed 表示索引文件本身是否更新。"""
    cache = CACHE_DIR / rel / "index.json"
    raw = None
    changed = False
    if not root and isinstance(expected, str) and cache.is_file():
        try:
            local = cache.read_bytes()
            if _sha256(local) == expected.lower():
                raw = local
        except Exception:
            raw = None
    if raw is None:
        try:
            raw = _get_bytes(session, url)
        except Exception:
            return None, False
        if not root and isinstance(expected, str) and _sha256(raw) != expected.lower():
            return None, False
        old = None
        try:
            old = cache.read_bytes()
        except Exception:
            old = None
        changed = raw != old
        _write_atomic(cache, raw)
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        return None, False
    return (data if isinstance(data, dict) else None), changed


def _load_index_tree(session: requests.Session, url: str, rel: Path,
                     expected: str | None = None, root: bool = False,
                     seen: set | None = None):
    """递归遍历索引。返回 ((所在目录, 文件名, entry) 列表, index_changed)。

    第一步只更新/校验 index；file 的哈希校验留给第二阶段。
    """
    if seen is None:
        seen = set()
    data, changed = _read_index(session, url, rel, expected, root=root)
    if data is None:
        return None, False
    key = str(rel).lower()
    if key in seen:
        return [], changed
    seen.add(key)

    result = []
    for entry in _index_entries(data):
        name = entry.get("name")
        if not isinstance(name, str) or not name:
            continue
        typ = str(entry.get("type") or "file").lower()
        if typ == "index":
            child = rel / _safe_rel(name)
            child_url = entry.get("url") or entry.get("index_url")
            if not isinstance(child_url, str):
                continue
            child_items, child_changed = _load_index_tree(
                session, child_url, child, entry.get("sha256"),
                root=False, seen=seen)
            changed = changed or child_changed
            if child_items:
                result.extend(child_items)
        else:
            result.append((rel, name, entry))
    return result, changed


def _payload(raw: bytes):
    """仅用于通知：JSON 能解析就返回对象，否则原样返回字节。"""
    try:
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else raw
    except Exception:
        return raw


def _stage_file(session: requests.Session, target: Path, info: dict,
                stage_root: Path, index: int):
    """下载到 staging；返回 (raw, changed, staged_path)。"""
    url = info.get("url")
    expected = info.get("sha256")
    if not isinstance(url, str) or not isinstance(expected, str):
        return None, False, None
    expected = expected.lower()
    if target.is_file():
        try:
            local = target.read_bytes()
            if _sha256(local) == expected:
                return local, False, None
        except Exception:
            pass

    raw = _get_bytes(session, url)
    if _sha256(raw) != expected:
        return None, False, None
    staged = stage_root / ("%04d" % index) / target.name
    _write_atomic(staged, raw)
    return raw, True, staged


def _commit_staged(items: list[tuple[Path, Path]]) -> None:
    """把所有 staged 文件一次性搬到最终位置。"""
    for staged, target in items:
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(staged, target)


def _sync_file(session: requests.Session, filename: str,
               cache_path: str | Path, info: dict):
    """单文件兼容入口：仍然先 staging，再立即提交。"""
    target = Path(cache_path)
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    stage_root = Path(tempfile.mkdtemp(prefix="stage-", dir=str(TMP_DIR)))
    try:
        raw, changed, staged = _stage_file(session, target, info, stage_root, 0)
        if staged is not None:
            _commit_staged([(staged, target)])
        return raw, changed
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)


def sync_library_file(filename: str, cache_path: str | Path):
    """同步单个文件（保留给脚本/兼容调用；界面用 resourceLibrary）。"""
    session = requests.Session()
    try:
        items, _changed = _load_index_tree(session, ROOT_INDEX, Path(), root=True)
        if not items:
            return None, False
        for _folder, name, info in items:
            if name == filename:
                raw, changed = _sync_file(session, filename, cache_path, info)
                return _payload(raw) if raw is not None else None, changed
        return None, False
    except Exception:
        return None, False
    finally:
        session.close()


class MdtResourceLibrary(QObject):
    fileUpdated = Signal(str, object)
    syncError = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._subs: dict[int, tuple[str, Path, object]] = {}
        self._next_token = 1
        self._timer = QTimer(self)
        self._timer.setInterval(5 * 60 * 1000)
        self._timer.timeout.connect(self.request_sync)
        self._window = None
        self._syncing = False
        self._deferred = False
        self._last_active = time.monotonic()
        self._idle_timeout = 15 * 60
        self._started = False
        self._settings = None

    def bind_settings(self, settings) -> None:
        self._settings = settings

    def _too_soon(self) -> bool:
        settings = self._settings
        if settings is None:
            return False
        cfg = settings.get("resourceLibrary") or {}
        try:
            last = float(cfg.get("lastSync") or 0)
            interval = float(cfg.get("interval") or 300)
        except (TypeError, ValueError):
            return False
        return last > 0 and time.time() - last < interval

    def _mark_sync(self) -> None:
        settings = self._settings
        if settings is None:
            return
        try:
            cfg = settings.setdefault("resourceLibrary", {})
            cfg["lastSync"] = int(time.time())
        except Exception:
            pass

    def subscribe(self, filename: str, cache_path: str | Path, callback=None) -> int:
        token = self._next_token
        self._next_token += 1
        self._subs[token] = (filename, Path(cache_path), callback)
        if not self._started:
            self._started = True
            self._timer.start()
        return token

    def unsubscribe(self, token: int) -> None:
        self._subs.pop(token, None)
        if not self._subs:
            self._timer.stop()
            self._started = False

    def attach_window(self, window) -> None:
        if window is None or window is self._window:
            return
        if self._window is not None:
            try:
                self._window.removeEventFilter(self)
            except Exception:
                pass
        self._window = window
        window.installEventFilter(self)
        self._last_active = time.monotonic()

    def _window_active(self) -> bool:
        win = self._window
        return bool(win is not None and win.isVisible()
                    and not win.isMinimized()
                    and (win.isActiveWindow() or win.hasFocus()))

    def _can_sync(self) -> bool:
        win = self._window
        if win is not None and (not win.isVisible() or win.isMinimized()):
            self._deferred = True
            return False
        if (not self._window_active()
                and time.monotonic() - self._last_active >= self._idle_timeout):
            self._deferred = True
            return False
        return True

    def start(self) -> None:
        """启动器启动时调用：启动全量遍历下载，间隔未到则跳过。"""
        if not self._started:
            self._started = True
            self._timer.start()
        self.request_sync()

    def request_sync(self) -> None:
        if (not self._subs and not self._started) or self._syncing:
            return
        if self._too_soon():
            return
        if not self._can_sync():
            return
        self._syncing = True
        subs = list(self._subs.items())

        def job(event):
            results = []
            session = requests.Session()
            try:
                items, index_changed = _load_index_tree(
                    session, ROOT_INDEX, Path(), root=True)
                if items is None:
                    return None
                # index 没变也继续走第二阶段：逐个校验全部 file 的 sha256。

                # 遍历所有 index 的 file entry；默认保持 BMLLib/<folder>/<file>。
                entries = {}
                targets = {}
                for folder, filename, info in items:
                    key = (str(folder).replace("\\", "/"), filename)
                    entries[key] = info
                    targets[key] = _default_path(folder, filename)
                for _token, (filename, path, _callback) in subs:
                    for key in targets:
                        if key[1] == filename:
                            targets[key] = path
                            break

                TMP_DIR.mkdir(parents=True, exist_ok=True)
                stage_root = Path(tempfile.mkdtemp(prefix="stage-", dir=str(TMP_DIR)))
                staged = []
                try:
                    for idx, (key, target) in enumerate(targets.items()):
                        _folder, filename = key
                        info = entries.get(key)
                        if info is None:
                            continue
                        try:
                            raw, changed, tmp = _stage_file(
                                session, target, info, stage_root, idx)
                        except Exception:
                            staged.clear()
                            return None
                        if raw is None:
                            staged.clear()
                            return None
                        if tmp is not None:
                            staged.append((tmp, target))
                        results.append((filename, raw, changed))
                    # 全部下载并校验成功后才一次性转移，避免缓存目录出现半套文件。
                    _commit_staged(staged)
                except Exception:
                    staged.clear()
                    return None
                finally:
                    shutil.rmtree(stage_root, ignore_errors=True)
            finally:
                session.close()
            return results

        def done(result):
            self._syncing = False
            if not isinstance(result, list):
                self.syncError.emit("resource library sync failed")
                return
            self._mark_sync()
            events.emit("resourceLibrarySynced")

            # 用当前订阅表，而不是本轮开始时的快照：同步期间新开的下载页
            # 也要收到这一轮结果，否则会空等下一次 5 分钟同步。
            by_name: dict[str, list[tuple[int, object]]] = {}
            for token, (filename, _path, callback) in self._subs.items():
                by_name.setdefault(filename, []).append((token, callback))

            for filename, raw, changed in result:
                if not changed:
                    continue
                data = _payload(raw)
                self.fileUpdated.emit(filename, data)
                events.emit("resourceLibraryUpdated", filename, data)
                for token, callback in by_name.get(filename, ()):
                    if token not in self._subs or not callable(callback):
                        continue
                    try:
                        callback(filename, data, changed)
                    except Exception:
                        pass

        QThTimer.task(0, job, result_callback=done, dedicated=True)

    def eventFilter(self, obj, event):
        et = event.type()
        if et in (QEvent.Show, QEvent.WindowActivate, QEvent.FocusIn):
            self._last_active = time.monotonic()
            if self._deferred:
                self._deferred = False
                self._timer.start()
                QTimer.singleShot(0, self.request_sync)
        elif et in (QEvent.Hide, QEvent.WindowDeactivate, QEvent.FocusOut,
                    QEvent.WindowStateChange):
            win = self._window
            if win is not None and (not win.isVisible() or win.isMinimized()):
                self._deferred = True
            if not self._window_active():
                self._last_active = time.monotonic()
        return super().eventFilter(obj, event)


resourceLibrary = MdtResourceLibrary()

__all__ = ["MdtResourceLibrary", "resourceLibrary", "sync_library_file"]
