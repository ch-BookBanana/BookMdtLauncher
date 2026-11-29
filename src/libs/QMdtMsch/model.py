# -*- coding: utf-8 -*-
"""Mindustry schematic (`.msch`) 读写。

格式来自 Mindustry ``Schematics.java``：
    b"msch" + version(1) + zlib(
        width:u16, height:u16,
        tag_count:u8, [tag:utf, value:utf] * tag_count,
        block_type_count:u8, [name:utf] * block_type_count,
        tile_count:i32,
        [block_index:u8, x:i16, y:i16, config:object, rotation:u8] * tile_count
    )

config 是 Mindustry ``TypeIO`` 的带类型对象；本模块覆盖了蓝图里常见的类型，
未知类型会抛 ``MschError``，不会静默错位。
"""

from __future__ import annotations

import base64
import json
import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator

HEADER = b"msch"
DEFAULT_VERSION = 1
MAX_SIZE = 128


class MschError(ValueError):
    """蓝图格式错误。"""


@dataclass(slots=True)
class ContentRef:
    """Mindustry Content 引用：类型序号 + 内容 id。"""

    type_id: int
    id: int


@dataclass(slots=True)
class Point:
    x: int
    y: int


@dataclass(slots=True)
class PointArray:
    points: list[Point] = field(default_factory=list)


@dataclass(slots=True)
class Vec2:
    x: float
    y: float


@dataclass(slots=True)
class BuildingRef:
    pos: int


@dataclass(slots=True)
class TeamRef:
    id: int


@dataclass(slots=True)
class NamedRef:
    name: str
    id: int | None = None


@dataclass(slots=True)
class Stile:
    """蓝图中的一个方块。x/y 是方块左下角所在的格坐标。"""

    block: str
    x: int
    y: int
    config: Any = None
    rotation: int = 0
    size: int = 1


@dataclass
class Schematic:
    width: int
    height: int
    tags: dict[str, str] = field(default_factory=dict)
    labels: list[str] = field(default_factory=list)
    tiles: list[Stile] = field(default_factory=list)
    version: int = DEFAULT_VERSION

    def __len__(self) -> int:
        return len(self.tiles)

    def __iter__(self) -> Iterator[Stile]:
        return iter(self.tiles)

    def name(self) -> str:
        return self.tags.get("name", "unknown")

    def description(self) -> str:
        return self.tags.get("description", "")

    def to_bytes(self, version: int = DEFAULT_VERSION) -> bytes:
        return encode(self, version=version)

    def to_base64(self, version: int = DEFAULT_VERSION) -> str:
        return base64.standard_b64encode(self.to_bytes(version)).decode("ascii")

    def write_file(self, path: str | Path, version: int = DEFAULT_VERSION) -> None:
        Path(path).write_bytes(self.to_bytes(version))


class _Reader:
    __slots__ = ("data", "pos")

    def __init__(self, data: bytes | bytearray):
        self.data = memoryview(data)
        self.pos = 0

    def take(self, n: int) -> bytes:
        if n < 0 or self.pos + n > len(self.data):
            raise MschError("schematic data ended early")
        out = self.data[self.pos:self.pos + n].tobytes()
        self.pos += n
        return out

    def u8(self) -> int:
        return self.take(1)[0]

    def i8(self) -> int:
        return struct.unpack(">b", self.take(1))[0]

    def u16(self) -> int:
        return struct.unpack(">H", self.take(2))[0]

    def i16(self) -> int:
        return struct.unpack(">h", self.take(2))[0]

    def i32(self) -> int:
        return struct.unpack(">i", self.take(4))[0]

    def i64(self) -> int:
        return struct.unpack(">q", self.take(8))[0]

    def f32(self) -> float:
        return struct.unpack(">f", self.take(4))[0]

    def f64(self) -> float:
        return struct.unpack(">d", self.take(8))[0]

    def utf(self) -> str:
        n = self.u16()
        return self.take(n).decode("utf-8", "replace")

    def obj(self) -> Any:
        kind = self.u8()
        if kind == 0:
            return None
        if kind == 1:
            return self.i32()
        if kind == 2:
            return self.i64()
        if kind == 3:
            return self.f32()
        if kind == 4:
            return self.utf()
        if kind == 5:
            return ContentRef(self.u8(), self.u16())
        if kind == 6:
            return [self.i32() for _ in range(self.i16())]
        if kind == 7:
            return Point(self.i32(), self.i32())
        if kind == 8:
            points = []
            for _ in range(self.u8()):
                packed = self.i32()
                low = packed & 0xFFFF
                points.append(Point(packed >> 16, low - 0x10000 if low >= 0x8000 else low))
            return PointArray(points)
        if kind == 9:
            return ContentRef(self.u8(), self.u16())
        if kind == 10:
            return bool(self.u8())
        if kind == 11:
            return self.f64()
        if kind == 12:
            return BuildingRef(self.i32())
        if kind == 13:
            return NamedRef("LAccess", self.i16())
        if kind == 14:
            return self.take(self.i32())
        if kind == 16:
            return [bool(self.u8()) for _ in range(self.i32())]
        if kind == 17:
            return NamedRef("unit", self.i32())
        if kind == 18:
            return [Vec2(self.f32(), self.f32()) for _ in range(self.i16())]
        if kind == 19:
            return Vec2(self.f32(), self.f32())
        if kind == 20:
            return TeamRef(self.u8())
        if kind == 21:
            return [self.i32() for _ in range(self.i16())]
        if kind == 22:
            return [self.obj() for _ in range(self.i32())]
        if kind == 23:
            return NamedRef("unitCommand", self.i16())
        raise MschError("unsupported schematic config object type: %d" % kind)


