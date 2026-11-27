# -*- coding: utf-8 -*-
"""页签按钮组：下载页的横向来源页签与游戏管理 Mods 页的分页栏共用。"""

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QPushButton, QWidget

from ..events import events
from ..path_utils import getPath
from ..utils import change_color, theme_icon
from .scrolls import Scroll


class TabBar(QWidget):
    """一排互斥的页签按钮，可选横向滚动。

    scroll=True 时按钮放在横向 Scroll 里（下载页来源多，放不下可拖/滚）；
    scroll=False 时直接排成一行（Mods 分页栏）。
    点击已选中按钮不会重复发 currentChanged。
    """

    currentChanged = Signal(int)

    def __init__(self, parent=None, scroll=True):
        super().__init__(parent)
        self.layout = QHBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(6)
        self.layout.setAlignment(Qt.AlignLeft)

        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.group.buttonClicked.connect(self._on_clicked)

        self.buttons = []
        self.scroll = None
        self._stretch = None
        if scroll:
            self.scroll = Scroll(self, horizontal=True, drag=True, spacing=6)
            self.layout.addWidget(self.scroll)
        else:
            self._stretch = self.layout.addStretch(1)

    def add(self, text=None, icon=None, color=True):
        btn = TabButton(text, icon, self, color)
        self.buttons.append(btn)
        self.group.addButton(btn)
        if self.scroll is not None:
            self.scroll.add(btn)
        else:
            self.layout.insertWidget(self.layout.count() - 1, btn)
        if len(self.buttons) == 1:
            btn.setChecked(True)
        return btn

    def _on_clicked(self, btn):
        self.currentChanged.emit(self.buttons.index(btn))


class TabButton(QPushButton):
    """单个页签：图标 + 文案，选中态由 QSS `wid="tab"` 画下划线。"""

    def __init__(self, text=None, icon=None, parent=None, color=True):
        super().__init__(parent)
        self.text_ = text
        self.icon_path = icon
        self.colorable = color
        self.setProperty("wid", "tab")
        self.setCheckable(True)
        self.setFixedHeight(30)
        self.setMinimumWidth(100)
        self.setIconSize(QSize(16, 16))
        self.langing()
        self.lighting(bool(events.settings["theme"]))
        events.theme.changed.connect(self.lighting)
        events.lang.changed.connect(self.langing)

    def langing(self):
        if self.text_ is not None:
            self.setText(events.lang.get(self.text_))
            self.setToolTip(events.lang.get(self.text_))

    def lighting(self, light: bool):
        if not self.icon_path:
            return
        path = getPath(self.icon_path)
        if self.colorable:
            self.setIcon(change_color(path, theme_icon(light)))
        else:
            self.setIcon(QIcon(path))
