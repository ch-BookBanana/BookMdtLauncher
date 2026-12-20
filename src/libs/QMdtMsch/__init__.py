# -*- coding: utf-8 -*-
"""QMdtMsch：内置的 Mindustry 蓝图（.msch）读写与预览库。

用法::

    from src.libs.QMdtMsch import parse_file, render_to_file, RenderOptions

    schem = parse_file("example.msch")
    render_to_file(schem, "preview.png", RenderOptions(
        assets_root=r"C:\\...\\Mindustry-master\\core"))

数据层不依赖 Qt；渲染层使用 PySide6 的 QImage/QPainter。
"""

from .model import (
    DEFAULT_VERSION, HEADER, MAX_SIZE, MschError,
    BuildingRef, ContentRef, NamedRef, Point, PointArray, QMdtMsch,
    Schematic, Stile, TeamRef, Vec2, encode, load, parse, parse_file,
)
from .atlas import BUILTIN_ATLAS, Atlas, AtlasError, load_atlas
from .render import AssetLibrary, RenderOptions, render, render_to_file
from .widget import QMdtMschView, QMdtMschWidget

__all__ = [
    "DEFAULT_VERSION", "HEADER", "MAX_SIZE", "MschError",
    "BuildingRef", "ContentRef", "NamedRef", "Point", "PointArray",
    "QMdtMsch", "Schematic", "Stile", "TeamRef", "Vec2",
    "encode", "load", "parse", "parse_file",
    "AssetLibrary", "RenderOptions", "render", "render_to_file",
    "Atlas", "AtlasError", "BUILTIN_ATLAS", "load_atlas",
    "QMdtMschWidget", "QMdtMschView",
]
