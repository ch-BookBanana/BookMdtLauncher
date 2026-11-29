# -*- coding: utf-8 -*-
"""把 Schematic 画成预览图。

实现参考 Mindustry 的 ``Schematics.getBuffer``：
- 每格 32px，四周留 2 格 padding；
- 先画方块 footprint 阴影，再按 y/x 顺序画贴图；
- 默认使用 ``assets-raw/sprites/blocks`` 的原始 png；
- 找不到贴图时画带方块名的占位块，保证不会因为缺素材整张空白。

这不是 Mindustry 的完整 block drawer 移植：传送带连接、炮塔炮管、桥的
tiling 等特殊绘制会被近似为 base/top 贴图。数据层仍是完整的 .msch。
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPen, QPolygonF

from .atlas import Atlas, AtlasError, find_atlas_jar, load_atlas
from .model import ContentRef, Point, PointArray, Schematic, Stile

DEFAULT_TILE = 32
DEFAULT_PADDING = 2
_BLOCK_DIR = Path("assets-raw") / "sprites" / "blocks"
_BG_REL = Path("assets") / "sprites" / "schematic-background.png"

# 常见 item 的 content id（Mindustry 当前版本）。
_ITEM_NAMES = {
    0: "copper", 1: "lead", 2: "metaglass", 3: "graphite",
    4: "sand", 5: "coal", 6: "titanium", 7: "thorium",
    8: "scrap", 9: "silicon", 10: "plastanium", 11: "phase-fabric",
    12: "surge-alloy", 13: "spore-pod", 14: "blast-compound",
    15: "pyratite", 16: "beryllium", 17: "tungsten", 18: "oxide",
    19: "carbide", 20: "fissile-matter", 21: "dormant-cyst",
}


def _tint_mask(image: QImage, color: QColor) -> QImage:
    """按 team mask 的明暗重新着色，保留高光和暗面，而不是纯色/屏幕过曝。"""
    src = image.convertToFormat(QImage.Format_ARGB32)
    out = QImage(src.size(), QImage.Format_ARGB32_Premultiplied)
    out.fill(Qt.transparent)
    hue, sat, _value, _alpha = color.getHsv()
    if hue < 0:
        hue = 0
    for y in range(src.height()):
        for x in range(src.width()):
            pixel = src.pixelColor(x, y)
            alpha = pixel.alpha()
            if alpha == 0:
                continue
            gray = (pixel.red() * 299 + pixel.green() * 587 + pixel.blue() * 114) // 1000
            # 亮部保留高光，暗部仍压暗，只换色相/饱和度。
            value = min(255, int(gray * 1.25))
            out.setPixelColor(x, y, QColor.fromHsv(hue, sat, value, alpha))
    return out


def _content_name(config) -> str | None:
    if isinstance(config, ContentRef) and config.type_id == 0:
        return _ITEM_NAMES.get(config.id)
    if isinstance(config, str) and config:
        return config
    return None


@dataclass
class RenderOptions:
    # 与 Mindustry 的 Schematics.padding 一致：总留白格数（默认 2 = 每边 1 格）
    tile_size: int = DEFAULT_TILE
    padding: int = DEFAULT_PADDING
    background: bool = True
    shadow: bool = True
    fallback: bool = True
    assets_root: str | Path | None = None
    atlas: str | Path | None = None
    team_color: str = "#ffd37f"
    # True: 模拟编辑器世界（含 team 色）；False: 模拟官方 SchematicImage 预览。
    world_context: bool = True
    show_connections: bool = True
    asset_library: "AssetLibrary | None" = None


class AssetLibrary:
    """定位贴图：优先用 mdt.jar 的 sprites.aatls，退回 assets-raw。"""

    def __init__(self, root: str | Path | None = None,
                 atlas: str | Path | None = None):
        self.root = Path(root).expanduser().resolve() if root else None
        self.blocks = self._find_blocks_dir(self.root)
        self.background = self._find_background(self.root)
        self._index: dict[str, Path] = {}
        if self.blocks is not None and self.blocks.is_dir():
            for path in self.blocks.rglob("*.png"):
                self._index.setdefault(path.stem.lower(), path)
        self.atlas: Atlas | None = None
        if atlas is None:
            # 先内置图集；没有或用不了再找运行目录里的 mdt.jar。
            self.atlas = load_atlas(None)
            if self.atlas is None:
                try:
                    external = find_atlas_jar(None) or find_atlas_jar(self.root)
                except Exception:
                    external = None
                self.atlas = load_atlas(external)
        else:
            self.atlas = load_atlas(atlas)

    @staticmethod
    def _find_blocks_dir(root: Path | None) -> Path | None:
        candidates: list[Path] = []
        if root is not None:
            candidates += [root, root / "blocks", root / _BLOCK_DIR,
                           root / "core" / _BLOCK_DIR]
        else:
            env = os.environ.get("QMdtMsch_ASSETS") or os.environ.get("MINDUSTRY_ASSETS")
            if env:
                candidates.append(Path(env).expanduser())
            cwd = Path.cwd()
            for parent in (cwd, *cwd.parents):
                candidates.append(parent / "Mindustry-master" / "core")
                candidates.append(parent / "Mindustry-master" / "core" / _BLOCK_DIR)
                candidates.append(parent / "项目" / "Mindustry-master" / "core")
                candidates.append(parent / "项目" / "Mindustry-master" / "core" / _BLOCK_DIR)
        for candidate in candidates:
            if (candidate / "walls").is_dir() or (candidate / "defense").is_dir():
                return candidate
            if candidate.is_dir() and any(candidate.glob("*/*.png")):
                return candidate
        return None

    @staticmethod
    def _find_background(root: Path | None) -> Path | None:
        candidates: list[Path] = []
        if root is not None:
            candidates += [root / _BG_REL, root.parent / _BG_REL,
                           root / "sprites" / "schematic-background.png"]
        else:
            cwd = Path.cwd()
            for parent in (cwd, *cwd.parents):
                candidates += [
                    parent / "Mindustry-master" / "core" / _BG_REL,
                    parent / "项目" / "Mindustry-master" / "core" / _BG_REL,
                ]
        for candidate in candidates:
            if candidate.is_file():
                return candidate
        return None

    def path_for(self, block: str, rotation: int = 0) -> Path | None:
        key = block.lower()
        # 方块本身的 base 图最重要；preview 只是 UI 图标，不能当整块。
        path = self._index.get(key)
        if path is not None:
            return path
        # 传送带/管道按方向拆成 conveyor-<rotation>-0.png，方向已经烘进图里。
        baked = self._index.get("%s-%d-0" % (key, rotation % 4))
        if baked is not None:
            return baked
        # 管道/桥这类只有 top/bottom 分层图；top 才是可见的那层，不能拿
        # conduit-bottom-0 当整块（它基本是透明的）。
        for suffix in ("-top-%d" % (rotation % 4), "-top",
                       "-bottom-%d" % (rotation % 4), "-bottom"):
            layered = self._index.get(key + suffix)
            if layered is not None:
                return layered
        preview = self._index.get(key + "-preview")
        if preview is not None:
            return preview
        # 原始素材里部分方块带变体后缀，退而求其次找同名开头。
        for stem, candidate in self._index.items():
            if stem.startswith(key + "-") and not any(
                    marker in stem for marker in
                    ("-bottom-", "-top-", "-heat", "-team", "-glow",
                     "-light", "-pod")):
                return candidate
        return None

    def is_rotation_baked(self, block: str, rotation: int = 0) -> bool:
        return self._index.get("%s-%d-0" % (block.lower(), rotation % 4)) is not None

    def top_for(self, block: str, rotation: int = 0) -> Path | None:
        base = self.path_for(block, rotation)
        if base is None or "-top" in base.stem or base.stem.endswith("-preview"):
            return None
        # DrawTurret.drawPlan：base + preview（preview 是炮塔/炮管层），
        # 不能把 preview 当成唯一贴图。
        for candidate in (base.with_name(base.stem + "-top.png"),
                          base.with_name(base.stem + "-preview.png")):
            if candidate.is_file():
                return candidate
        return None

    def _atlas_candidates(self, block: str, rotation: int, variant: int | None = None):
        key = block.lower()
        rot = rotation % 4
        variants = []
        if variant is not None:
            variants.append(("%s-%d-0" % (key, variant), False))
            variants.append(("%s-top-%d" % (key, variant), False))
            variants.append(("%s-bottom-%d" % (key, variant), False))
        return tuple(variants) + (
            (key, False),
            ("%s-%d-0" % (key, rot), False),
            ("%s-top-%d" % (key, rot), False),
            (key + "-top", False),
            ("%s-bottom-%d" % (key, rot), False),
            (key + "-bottom", False),
            (key + "-preview", False),
        )

    def image_for(self, block: str, rotation: int = 0,
                  variant: int | None = None) -> tuple[QImage, bool]:
        """返回 (贴图, 方向是否已烘焙在贴图里)。"""
        if self.atlas is not None:
            for name, baked in self._atlas_candidates(block, rotation, variant):
                image = self.atlas.get(name)
                if image is not None and not image.isNull():
                    return image, baked
        path = self.path_for(block, rotation)
        return _load(path), False

    def top_image_for(self, block: str, rotation: int = 0) -> QImage:
        if self.atlas is not None:
            key = block.lower()
            base = self.atlas.get(key)
            if base is not None:
                # turret: base + preview（炮管/完整炮塔层）
                top = self.atlas.get(key + "-top")
                if top is None:
                    top = self.atlas.get(key + "-preview")
                return top or QImage()
        top = self.top_for(block, rotation)
        return _load(top)

    def overlay_images_for(self, block: str, rotation: int = 0):
        """返回 base 之后要叠的层：team / rotator / top。"""
        if self.atlas is None:
            return []
        key = block.lower()
        layers = []
        # 官方 fullIcon 用的是 Team.sharded 的预生成 team region，不是运行时纯色。
        team = self.atlas.get(key + "-team-sharded")
        if team is not None:
            layers.append(("normal", team))
        else:
            team = self.atlas.get(key + "-team")
            if team is not None:
                layers.append(("tint", team))
        # 只有 Drill.icons() 明确把 rotator/top 当成图标层；通用方块
        # 的 *-top 是工作状态/火焰层，不能贴进 plan 预览。
        if "drill" in key:
            # 对齐 Drill.icons()：region + rotator + top；rim 是运行时热层。
            for suffix in ("-rotator", "-top"):
                layer = self.atlas.get(key + suffix)
                if layer is not None:
                    layers.append(("normal", layer))
        # 炮塔的 DrawTurret.drawPlan 是 base + preview；preview 不是工作状态。
        preview = self.atlas.get(key + "-preview")
        if preview is not None:
            layers.append(("normal", preview))
        return layers

    def background_image(self, tile_size: int) -> QImage | None:
        image = None
        if self.atlas is not None:
            image = self.atlas.get("schematic-background")
        if image is None or image.isNull():
            if self.background is None:
                return None
            image = QImage(str(self.background))
        if image.isNull():
            return None
        return image.scaled(tile_size, tile_size,
                            Qt.KeepAspectRatio, Qt.SmoothTransformation)

    def item_image(self, name: str) -> QImage:
        if self.atlas is None or not name:
            return QImage()
        for key in ("item-%s-ui" % name, "item-%s" % name, name):
            image = self.atlas.get(key)
            if image is not None:
                return image
        return QImage()


def _sprite_size(image: QImage, tile_size: int) -> int:
    if image.isNull() or tile_size <= 0:
        return 1
    # 图集里的 originalWidth 可能带 1~2px 的裁切余量，按四舍五入取格数。
    return max(1, int(round(image.width() / tile_size)))


def _palette(name: str) -> QColor:
    """缺素材时的稳定占位色。"""
    value = sum((i + 1) * ord(ch) for i, ch in enumerate(name)) % 360
    return QColor.fromHsv(value, 90, 155)


def render(schematic: Schematic, options: RenderOptions | None = None) -> QImage:
    """渲染为 ARGB32 QImage。"""
    opt = options or RenderOptions()
    tile = max(1, int(opt.tile_size))
    padding = max(0, int(opt.padding))
    # padding 是总留白格数：2 表示左右/上下各 1 格，和原版 FrameBuffer 一致。
    margin = padding / 2.0
    width = max(1, int(round((schematic.width + padding) * tile)))
    height = max(1, int(round((schematic.height + padding) * tile)))

    image = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)

    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

    library = opt.asset_library or AssetLibrary(opt.assets_root, opt.atlas)
    background = library.background_image(tile) if opt.background else None
    if background is not None:
        for gy in range(0, height, tile):
            for gx in range(0, width, tile):
                painter.drawImage(gx, gy, background)

    if opt.shadow:
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 80))
        for stile in schematic.tiles:
            sprite, _baked = library.image_for(stile.block, stile.rotation)
            size = stile.size if stile.size > 1 else _sprite_size(sprite, tile)
            left, bottom = _block_origin(stile, size)
            painter.drawRect(QRectF(
                (margin + left) * tile + 2,
                (margin + schematic.height - bottom - size) * tile + 2,
                size * tile - 4,
                size * tile - 4,
            ))
        painter.setBrush(Qt.NoBrush)

    # 原版按 schematic.tiles 的原始顺序绘制，不在这里重排，避免遮挡关系漂移。
    positions = {(t.x, t.y): t for t in schematic.tiles}
    for stile in schematic.tiles:
        family = _family(stile.block)
        mask = _neighbor_mask(stile, positions, family) if family else 0
        _draw_stile(painter, stile, library, tile, margin, schematic.height,
                    opt.fallback, QColor(opt.team_color), opt.world_context,
                    mask)

    if opt.show_connections:
        _draw_connections(painter, schematic, library, tile, margin)

    painter.end()
    return image


def _load(path: Path | None) -> QImage:
    if path is None:
        return QImage()
    image = QImage(str(path))
    return image if not image.isNull() else QImage()


def _block_origin(stile: Stile, size: int) -> tuple[int, int]:
    """返回方块的左下角格坐标。

    Stile 的 x/y 是方块锚点，按 ``Schematics.create`` 的定义：
    footprint 从 ``x - (size - 1)//2`` 到 ``x + size//2``。
    2x2 时锚点就是左下角；3x3 时锚点是中心；4x4 时左下角要减 1。
    """
    offset = (size - 1) // 2
    return stile.x - offset, stile.y - offset


def _family(block: str) -> str | None:
    name = block.lower()
    if "conveyor" in name or name.endswith("duct"):
        return "conveyor"
    if "conduit" in name:
        return "conduit"
    return None


_ITEM_TRANSPORT = ("router", "sorter", "unloader", "junction", "gate", "driver")
_LIQUID_TRANSPORT = ("liquid-router", "liquid-junction", "pump")


def _compatible(block: str, family: str) -> bool:
    name = block.lower()
    if family == "conveyor":
        return (_family(name) == "conveyor"
                or any(part in name for part in _ITEM_TRANSPORT))
    if family == "conduit":
        return (_family(name) == "conduit"
                or any(part in name for part in _LIQUID_TRANSPORT))
    return False


def _is_directional(block: str) -> bool:
    name = block.lower()
    return _family(name) is not None or "bridge" in name


# Geometry.d4 的顺序是 E,N,W,S（bit0=E, bit1=N, bit2=W, bit3=S）。
# canonical 形状的输出方向统一为右(E)：
# 0: 左进右出           (W+E)
# 1: 上进右出           (N+E)
# 2: 左进下进右出       (W+S+E)
# 3: 左进上进下进右出   (W+N+S+E)
# 4: 上进下进右出       (N+S+E)
# 五种 canonical 形状，输出方向统一为 E；connections 用 E/N/W/S bit 表示。
_VARIANT_CONNECTIONS = {
    0: 0b0101,  # W+E
    1: 0b0011,  # N+E
    2: 0b1101,  # W+S+E
    3: 0b1111,  # W+N+S+E
    4: 0b1011,  # N+S+E
}

_MIRROR_INDEX = (0, 3, 2, 1)  # E,N,W,S -> E,S,W,N


def _map_index(index: int, mirror: bool, steps: int) -> int:
    if mirror:
        index = _MIRROR_INDEX[index]
    return (index + steps) % 4


def _map_mask(mask: int, mirror: bool, steps: int) -> int:
    out = 0
    for i in range(4):
        if mask & (1 << i):
            out |= 1 << _map_index(i, mirror, steps)
    return out


def _rotate_mask(mask: int, steps: int) -> int:
    out = 0
    for i in range(4):
        if mask & (1 << i):
            out |= 1 << ((i + steps) % 4)
    return out


def _find_tiling(mask: int, rotation: int):
    """返回 (variant, mirror_y)。

    源码 transformCase() 只改 variant 和 bits[2]（Y 镜像），
    真正朝向统一由 Draw.rect(..., plan.rotation * 90) 完成。
    所以这里先把邻居 mask 转到“输出向右”的本地坐标，再只枚举 mirror。
    """
    # 输出边不是输入；旋转到本地坐标后也要把 E 去掉再比较。
    local = _rotate_mask(mask, (-rotation) % 4) & ~0b0001
    for variant in range(5):
        # mask 只来自邻居；输出边由 rotation 决定，不是“判断方块”。
        # 所以比较时去掉 canonical 的 E 输出位。
        input_mask = _VARIANT_CONNECTIONS[variant] & ~0b0001
        if input_mask == local:
            return variant, False
        mirrored = _map_mask(input_mask, True, 0)
        if mirrored == local:
            return variant, True
    return 0, False


def _neighbor_mask(tile: Stile, tiles: dict, family: str) -> int:
    x, y = tile.x, tile.y
    mask = 0
    # Geometry.d4: 0=E, 1=N, 2=W, 3=S
    for bit, (dx, dy) in enumerate(((1, 0), (0, 1), (-1, 0), (0, -1))):
        other = tiles.get((x + dx, y + dy))
        if other is None or not _compatible(other.block, family):
            continue
        # Conveyor.blends(): 传送带之间至少一方朝向另一方；router/junction
        # 这类非方向方块只要相邻就算接上。
        if (not _is_directional(other.block)
                or tile.rotation == bit
                or other.rotation == (bit + 2) % 4):
            mask |= 1 << bit
    return mask


def _tile_center(stile: Stile, size: int, tile: int, margin: float,
                 world_height: int) -> tuple[float, float]:
    left, bottom = _block_origin(stile, size)
    return (
        (margin + left + size / 2) * tile,
        (margin + world_height - bottom - size / 2) * tile,
    )


def _draw_stretched_line(painter: QPainter, image: QImage | None,
                         start: QPointF, end: QPointF,
                         width: float, opacity: float) -> None:
    """对应 Arc Lines.line(region,...): 纹理沿线段方向拉伸，而不是平铺 brush。"""
    if image is None or image.isNull():
        return
    dx, dy = end.x() - start.x(), end.y() - start.y()
    length = math.hypot(dx, dy)
    if length <= 0:
        return
    painter.save()
    painter.setOpacity(opacity)
    painter.translate((start.x() + end.x()) / 2,
                      (start.y() + end.y()) / 2)
    painter.rotate(math.degrees(math.atan2(dy, dx)))
    painter.drawImage(QRectF(-length / 2, -width / 2, length, width), image)
    painter.restore()


def _draw_connections(painter: QPainter, schematic: Schematic,
                      library: AssetLibrary, tile: int, margin: float) -> None:
    """画 ItemBridge/LiquidBridge 和 PowerNode 的 config 连线。"""
    entries = []
    for stile in schematic.tiles:
        image, _ = library.image_for(stile.block, stile.rotation)
        size = stile.size if stile.size > 1 else _sprite_size(image, tile)
        cx, cy = _tile_center(stile, size, tile, margin, schematic.height)
        entries.append((stile, size, cx, cy))
    power_lines = []
    by_pos = {(stile.x, stile.y): (size, cx, cy) for stile, size, cx, cy in entries}

    for stile, _size, cx, cy in entries:
        config = stile.config
        name = stile.block.lower()

        # ItemBridge / LiquidBridge: config 是相对 Point2。
        if "bridge" in name and isinstance(config, Point):
            target = by_pos.get((stile.x + config.x, stile.y + config.y))
            if target is None:
                continue
            _tsize, tx, ty = target
            dx, dy = tx - cx, ty - cy
            dist = math.hypot(dx, dy)
            if dist <= 1:
                continue
            ux, uy = dx / dist, dy / dist
            # 源码从两端各缩进半个 tilesize，再用 bridgeRegion 画粗线。
            sx, sy = cx + ux * tile / 2, cy + uy * tile / 2
            ex, ey = tx - ux * tile / 2, ty - uy * tile / 2
            # Renderer.bridgeOpacity = 0.75；bridgeWidth = 6.5 (tilesize=8)
            # 官方 Lines.line(bridgeRegion, ...) 是沿线段方向拉伸纹理。
            bridge_img = library.atlas.get(name + "-bridge") if library.atlas else None
            if bridge_img is not None and not bridge_img.isNull():
                _draw_stretched_line(painter, bridge_img,
                                     QPointF(sx, sy), QPointF(ex, ey),
                                     max(2, tile * 6.5 / 8), 0.75)
            else:
                pen = QPen(QColor(255, 255, 255), max(2, tile * 6.5 / 8))
                pen.setCapStyle(Qt.FlatCap)
                painter.save()
                painter.setOpacity(0.75)
                painter.setPen(pen)
                painter.drawLine(QPointF(sx, sy), QPointF(ex, ey))
                painter.restore()

            mx, my = (sx + ex) / 2, (sy + ey) / 2
            angle = math.degrees(math.atan2(dy, dx))
            arrow = library.atlas.get(name + "-arrow") if library.atlas else None
            if arrow is not None and not arrow.isNull():
                painter.save()
                painter.translate(mx, my)
                painter.rotate(angle)
                aw = tile * 0.65
                painter.drawImage(QRectF(-aw / 2, -aw / 2, aw, aw), arrow)
                painter.restore()
            else:
                painter.setBrush(QColor(235, 235, 235, 220))
                painter.setPen(Qt.NoPen)
                painter.drawPolygon(QPolygonF([
                    QPointF(mx + math.cos(math.radians(angle)) * tile * 0.28,
                            my + math.sin(math.radians(angle)) * tile * 0.28),
                    QPointF(mx + math.cos(math.radians(angle + 150)) * tile * 0.18,
                            my + math.sin(math.radians(angle + 150)) * tile * 0.18),
                    QPointF(mx + math.cos(math.radians(angle - 150)) * tile * 0.18,
                            my + math.sin(math.radians(angle - 150)) * tile * 0.18),
                ]))
            continue

        # PowerNode: config 是 Point2[]（相对坐标）。
        if isinstance(config, PointArray):
            points = config.points
        elif isinstance(config, (list, tuple)) and all(isinstance(p, Point) for p in config):
            points = config
        else:
            continue
        if not ("power" in name or "node" in name or "tower" in name):
            continue
        for point in points:
            px, py = stile.x + point.x, stile.y + point.y
            target = None
            for other, osize, ocx, ocy in entries:
                left, bottom = _block_origin(other, osize)
                if left <= px <= left + osize - 1 and bottom <= py <= bottom + osize - 1:
                    target = (osize, ocx, ocy)
                    break
            if target is None:
                continue
            _osize, tx, ty = target
            dx, dy = tx - cx, ty - cy
            dist = math.hypot(dx, dy)
            if dist <= 1:
                continue
            ux, uy = dx / dist, dy / dist
            # 源码 drawLaser：从方块半径 - 1.5 世界像素处开始。
            pad1 = _size * tile / 2 - 1.5 / 8 * tile
            pad2 = _osize * tile / 2 - 1.5 / 8 * tile
            # Renderer.laserOpacity = 0.5；laserColor1=white, laserColor2=#fbd367。
            # 预览里 setupColor(1f) 接近白色，所以先铺一层淡黄色辉光，再画白芯。
            a = QPointF(cx + ux * pad1, cy + uy * pad1)
            b = QPointF(tx - ux * pad2, ty - uy * pad2)
            power_lines.append((a, b, name))

    # 电力连线在建筑渲染里优先级最高：所有桥线画完后统一覆盖。
    for a, b, name in power_lines:
        laser_img = library.atlas.get(name + "-laser") if library.atlas else None
        if laser_img is None and library.atlas:
            laser_img = library.atlas.get("laser")
        if laser_img is not None and not laser_img.isNull():
            _draw_stretched_line(painter, laser_img, a, b,
                                 max(1, tile * 0.25), 0.5)
        else:
            painter.save()
            painter.setOpacity(0.5)
            painter.setPen(QPen(QColor(255, 255, 255),
                                max(1, tile / 16)))
            painter.drawLine(a, b)
            painter.restore()

    painter.setPen(Qt.NoPen)
    painter.setBrush(Qt.NoBrush)


def _draw_stile(painter: QPainter, stile: Stile, library: AssetLibrary,
                tile: int, margin: float, world_height: int,
                fallback: bool, team_color: QColor,
                world_context: bool, mask: int = 0) -> None:
    family = _family(stile.block)
    if family:
        variant, mirror = _find_tiling(mask, stile.rotation)
        tiling_rot = stile.rotation
    else:
        variant, tiling_rot, mirror = None, 0, False
    base, baked = library.image_for(stile.block, stile.rotation, variant)
    size = stile.size if stile.size > 1 else _sprite_size(base, tile)
    left, bottom = _block_origin(stile, size)
    cx = (margin + left + size / 2) * tile
    # Mindustry 的 y=0 在左下角；QImage 的 y 轴向下，所以这里翻转 y。
    cy = (margin + world_height - bottom - size / 2) * tile
    side = size * tile

    if base.isNull():
        if not fallback:
            return
        painter.save()
        painter.setPen(QColor(25, 25, 25, 180))
        painter.setBrush(_palette(stile.block))
        painter.drawRoundedRect(QRectF(cx - side / 2 + 3, cy - side / 2 + 3,
                                       side - 6, side - 6), 5, 5)
        if side >= 18:
            painter.setPen(QColor(255, 255, 255, 230))
            font = QFont()
            font.setPixelSize(max(8, min(14, side // 4)))
            painter.setFont(font)
            painter.drawText(QRectF(cx - side / 2 + 4, cy - side / 2 + 4,
                                    side - 8, side - 8),
                             Qt.AlignCenter | Qt.TextWordWrap, stile.block)
        painter.restore()
        return

    painter.save()
    painter.translate(cx, cy)
    # 传送带/管道按 canonical 形状的镜像 + 旋转绘制；其他图标保持正立。
    if family:
        painter.rotate(-(tiling_rot % 4) * 90)
        if mirror:
            painter.scale(1, -1)
    painter.drawImage(QRectF(-side / 2, -side / 2, side, side), base)
    for kind, layer in library.overlay_images_for(stile.block, stile.rotation):
        if kind == "tint":
            layer = _tint_mask(layer, team_color)
        painter.drawImage(QRectF(-side / 2, -side / 2, side, side), layer)

    painter.restore()

    # 分类器/反向分类器：图标画在未旋转的世界坐标里，绝不跟着方块旋转。
    if "sorter" in stile.block:
        item_name = _content_name(stile.config)
        item = library.item_image(item_name) if item_name else QImage()
        if not item.isNull():
            icon_side = side * 0.58
            painter.drawImage(
                QRectF(cx - icon_side / 2, cy - icon_side / 2,
                       icon_side, icon_side),
                item.scaled(int(icon_side), int(icon_side),
                            Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            cross = library.image_for("cross-full", 0)[0]
            if not cross.isNull():
                painter.drawImage(
                    QRectF(cx - side / 2, cy - side / 2, side, side), cross)


def render_to_file(schematic: Schematic, path: str | Path,
                   options: RenderOptions | None = None) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    image = render(schematic, options)
    if not image.save(str(out), "PNG"):
        raise OSError("failed to save schematic preview: %s" % out)
    return out


__all__ = ["RenderOptions", "AssetLibrary", "render", "render_to_file"]
