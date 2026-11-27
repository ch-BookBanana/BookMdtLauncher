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

import os
import re
from urllib.parse import urljoin, urlparse

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QImage, QPainter, QPixmap

import hashlib

from concurrent.futures import ThreadPoolExecutor, as_completed
import markdown
import threading

from . import palette
from .mdtManager import mdtManager
from .path_utils import getPath
from .resources import (FILE_IMAGE)


def change_color(path, color: QColor):
    """白底png改色"""
    pix = QPixmap(getPath(path))
    colored = QPixmap(pix.size())
    colored.fill(Qt.transparent)
    painter = QPainter(colored)
    painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
    painter.drawPixmap(0, 0, pix)
    painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
    painter.fillRect(colored.rect(), color)
    painter.end()
    return QIcon(colored)


def theme_icon(light, strong=False):
    """图标随主题取色：次要图标是灰的（icon），主要图标近黑/白（icon_strong）。

    值来自两份 qss 的 <colors> 块（见 palette）；控件里不再各写一份三元表达式。
    """
    return palette.qcolor("icon_strong" if strong else "icon", light)


def pngSha(path):
    """计算png的sha256"""
    sha256 = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            data = f.read(65536)  # 64KB
            if not data:
                break
            sha256.update(data)
    return sha256.hexdigest()

def t(text, *args):
    """按传入顺序替换 $1 / $2 …（args[0] → $1），未匹配的占位符原样保留。"""
    try:
        for i, arg in enumerate(args, start=1):
            text = text.replace(f"${i}", str(arg))
    except Exception:
        pass
    return text


def primary_btn_style(light, enabled):
    """浮层「确定」这类主按钮的样式：可用=实心品牌黄，禁用=中性灰。

    禁用态刻意不沿用品牌黄。半透明的黄压上去，深色主题下混成暗橄榄金、
    浅色主题下发虚发脏 —— 两种都读不出「现在不能按」，倒像「按过了没反应」。
    改成中性灰后形状、尺寸都不变，只剩明度差：位置还在，但一眼看出按不动。

    light 为该主题是否为浅色（与 lighting(light) 的入参同义）。
    """
    if enabled:
        return "background-color: %s; border: none;" % palette.get("brand", light)
    return ("background-color: rgba(0, 0, 0, 24); border: none;"
            if light else "background-color: rgba(0, 0, 0, 60); border: none;")


def openFolder(path):
    """在系统文件管理器里打开目录（不存在就先建出来），返回是否成功打开。

    实例目录是解压出来的，mods/、schematics/ 这类目录在游戏写入数据前根本不存在，
    所以这里替游戏把目录建好再打开——只是想看一眼也不该被「目录不存在」挡住。
    路径为空、或目录建不出来（非法路径/无权限）时返回 False，提示与否交给调用方。
    """
    if not path:
        return False
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        return False
    return QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def _is_mdt_download(dest):
    """dest 是否指向当前实例目录下的 mdt 游戏下载目标（BML/.Mindustrys/ 下）。"""
    if not dest:
        return False
    try:
        base = os.path.normcase(os.path.normpath(mdtManager.base_dir))
        path = os.path.normcase(os.path.normpath(dest))
        return path == base or path.startswith(base + os.sep)
    except Exception:
        return False


def mdt_dir_of_dest(dest):
    """dest 指向某个 mdt 实例时，返回该实例**当前**所在的目录（绝对路径）。

    为什么不直接用 ``os.path.dirname(dest)``：dest 是绝对路径，被抄进了
    ``downloading.json`` 和 ``.tmp/QDownloader/*/state.json``。启动器整个目录
    搬过家之后（比如从 ``新版MDT/`` 挪到 ``新版MDT/归档/``），这些记录仍指着
    旧位置 —— ``dirname`` 拿到的是个不存在的目录，删它什么也删不掉，于是
    「取消」看起来毫无效果，重启又按记录续回来。

    实例名是唯一的（见 ``mdtManager.unique_name``），所以按目录名回到当前的
    base_dir 下就能找回同一个实例。只认「里面确实有 downloading.json」的目录，
    避免把同名的别的文件夹当实例删了。

    找不到 / 不像 mdt 下载时返回空串。
    """
    if not dest:
        return ""
    try:
        parent = os.path.dirname(os.path.normpath(dest))
        name = os.path.basename(parent)
        if not name:
            return ""
        if _is_mdt_download(dest):
            return parent
        candidate = os.path.join(mdtManager.base_dir, name)
        if os.path.isfile(os.path.join(candidate, "downloading.json")):
            return candidate
    except Exception:
        pass
    return ""


