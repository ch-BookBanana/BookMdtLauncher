# -*- coding: utf-8 -*-
"""
Copyright (C) 2026 BookBanana
This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program.  If not, see <http://www.gnu.org/licenses/>.
"""

"""
QDownloader 模块文档说明
========================

本模块提供了一个支持多线程、断点续传和代理配置的文件下载器类。
它基于 PySide6 的信号槽机制设计，适合在 GUI 应用程序中异步执行下载任务。

主要特性:
1. **多线程下载**: 支持将文件分块，使用线程池并行下载，提高大文件下载速度。
2. **断点续传**: 自动保存下载状态到本地 JSON 文件，意外中断后可从上次进度恢复。
3. **代理支持**: 未手动指定代理时，自动检测系统代理（加速器/VPN），也兼容环境变量代理（HTTP_PROXY / HTTPS_PROXY）。
4. **原子性写入**: 下载完成后先合并到临时文件，再原子性移动到目标路径，避免产生损坏的目标文件。
5. **暂停/恢复/取消**: 提供完整的生命周期控制接口（暂停后可随时恢复，取消则清理并放弃）。

使用示例:
    downloader = QDownloader(
        url="https://example.com/largefile.zip",
        dest_path="./downloads/largefile.zip",
        num_threads=4,
        chunk_size_mb=2
    )
    
    # 连接信号
    downloader.progress.connect(lambda current, total: print(f"Progress: {current}/{total}"))
    downloader.finished.connect(lambda success: print("Download finished" if success else "Download failed"))
    downloader.error.connect(lambda err: print(f"Error: {err}"))
    
    # 开始下载
    downloader.start()

注意事项:
- 请确保目标路径所在的目录具有写入权限。
- 未手动指定代理时，会自动检测系统代理（环境变量或 Windows 系统代理设置），加速器开启后即可自动生效。
- 如果服务器不支持 'Accept-Ranges: bytes'，下载将失败。

最后，感谢d老师！
"""


import os
import sys
import json
import time
import hashlib
import shutil
import socket
import threading
from threading import Lock
from concurrent.futures import ThreadPoolExecutor, wait
from urllib.parse import urlsplit

import requests
from PySide6.QtCore import QObject, QThread, Qt, Signal

from .path_utils import getPath


# 默认 User-Agent：统一使用下载工具 UA（curl 风格）。
# 部分站点按 UA 做反爬白名单，python-requests / 浏览器 UA 会被 403，
# 下载工具 UA 可正常放行；对 GitHub 等其他源无副作用。
_DEFAULT_USER_AGENT = "curl/8.5.0"


# ==================== SSL 证书验证容错 ====================
# Watt Toolkit（Steam++）等加速器会注入自签根证书，Python 的 certifi 不信任，
# 导致 SSLError: CERTIFICATE_VERIFY_FAILED。默认走证书验证（安全），
# 遇 SSLError 自动降级为 verify=False 重试一次并抑制 InsecureRequestWarning。
def _ssl_retry_request(sess, method, url, **kwargs):
    """带 SSL 降级重试的请求。正常环境走证书验证，证书异常时降级 verify=False。"""
    try:
        return getattr(sess, method)(url, **kwargs)
    except requests.exceptions.SSLError:
        try:
            import warnings
            from urllib3.exceptions import InsecureRequestWarning
            warnings.simplefilter("ignore", InsecureRequestWarning)
        except Exception:
            pass
        kwargs["verify"] = False
        return getattr(sess, method)(url, **kwargs)


# ==================== 1. 系统代理检测（支持加速器/VPN） ====================
def _detect_system_proxy():
    """
    自动检测系统代理，用于支持加速器（Clash、v2rayN 等）。
    优先级: 环境变量 (HTTPS_PROXY/HTTP_PROXY) > Windows 系统代理设置（注册表）。
    返回代理字符串（如 http://127.0.0.1:7890），未检测到时返回 None。
    """
    # 1. 环境变量（requests 的 trust_env 也会读取，这里优先显式获取）
    for var in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        val = os.environ.get(var)
        if val:
            return val

    # 2. Windows 系统代理（加速器开启后通常会自动写入注册表）
    if sys.platform == "win32":
        try:
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
            )
            try:
                proxy_enable, _ = winreg.QueryValueEx(key, "ProxyEnable")
            except OSError:
                return None
            if not proxy_enable:
                return None
            proxy_server, _ = winreg.QueryValueEx(key, "ProxyServer")
            if not proxy_server:
                return None
            # 可能包含多协议配置，如 "http=127.0.0.1:7890;https=127.0.0.1:7890"
            if "=" in proxy_server:
                for part in proxy_server.split(";"):
                    if part.lower().startswith("https="):
                        return part.split("=", 1)[1]
                return proxy_server.split(";")[0].split("=", 1)[-1]
            return proxy_server
        except Exception:
            return None

    return None


# ==================== 2. 全局任务注册表（防重复） ====================
_TASK_REGISTRY = {}
_REGISTRY_LOCK = Lock()

TMP_PATH = getPath(os.path.join("BML", ".tmp", "QDownloader"))

# 用户点了取消、但工作线程还没停下来的标记文件（放在各自的临时任务目录里）。
#
# 为什么需要它：cancel() 只能等线程自己退出，线程要是正卡在 _prepare 的
# 网络请求里（连不上的 GitHub），8 秒根本等不回来 —— 真实日志里那一串
# 「下载线程仍在网络请求中，未能及时停止」就是这种。此时临时目录还在，
# 光看磁盘分不出「下到一半」和「已经取消」，重启后扫描照样把它列成待续传、
# 甚至按 downloading.json 再下一遍。标记文件是跨进程的唯一凭据：
# 扫描时跳过、启动时连目录一起删（见 clean_cancelled_tasks）。
CANCELLED_FLAG = "cancelled.flag"

# 全局退出标志：应用退出时置位，工作线程据此快速结束网络请求
_ABORT_EVENT = threading.Event()


def _interruptible_sleep(seconds, stop_event=None):
    """休眠一段时间，可被提前唤醒（替代 time.sleep，避免退避期卡住取消/退出）。

    直接等 Event：置位即返回，不等满、也不轮询。两个来源：
    - 不传 stop_event：等全局退出标志 _ABORT_EVENT（整进程停机）；
    - 传任务的 self._cancel_event：用户点取消时置位，工作线程立刻从
      2**attempt 的退避里醒来 —— 否则最长要空等 16 秒，界面上早点了取消、
      线程却还在睡，看起来就是「取消不掉」。
    """
    (stop_event or _ABORT_EVENT).wait(seconds)