class _Writer:
    __slots__ = ("data",)

    def __init__(self):
        self.data = bytearray()

    def u8(self, v: int) -> None:
        self.data += struct.pack(">B", v & 0xFF)

    def i16(self, v: int) -> None:
        self.data += struct.pack(">h", v)

    def u16(self, v: int) -> None:
        self.data += struct.pack(">H", v & 0xFFFF)

    def i32(self, v: int) -> None:
        self.data += struct.pack(">i", v)

    def i64(self, v: int) -> None:
        self.data += struct.pack(">q", v)

    def f32(self, v: float) -> None:
        self.data += struct.pack(">f", float(v))

    def f64(self, v: float) -> None:
        self.data += struct.pack(">d", float(v))

    def utf(self, s: str) -> None:
        raw = s.encode("utf-8")
        if len(raw) > 0xFFFF:
            raise MschError("UTF string too long")
        self.u16(len(raw))
        self.data += raw

    def obj(self, value: Any) -> None:
        if value is None:
            self.u8(0)
        elif isinstance(value, bool):
            self.u8(10)
            self.u8(1 if value else 0)
        elif isinstance(value, int):
            self.u8(1)
            self.i32(value)
        elif isinstance(value, float):
            self.u8(3)
            self.f32(value)
        elif isinstance(value, str):
            self.u8(4)
            self.utf(value)
        elif isinstance(value, ContentRef):
            self.u8(5)
            self.u8(value.type_id)
            self.u16(value.id)
        elif isinstance(value, Point):
            self.u8(7)
            self.i32(value.x)
            self.i32(value.y)
        elif isinstance(value, PointArray):
            self.u8(8)
            self.u8(len(value.points))
            for point in value.points:
                self.i32(((point.x & 0xFFFF) << 16) | (point.y & 0xFFFF))
        elif isinstance(value, Vec2):
            self.u8(19)
            self.f32(value.x)
            self.f32(value.y)
        elif isinstance(value, BuildingRef):
            self.u8(12)
            self.i32(value.pos)
        elif isinstance(value, TeamRef):
            self.u8(20)
            self.u8(value.id)
        elif isinstance(value, NamedRef):
            if value.name == "LAccess":
                self.u8(13)
                self.u16(value.id or 0)
            elif value.name == "unit":
                self.u8(17)
                self.i32(value.id or 0)
            elif value.name == "unitCommand":
                self.u8(23)
                self.u16(value.id or 0)
            else:
                raise MschError("unsupported named reference: %s" % value.name)
        elif isinstance(value, (bytes, bytearray)):
            raw = bytes(value)
            self.u8(14)
            self.i32(len(raw))
            self.data += raw
        elif isinstance(value, (list, tuple)):
            self.u8(22)
            self.i32(len(value))
            for item in value:
                self.obj(item)
        else:
            raise MschError("unsupported config value: %r" % (value,))


def parse(data: bytes | bytearray | str, *, is_base64: bool | None = None) -> Schematic:
    """解析 `.msch` 字节或 base64 文本。"""
    if isinstance(data, str):
        raw = data.strip().encode("ascii", "strict")
        if is_base64 is None:
            is_base64 = not raw.startswith(HEADER)
        if is_base64:
            raw = base64.standard_b64decode(raw)
    else:
        raw = bytes(data)

    if len(raw) < 5 or raw[:4] != HEADER:
        raise MschError("not a Mindustry schematic (missing msch header)")
    version = raw[4]
    if version > DEFAULT_VERSION:
        raise MschError("unsupported schematic version: %d" % version)
    try:
        payload = zlib.decompress(raw[5:])
    except zlib.error as exc:
        # 有些复制/编辑工具会改坏 zlib 末尾 4 字节 Adler32，但 deflate 数据本身
        # 完整。去掉尾部校验再解一次；后续结构解析会继续校验长度/索引。
        try:
            payload = zlib.decompressobj().decompress(raw[5:-4])
        except zlib.error:
            raise MschError("schematic zlib payload is corrupt: %s" % exc) from exc
        if not payload:
            raise MschError("schematic zlib payload is corrupt: %s" % exc) from exc

    r = _Reader(payload)
    width = r.i16()
    height = r.i16()
    if width <= 0 or height <= 0 or width > MAX_SIZE or height > MAX_SIZE:
        raise MschError("invalid schematic size: %dx%d" % (width, height))

    tags: dict[str, str] = {}
    for _ in range(r.u8()):
        key = r.utf()
        tags[key] = r.utf()

    labels: list[str] = []
    raw_labels = tags.get("labels")
    if raw_labels:
        try:
            value = json.loads(raw_labels)
            if isinstance(value, list):
                labels = [str(v) for v in value]
        except (ValueError, TypeError):
            labels = []

    names = [r.utf() for _ in range(r.u8())]

    total = r.i32()
    if total < 0 or total > MAX_SIZE * MAX_SIZE:
        raise MschError("invalid tile count: %d" % total)

    tiles: list[Stile] = []
    for _ in range(total):
        index = r.u8()
        x = r.i16()
        y = r.i16()
        config = r.i32() if version == 0 else r.obj()
        rotation = r.u8()
        if index >= len(names):
            raise MschError("block dictionary index out of range: %d" % index)
        if names[index] == "air":
            continue
        tiles.append(Stile(names[index], x, y, config, rotation))

    return Schematic(width, height, tags, labels, tiles, version)