def mdt_rmtree(path):
    """删一个 mdt 实例目录（含存档），只允许删 base_dir 下的**直接**子目录。

    取消/删除下载会连实例目录一起删，路径一旦算错就是用户数据没了。所以即使
    调用方已经从 ``mdt_dir_of_dest`` 拿到了路径，这里再挡一道：越界、等于
    base_dir、不是目录，一律不删。返回是否真的删了。
    """
    if not path:
        return False
    try:
        base = os.path.normcase(os.path.abspath(mdtManager.base_dir))
        target = os.path.normcase(os.path.abspath(path))
        if target == base or not target.startswith(base + os.sep):
            return False
        if os.path.dirname(target) != base:
            return False
        if not os.path.isdir(path):
            return False
        import shutil
        # ignore_errors=True 是为了「删不掉的文件不要炸掉取消流程」，但它同时也
        # 吞掉了失败 —— Windows 上目录被别的进程占着时 rmtree 会静默停下。
        # 所以删完复查一遍：还在就报 False，别让日志说「已清理」而实际没清。
        shutil.rmtree(path, ignore_errors=True)
        return not os.path.exists(path)
    except Exception:
        return False


def _preprocess_md(text):
    """markdown 预处理：修复 GitHub release body 中的表格解析问题。

    - 统一换行符为 \\n
    - 表格块（连续的 | 行）前若无空行则补空行（tables 扩展要求表格是新块开头）
    - 去除表格行前导缩进（缩进的表格会被当作代码块/列表续行）
    """
    if not text:
        return text
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    out = []
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        stripped = line.strip()
        is_table_row = stripped.startswith("|") and "|" in stripped[1:]
        if is_table_row:
            block = []
            j = i
            while j < n:
                s = lines[j].strip()
                if s.startswith("|") and "|" in s[1:]:
                    block.append(s)  # 去缩进
                    j += 1
                else:
                    break
            if out and out[-1].strip() != "":
                out.append("")
            out.extend(block)
            i = j
            continue
        out.append(line)
        i += 1
    return "\n".join(out)


def md_to_html(text, base_url=None, session=None, cache_dir=None, on_image=None):
    """markdown → HTML（含表格支持），并把 <img> 资源缓存到本地。

    参数:
        text      : markdown 原文
        base_url  : 相对路径图片的解析基准（如 README 的 raw 地址）
        session   : requests.Session，用于下载图片（可为 None 表示离线）
        cache_dir : 图片缓存目录（默认 BML/.tmp/mdimg，属于临时工作区）
        on_image  : 可选回调 on_image(full, local)。未缓存图片先以占位图显示，
                    后台逐张下载，每成功一张调用一次该回调（下载线程中触发）。
    返回:
        HTML 字符串。
    """
    if not text:
        return text or ""
    try:
        # 预处理：修复表格块（补空行 + 去缩进）
        text = _preprocess_md(text)
        # nl2br：把单个换行（CRLF 等）也转为 <br>，避免 markdown 默认合并为同一行
        html = markdown.markdown(text, extensions=["tables", "fenced_code", "sane_lists", "nl2br"])
    except Exception:
        return text
    # 给表格加边框（Qt 富文本渲染表格默认无边框）
    html = re.sub(r"<table[^>]*>", '<table border="1" cellspacing="0" cellpadding="4">', html)
    # 图片缓存：立即返回（未缓存图先占位），后台下载完成后经 on_image 逐张替换
    try:
        html = _cache_md_images(html, base_url, session, cache_dir, on_image)
    except Exception:
        pass
    return html