def shutdown_all(timeout=5):
    """停止所有活动下载任务（应用退出时调用）。

    置位全局退出标志 → 逐个让任务停下（有界等待）→ 等待注册表清空。
    注意用 persist=False：关掉启动器只是停机，不是「放弃下载」——
    临时文件与断点状态留着，下次启动接着下（mdt 任务由 downloading.json 拉起）。
    若有线程仍在网络请求中未能及时退出，由进程退出兜底处理。
    """
    _ABORT_EVENT.set()
    with _REGISTRY_LOCK:
        tasks = list(_TASK_REGISTRY.values())
    deadline = time.time() + timeout
    for task in tasks:
        try:
            task.cancel(timeout=3, persist=False)
        except Exception:
            pass
    while time.time() < deadline:
        with _REGISTRY_LOCK:
            alive = bool(_TASK_REGISTRY)
        if not alive:
            break
        time.sleep(0.05)

def get_active_task(task_id):
    with _REGISTRY_LOCK:
        return _TASK_REGISTRY.get(task_id)

def get_active_tasks():
    """返回所有活动任务的快照。

    返回: {task_id: QDownloader实例}
    （运行中 + 暂停中，均已注册到路由表）
    """
    with _REGISTRY_LOCK:
        return dict(_TASK_REGISTRY)

def register_task(task_id, instance):
    with _REGISTRY_LOCK:
        if task_id in _TASK_REGISTRY:
            raise RuntimeError(f"任务 {task_id} 已在运行中，不能重复创建")
        _TASK_REGISTRY[task_id] = instance

def unregister_task(task_id, instance=None):
    with _REGISTRY_LOCK:
        if instance is None or _TASK_REGISTRY.get(task_id) is instance:
            _TASK_REGISTRY.pop(task_id, None)


