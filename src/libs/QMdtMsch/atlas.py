# -*- coding: utf-8 -*-
"""读取 Mindustry/Arc 的 ``sprites.aatls`` 二进制图集。

格式（Arc ``TextureAtlasData``）：
    "AATLS" + 2 字节头 + 反复的 page 块：
        page_name: readUTF
        width:u16, height:u16
        4 个 filter/wrap 字节
        region_count:i32
        每个 region: name:readUTF, left/top/width/height:u16，
        可选 offset、splits、pads（各 4 个 u16）

``QMdtMsch/assets/sprites`` 内置了由最新 ``core/assets-raw/sprites`` 打包的
``sprites.aatls`` 和页面 PNG；内置库默认只读这里，不依赖父级 ``mdt.jar``。
``find_atlas_jar`` 仅作为显式工具保留。
"""

from __future__ import annotations

import zipfile
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter, QPainter


class AtlasError(ValueError):
    pass


class _Reader:
    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0

    def u8(self) -> int:
        if self.pos >= len(self.data):
            raise AtlasError("atlas data ended")
        value = self.data[self.pos]
        self.pos += 1
        return value

    def u16(self) -> int:
        if self.pos + 2 > len(self.data):
            raise AtlasError("atlas data ended")
        value = int.from_bytes(self.data[self.pos:self.pos + 2], "big")
        self.pos += 2
        return value

    def i32(self) -> int:
        if self.pos + 4 > len(self.data):
            raise AtlasError("atlas data ended")
        value = int.from_bytes(self.data[self.pos:self.pos + 4], "big", signed=True)
        self.pos += 4
        return value

    def utf(self) -> str:
        n = self.u16()
        if self.pos + n > len(self.data):
            raise AtlasError("atlas string ended")
        value = self.data[self.pos:self.pos + n].decode("utf-8", "replace")
        self.pos += n
        return value

    def bool(self) -> bool:
        return self.u8() != 0

    def skip(self, n: int) -> None:
        self.pos += n


class Atlas:
    """名称 -> QImage。"""

    def __init__(self):
        self.regions: dict[str, QImage] = {}
        self.pages: dict[str, QImage] = {}

    @classmethod
    def from_bytes(cls, data: bytes, page_loader=None) -> "Atlas":
        if not data.startswith(b"AATLS"):
            raise AtlasError("not an AATLS atlas")
        atlas = cls()
        r = _Reader(data)
        r.skip(7)  # "AATLS" + 2 header bytes
        while r.pos < len(data):
            page_name = r.utf()
            page = page_loader(page_name) if page_loader else None
            if page is None or page.isNull():
                page = QImage()
            r.u16()  # width
            r.u16()  # height
            r.skip(4)  # filters / wraps
            count = r.i32()
            if count < 0:
                raise AtlasError("invalid atlas region count")
            for _ in range(count):
                name = r.utf()
                left = r.u16()
                top = r.u16()
                width = r.u16()
                height = r.u16()
                offset_x = offset_y = 0
                original_width = width
                original_height = height
                if r.bool():
                    offset_x = r.u16()
                    offset_y = r.u16()
                    original_width = r.u16()
                    original_height = r.u16()
                for _flag in range(2):
                    if r.bool():
                        r.skip(8)
                if not page.isNull() and width and height:
                    crop = page.copy(left, top, width, height)
                    if (original_width, original_height) != (width, height):
                        full = QImage(original_width, original_height,
                                      QImage.Format_ARGB32_Premultiplied)
                        full.fill(Qt.transparent)
                        p = QPainter(full)
                        p.drawImage(offset_x, offset_y, crop)
                        p.end()
                        crop = full
                    atlas.regions.setdefault(name, crop)
            if not page.isNull():
                atlas.pages.setdefault(page_name, page)
            # 多页图集在每页之间有一个 0x01 分隔字节。
            if r.pos < len(data) and data[r.pos] == 1:
                r.skip(1)
        return atlas

    @classmethod
    def from_directory(cls, directory: str | Path,
                       aatls: str = "sprites.aatls") -> "Atlas":
        directory = Path(directory)
        path = directory / aatls
        if not path.is_file():
            raise AtlasError("no %s in %s" % (aatls, directory))
        data = path.read_bytes()

        def load_page(name: str) -> QImage:
            candidate = directory / name
            if not candidate.is_file():
                candidate = directory / "fallback" / name
            if not candidate.is_file():
                return QImage()
            return QImage(str(candidate))

        return cls.from_bytes(data, load_page)

    @classmethod
    def from_zip(cls, path: str | Path) -> "Atlas":
        path = Path(path)
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            atlases = [n for n in names if n.lower().endswith(".aatls")]
            if not atlases:
                raise AtlasError("no .aatls in %s" % path)
            preferred = next(
                (n for n in atlases if n.lower().endswith("sprites/sprites.aatls")),
                atlases[0],
            )
            data = z.read(preferred)
            base = preferred.rsplit("/", 1)[0] + "/" if "/" in preferred else ""

            def load_page(name: str) -> QImage:
                for candidate in (base + name, name,
                                  base + "fallback/" + name):
                    if candidate in names:
                        image = QImage.fromData(z.read(candidate))
                        if not image.isNull():
                            return image
                return QImage()

            return cls.from_bytes(data, load_page)

    def get(self, name: str) -> QImage | None:
        return self.regions.get(name)


def find_atlas_jar(root: str | Path | None = None) -> Path | None:
    """在当前项目附近找 Mindustry 的 mdt.jar。"""
    roots = [Path(root)] if root else []
    cwd = Path.cwd()
    roots += [cwd, *cwd.parents]
    for base in roots:
        for pattern in ("BML/.Mindustrys/*/mdt.jar",
                        "*.Mindustrys/*/mdt.jar",
                        "**/Mindustry*/mdt.jar"):
            try:
                hit = next(base.glob(pattern), None)
            except OSError:
                hit = None
            if hit is not None and hit.is_file():
                return hit
    return None


BUILTIN_ATLAS = Path(__file__).with_name("assets") / "sprites" / "sprites.aatls"


def load_atlas(source: str | Path | None) -> Atlas | None:
    if source is None:
        source = BUILTIN_ATLAS
    path = Path(source)
    try:
        if path.is_dir():
            return Atlas.from_directory(path)
        if path.suffix.lower() in (".jar", ".zip"):
            return Atlas.from_zip(path)
        if path.is_file():
            return Atlas.from_directory(path.parent, path.name)
    except (AtlasError, OSError, ValueError):
        return None
    return None


__all__ = ["Atlas", "AtlasError", "find_atlas_jar", "load_atlas", "BUILTIN_ATLAS"]
