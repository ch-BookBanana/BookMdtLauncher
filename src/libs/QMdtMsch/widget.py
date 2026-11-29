# -*- coding: utf-8 -*-
"""QMdtMsch 的 Qt 控件。

数据对象 ``QMdtMsch`` 只负责 .msch；显示交给 ``QMdtMschWidget``：
    view = QMdtMschWidget("a.msch")
    view.setSchematic(QMdtMsch("b.msch"))
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Property, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QSizePolicy, QWidget

from .model import QMdtMsch, Schematic
from .render import RenderOptions, render


class QMdtMschWidget(QWidget):
    """显示蓝图预览的控件；按控件大小等比缩放，不拉伸变形。"""

    loaded = Signal(object)
    loadFailed = Signal(str)
    changed = Signal()

    def __init__(self, schematic=None, parent=None,
                 options: RenderOptions | None = None):
        # 兼容 Qt 习惯：第一个参数传 parent 也认
        if isinstance(schematic, QWidget) and parent is None:
            schematic, parent = None, schematic
        super().__init__(parent)
        self._schematic: QMdtMsch | Schematic | None = None
        self._source_path = ""
        self._options = options or RenderOptions()
        self._image = QImage()
        self._error = ""
        self._last_rect = QRectF()
        self._last_scale = 0.0
        self.setMinimumSize(160, 120)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setAcceptDrops(True)
        if schematic is not None:
            self.setSchematic(schematic)

    # ---------- 数据 ----------
    @property
    def schematic(self):
        return self._schematic

    @property
    def image(self) -> QImage:
        return self._image

    @property
    def error(self) -> str:
        return self._error

    # Qt 可直接读取的值；QML / Designer 也能通过 Property 访问。
    @Property(str)
    def schematicName(self) -> str:
        return self._schematic.name() if self._schematic is not None else ""

    @Property(int)
    def gridWidth(self) -> int:
        return self._schematic.width if self._schematic is not None else 0

    @Property(int)
    def gridHeight(self) -> int:
        return self._schematic.height if self._schematic is not None else 0

    @Property(int)
    def tileCount(self) -> int:
        return len(self._schematic.tiles) if self._schematic is not None else 0

    @Property(int)
    def blockCount(self) -> int:
        return self.tileCount

    @Property(int)
    def tileSize(self) -> int:
        return int(self._options.tile_size)

    @Property(int)
    def padding(self) -> int:
        return int(self._options.padding)

    @Property(int)
    def imageWidth(self) -> int:
        return self._image.width() if not self._image.isNull() else 0

    @Property(int)
    def imageHeight(self) -> int:
        return self._image.height() if not self._image.isNull() else 0

    @Property(float)
    def displayScale(self) -> float:
        if self._last_scale > 0:
            return self._last_scale
        return self.fitScale()

    @Property(float)
    def fitScale(self) -> float:
        if self._image.isNull():
            return 0.0
        available = self.contentsRect()
        if available.width() <= 0 or available.height() <= 0:
            return 0.0
        return min(available.width() / self._image.width(),
                   available.height() / self._image.height())

    @Property(int)
    def displayWidth(self) -> int:
        return int(round(self.imageWidth * self.displayScale))

    @Property(int)
    def displayHeight(self) -> int:
        return int(round(self.imageHeight * self.displayScale))

    @property
    def renderRect(self) -> QRectF:
        if self._last_rect.isValid():
            return QRectF(self._last_rect)
        if self._image.isNull():
            return QRectF()
        scale = self.fitScale()
        width = self._image.width() * scale
        height = self._image.height() * scale
        area = QRectF(self.contentsRect())
        return QRectF(area.center().x() - width / 2,
                      area.center().y() - height / 2, width, height)

    @Property(str)
    def sourcePath(self) -> str:
        return self._source_path

    @Property(bool)
    def ready(self) -> bool:
        return self._schematic is not None and not self._image.isNull()

    @property
    def labels(self) -> list[str]:
        return list(self._schematic.labels) if self._schematic is not None else []

    @property
    def tags(self) -> dict[str, str]:
        return dict(self._schematic.tags) if self._schematic is not None else {}

    @property
    def metadata(self) -> dict:
        return {
            "name": self.schematicName,
            "width": self.gridWidth,
            "height": self.gridHeight,
            "tiles": self.tileCount,
            "labels": self.labels,
            "source": self._source_path,
        }

    def setSchematic(self, value) -> None:
        """设置蓝图：QMdtMsch、Schematic、路径、bytes 或 base64。"""
        try:
            if isinstance(value, Schematic) and not isinstance(value, QMdtMsch):
                obj = QMdtMsch()
                obj.width = value.width
                obj.height = value.height
                obj.tags = dict(value.tags)
                obj.labels = list(value.labels)
                obj.tiles = list(value.tiles)
                obj.version = value.version
            elif isinstance(value, QMdtMsch):
                obj = value
            else:
                obj = QMdtMsch(value)
            image = render(obj, self._options)
        except Exception as exc:
            self._schematic = None
            self._image = QImage()
            self._error = str(exc)
            self.update()
            self.changed.emit()
            self.loadFailed.emit(self._error)
            return

        self._schematic = obj
        self._source_path = getattr(obj, "source", "") or ""
        self._image = image
        self._error = ""
        self.updateGeometry()
        self.update()
        self.changed.emit()
        self.loaded.emit(obj)

    def load(self, source) -> None:
        self.setSchematic(source)

    def reload(self) -> None:
        if self._source_path:
            self.setPath(self._source_path)
        elif self._schematic is not None:
            self.setSchematic(self._schematic)

    def setPath(self, path: str | Path) -> None:
        self.setSchematic(path)

    def setTileSize(self, size: int) -> None:
        self._options.tile_size = max(1, int(size))
        if self._schematic is not None:
            self.setSchematic(self._schematic)
        else:
            self.update()

    def setPadding(self, padding: int) -> None:
        self._options.padding = max(0, int(padding))
        if self._schematic is not None:
            self.setSchematic(self._schematic)
        else:
            self.update()

    def clear(self) -> None:
        self._schematic = None
        self._image = QImage()
        self._error = ""
        self._source_path = ""
        self.update()
        self.changed.emit()

    def setRenderOptions(self, options: RenderOptions) -> None:
        self._options = options
        if self._schematic is not None:
            self.setSchematic(self._schematic)
        else:
            self.update()

    def renderOptions(self) -> RenderOptions:
        return self._options

    # ---------- Qt ----------
    def sizeHint(self) -> QSize:
        if not self._image.isNull():
            return self._image.size().boundedTo(QSize(640, 480))
        return QSize(320, 240)

    def minimumSizeHint(self) -> QSize:
        return QSize(120, 90)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 0))

        if self._image.isNull():
            painter.setPen(self.palette().color(self.foregroundRole()))
            text = self._error or "No schematic"
            painter.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, text)
            return

        image = self._image
        available = QRectF(self.contentsRect())
        if available.width() <= 0 or available.height() <= 0:
            return
        scale = min(available.width() / image.width(),
                    available.height() / image.height())
        width = image.width() * scale
        height = image.height() * scale
        target = QRectF(
            available.center().x() - width / 2,
            available.center().y() - height / 2,
            width, height,
        )
        self._last_scale = scale
        self._last_rect = QRectF(target)
        painter.drawImage(target, image)

    def dragEnterEvent(self, event) -> None:
        urls = event.mimeData().urls() if event.mimeData().hasUrls() else []
        if any(u.toLocalFile().lower().endswith(".msch") for u in urls):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path.lower().endswith(".msch"):
                self.setPath(path)
                event.acceptProposedAction()
                return
        event.ignore()


QMdtMschView = QMdtMschWidget

__all__ = ["QMdtMschWidget", "QMdtMschView"]
