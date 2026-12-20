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
from PySide6.QtWidgets import QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget

from src.BMLCore import registrar
from ...options.tabBar import TabBar
from ...resources import NAV_MENU
from ...registry import Box, registry


@registrar("core/download.tabs").add("game", title="core.wid.pages.download.game", icon=NAV_MENU)
class Game(QWidget):
    def __init__(self, parent=None, text=None, icon=None):
        super().__init__()
        # 条目 init 收到的是 Box（见 sources/_init.unpack_box 的说明）
        parent, text, icon = unpack_box(parent, text, icon)
        self.parent = parent
        self.text = text
        self.icon = icon
        self.init_wid()

    def init_wid(self):
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(10, 10, 10, 10)
        self.layout.setSpacing(0)

        self.top = self.Top(self)
        self.layout.addWidget(self.top,0)

        self.line = QWidget()
        self.line.setFixedHeight(1)
        self.line.setProperty("wid", "line")
        self.line.setAttribute(Qt.WA_StyledBackground, True)
        self.layout.addWidget(self.line,0)

        self.main = self.Main(self)
        self.layout.addWidget(self.main, 1)
    
    class Top(QWidget):
        def __init__(self, parent=None):
            super().__init__()
            self.parent = parent
            self.setFixedHeight(35)  # 30 按钮 + 5 底部横向滑块
            self.init_wid()

        def init_wid(self):
            self.layout = QHBoxLayout(self)
            self.layout.setContentsMargins(0, 0, 0, 0)
            self.layout.setSpacing(0)

            # 横向区：滚轮转为横向滚动，空白处可拖拽
            self.tabs = TabBar(self, scroll=True)
            self.layout.addWidget(self.tabs)

        def add_btn(self, text=None, icon=None, color=True):
            return self.tabs.add(text, icon, color=color)

    class Main(QWidget):
        def __init__(self, parent=None):
            super().__init__()
            self.parent = parent
            self.init_wid()

        def init_wid(self):
            self.layout = QVBoxLayout(self)
            self.layout.setContentsMargins(0, 0, 0, 0)
            self.layout.setSpacing(0)
            self.layout.setAlignment(Qt.AlignHCenter)

            # 页面栈（每个 Template 自带滚动 + 按钮栏）
            self.stack = QStackedWidget()
            self.layout.addWidget(self.stack, 1)

            self.pages_ = []
            self.btns_ = []

            # 每个源在自己的模块中登记，允许插件添加或移除来源。
            for e in registry.entries("core.download.sources"):
                page = self.add_page(e, color=getattr(e.init, "tint_icon", True))
                registry.bind("core.download.sources", e.key, main=page, btn=page.btn)

        def add_page(self, entry, color=True):
            """按条目建一个下载源：备好页签按钮 → 交给条目的 init 去造。"""
            btn = self.parent.top.add_btn(entry.title, entry.icon, color=color)
            page_ = entry.init(Box(parent=self, entry=entry))
            self.pages_.append(page_)
            self.btns_.append(btn)
            self.stack.addWidget(page_)
            page_.btn = btn
            btn.clicked.connect(lambda: self.stack.setCurrentWidget(page_))
            if len(self.btns_) == 1:
                btn.click()
            return page_

# 三个源在 sources/ 下（Template 在 sources/_init.py），import 即登记
from .sources._init import unpack_box