def parse_file(path: str | Path) -> "QMdtMsch":
    return QMdtMsch(path)


def encode(schematic: Schematic, version: int = DEFAULT_VERSION) -> bytes:
    if version not in (0, 1):
        raise MschError("unsupported schematic version: %d" % version)
    if schematic.width <= 0 or schematic.height <= 0:
        raise MschError("schematic width/height must be positive")

    names: list[str] = []
    indexes: dict[str, int] = {}
    for tile in schematic.tiles:
        if tile.block not in indexes:
            if len(names) >= 0xFF:
                raise MschError("too many distinct block types")
            indexes[tile.block] = len(names)
            names.append(tile.block)

    tags = dict(schematic.tags)
    if schematic.labels:
        tags["labels"] = json.dumps(schematic.labels, ensure_ascii=False, separators=(",", ":"))
    else:
        tags.pop("labels", None)

    w = _Writer()
    w.i16(schematic.width)
    w.i16(schematic.height)
    w.u8(len(tags))
    for key, value in tags.items():
        w.utf(str(key))
        w.utf(str(value))
    w.u8(len(names))
    for name in names:
        w.utf(name)
    w.i32(len(schematic.tiles))
    for tile in schematic.tiles:
        w.u8(indexes[tile.block])
        w.i16(tile.x)
        w.i16(tile.y)
        if version == 0:
            if not isinstance(tile.config, int) or isinstance(tile.config, bool):
                raise MschError("version 0 only supports integer configs")
            w.i32(tile.config)
        else:
            w.obj(tile.config)
        w.u8(tile.rotation)

    return HEADER + bytes((version,)) + zlib.compress(bytes(w.data))


class QMdtMsch(Schematic):
    """Qt 风格的蓝图对象：``QMdtMsch("path/to/x.msch")``。

    - 传文件路径：从磁盘读取；
    - 传 bytes / bytearray：按 .msch 字节解析；
    - 传 str：优先当路径，不存在时按 base64 解析；
    - 不传：空的 1x1 蓝图，便于后续 add tile。
    """

    def __init__(self, source: str | Path | bytes | bytearray | None = None,
                 *, is_base64: bool | None = None):
        self.source: str | None = None
        if source is None:
            super().__init__(1, 1)
            return

        if isinstance(source, Path):
            self.source = str(source)
            data = source.read_bytes()
        elif isinstance(source, str):
            try:
                path = Path(source)
                if path.is_file():
                    self.source = str(path)
                    data = path.read_bytes()
                else:
                    data = source
            except OSError:
                data = source
        else:
            data = source

        parsed = parse(data, is_base64=is_base64)
        super().__init__(
            parsed.width, parsed.height, parsed.tags, parsed.labels,
            parsed.tiles, parsed.version,
        )

    @classmethod
    def from_data(cls, data: bytes | bytearray | str,
                  *, is_base64: bool | None = None) -> "QMdtMsch":
        return cls(data, is_base64=is_base64)

    def to_image(self, options=None):
        """渲染为 QImage；``options`` 为 RenderOptions。"""
        from .render import render
        return render(self, options)

    def save_image(self, path: str | Path, options=None) -> Path:
        """渲染并保存 PNG。"""
        from .render import render_to_file
        return render_to_file(self, path, options)

    def __repr__(self) -> str:
        return "QMdtMsch(%r, %dx%d, %d tiles)" % (
            self.name(), self.width, self.height, len(self.tiles))


def load(source: str | Path | bytes | bytearray,
         *, is_base64: bool | None = None) -> QMdtMsch:
    return QMdtMsch(source, is_base64=is_base64)


__all__ = [
    "HEADER", "DEFAULT_VERSION", "MAX_SIZE", "MschError",
    "ContentRef", "Point", "PointArray", "Vec2", "BuildingRef",
    "TeamRef", "NamedRef", "Stile", "Schematic",
    "parse", "parse_file", "load", "QMdtMsch", "encode",
]
