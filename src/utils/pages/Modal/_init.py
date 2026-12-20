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
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from src.utils.events import events
from src.utils.resources import TBT_CLOSE
from src.utils.utils import change_color, theme_icon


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
        from src.utils.themeScope import theme_scope
        theme_scope.register(wid)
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


class OverlayCard(QWidget):
    """叠加浮层里的卡片底板：标题栏（标题 + ×）+ 分割线 + 内容区。

    遮罩与居中由 FloatingOverlay 提供，这里只画面板。子类给标题、尺寸，
    再往 init_body(layout) 里塞控件。

    为什么要有这一层：以前各处弹窗各写一份标题栏，尺寸/关闭按钮/主题取色
    各差一点；更糟的是有人图省事直接用 QInputDialog / QMessageBox —— 那是
    系统窗口，不跟主题、不走遮罩，和宿主界面完全不一个东西。
    宿主里的弹窗一律用这个底板 + overlayRequested 挂上去。
    """

    WIDTH = 380
    HEIGHT = 190
    TITLE_KEY = ""

    def __init__(self, parent=None):
        super().__init__()
        self.parent = parent
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setProperty("wid", "panel-alt")
        self._light = bool(events.settings.get("theme"))
        self.init_wid()
        self.langing()
        self.lighting(self._light)
        events.lazy_theme(self, self.lighting)
        events.lazy_lang(self, self.langing)

    def init_wid(self):
        self.setFixedSize(self.WIDTH, self.HEIGHT)
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(0)
        self.layout.setAlignment(Qt.AlignTop)

        self.top = QWidget()
        self.top.setProperty("wid", "plain")
        self.top.setFixedHeight(30)
        self.layout.addWidget(self.top, 0)
        self.top_l = QHBoxLayout(self.top)
        self.top_l.setContentsMargins(15, 0, 3, 0)
        self.top_l.setSpacing(0)

        self.title = QLabel()
        self.title.setProperty("wid", "title")
        self.title.setStyleSheet("font-size: 16px;")
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.top_l.addWidget(self.title, 1)

        self.btn_close = QPushButton()
        self.btn_close.setFixedSize(24, 24)
        self.btn_close.setProperty("wid", "btn-tool")
        self.btn_close.clicked.connect(self._close)
        self.top_l.addWidget(self.btn_close, 0)

        self.line = QWidget()
        self.line.setProperty("wid", "line")
        self.line.setFixedHeight(1)
        self.layout.addWidget(self.line, 0)

        self.body = QWidget()
        self.body.setProperty("wid", "plain")
        self.layout.addWidget(self.body, 1)
        self.body_l = QVBoxLayout(self.body)
        self.body_l.setContentsMargins(15, 10, 15, 15)
        self.body_l.setSpacing(8)
        self.body_l.setAlignment(Qt.AlignTop)
        self.init_body(self.body_l)

    def init_body(self, layout):
        """内容区：子类往这个布局里塞控件。"""
        pass

    def langing(self):
        self.title.setText(events.lang.get(self.TITLE_KEY))
        self.btn_close.setToolTip(events.lang.get("core.text.close"))

    def lighting(self, light):
        self._light = bool(light)
        self.btn_close.setIcon(QIcon(change_color(TBT_CLOSE, theme_icon(light)).pixmap(24, 24)))

    def _close(self):
        events.emit("overlayClosed", self, True)
