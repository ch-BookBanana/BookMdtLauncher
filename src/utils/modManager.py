# -*- coding: utf-8 -*-
"""实例模组发现与启用状态管理。

模组元数据来自 mods/ 下 jar/zip/文件夹里的 mod.hjson；
启用状态来自游戏 settings.bin 的 mod-<name>-enabled（缺省视为启用）。
"""

import logging
import os
import shutil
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


def install_mod(game, source, overwrite=False):
    """把本地 jar/zip 复制进 mods/；目标已存在时需显式 overwrite。"""
    name = os.path.basename(source)
    folder = _mods_dir(game)
    os.makedirs(folder, exist_ok=True)
    dest = os.path.join(folder, name)
    if os.path.exists(dest) and not overwrite:
        return False
    shutil.copy2(source, dest)
    return True


def _read_meta(path):
    """从 jar/zip 或文件夹读取 mod.hjson；返回 (meta, icon_bytes)。"""
    if os.path.isdir(path):
        meta_path = os.path.join(path, "mod.hjson")
        if not os.path.isfile(meta_path):
            return None, None
        with open(meta_path, "r", encoding="utf-8-sig") as f:
            meta = hjson.load(f)
        icon_path = os.path.join(path, "icon.png")
        icon = open(icon_path, "rb").read() if os.path.isfile(icon_path) else None
        return meta, icon
    if not zipfile.is_zipfile(path):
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
    """返回该实例的 ModInfo 列表；读不出元数据的文件会被跳过。"""
    folder = _mods_dir(game)
    if not os.path.isdir(folder):
        return []
    settings = mdtManager.getSettings(game)
    mods = []
    for entry in sorted(os.listdir(folder)):
        path = os.path.join(folder, entry)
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
    settings = mdtManager.getSettings(game)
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
    for mod in mods:
        try:
            if os.path.isdir(mod.path):
                shutil.rmtree(mod.path)
            else:
                os.remove(mod.path)
        except OSError as exc:
            _log.warning("删除模组 %s 失败: %r", mod.file_name, exc)
            return False
    settings = mdtManager.getSettings(game)
    for mod in mods:
        for key in (f"mod-{mod.name}-enabled", f"mod-{mod.name}-failed",
                    f"mod-{mod.name}-repo"):
            settings.pop(key, None)
    return mdtManager.setSettings(game, settings)

