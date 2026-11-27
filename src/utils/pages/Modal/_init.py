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

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget, QGridLayout

from src.utils.events import events


class _OverlayLayer(QWidget):
    """一页浮层自带的全屏事件屏障。

    每层都是一个铺满遮罩的 QWidget，页面只是它里面的子控件；这样叠第二层时
    点击不会落到下层页面，第二层还会在同一条遮罩上再压一层暗色。
    """

    def __init__(self, parent, alpha):
        super().__init__(parent)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAttribute(Qt.WA_NoMousePropagation, True)
        self.setObjectName("overlayLayer")
        if alpha:
            self.setStyleSheet(
                "QWidget#overlayLayer {"
                f"background-color: rgba(0, 0, 0, {alpha});"
                "}")
        self.layout = QGridLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(0)
        self.layout.setAlignment(Qt.AlignCenter)

    def mousePressEvent(self, event):
        # 铺满的层自己吃掉点击，事件不往父级/下层走
        events.emit("dragRequested", "begin", event)
        event.accept()

    def mouseMoveEvent(self, event):
        events.emit("dragRequested", "move", event)
        event.accept()

    def mouseReleaseEvent(self, event):
        events.emit("dragRequested", "end", event)
        event.accept()


class FloatingOverlay(QWidget):
    """叠加形悬浮窗：注册方式与 FloatingStack 相同（add_page/pop_page/clear + close_page 闭包），
    但页面为叠加显示（后进者盖在上层、互不销毁）。
    每一页都有自己的全屏层，所以双层时每层各有一层遮罩，点击不会穿到下一层。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.parent = parent
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setProperty("wid_", "scrim")
        self.setStyleSheet(
            'QWidget[wid_="scrim"]{background-color: rgba(0,0,0,0.5);}')
        self._pages = []
        self._layers = {}
        self.init_wid()
        self.hide()

    def init_wid(self):
        self.layout = QGridLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(0)
        self.layout.setAlignment(Qt.AlignCenter)

    def add_page(self, wid):
        if wid in self._pages:
            self.pop_page(wid, deletable=False)

        wid.setAttribute(Qt.WA_NoMousePropagation, True)

        def close_page():
            self.pop_page(wid)

        wid.close_page = close_page

        # 第一层只借用宿主遮罩；第二层起每层再叠一层暗色
        alpha = 0.0 if not self._pages else 0.35
        layer = _OverlayLayer(self, alpha)
        layer.layout.addWidget(wid, 0, 0, Qt.AlignCenter)
        self.layout.addWidget(layer, 0, 0)
        self._layers[wid] = layer
        self._pages.append(wid)

        layer.show()
        wid.show()
        layer.raise_()
        self.show()

    def pop_page(self, wid=None, deletable=True):
        if wid is None:
            wid = self._pages[-1] if self._pages else None
        if wid is None or wid not in self._pages:
            return
        self._pages.remove(wid)
        layer = self._layers.pop(wid, None)
        if layer is not None:
            self.layout.removeWidget(layer)
            layer.layout.removeWidget(wid)
            layer.hide()
        wid.setParent(None)
        wid.hide()
        on_close = getattr(wid, "on_close", None)
        if on_close is not None:
            on_close()
        if deletable:
            wid.deleteLater()
        if layer is not None:
            layer.deleteLater()
        if self._pages:
            self._layers[self._pages[-1]].raise_()
        else:
            self.hide()

    def clear(self, deletable=True):
        while self._pages:
            self.pop_page(self._pages[0], deletable=deletable)
        self.hide()

    def showEvent(self, event):
        super().showEvent(event)
        self.raise_()

    def mousePressEvent(self, event):
        events.emit("dragRequested", "begin", event)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        events.emit("dragRequested", "move", event)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        events.emit("dragRequested", "end", event)
        super().mouseReleaseEvent(event)