def _read_json(path):
    """读一个 json 文件；读不到、坏掉、不是对象都返回 None（不抛）。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _state_from_download(d):
    """用 download.json 重建一份等价于 state.json 的状态；字段不够就返回 None。

    为什么要这条兜底：state.json 每完成 10 个块才写一次（_save_state_if_needed），
    所以「下到一半被关掉/取消」的任务常常只有 download.json。只认 state.json
    的话，这些任务在下载列表里既不显示、也就删不掉，而启动时又会按
    downloading.json 自动续传 —— 用户看到的就是「取消不掉、删不了、每次开
    都自己下」。download.json 里块状态、块大小、目标路径、源都在，够重建。
    """
    if not isinstance(d, dict):
        return None
    try:
        total = int(d.get("total_size") or 0)
        block_size = int(d.get("block_size") or 0)
    except (TypeError, ValueError):
        return None
    if total <= 0 or block_size <= 0:
        return None
    blocks = d.get("blocks") or []
    done = []
    for i, b in enumerate(blocks):
        try:
            if int((b or {}).get("p", 0)) >= 100:
                done.append(i)
        except (TypeError, ValueError, AttributeError):
            pass
    urls = d.get("urls") or ([d["url"]] if d.get("url") else [])
    if not isinstance(urls, list):
        return None
    return {
        "total_size": total,
        "block_count": int(d.get("block_count") or len(blocks)),
        "block_size": block_size,
        "completed_blocks": done,
        "url": urls[0] if urls else "",
        "urls": urls,
        "dest_path": d.get("dest_path", "") or "",
        "title": d.get("title", "") or "",
    }


# ==================== 3. 下载器主类 ====================
class QDownloader(QObject):
    """
    多线程断点续传下载器（全程运行在子线程 QThread 中，外部只能通过信号槽交互）

    信号：
        started()                    - 下载开始
        finished(bool)               - 下载完成（True 成功 / False 失败）
        cancelled()                  - 下载被取消（与失败区分，不再发射 finished）
        progress(done, total)        - 总体进度（已下载字节量, 总字节）
        thread_progress(id, idx, %)  - 单块进度
        source_selected(str)         - 多源竞速后选定的下载源 URL
        source_probed(str, float)    - 单个源的测速结果 (URL, 字节/秒)，不可用为 -1.0
        error(str)                   - 错误信息

    多源竞速：
        传入 urls 列表时，启动前并发对每个源进行 5 秒或 8MB 的限时测速
        （每个源先到先停），选择速度最高的源作为实际下载地址，
        通过 source_selected 信号通知；各源测速结果通过 source_probed 上报，
        便于日志区分"源不可用"与"源太慢"。

    任务信息：
        运行时在 tmp 目录目标任务文件夹（BML/.tmp/QDownloader/<task_id>/）
        下写入 download.json：块数量、每块状态
        （p: 100 完成 / 1~99 未完成百分比 / 0 未开始）与已下载字节（b），
        以及总进度 done_bytes，供界面展示与下次续传使用。

    进度汇总：
        下载线程每 1 秒遍历各分线程实时更新的已下载字节量，
        汇总为总进度发射 progress 信号；get_progress() 返回字节进度。
    """
    started = Signal()
    finished = Signal(bool)
    cancelled = Signal()
    progress = Signal(int, int)
    thread_progress = Signal(int, int, int)
    source_selected = Signal(str)
    source_probed = Signal(str, float)      # 竞速测速结果 (url, 字节/秒)，不可用源为 -1.0
    error = Signal(str)
    cancel_allowed_changed = Signal(bool)   # 允许取消状态变化
    pause_allowed_changed = Signal(bool)    # 允许暂停状态变化
    paused_changed = Signal(bool)           # 实际暂停状态变化（True=已暂停 / False=已恢复）

    # ---------- 初始化 ----------
    def __init__(self, url=None, urls=None, dest_path=None, num_threads=4, chunk_size_mb=2, headers=None, proxy=None, cancel_allowed=True, pause_allowed=True, title=None, owner=None, state_dir=None):
        super().__init__()
        # 支持单源（url）与多源（urls 列表，启动时竞速选优）
        if urls:
            self.urls = [u for u in urls if u]
        elif isinstance(url, (list, tuple)):
            self.urls = [u for u in url if u]
        else:
            self.urls = [url] if url else []
        self.url = self.urls[0] if len(self.urls) == 1 else None   # 多源时竞速后确定
        self.dest_path = os.path.abspath(dest_path) if dest_path else None
        self.title = title or ""        # 显示名称（下载列表直接展示，而非文件名）
        self.owner = owner            # 谁发起的（插件 id / core）—— 卸载收尾时按它找
        self.state_dir = state_dir    # 断点续传状态放哪；None = 宿主的 BML/.tmp/QDownloader
        self.num_threads = max(1, min(num_threads, 8))
        self.chunk_size = chunk_size_mb * 1024 * 1024
        self.headers = headers or {}
        # 未显式指定代理时，自动检测系统代理（加速器/VPN）
        self.proxy = proxy if proxy else _detect_system_proxy()

        # 内部状态
        self.total_size = 0
        self.block_count = 0
        self.block_size = 0
        self.completed_blocks = set()
        self._block_bytes = []             # 每块已下载字节量（分线程写入，主下载线程汇总）
        self._block_bytes_lock = Lock()
        self._lock = Lock()
        self._save_counter = 0
        self._json_save_counter = 0
        self._is_paused = False
        self._is_cancelled = False
        self._user_cancelled = False   # 用户主动取消（区别于退出时的停机，见 cancel）
        self._is_running = False
        self._cancel_allowed = bool(cancel_allowed)
        self._pause_allowed = bool(pause_allowed)
        self._pause_event = threading.Event()
        self._pause_event.set()   # 默认未暂停
        # 取消即置位：用来立刻唤醒「重试退避」里的等待（见 _interruptible_sleep）。
        # 与 _ABORT_EVENT 分工 —— 那个管整进程退出，这个管单个任务的取消。
        self._cancel_event = threading.Event()

        # 停滞监控（供诊断/看门狗）
        self._watch_tick = 0               # 主下载线程轮询次数
        self._stall_checks = 0             # 停滞检测计数
        self._last_activity = time.monotonic()
        self._active_responses = {}        # {block_idx: response} 进行中的网络响应

        # 任务ID（由目标路径哈希生成）
        self.task_id = None
        self.temp_root = None
        self.temp_dir = None
        self.state_file = None
        self.merged_temp = None

        if self.dest_path:
            self._init_task_id()

        # 内部线程：run/下载逻辑只在子线程执行，外部只能通过信号槽交互
        self._thread = QThread()
        self.moveToThread(self._thread)
        self._thread.started.connect(self._run)
        # finished / cancelled 均需退出线程并注销任务。
        # quit 用 DirectConnection：信号在下载线程发射，若默认 AutoConnection 会
        # 排队到主线程事件循环，而持有方可能在主线程阻塞等待本线程退出（wait），
        # 导致 quit 永远处理不到、线程无法退出，随后销毁运行中的 QThread 崩溃。
        # QThread::quit 线程安全，可在任意线程直接调用。
        # 删除对象统一由持有方（JavaDownloadFlow）在 wait_thread 确保线程退出后执行。
        self.finished.connect(self._thread.quit, Qt.DirectConnection)
        self.cancelled.connect(self._thread.quit, Qt.DirectConnection)
        # 始终等线程和分片全部退出后再释放 task_id，避免重试时两批任务写同一块。
        self._thread.finished.connect(self._on_thread_finished, Qt.DirectConnection)

    def _on_thread_finished(self):
        """内部线程彻底退出：这时才把任务从路由表摘掉（见 __init__ 里的说明）。"""
        if self.task_id:
            unregister_task(self.task_id, self)

    @staticmethod
    def task_id_for(dest_path):
        """所有入口统一用绝对路径，兼容 Windows 下混用的路径分隔符。"""
        return hashlib.md5(os.path.abspath(dest_path).encode("utf-8")).hexdigest()

    def _init_task_id(self):
        """根据目标路径生成任务ID，并创建对应的临时目录结构"""
        if not self.dest_path:
            return
        self.task_id = self.task_id_for(self.dest_path)
        _root = self.state_dir or TMP_PATH
        os.makedirs(_root, exist_ok=True)
        self.temp_root = os.path.join(_root, self.task_id)
        self.temp_dir = self.temp_root
        self.state_file = os.path.join(self.temp_root, "state.json")
        self.merged_temp = os.path.join(self.temp_root, os.path.basename(self.dest_path))
        # 自动注册到路由表
        register_task(self.task_id, self)

    # ---------- 公共接口 ----------
    def set(self, **kwargs):
        """手动配置下载参数（链式调用），运行中拒绝修改"""
        if self._is_running:
            raise RuntimeError("任务正在运行，无法修改配置")
        if 'url' in kwargs:
            self.url = kwargs['url']
        if 'dest_path' in kwargs:
            # 注销旧任务，重新初始化
            if self.task_id:
                unregister_task(self.task_id, self)
            self.dest_path = os.path.abspath(kwargs['dest_path'])
            self._init_task_id()   # 重新生成ID并注册
        if 'num_threads' in kwargs:
            self.num_threads = max(1, min(kwargs['num_threads'], 8))
        if 'headers' in kwargs:
            self.headers = kwargs['headers']
        if 'proxy' in kwargs:
            self.proxy = kwargs['proxy'] if kwargs['proxy'] else _detect_system_proxy()
        if 'title' in kwargs:
            self.title = kwargs['title'] or ""
        return self

    def start(self):
        """启动下载（非阻塞）"""
        if self._is_running:
            return
        if not self.dest_path:
            self.error.emit("未设置目标路径")
            return
        # 多源模式允许 url 暂为 None：启动后在子线程中竞速确定
        if not self.url and not self.urls:
            self.error.emit("未设置下载链接")
            return
        if not self._thread.isRunning():
            self._thread.start()

    def pause(self):
        """暂停下载（线程在安全点等待，可 resume 恢复）"""
        if self._cancel_event.is_set():
            return
        self._is_paused = True
        self._pause_event.clear()
        self.paused_changed.emit(True)

    def resume(self):
        """恢复暂停的下载"""
        self._is_paused = False
        self._pause_event.set()
        self.paused_changed.emit(False)

    # ---------- 允许状态（UI 据此显示/隐藏 暂停/取消 操作） ----------
    @property
    def cancel_allowed(self):
        """是否允许取消该任务（False 时界面隐藏取消按钮）。"""
        return self._cancel_allowed

    @property
    def pause_allowed(self):
        """是否允许暂停/继续该任务（False 时界面隐藏暂停按钮）。"""
        return self._pause_allowed

    def set_cancel_allowed(self, allowed):
        """设置是否允许取消，变化时发射 cancel_allowed_changed 信号。"""
        allowed = bool(allowed)
        if allowed != self._cancel_allowed:
            self._cancel_allowed = allowed
            self.cancel_allowed_changed.emit(allowed)

    def set_pause_allowed(self, allowed):
        """设置是否允许暂停/继续，变化时发射 pause_allowed_changed 信号。"""
        allowed = bool(allowed)
        if allowed != self._pause_allowed:
            self._pause_allowed = allowed
            self.pause_allowed_changed.emit(allowed)

    def cancel(self, timeout=None, persist=True):
        """取消下载并清理临时文件（不可恢复）。

        timeout: 等待工作线程退出的**秒数**；None 表示无限等待。
        persist: 是否把「这个任务作废」落盘。
            True  —— 用户主动取消：写取消标记、删临时文件，重启不再续传。
            False —— 应用退出时的停机：只让线程停下，临时文件与状态原样保留，
                     下次启动照常续传（关掉启动器不等于放弃下载）。

        返回线程是否已退出。分片线程通常会被直接打断（见 _interrupt_inflight），
        因此绝大多数情况下这里是 True；返回 False 说明线程还卡在某个请求里
        （最典型的是 _prepare 拿响应头，那条连接没有可 shutdown 的 socket），
        临时文件原样保留，等它自己超时退出后再由 _run 的 finally 收尾。

        注意：**取消这件事本身已经生效**，与返回值无关 —— _is_cancelled 已置位、
        取消标记已落盘（见 CANCELLED_FLAG）。返回值只说明「现在能不能立刻删
        目标目录/临时文件」，不再代表「取消成功没有」。
        """
        self._is_cancelled = True
        self._cancel_event.set()   # 唤醒正在退避重试的线程（不等满 2**attempt）
        self._pause_event.set()    # 唤醒暂停等待中的线程，使其退出
        if persist:
            self._user_cancelled = True
            # 标记先落盘，再去打断网络读：线程可能卡在 _prepare（连不上的源），
            # 8 秒也停不下来，那时目录和状态都还在，只有这个标记能告诉下次启动
            # 「这条不是待续传，是用户取消的」。
            self._mark_cancelled()
        # 打断在途网络读：不这么做的话，分片线程要一直阻塞到读超时（60 秒）
        # 才看得到取消标志，cancel() 也就跟着卡同样久。
        self._interrupt_inflight()
        stopped = True
        if self._thread.isRunning():
            # QThread.wait 收的是毫秒，而本方法的 timeout 是秒。直接把它传进去
            # 就是「等 8 毫秒」—— 取消立刻判超时返回 False，调用方以为失败，
            # 实际线程还在一路把块写完（真实日志里那两条「未能及时停止」）。
            if timeout is None:
                stopped = self._thread.wait()
            else:
                stopped = self._thread.wait(max(0, int(timeout * 1000)))
        if stopped and persist:
            self._cleanup(keep_state=False)
        # 线程没停下来就先别从路由表里摘：摘了界面上这张卡会直接消失，而它
        # 仍在往同一个 task_id 的临时目录里写块。紧接着重下一次同一个目标会
        # 复用这个 id，两批数据就写进同一批分块文件了。运行中的任务由
        # _on_thread_finished 注销，这里也处理尚未启动的任务。
        if not self._thread.isRunning():
            unregister_task(self.task_id, self)
        return stopped

    def _mark_cancelled(self):
        """把「已取消」写进临时任务目录（best effort，失败不影响取消本身）。

        目录可能还不存在（卡在 _prepare 时 _prepare_temp_files 还没跑），
        这里一并建出来 —— 空目录没有 state.json / download.json，扫描本来就
        不会把它当任务，删目录时也不会漏。
        """
        if not self.temp_root:
            return
        try:
            os.makedirs(self.temp_root, exist_ok=True)
            with open(os.path.join(self.temp_root, CANCELLED_FLAG), "w",
                      encoding="utf-8") as f:
                f.write("%d\n" % int(time.time()))
        except OSError:
            pass

    def _interrupt_inflight(self):
        """打断所有进行中的网络读，让阻塞在 recv 上的分片线程立刻返回。

        为什么不用 resp.close()：socket.close() 只是把引用计数减一，内核里
        已经阻塞的 recv 不会因此返回，要等对端发数据或读超时（实测 60 秒）。
        必须 shutdown(SHUT_RDWR)，内核才会中断这个读并让 recv 立刻拿到 EOF。

        副作用是安全的：被打断的分片会收到 ChunkedEncodingError（已在
        _download_block 的 except 里），重试前会看到 _is_cancelled 而直接
        返回 False，不会误判成下载失败。

        socket 的取法（resp.raw._fp.fp.raw._sock）不是 requests / urllib3 的
        公开 API，版本升级可能变。所以这里层层兜住：取不到就跳过，退回
        「等读超时」的旧行为，不会崩，也不会影响那些已经正常结束的响应。
        """
        with self._lock:
            resps = list(self._active_responses.values())
        for resp in resps:
            try:
                sock = resp.raw._fp.fp.raw._sock
            except Exception:
                continue
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            except Exception:
                pass

    def wait_thread(self, timeout=None):
        """等待内部下载线程完全退出（返回是否已退出）。

        timeout 是**毫秒**（与 QThread.wait 同单位，调用方传 5000 = 5 秒）；
        None 表示一直等。注意 cancel() 的 timeout 是秒，两者别混。

        在释放/删除本对象前调用，确保 QThread 不再运行，
        避免销毁运行中的线程导致 Qt 致命崩溃。
        """
        t = self._thread
        if t is not None and t.isRunning():
            return t.wait() if timeout is None else t.wait(max(0, int(timeout)))
        return True

    def __del__(self):
        """兜底：对象被 GC 时若线程仍在运行，先等待其退出再销毁。

        在线程内被 GC（引用计数归零恰好发生在下载线程收尾的那一句）时不等待，
        否则就是线程等自己，Qt 会报 QThread::wait: Thread tried to wait on itself，
        线程局部存储也会报 destroyed before end of thread。
        """
        try:
            t = getattr(self, "_thread", None)
            if t is None or not t.isRunning():
                return
            if t is QThread.currentThread():
                return
            t.wait(3000)
        except Exception:
            pass

    def get_progress(self):
        """获取总进度（已下载字节量, 总字节）。"""
        with self._block_bytes_lock:
            done = sum(self._block_bytes)
        return min(done, self.total_size), self.total_size

    # ---------- 字节进度与任务信息 ----------
    def _init_block_bytes(self):
        """初始化每块已下载字节：从临时块文件实际大小 + 已完成块推断。"""
        with self._block_bytes_lock:
            self._block_bytes = [0] * self.block_count
        for i in range(self.block_count):
            tmp = os.path.join(self.temp_dir, f"block_{i}.tmp")
            if os.path.isfile(tmp):
                try:
                    size = os.path.getsize(tmp)
                except OSError:
                    size = 0
                with self._block_bytes_lock:
                    self._block_bytes[i] = size
        with self._lock:
            completed = list(self.completed_blocks)
        for i in completed:
            if 0 <= i < self.block_count:
                with self._block_bytes_lock:
                    self._block_bytes[i] = self._block_size_of(i)

    def _emit_progress(self):
        """汇总各分线程的已下载字节量并发射总进度信号。"""
        with self._block_bytes_lock:
            done = sum(self._block_bytes)
        self.progress.emit(min(done, self.total_size), self.total_size)

    def _save_download_json(self):
        """把任务信息写入 tmp 目标任务文件夹下的 download.json。

        块状态 p：100 完成 / 1~99 未完成（百分比）/ 0 未开始；b 为该块已下载字节。
        """
        try:
            with self._block_bytes_lock:
                block_bytes = list(self._block_bytes)
            with self._lock:
                completed = set(self.completed_blocks)
            blocks = []
            done_total = 0
            for i in range(self.block_count):
                b = block_bytes[i] if i < len(block_bytes) else 0
                done_total += b
                if i in completed:
                    p = 100
                elif b > 0:
                    total_b = self._block_size_of(i)
                    p = max(1, min(99, int(b * 100 / total_b))) if total_b else 0
                else:
                    p = 0
                blocks.append({"p": p, "b": b})
            data = {
                "url": self.url,
                "urls": self.urls,
                "dest_path": self.dest_path,
                "title": self.title,
                "total_size": self.total_size,
                "block_count": self.block_count,
                "block_size": self.block_size,
                "blocks": blocks,
                "done_bytes": min(done_total, self.total_size),
                "updated_at": int(time.time())
            }
            os.makedirs(self.temp_root, exist_ok=True)
            with open(os.path.join(self.temp_root, "download.json"), "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
        except Exception:
            pass

    def _save_download_json_if_needed(self):
        """节流写 download.json（约每 5 秒一次）。"""
        self._json_save_counter += 1
        if self._json_save_counter >= 5:
            self._json_save_counter = 0
            self._save_download_json()

    def _race_sources(self, sess):
        """多源竞速：并发对每个 URL 限时 5 秒或 8MB 测速，返回速度最高的 URL。

        各源在独立线程中同时测速，总耗时为"最慢的那个源"（上限 5 秒），
        而不是各源耗时之和；某个源是死链时也不会再拖慢其余源的测速。
        每个探测线程用独立 Session（requests.Session 非线程安全，且中途
        close 未读完的响应可能污染连接池），仅从传入 sess 复制代理与请求头。

        采样量必须足够大：TCP 慢启动阶段的速度远低于稳态，若采样阈值太小
        （如 1MB），4MB/s 的源只要 0.25 秒就采满，测出的全是慢启动阶段的
        速度（实测仅 422 KB/s），反而会系统性低估快源、让竞速选错源。
        """
        if not self.urls:
            return None
        probe_size = 8 * 1024 * 1024
        timeout = 5.0
        speeds = {}
        lock = Lock()

        def probe(url):
            t0 = time.monotonic()
            got = 0
            speed = -1.0
            try:
                with requests.Session() as s:
                    s.trust_env = sess.trust_env
                    s.headers.update(dict(sess.headers))
                    s.proxies.update(dict(sess.proxies))
                    resp = _ssl_retry_request(s, "get", url,
                                              headers={"Range": "bytes=0-%d" % (probe_size - 1)},
                                              stream=True, timeout=10)
                    try:
                        resp.raise_for_status()
                        # 只接受 206：返回 200 说明服务器忽略了 Range（不支持分块/续传），
                        # 会被 _prepare 直接拒绝。这类源无视 Range 全量推数据、测速虚高，
                        # 若不在这里剔除，它会赢下竞速再让整次下载以"不支持断点续传"失败。
                        if resp.status_code != 206:
                            raise ValueError("no range support")
                        for chunk in resp.iter_content(chunk_size=65536):
                            if self._is_cancelled or _ABORT_EVENT.is_set():
                                break
                            # 首个分片校验 zip 魔数：有的源对不存在的文件返回
                            # 206 + HTML 错误页，只查状态码挡不住。
                            if got == 0 and chunk and chunk[:2] != b"PK":
                                raise ValueError("not a zip payload")
                            got += len(chunk)
                            if got >= probe_size or time.monotonic() - t0 >= timeout:
                                break
                    finally:
                        resp.close()
                cost = time.monotonic() - t0
                if got > 0 and cost > 0:
                    speed = got / cost
            except Exception:
                # 源不可用（404/超时/TLS/Range 不支持/内容异常）不中断竞速，
                # 但要上报给上层记录，否则死链会被静默跳过、只剩慢源可用却毫无提示。
                speed = -1.0
            with lock:
                speeds[url] = speed
            self.source_probed.emit(url, speed)

        # with 会等所有探测结束，但每个探测有 5 秒硬上限，最坏也只阻塞 5 秒
        with ThreadPoolExecutor(max_workers=len(self.urls)) as executor:
            list(executor.map(probe, self.urls))

        best_url = self.urls[0]
        best_speed = -1.0
        for url in self.urls:
            speed = speeds.get(url, -1.0)
            if speed > best_speed:
                best_speed = speed
                best_url = url
        return best_url

    # ---------- 内部核心 ----------
    def _run(self):
        if self._is_running:
            return
        self._is_running = True
        success = False
        self.started.emit()

        try:
            # 创建带代理的 Session（trust_env 兜底读取环境变量代理）
            sess = requests.Session()
            sess.trust_env = True
            sess.headers.update({"User-Agent": _DEFAULT_USER_AGENT})
            if self.proxy:
                sess.proxies.update({"http": self.proxy, "https": self.proxy})

            # 多源竞速：并发对每个 URL 限时 5s 或 8MB 测速，选择速度最高的源
            if not self.url and len(self.urls) > 1:
                picked = self._race_sources(sess)
                if picked:
                    self.url = picked
                    self.source_selected.emit(picked)
            elif not self.url and self.urls:
                self.url = self.urls[0]
            if not self.url:
                self.error.emit("未设置下载链接")
                return

            # 准备下载（获取文件大小，检查断点支持）
            if self._is_cancelled or not self._prepare():
                return
            if self._is_cancelled:
                return

            # 总大小一确定就立刻广播一次：块还没开始下时界面也知道文件多大，
            # 不再停在“0 B”上，避免误以为下载卡死。
            self.progress.emit(0, self.total_size)

            # 创建临时目录，加载断点状态，初始化每块字节进度
            self._prepare_temp_files()
            self._load_state()
            self._init_block_bytes()

            # 写入任务信息 download.json（块数量/每块状态/已下载字节）
            self._save_download_json()

            # 构建待下载块列表
            pending = [i for i in range(self.block_count) if i not in self.completed_blocks]
            if not pending:
                if not self._is_cancelled:
                    self._merge_files()
                    self._cleanup(keep_state=False)
                    success = True
                return

            # 失败或取消时先打断其它分片，再等待它们全部退出。
            executor = ThreadPoolExecutor(max_workers=self.num_threads)
            try:
                futures = {executor.submit(self._download_block, sess, idx): idx for idx in pending}
                pending_futures = set(futures.keys())

                # 主下载线程每 1 秒轮询：遍历各分线程的字节进度并汇总为总进度，
                # 同时节流写 download.json，供界面展示与下次续传
                while pending_futures:
                    if self._is_cancelled:
                        return
                    done_set, pending_futures = wait(pending_futures, timeout=1.0)
                    self._watch_tick += 1
                    self._emit_progress()
                    self._save_download_json_if_needed()
                    # 简单停滞监控：长时间无字节写入且任务未完成则计数（供诊断/看门狗）
                    if self._last_activity is not None and time.monotonic() - self._last_activity > 20:
                        self._stall_checks += 1

                    for fut in done_set:
                        idx = futures[fut]
                        try:
                            ok = fut.result()
                            if ok:
                                with self._lock:
                                    self.completed_blocks.add(idx)
                                    with self._block_bytes_lock:
                                        self._block_bytes[idx] = self._block_size_of(idx)
                                    self._save_state_if_needed()
                            else:
                                if not self._is_cancelled:
                                    self.error.emit(f"块 {idx} 下载失败（重试耗尽）")
                                return
                        except Exception as e:
                            if not self._is_cancelled:
                                self.error.emit(str(e))
                            return
            finally:
                if len(self.completed_blocks) < self.block_count:
                    self._cancel_event.set()
                    self._pause_event.set()
                    self._interrupt_inflight()
                executor.shutdown(wait=True, cancel_futures=True)

            # 完成所有块（暂停只作用于块下载阶段，合并阶段不再阻塞，避免静默结束）
            if not self._is_cancelled:
                self._merge_files()
                self._cleanup(keep_state=False)
                success = True

        except Exception as e:
            self.error.emit(str(e))
        finally:
            self._is_running = False
            if self._user_cancelled:
                # 用户取消时线程可能比 cancel() 等的 8 秒更晚才走到这里（卡在
                # 网络读上）。那时 cancel() 已经跳过清理，留下的临时目录只有
                # 这里能收 —— 不收的话它会以「待续传」的样子一直躺在列表里。
                # 退出时的停机不算（_user_cancelled=False），状态要留着续传。
                try:
                    self._cleanup(keep_state=False)
                except OSError as e:
                    self.error.emit(str(e))
            # 最后一块返回时也可能恰好收到取消。所有出口只发一次结束信号，驱动 QThread.quit。
            if self._is_cancelled and not success:
                self.cancelled.emit()
            else:
                self.finished.emit(success)

    def _prepare(self):
        """
        获取文件大小并探测断点续传支持。
        优先一次 GET + Range 探测：同一个响应里拿到总大小（Content-Range）
        和是否支持断点续传（206），只有它失败才退化为 HEAD。
        部分服务器不返回 accept-ranges 头但仍支持 Range，此时以 206 为准。
        """
        resp = None
        try:
            sess = requests.Session()
            sess.trust_env = True  # 兜底读取环境变量代理（加速器）
            sess.headers.update({"User-Agent": _DEFAULT_USER_AGENT})
            if self.proxy:
                sess.proxies.update({"http": self.proxy, "https": self.proxy})

            sess.headers.update(self.headers)
            sess.headers["Accept-Encoding"] = "identity"
            # 探测只发一次请求（旧逻辑 HEAD + 二次 GET 确认最坏要 3 次往返，
            # 高延迟线路下就是“开始下载后十几秒进度不动”的主因）
            supports_range = False
            try:
                resp = _ssl_retry_request(sess, "get", self.url,
                                          headers={"Range": "bytes=0-0"},
                                          stream=True, allow_redirects=True, timeout=30)
                resp.raise_for_status()
                supports_range = resp.status_code == 206
            except requests.exceptions.RequestException:
                resp = _ssl_retry_request(sess, "head", self.url,
                                          allow_redirects=True, timeout=30)
                resp.raise_for_status()

            # 解析文件大小（206 从 Content-Range 取总大小，否则用 Content-Length）
            if resp.status_code == 206:
                content_range = resp.headers.get('content-range', '')
                total_str = content_range.rsplit('/', 1)[-1] if content_range else '0'
                self.total_size = int(total_str) if total_str.isdigit() else 0
                supports_range = True
            else:
                self.total_size = int(resp.headers.get('content-length', 0))
                # 显式声明支持 Range
                if resp.headers.get('accept-ranges') == 'bytes':
                    supports_range = True

            if self.total_size <= 0:
                self.error.emit("无法获取文件大小")
                return False

            if not supports_range:
                self.error.emit("服务器不支持断点续传")
                return False

            self.block_size = self.chunk_size
            self.block_count = (self.total_size + self.block_size - 1) // self.block_size
            return True

        except Exception as e:
            self.error.emit(f"准备失败: {e}")
            return False
        finally:
            if resp is not None:
                resp.close()

    def _prepare_temp_files(self):
        os.makedirs(self.temp_root, exist_ok=True)

    def _block_size_of(self, idx):
        """计算第 idx 块的预期字节数"""
        start = idx * self.block_size
        end = min(start + self.block_size - 1, self.total_size - 1)
        return end - start + 1

    def _load_state(self):
        """断点只适用于同一个资源和分块方式，以磁盘上的实际字节为准。"""
        # download.json 每隔几秒更新，state.json 每 10 块才有一次。
        data = (_read_json(os.path.join(self.temp_dir, "download.json"))
                or _read_json(self.state_file) or {})
        compatible = (data.get("total_size") == self.total_size
                      and data.get("block_size") == self.block_size
                      and data.get("url") == self.url)
        self.completed_blocks.clear()
        for idx in range(self.block_count):
            tmp = os.path.join(self.temp_dir, f"block_{idx}.tmp")
            if not os.path.isfile(tmp):
                continue
            size = os.path.getsize(tmp)
            expected = self._block_size_of(idx)
            if not compatible or size > expected:
                os.remove(tmp)
            elif size == expected:
                self.completed_blocks.add(idx)

    def _save_state(self):
        """保存当前进度到状态文件"""
        data = {
            'total_size': self.total_size,
            'block_count': self.block_count,
            'block_size': self.block_size,
            'completed_blocks': list(self.completed_blocks),
            'url': self.url,
            'dest_path': self.dest_path,
            'title': self.title or ''
        }
        try:
            with open(self.state_file, 'w', encoding='utf-8') as f:
                json.dump(data, f)
        except Exception:
            pass

    def _save_state_if_needed(self):
        # 状态文件节流保存（每 10 块一次，避免频繁磁盘写入）
        self._save_counter += 1
        if self._save_counter >= 10:
            self._save_counter = 0
            self._save_state()
        # 总体进度：每完成一个块就发射一次，保证 UI 平滑。
        # 必须走 _emit_progress 汇总各块已下载字节；用 completed_blocks *
        # block_size 会忽略未完成块的进度，和主循环的汇总值来回打架。
        self._emit_progress()

    def _download_block(self, session, block_idx, max_retries=5):
        """下载单个块，带指数退避重试"""
        if self._is_cancelled or _ABORT_EVENT.is_set():
            return False

        start = block_idx * self.block_size
        end = min(start + self.block_size - 1, self.total_size - 1)
        tmp_path = os.path.join(self.temp_dir, f"block_{block_idx}.tmp")

        total_block = end - start + 1
        for attempt in range(max_retries):
            self._pause_event.wait()
            if self._cancel_event.is_set() or _ABORT_EVENT.is_set():
                return False
            # 断流后文件可能已增长。每次请求都从盘上重新计算 Range 和写入方式，
            # 避免对原先不存在的块继续用 wb，截断第一次请求已写好的前缀。
            cur = os.path.getsize(tmp_path) if os.path.isfile(tmp_path) else 0
            if cur == total_block:
                return True
            if cur > total_block:
                cur = 0
            resume_from = start + cur
            mode = 'ab' if cur else 'wb'

            # stream=True 的响应必须显式 close 才会把连接还给连接池；中途放弃
            # （取消 / 断流重试 / raise_for_status 失败）时 iter_content 不会读到
            # 结尾，不关就漏一个连接。8 线程 × 重试足以耗尽默认 pool_maxsize=10，
            # 表现为下载后段变慢或卡住重连。`_race_sources` 的探测分支出于同一
            # 原因也是显式 close 的（见该函数注释）。
            resp = None
            try:
                local_headers = self.headers.copy()
                local_headers['Range'] = f'bytes={resume_from}-{end}'
                local_headers['Accept-Encoding'] = 'identity'
                resp = _ssl_retry_request(session, "get", self.url,
                                          headers=local_headers, stream=True, timeout=60)
                resp.raise_for_status()

                expected_range = f"bytes {resume_from}-{end}/{self.total_size}"
                if resp.status_code == 206:
                    if resp.headers.get("content-range", "").strip().lower() != expected_range:
                        raise ValueError(f"块 {block_idx} 的 Content-Range 与请求不符")
                elif not (resp.status_code == 200 and resume_from == 0
                          and end + 1 == self.total_size):
                    raise ValueError(f"块 {block_idx} 的 Range 请求未被正确响应")
                with self._lock:
                    self._active_responses[block_idx] = resp
                downloaded = cur
                try:
                    with open(tmp_path, mode) as f:
                        for chunk in resp.iter_content(chunk_size=8192):
                            # 暂停时阻塞等待（线程不退出，resume 后继续）
                            self._pause_event.wait()
                            if self._cancel_event.is_set() or _ABORT_EVENT.is_set():
                                return False
                            if chunk:
                                if downloaded + len(chunk) > total_block:
                                    raise ValueError(f"块 {block_idx} 超过预期长度")
                                f.write(chunk)
                                downloaded += len(chunk)
                                # 实时记录本块已下载字节（供主下载线程汇总总进度）
                                with self._block_bytes_lock:
                                    self._block_bytes[block_idx] = downloaded
                                self._last_activity = time.monotonic()
                                if downloaded % (512 * 1024) == 0 or downloaded >= total_block:
                                    percent = int((downloaded / total_block) * 100)
                                    self.thread_progress.emit(
                                        block_idx % self.num_threads,
                                        block_idx,
                                        min(percent, 100)
                                    )
                finally:
                    with self._lock:
                        self._active_responses.pop(block_idx, None)
                # 连接被提前关掉时（对端断开、中间设备掐断、或有人从外部 close
                # 了这个响应）iter_content 不抛异常、静默结束，上面的 for 循环
                # 照常走完。不校验字节数就 return True 的话，没下完的块会被当成
                # 完成写进 completed_blocks，到合并阶段才发现块不完整。
                if downloaded < total_block:
                    if self._is_cancelled or _ABORT_EVENT.is_set():
                        return False
                    raise requests.exceptions.ChunkedEncodingError(
                        "连接提前结束：已读 %d / 应有 %d 字节"
                        % (downloaded, total_block))
                return True

            except (requests.exceptions.Timeout,
                    requests.exceptions.ConnectionError,
                    requests.exceptions.ChunkedEncodingError):
                # 网络抖动/断流：指数退避重试，并从断点位置继续
                if attempt < max_retries - 1:
                    _interruptible_sleep(2 ** attempt, self._cancel_event)
                    continue
                else:
                    raise  # 最后一次失败，抛出异常

            except requests.exceptions.HTTPError as e:
                # 服务器 5xx / 429 限流可重试，其余（4xx）直接失败
                status = e.response.status_code if e.response is not None else 0
                if status in (429, 500, 502, 503, 504) and attempt < max_retries - 1:
                    _interruptible_sleep(2 ** attempt, self._cancel_event)
                    continue
                raise

            finally:
                if resp is not None:
                    resp.close()

        return False

    def _merge_files(self):
        """
        合并所有分块到目标文件（先合到临时目录，再原子性移动）。
        合并前校验所有块完整性，缺失/不完整的块直接抛异常，避免产生损坏文件。
        """
        # 合并前校验所有块完整性
        for i in range(self.block_count):
            tmp = os.path.join(self.temp_dir, f"block_{i}.tmp")
            expected = self._block_size_of(i)
            if not os.path.isfile(tmp) or os.path.getsize(tmp) != expected:
                raise RuntimeError(f"块 {i} 不完整或缺失（预期 {expected} 字节），无法合并")

        self._save_state()
        self.progress.emit(self.total_size, self.total_size)

        # 在临时目录合并（分块复制，避免大文件一次性读入内存）
        with open(self.merged_temp, 'wb') as outfile:
            for i in range(self.block_count):
                tmp = os.path.join(self.temp_dir, f"block_{i}.tmp")
                with open(tmp, 'rb') as infile:
                    shutil.copyfileobj(infile, outfile, length=1024 * 1024)
                os.remove(tmp)

        # 确保目标文件夹存在
        os.makedirs(os.path.dirname(self.dest_path), exist_ok=True)
        # 原子性移动（同盘符下极快）
        shutil.move(self.merged_temp, self.dest_path)

        # 删除空临时目录。目录里还躺着 state.json / download.json，不先删掉
        # 的话 rmdir 必然失败，留下一个「只剩两个 json 的任务目录」——扫描时
        # 会被当成一条待续传任务（见 get_pending_tasks）。
        for name in ("state.json", "download.json"):
            try:
                os.remove(os.path.join(self.temp_root, name))
            except OSError:
                pass
        try:
            os.rmdir(self.temp_root)
        except OSError:
            pass

    def _cleanup(self, keep_state=False):
        """清理所有临时文件"""
        if os.path.exists(self.temp_root):
            shutil.rmtree(self.temp_root, ignore_errors=True)
        if not keep_state and os.path.exists(self.state_file):
            os.remove(self.state_file)

    # ---------- 类方法：任务扫描与接管 ----------
    @classmethod
    def get_pending_tasks(cls):
        """
        扫描磁盘上的未完成任务（不在路由表中的）。
        返回: {task_id: {url, dest_path, total_size, block_count,
                        completed_blocks, done_bytes, progress_percent, state_file}}
        """
        pending = {}
        temp_root_dir = TMP_PATH
        if not os.path.exists(temp_root_dir):
            return pending

        for task_id in os.listdir(temp_root_dir):
            task_dir = os.path.join(temp_root_dir, task_id)
            if not os.path.isdir(task_dir):
                continue
            # 用户取消过、但线程当时没停下来：目录里已经写了取消标记。
            # 这不是「待续传」，不能列出来（否则用户看到的就是「删了又回来」）。
            if os.path.isfile(os.path.join(task_dir, CANCELLED_FLAG)):
                continue
            state_file = os.path.join(task_dir, "state.json")
            if not os.path.isfile(state_file) and not os.path.isfile(
                    os.path.join(task_dir, "download.json")):
                continue

            # 跳过已在路由表中的任务（正在运行）
            if get_active_task(task_id):
                continue

            try:
                djson = _read_json(os.path.join(task_dir, "download.json"))
                if os.path.isfile(state_file):
                    with open(state_file, 'r', encoding='utf-8') as f:
                        state = json.load(f)
                else:
                    # 只有 download.json 的残局（下到一半就被关掉）：也要列出来，
                    # 否则界面上既看不见也删不掉，而它每次启动都会自己续传。
                    state = _state_from_download(djson)
                    if not state:
                        continue
                djson = djson or {}
                total = state.get('total_size', 0)
                blocks = state.get('completed_blocks', [])
                # 目标文件已经在、大小也对得上：这是合并完没清干净的残局，不是
                # 待续传任务。列出来只会让用户看到一条永远「待续传」的假任务。
                dest = state.get('dest_path', '')
                if dest and total > 0:
                    try:
                        if os.path.isfile(dest) and os.path.getsize(dest) == total:
                            continue
                    except OSError:
                        pass
                # 优先取 download.json 的实时字节进度；没有就从各 block_*.tmp
                # 的实际大小汇总（包含所有未完成块，不能只用完成块数估算）。
                done = djson.get('done_bytes') or 0
                urls = djson.get('urls') or state.get('urls') or None
                file_done = 0
                try:
                    for name in os.listdir(task_dir):
                        if name.startswith("block_") and name.endswith(".tmp"):
                            file_done += os.path.getsize(os.path.join(task_dir, name))
                except OSError:
                    pass
                done = max(done, file_done)
                percent = (done / total * 100) if total > 0 else 0.0

                pending[task_id] = {
                    "url": state.get('url', '') or (urls[0] if urls else ''),
                    "urls": urls or [state.get('url', '')],
                    "dest_path": state.get('dest_path', ''),
                    "title": state.get('title', '') or '',
                    "total_size": total,
                    "block_count": state.get('block_count', 0),
                    "completed_blocks": blocks,
                    "done_bytes": min(done, total),
                    "progress_percent": round(percent, 2),
                    "state_file": state_file
                }
            except (json.JSONDecodeError, KeyError, OSError):
                continue

        return pending

    @classmethod
    def continue_task(cls, task_id, headers=None, num_threads=4, proxy=None, *, auto_start=True):
        """
        恢复一个未完成的任务。
        如果任务已在路由表中，抛出 RuntimeError。
        如果状态文件不存在，抛出 FileNotFoundError。
        返回一个新的 QDownloader 实例，默认自动启动。传 auto_start=False 可以先连接信号。
        """
        if (not isinstance(task_id, str) or len(task_id) != 32
                or any(c not in "0123456789abcdef" for c in task_id)):
            raise ValueError("任务 ID 无效")
        if get_active_task(task_id):
            raise RuntimeError(f"任务 {task_id} 已在运行中，无法重复接管")

        temp_root = os.path.join(TMP_PATH, task_id)
        state_file = os.path.join(temp_root, "state.json")
        # 用户取消过、线程当时还没停下来的任务：目录带着取消标记。不能接管 ——
        # 接管就是「取消了又开始下」。顺手把这个残留清掉。
        if os.path.isfile(os.path.join(temp_root, CANCELLED_FLAG)):
            shutil.rmtree(temp_root, ignore_errors=True)
            raise FileNotFoundError(f"任务 {task_id} 已被取消")
        # 两份记录都按 UTF-8 读取。只有 download.json 时仍可恢复未写入 state.json 的块。
        snapshot = _read_json(os.path.join(temp_root, "download.json")) or {}
        state = _read_json(state_file) or _state_from_download(snapshot)
        if not state:
            raise FileNotFoundError(f"未找到任务 {task_id} 的状态文件")

        # 在注册任务前检查断点，避免错误目标或无效链接留下永远不会启动的任务。
        dest = state.get("dest_path")
        if not isinstance(dest, str) or not dest or cls.task_id_for(dest) != task_id:
            raise ValueError("续传记录中的目标路径与任务 ID 不符")
        urls = snapshot.get("urls") or state.get("urls") or [state.get("url")]
        if not isinstance(urls, list):
            raise ValueError("续传记录中的下载源列表无效")
        for url in urls:
            parsed = urlsplit(url) if isinstance(url, str) else None
            if not parsed or parsed.scheme not in ("http", "https") or not parsed.hostname:
                raise ValueError("续传记录中的下载链接无效")
        block_size = state.get("block_size")
        if type(block_size) is not int or block_size <= 0:
            raise ValueError("续传记录中的分块大小无效")
        # 创建新实例（多源续传同样在子线程中竞速选优），自动注册
        downloader = cls(
            urls=urls,
            dest_path=dest,
            num_threads=num_threads,
            headers=headers or {},
            proxy=proxy,
            title=state.get('title', '') or ''
        )
        # _prepare 会从 chunk_size 重新计算块边界，必须恢复原始字节大小；
        # 完成情况由 _load_state 在探测远端后按实际块文件重建。
        downloader.chunk_size = downloader.block_size = block_size
        downloader.total_size = state.get('total_size', 0)
        downloader.block_count = state.get('block_count', 0)
        if auto_start:
            downloader.start()
        return downloader

    @classmethod
    def clean_cancelled_tasks(cls):
        """删除带取消标记的临时任务目录，返回删掉的数量。

        取消的那一刻线程可能还卡在网络请求里，目录里的文件还开着，Windows 上
        删不干净；进程重启后那些线程已经不存在了，正好一次收干净。启动时调
        （见 on_start.game.resume_mdt_downloads），别在运行期调 —— 可能正在写。
        """
        if not os.path.isdir(TMP_PATH):
            return 0
        removed = 0
        for name in os.listdir(TMP_PATH):
            path = os.path.join(TMP_PATH, name)
            if os.path.isfile(os.path.join(path, CANCELLED_FLAG)):
                shutil.rmtree(path, ignore_errors=True)
                if not os.path.exists(path):
                    removed += 1
        return removed

    @classmethod
    def clean_orphan_tasks(cls):
        """
        删除所有未在路由表中的临时任务目录（谨慎使用）
        返回被清理的任务数量
        """
        pending = cls.get_pending_tasks()
        count = 0
        for task_id in pending.keys():
            task_dir = os.path.join(TMP_PATH, task_id)
            try:
                shutil.rmtree(task_dir, ignore_errors=True)
                count += 1
            except Exception:
                pass
        return count

    @classmethod
    def get_active_tasks(cls):
        return get_active_tasks()