def _cache_md_images(html, base_url, session, cache_dir, on_image=None):
    """把 <img> 的远程 src 换成本地缓存；未缓存的先以占位图显示并打上 data-mdimg 标记，
    后台线程池逐张下载，每成功一张就回调 on_image(full, local)，由调用方把该图替换为真实图。

    注意：本函数立即返回（不等待下载完成），下载线程为 daemon。
    """
    if cache_dir is None:
        cache_dir = getPath("BML/.tmp/mdimg")
    os.makedirs(cache_dir, exist_ok=True)
    fallback = getPath(FILE_IMAGE)

    def _local_path(full):
        """url → 缓存文件路径（sha1 前 16 位 + 扩展名）"""
        ext = os.path.splitext(urlparse(full).path)[1]
        if not ext or len(ext) > 8:
            ext = ".png"
        name = hashlib.sha1(full.encode("utf-8")).hexdigest()[:16] + ext
        return os.path.join(cache_dir, name)

    def _download(full):
        """下载单张图片到缓存，返回 (full, 本地路径或 None)"""
        local = _local_path(full)
        if os.path.exists(local) and os.path.getsize(local) > 0:
            return full, local
        if session is None:
            return full, None
        try:
            resp = session.get(full, timeout=10, stream=True)
            if resp.status_code == 200:
                with open(local, "wb") as f:
                    for chunk in resp.iter_content(65536):
                        f.write(chunk)
                if os.path.exists(local) and os.path.getsize(local) > 0:
                    return full, local
        except Exception:
            pass
        return full, None

    remote = []
    for s in re.findall(r'<img\b[^>]*\bsrc\s*=\s*["\']([^"\']+)["\']', html, flags=re.IGNORECASE):
        s = s.strip()
        if not s or s.startswith(("data:", "#", "file:")):
            continue
        if s.startswith(("http://", "https://")):
            full = s
        elif base_url:
            full = urljoin(base_url, s)
        else:
            continue
        remote.append(full)

    mapping = {}   # full → 本地路径（仅已缓存成功的）
    pending = []   # 需要后台下载的 URL
    for full in remote:
        local = _local_path(full)
        if os.path.exists(local) and os.path.getsize(local) > 0:
            mapping[full] = local
        else:
            pending.append(full)

    def _resolve_full(src):
        src = src.strip()
        if src.startswith(("http://", "https://")):
            return src
        if base_url:
            return urljoin(base_url, src)
        return None

    def _to_local(src):
        src = src.strip()
        if not src or src.startswith(("data:", "#", "file:")):
            return src
        full = _resolve_full(src)
        if not full:
            return QUrl.fromLocalFile(fallback).toString()
        local = mapping.get(full)
        if local is not None and os.path.exists(local):
            return QUrl.fromLocalFile(local).toString()
        return QUrl.fromLocalFile(fallback).toString()

    def _replace(m):
        tag = m.group(0)
        # 替换 src 为本地路径
        def _src(m2):
            return m2.group(1) + _to_local(m2.group(2)) + m2.group(3)
        new_tag = re.sub(r'(\bsrc\s*=\s*["\'])([^"\']+)(["\'])', _src, tag, flags=re.IGNORECASE)
        full = None
        ms = re.search(r'\bsrc\s*=\s*["\']([^"\']+)["\']', tag, flags=re.IGNORECASE)
        if ms:
            full = _resolve_full(ms.group(1))
        new_tag = re.sub(r'\s+(?:width|height)\s*=\s*["\'][^"\']*["\']', '', new_tag, flags=re.IGNORECASE)
        if full and full not in mapping:
            attrs = ' data-mdimg="%s" width="64" height="64"' % _html_escape(full)
        else:
            attrs = _img_size_attr(mapping.get(full)) if full else ""
        if attrs:
            if re.search(r'/\s*>$', new_tag):
                new_tag = re.sub(r'/\s*>$', attrs + '/>', new_tag)
            else:
                new_tag = re.sub(r'>$', attrs + '>', new_tag)
        return new_tag

    html = re.sub(r'<img\b[^>]*>', _replace, html, flags=re.IGNORECASE)

    if pending and session is not None and on_image is not None:
        def _run():
            max_workers = min(len(pending), 8)
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                futures = {pool.submit(_download, full): full for full in pending}
                for fut in as_completed(futures):
                    full = futures[fut]
                    try:
                        _, local = fut.result()
                    except Exception:
                        local = None
                    if local is not None and os.path.exists(local):
                        mapping[full] = local
                        try:
                            on_image(full, local)
                        except Exception:
                            pass
        threading.Thread(target=_run, daemon=True).start()
    return html


def _html_escape(s):
    """字符串转义，可安全放入 HTML 双引号属性。"""
    return s.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")


def _img_size_attr(local):
    """按本地图片实际尺寸计算 width/height 属性字符串；空串表示不设置。

    只缩放部分过大图片：原始尺寸超过 500x400 的等比缩放到限内；
    普通大小图片保持原尺寸显示（不写 width/height，Qt 按原图大小渲染）。
    """
    try:
        q = QImage(local)
        if not q.isNull():
            w = q.width()
            h = q.height()
            # 只对过大图片缩放：超过最大宽/高时等比缩放
            MAX_W, MAX_H = 500, 400
            if w > MAX_W or h > MAX_H:
                scale = min(MAX_W / w, MAX_H / h)
                w = max(1, int(w * scale))
                h = max(1, int(h * scale))
                return ' width="%d" height="%d"' % (w, h)
    except Exception:
        pass
    return ""


def _apply_md_image(html, full, local):
    """把 HTML 中标记为 data-mdimg="full" 的图片换成本地缓存图，并重算尺寸。"""
    key = _html_escape(full)

    def _one(m):
        tag = m.group(0)
        # 换 src 为本地文件
        tag = re.sub(
            r'(\bsrc\s*=\s*["\'])[^"\']+(["\'])',
            lambda m2: m2.group(1) + QUrl.fromLocalFile(local).toString() + m2.group(2),
            tag, flags=re.IGNORECASE)
        # 去掉占位标记与旧尺寸
        tag = re.sub(r'\s+data-mdimg\s*=\s*["\'][^"\']*["\']', '', tag, flags=re.IGNORECASE)
        tag = re.sub(r'\s+(?:width|height)\s*=\s*["\'][^"\']*["\']', '', tag, flags=re.IGNORECASE)
        # 按本地图实际尺寸
        size_attr = _img_size_attr(local)
        if size_attr:
            if re.search(r'/\s*>$', tag):
                tag = re.sub(r'/\s*>$', size_attr + '/>', tag)
            else:
                tag = re.sub(r'>$', size_attr + '>', tag)
        return tag

    return re.sub(
        r'<img\b[^>]*\bdata-mdimg\s*=\s*["\']' + re.escape(key) + r'["\'][^>]*>',
        _one, html, flags=re.IGNORECASE)