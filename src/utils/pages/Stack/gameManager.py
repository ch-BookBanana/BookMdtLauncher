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

游戏管理浮层：容器 GameManager。具体功能页在 gameSettings.py / mods.py。
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QButtonGroup, QHBoxLayout, QScrollArea,
                               QStackedWidget, QVBoxLayout, QWidget)

from src.utils.options.navBtn import NavBtn
from src.utils.options.scrolls import Scroll
from src.utils.registry import Box, registry
from src.BMLCore import registrar


@registrar("core/stacks").add(
    "gameManager", title="core.wid.pages.gameManager")
class GameManager(QWidget):
    """**指定实例**的游戏管理浮层。

    管哪个实例由打开的人给（见 register 里的 b.game），这里不摸全局默认值：
    摸全局的话这个浮层就只能管默认那一个，想给别的实例开管理没处表达，
    而且「为什么管的是它」会藏进构造函数里 —— 出事时只看得到一个 None。
    """

    def __init__(self, box):
        super().__init__()
        self.parent = box.parent
        self.game = box.game
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.init_wid()

    def init_wid(self):
        self.layout = QHBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(0)

        self.left = QWidget()
        self.left.setFixedWidth(NavBtn.WIDTH)
        self.left.setAttribute(Qt.WA_StyledBackground, True)
        self.left_layout = QVBoxLayout(self.left)
        self.left_layout.setContentsMargins(0, 0, 0, 0)
        self.left_layout.setSpacing(0)

        self.scroll = Scroll(self.left)
        self.left_layout.addWidget(self.scroll)
        self.group = QButtonGroup(self)

        self.line = QWidget()
        self.line.setProperty("wid", "line")
        self.line.setFixedWidth(1)
        self.line.setAttribute(Qt.WA_StyledBackground, True)

        # 右栏：各功能页
        self.pages = QStackedWidget()

        self.layout.addWidget(self.left, 0)
        self.layout.addWidget(self.line, 0)
        self.layout.addWidget(self.pages, 1)

        self._build_pages()

    @staticmethod
    def _reset_page_scroll(wid):
        for area in [wid] + wid.findChildren(QScrollArea):
            if isinstance(area, QScrollArea):
                area.verticalScrollBar().setValue(0)

    def _switch_page(self, wid):
        self._reset_page_scroll(wid)
        self.pages.setCurrentWidget(wid)

    def _build_pages(self):
        """按 core.gameManager.pages 构建左栏与右栏。

        子页的 init 由各自提供（注册方知道怎么造），这里只备一个 parent
        （就是本浮层，子页要用 self.game 时从 b.parent.game 现取）。
        """
        self.btns = []
        for e in registry.entries("core.gameManager.pages"):
            wid = e.init(Box(parent=self, entry=e))
            self.pages.addWidget(wid)

            # text 传语言键：NavBtn 的 langing 在语言切换时自己重取
            btn = NavBtn(e.title, e.get("icon"), self.left)
            self.scroll.add(btn)
            self.group.addButton(btn)
            btn.clicked.connect(
                lambda _checked=False, w=wid: self._switch_page(w))
            self.btns.append(btn)

        if self.btns:
            self.btns[0].click()


from .GameManager import gameSettings, mods#, bps  # noqa: E402,F401
