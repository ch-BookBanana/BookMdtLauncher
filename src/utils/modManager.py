# -*- coding: utf-8 -*-
"""实例模组发现与启用状态管理。

只支持 .zip / .jar；模组元数据来自压缩包内的 mod.hjson；
启用状态来自游戏 settings.bin 的 mod-<name>-enabled（缺省视为启用）。
"""

import logging
import os
import shutil
import tempfile
import zipfile
from difflib import SequenceMatcher

import hjson

from .mdtManager import mdtManager

_log = logging.getLogger(__name__)


class ModInfo:
    __slots__ = ("name", "display_name", "version", "author", "description",
                 "file_name", "path", "enabled", "failed", "hidden", "icon")

    def __init__(self, **kw):
        for key in self.__slots__:
            setattr(self, key, kw.get(key))


def _mods_dir(game):
    return os.path.join(mdtManager.getDataFolder(game, "data"), "mods")


def mods_dir(game):
    return _mods_dir(game)


MOD_SUFFIXES = (".zip", ".jar")


def _is_mod_file(path):
    return os.path.isfile(path) and path.lower().endswith(MOD_SUFFIXES)


def install_mod(game, source, overwrite=False):
    """把本地 jar/zip 复制进 mods/；其他扩展名直接拒绝。"""
    name = os.path.basename(source)
    if not name.lower().endswith(MOD_SUFFIXES):
        return False
    folder = _mods_dir(game)
    os.makedirs(folder, exist_ok=True)
    dest = os.path.join(folder, name)
    if os.path.exists(dest) and not overwrite:
        return False
    shutil.copy2(source, dest)
    return True


def _read_meta(path):
    """从 jar/zip 读取 mod.hjson；返回 (meta, icon_bytes)。"""
    if not _is_mod_file(path) or not zipfile.is_zipfile(path):
        return None, None
    with zipfile.ZipFile(path) as z:
        try:
            raw = z.read("mod.hjson")
        except KeyError:
            return None, None
        try:
            icon = z.read("icon.png")
        except KeyError:
            icon = None
    return hjson.loads(raw.decode("utf-8-sig")), icon


def list_mods(game):
    """返回该实例的 ModInfo 列表；非 zip/jar 或读不出元数据的文件跳过。"""
    folder = _mods_dir(game)
    if not os.path.isdir(folder):
        return []
    settings = mdtManager.getSettings(game)
    mods = []
    for entry in sorted(os.listdir(folder)):
        path = os.path.join(folder, entry)
        if not _is_mod_file(path):
            continue
        try:
            meta, icon = _read_meta(path)
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            _log.warning("读取模组 %s 失败: %r", entry, exc)
            continue
        if not isinstance(meta, dict):
            continue
        name = str(meta.get("name") or os.path.splitext(entry)[0])
        mods.append(ModInfo(
            name=name,
            display_name=str(meta.get("displayName") or name),
            version=str(meta.get("version", "")),
            author=str(meta.get("author", "")),
            description=str(meta.get("description", "")).strip(),
            file_name=entry,
            path=path,
            enabled=bool(settings.get(f"mod-{name}-enabled", True)),
            failed=bool(settings.get(f"mod-{name}-failed", False)),
            hidden=bool(meta.get("hidden", False)),
            icon=icon,
        ))
    mods.sort(key=lambda m: (m.display_name.lower(), m.name.lower()))
    return mods


def set_enabled_many(game, names, enabled):
    """一次写回多个模组的启用状态。"""
    settings = mdtManager.getSettings(game, for_update=True)
    if settings is None:
        return False
    enabled = bool(enabled)
    for name in names:
        settings[f"mod-{name}-enabled"] = enabled
        if enabled:
            settings.pop(f"mod-{name}-failed", None)
    return mdtManager.setSettings(game, settings)


def set_enabled(game, name, enabled):
    return set_enabled_many(game, [name], enabled)


def _fuzzy_score(query, text):
    """模糊匹配分：0 不匹配，1 完全匹配；大小写不敏感。"""
    q = query.casefold().strip()
    t = text.casefold()
    if not q or not t:
        return 0.0
    if q == t:
        return 1.0

    pos = t.find(q)
    if pos >= 0:
        # 连续子串优先，越靠前、占比越高分越高
        cover = len(q) / len(t)
        start = 1.0 - pos / len(t)
        return min(1.0, 0.90 + 0.06 * cover + 0.04 * start)

    # 非连续子序列：按命中覆盖率、连续段、起点位置补分
    qi = 0
    hits = []
    for i, ch in enumerate(t):
        if qi < len(q) and ch == q[qi]:
            hits.append(i)
            qi += 1
    if qi < len(q):
        return 0.0

    runs = 1 + sum(1 for a, b in zip(hits, hits[1:]) if b == a + 1)
    cover = len(q) / len(t)
    contig = runs / len(q)
    start = 1.0 - hits[0] / len(t)
    ratio = SequenceMatcher(None, q, t).ratio()
    return max(ratio, 0.40 * cover + 0.30 * contig + 0.20 * start + 0.10 * ratio)


def search_mods(mods, query):
    """按文件名/显示名/ID 模糊搜索，按匹配度降序；低分结果丢弃。"""
    results = []
    for mod in mods:
        stem = os.path.splitext(mod.file_name)[0]
        file_score = _fuzzy_score(query, stem)
        name_score = _fuzzy_score(query, mod.display_name)
        id_score = _fuzzy_score(query, mod.name)
        # 文件名命中给一点额外权重：同分时文件名的结果优先
        score = max(name_score, id_score * 0.95, min(1.0, file_score * 1.05))
        if score >= 0.35:
            results.append((score, mod))
    results.sort(key=lambda item: (-item[0], item[1].display_name.casefold()))
    return [mod for _, mod in results]


def delete_mods(game, mods):
    """删除模组文件，并清掉对应的 mod-* 设置。"""
    if not game:
        return False
    # 先确认能读取完整设置，避免删掉文件后才发现不能清理设置。
    settings = mdtManager.getSettings(game, for_update=True)
    if settings is None:
        return False
    mods = tuple(mods)
    if not mods:
        return True
    # 先在同盘隔离选中的文件。全部移走且设置保存成功后，才真正删除。
    folder = os.path.normcase(os.path.abspath(_mods_dir(game)))
    for mod in mods:
        if os.path.normcase(os.path.dirname(os.path.abspath(mod.path))) != folder:
            return False
        for key in (f"mod-{mod.name}-enabled", f"mod-{mod.name}-failed",
                    f"mod-{mod.name}-repo"):
            settings.pop(key, None)

    staged = []
    staging = None
    committed = False
    try:
        staging = tempfile.mkdtemp(prefix=".bml-delete-", dir=os.path.dirname(folder))
        for mod in mods:
            dest = os.path.join(staging, os.path.basename(mod.path))
            os.rename(mod.path, dest)
            staged.append((mod.path, dest))
        committed = mdtManager.setSettings(game, settings)
        return committed
    except OSError as exc:
        _log.warning("删除模组失败: %r", exc)
        return False
    finally:
        if not committed:
            for original, dest in reversed(staged):
                try:
                    os.rename(dest, original)
                except OSError as exc:
                    # 还原失败时保留暂存文件，尤其不能覆盖同名新文件。
                    _log.error("恢复 %s 失败，原文件保留在 %s: %r", original, dest, exc)
        if staging:
            try:
                if committed:
                    shutil.rmtree(staging)
                else:
                    os.rmdir(staging)  # 只移除空目录
            except OSError as exc:
                _log.warning("模组暂存目录保留在 %s: %r", staging, exc)

