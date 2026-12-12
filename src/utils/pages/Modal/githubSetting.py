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

GitHub 设置浮层：登录/退出、账号信息、rate 余量、延迟测试。

登录方式为 GitHub 8 位设备验证码（见 api/githubAuth.py）：用户点一下
「登录 GitHub」，浏览器打开 GitHub 验证页，面板显示验证码，输入后完成登录。
这里没有、也不该有「粘贴 token」的输入框 —— 手输长期凭据既有泄漏风险，
又会让用户在权限上做没必要的取舍。

不再支持 GitHub App OAuth 回跳或自定义 App，用户不需要配置
BML/githubApp.json 或回调地址。

原先长在 main.py 里（Window.GithubSetting，约 690 行），由 Window 在启动时
**建好并一直攥着**，打开它的按钮直接点 Window 的方法 —— 窗口因此认识这个类，
面板也永远只有那一个实例（改完配置关掉再开，看到的还是旧状态）。
现在按浮层扩展点登记（core.overlays），谁要打开就从注册表取条目现建。

面板尺寸 520x365：它是浮在窗口上的小卡片，跟设置页那条 600px 正文列不是一个口径。
"""

import os
import time

from PySide6.QtCore import QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QGridLayout, QHBoxLayout,
                               QLabel, QPushButton, QSizePolicy,
                               QStackedWidget, QVBoxLayout, QWidget)

from shiboken6 import isValid

from src.utils.api.githubAuth import open_in_browser
from src.utils.events import events
from src.utils.options.scrolls import Scroll
from src.utils.path_utils import getPath
from src.utils.qthtimer import QThTimer
from src.utils.registry import Box, registry
from src.utils.resources import (ACT_TIPS, BRAND_GITHUB, TBT_CLOSE)
from src.utils.utils import change_color, theme_icon


def sync_rate_from_api():
    """把 GithubAPI 的实时 rate 同步到 settings 内存（不写盘）。

    只是把一份内存数据挪个地方：不碰控件，所以不必挂在页面上 ——
    面板刷新与「token 校验后重取」两处都要，写成模块函数谁都能调。
    """
    rate = events.githubAPI.rate
    s = events.settings["github"]
    now = int(time.time())
    s["rate"]["core"] = {
        "remaining": rate["core"]["remaining"],
        "reset": rate["core"]["reset"],
        "reset_ts": rate["core"].get("reset_ts", 0),
        "updated_at": now,
    }
    s["rate"]["search"] = {
        "remaining": rate["search"]["remaining"],
        "reset": rate["search"]["reset"],
        "reset_ts": rate["search"].get("reset_ts", 0),
        "updated_at": now,
    }


def clear_token_data():
    """退出登录：授权包（内存 + settings）与上一个账号的 rate/用户信息一起清掉。

    只在两种时候调：用户自己点「退出登录」，或 token 被 GitHub 明确判为
    无效（401/403）。网络不通时要保留 token —— 那不是凭据的问题。
    """
    events.githubAPI.logout(events.settings)
    s = events.settings["github"]
    s["rate"]["core"] = {"remaining": None, "reset": []}
    s["rate"]["search"] = {"remaining": None, "reset": []}


class StatusLabel(QLabel):
    """空文本时自动收起，避免状态区留下一条无意义的空行。"""

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setVisible(bool(text))

    def setText(self, text):
        super().setText(text)
        self.setVisible(bool(text))


class DeviceCodeBoxes(QWidget):
    """8 个验证码格子，4-4 分组；支持拖动选中 + Ctrl+C。"""

    BOX_W = 34
    BOX_H = 48
    GAP = 6
    DASH = 10

    def __init__(self, code, parent=None):
        super().__init__(parent)
        self.code = code.replace("-", "").replace(" ", "")
        self._anchor = None
        self._cursor = None
        self.setFixedSize(8 * self.BOX_W + 7 * self.GAP + self.DASH,
                          self.BOX_H)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setToolTip("拖动选择验证码，Ctrl+C 复制")
        events.theme.changed.connect(lambda *_: self.update())

    def _rects(self):
        x = 0
        for index in range(8):
            if index == 4:
                x += self.DASH
            yield index, QRect(x, 0, self.BOX_W, self.BOX_H)
            x += self.BOX_W + self.GAP

    def _index_at(self, x):
        last = 0
        for index, rect in self._rects():
            if x < rect.left():
                return last
            if rect.contains(x, self.BOX_H // 2):
                return index
            last = index
        return 7

    def _selection(self):
        if self._anchor is None or self._cursor is None:
            return None
        return sorted((self._anchor, self._cursor))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            index = self._index_at(event.position().x())
            self._anchor = self._cursor = index
            self.setFocus()
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton and self._anchor is not None:
            self._cursor = self._index_at(event.position().x())
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def keyPressEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            if event.key() == Qt.Key_C:
                selection = self._selection()
                if selection is not None:
                    lo, hi = selection
                    QApplication.clipboard().setText(
                        self.code[lo:hi + 1])
                    event.accept()
                    return
            if event.key() == Qt.Key_A:
                self._anchor, self._cursor = 0, 7
                self.update()
                event.accept()
                return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        light = bool(events.settings.get("theme"))
        fg = QColor("#111111" if light else "#f2f2f2")
        border = QColor("#bdbdbd" if light else "#555555")
        selection = self._selection()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        font = painter.font()
        font.setPointSize(22)
        font.setBold(True)
        painter.setFont(font)
        rects = list(self._rects())
        for index, rect in rects:
            selected = (selection is not None
                        and selection[0] <= index <= selection[1])
            if selected:
                painter.setBrush(QColor(74, 158, 255, 50))
                painter.setPen(Qt.NoPen)
                painter.drawRoundedRect(rect, 7, 7)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(border, 1))
            painter.drawRoundedRect(rect, 7, 7)
            if index < len(self.code):
                painter.setPen(fg)
                painter.drawText(rect, Qt.AlignCenter, self.code[index])
            if index == 3 and len(rects) > 4:
                # 横杠画在第 4、5 格之间的完整间隙中央。
                left = rect.right() + 1
                right = rects[4][1].left()
                dash_rect = QRect(left, 0, max(1, right - left), self.BOX_H)
                painter.setPen(border)
                painter.drawText(dash_rect, Qt.AlignCenter, "-")


class LatencyBadge(QWidget):
    """延迟结果：网络/转圈图标 + 状态色文字，无胶囊底。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text = "-ms"
        self._level = "neutral"
        self._bars = 4
        self._light = bool(events.settings["theme"])
        self._angle = 0
        self.setFixedSize(100, 30)
        self.setAttribute(Qt.WA_StyledBackground, False)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addStretch(1)
        self.icon = QLabel()
        self.icon.setFixedSize(16, 16)
        layout.addWidget(self.icon, 0)
        self.text = QLabel()
        self.text.setFixedWidth(74)
        self.text.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.text.setStyleSheet("font-size: 12px;")
        layout.addWidget(self.text, 0)
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tick)
        events.theme.changed.connect(self.lighting)
        self.lighting(self._light)

    def set_status(self, text, level="neutral", bars=None):
        self._text = text
        self._level = level
        if bars is None:
            bars = {"success": 4, "warning": 2, "danger": 1}.get(level, 4)
        self._bars = max(0, min(4, int(bars)))
        if level == "checking":
            self._timer.start()
        else:
            self._timer.stop()
        self._render()

    def lighting(self, light):
        self._light = bool(light)
        self._render()

    def _tick(self):
        self._angle = (self._angle + 30) % 360
        self._render_icon()

    def _colors(self):
        if self._level == "success":
            return "#4caf50"
        if self._level == "danger":
            return "#e06c6c"
        if self._level == "warning":
            return "#ff9800"
        if self._level == "checking":
            return "#8ab4f8"
        return "#8a8a8a"

    def _render(self):
        color = self._colors()
        self.text.setText(self._text)
        self.text.setStyleSheet(f"font-size: 12px; color: {color};")
        self.setToolTip(self._text)
        self._render_icon()

    def _render_icon(self):
        color = QColor(self._colors())
        pix = QPixmap(16, 16)
        pix.fill(Qt.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(color, 1.8)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        if self._level == "checking":
            painter.drawArc(3, 3, 10, 10, self._angle * 16, 270 * 16)
        else:
            # 信号/流量：四根柱状信号，只点亮当前信号强度
            dim = QColor(color)
            dim.setAlpha(55)
            painter.setPen(Qt.NoPen)
            for index, (x, height) in enumerate(((1, 5), (5, 8), (9, 11), (13, 14))):
                painter.setBrush(color if index < self._bars else dim)
                painter.drawRoundedRect(x, 15 - height, 2, height, 1, 1)
        painter.end()
        self.icon.setPixmap(pix)


class GithubSetting(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.parent = parent
        self.init_ui()
        self.init_wid()
        self.device_overlay = None
        self.panel.body.content.deviceCode.connect(self.show_device_code)
        self.panel.body.content.deviceFinished.connect(self.close_device_overlay)
        self.hide()

    def show_device_code(self, code, url):
        self.close_device_overlay()
        self.device_overlay = self.DeviceCode(self, code, url)
        events.emit("overlayRequested", self.device_overlay)

    def close_device_overlay(self):
        if self.device_overlay is not None:
            overlay, self.device_overlay = self.device_overlay, None
            events.emit("overlayClosed", overlay, True)

    def cancel_device(self):
        try:
            events.githubAPI.cancel_authorize()
        except Exception:
            pass
        self.close_device_overlay()

    def resizeEvent(self, event):
        super().resizeEvent(event)

    def init_ui(self):
        # 遮罩与居中由所属叠加浮层（FloatingOverlay）统一提供，本页仅承载 Panel
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setProperty("wid_", "dialog-github")

    def init_wid(self):
        self.l = QHBoxLayout(self)
        self.l.setContentsMargins(0, 0, 0, 0)
        self.l.setSpacing(0)
        self.l.setAlignment(Qt.AlignCenter)

        self.panel = self.Panel(self)
        self.l.addWidget(self.panel,0)

    def showEvent(self, event):
        # 显示时提层，盖过 floatingStack 等覆盖控件
        super().showEvent(event)
        self.raise_()

    def close_(self):
        """关闭自身：从叠加浮层出叠。

        不再留着实例复用（原先传 deletable=False）—— 现在每次打开都是现建的，
        留个旧实例在叠外只会让面板停在过期数据上。

        顺手取消还在等浏览器的那次授权：面板都关了，用户不会再看到结果，
        监听端口没有理由继续开着等满三分钟。
        """
        try:
            events.githubAPI.cancel_authorize()
        except Exception:
            pass
        self.close_device_overlay()
        events.emit("overlayClosed", self, True)

    class DeviceCode(QWidget):
        """二级浮层：显示 8 位验证码，不另开窗口。"""

        def __init__(self, owner, code, url):
            super().__init__(None)
            self.owner = owner
            self.code = code
            self.url = url
            self.setFixedSize(420, 280)
            self.setAttribute(Qt.WA_StyledBackground, True)
            self.setProperty("wid", "panel")
            self.setObjectName("deviceCodeOverlay")
            self.setStyleSheet(
                "QWidget#deviceCodeOverlay { border-radius: 14px; }")
            QApplication.clipboard().setText(self.code)
            self.init_wid()
            self.langing()
            events.lang.changed.connect(self.langing)

        def init_wid(self):
            layout = QVBoxLayout(self)
            layout.setContentsMargins(22, 18, 22, 18)
            layout.setSpacing(0)

            header = QHBoxLayout()
            header.setContentsMargins(0, 0, 0, 0)
            header.setSpacing(10)

            brand = QLabel()
            brand.setFixedSize(30, 30)
            brand.setPixmap(QPixmap(getPath(BRAND_GITHUB)).scaled(
                30, 30, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            header.addWidget(brand, 0, Qt.AlignTop)

            titles = QVBoxLayout()
            titles.setContentsMargins(0, 0, 0, 0)
            titles.setSpacing(2)
            self.title_label = QLabel()
            self.title_label.setProperty("wid", "text")
            self.title_label.setStyleSheet("font-size: 16px; font-weight: bold;")
            titles.addWidget(self.title_label, 0)
            self.tip_label = QLabel()
            self.tip_label.setProperty("wid", "title")
            self.tip_label.setStyleSheet("font-size: 11px;")
            self.tip_label.setWordWrap(True)
            titles.addWidget(self.tip_label, 0)
            header.addLayout(titles, 1)

            self.close_btn = QPushButton()
            self.close_btn.setFixedSize(24, 24)
            self.close_btn.setProperty("wid", "btn-tool")
            self.close_btn.setIcon(QIcon(change_color(
                getPath(TBT_CLOSE), theme_icon(bool(events.settings["theme"]))).pixmap(24, 24)))
            self.close_btn.clicked.connect(self.owner.cancel_device)
            header.addWidget(self.close_btn, 0, Qt.AlignTop)

            layout.addLayout(header)
            layout.addSpacing(16)

            self.code_boxes = DeviceCodeBoxes(self.code)
            layout.addWidget(self.code_boxes, 0, Qt.AlignHCenter)

            layout.addSpacing(10)
            url = QLabel(
                f'<a href="{self.url}" style="color:#8a8a8a; text-decoration:none;">'
                f'{self.url}</a>')
            url.setProperty("wid", "title")
            url.setAlignment(Qt.AlignCenter)
            url.setStyleSheet("font-size: 10px;")
            url.setOpenExternalLinks(True)
            layout.addWidget(url, 0)

            layout.addStretch(1)
            bottom = QVBoxLayout()
            bottom.setContentsMargins(0, 0, 0, 0)
            bottom.setSpacing(6)
            bottom.setAlignment(Qt.AlignHCenter)
            copy_btn = QPushButton()
            copy_btn.setProperty("wid", "btn-action")
            copy_btn.setFixedSize(150, 30)
            copy_btn.clicked.connect(
                lambda: QApplication.clipboard().setText(self.code))
            open_btn = QPushButton()
            open_btn.setProperty("wid", "btn-action")
            open_btn.setFixedSize(150, 30)
            open_btn.clicked.connect(lambda: open_in_browser(self.url))
            self.copy_btn = copy_btn
            self.open_btn = open_btn
            bottom.addWidget(copy_btn, 0, Qt.AlignHCenter)
            bottom.addWidget(open_btn, 0, Qt.AlignHCenter)
            layout.addLayout(bottom)

        def langing(self):
            self.title_label.setText(events.lang.get("core.github.settings.device.title"))
            self.tip_label.setText(events.lang.get("core.github.settings.device.copied"))
            self.copy_btn.setText(events.lang.get("core.github.settings.device.copyAgain"))
            self.open_btn.setText(events.lang.get("core.github.settings.device.open"))
            self.code_boxes.setToolTip(events.lang.get("core.github.settings.device.selectTip"))
            self.close_btn.setToolTip(events.lang.get("core.wid.top.close"))

        def closeEvent(self, event):
            self.owner.cancel_device()
            super().closeEvent(event)

    def closeEvent(self, event):
        try:
            events.githubAPI.cancel_authorize()
        except Exception:
            pass
        self.close_device_overlay()
        super().closeEvent(event)

    class Panel(QWidget):
        def __init__(self, parent=None):
            super().__init__()
            self.parent = parent
            self.githubAPI = events.githubAPI
            self.init_ui()
            self.init_wid()
            self.githubAPI.refreshed.connect(self._on_rate_refreshed)
            self.githubAPI.authChanged.connect(self.body.content._on_auth_changed)
            self.githubAPI.authExpired.connect(self.body.content._on_auth_expired)
            self.githubAPI.deviceCode.connect(self.body.content._on_device_code)


        def init_ui(self):
            self.setFixedSize(520, 365)
            self.setAttribute(Qt.WA_StyledBackground, True)
            self.setProperty("wid", "panel")

        def _on_rate_refreshed(self):
            sync_rate_from_api()
            if self.isVisible():
                self.body.content._update_rate_section()

        def init_wid(self):
            self.layout = QVBoxLayout(self)
            self.layout.setContentsMargins(0, 0, 0, 0)
            self.layout.setSpacing(0)
            self.layout.setAlignment(Qt.AlignTop)

            self.top = self.Top(self)
            self.layout.addWidget(self.top,0)

            self.line = QWidget(self)
            self.line.setFixedHeight(1)
            self.line.setProperty("wid","line")
            self.layout.addWidget(self.line,0)

            self.body = self.Body(self)
            self.layout.addWidget(self.body,1)


        class Top(QWidget):
            def __init__(self, parent=None):
                super().__init__(parent)
                self.parent = parent
                self.init_ui()
                self.init_wid()

            def init_ui(self):
                self.setFixedHeight(30)
                self.setAttribute(Qt.WA_StyledBackground, True)

            def init_wid(self):
                self.layout = QHBoxLayout(self)
                self.layout.setContentsMargins(30, 0, 0, 0)
                self.layout.setSpacing(0)
                self.layout.setAlignment(Qt.AlignLeft)

                self.title = QLabel("GitHub")
                self.title.setProperty("wid", "title")
                self.title.setStyleSheet("font-size: 16px;")
                self.layout.addWidget(self.title,0)

                self.layout.addStretch(1)

                self.close = self.Close(self)
                self.layout.addWidget(self.close,0)

                self.close.clicked.connect(self.parent.parent.close_)

            class Close(QPushButton):
                def __init__(self, parent=None):
                    super().__init__()
                    self.parent = parent
                    self.init_ui()
                    self.lighting(bool(events.settings["theme"]))
                    events.theme.changed.connect(self.lighting)

                def init_ui(self):
                    self.setFixedSize(30, 30)
                    self.setProperty("wid", "btn-tool")

                def lighting(self, light: bool):
                    color = theme_icon(light)
                    logo = change_color(getPath(TBT_CLOSE),color)
                    icon = QIcon(logo.pixmap(30,30))

                    self.setIcon(icon)

        class Body(QWidget):
            def __init__(self, parent=None):
                super().__init__(parent)
                self.parent = parent
                self.init_wid()

            def init_wid(self):
                self.layout = QVBoxLayout(self)
                self.layout.setContentsMargins(0, 0, 0, 0)
                self.layout.setSpacing(0)

                self.content = self.Content(self)
                self.layout.addWidget(self.content)

            class Content(Scroll):
                deviceCode = Signal(str, str)
                deviceFinished = Signal()

                def __init__(self, parent=None):
                    super().__init__(parent, margins=(20, 20, 20, 20), spacing=10)
                    self.parent = parent
                    self._authing = False
                    self.init_wid()
                    self.langing()
                    events.lang.changed.connect(self.langing)

                def init_wid(self):
                    self.layout = self.scroll_layout
                    self.layout.setSpacing(0)

                    self.accountCard = QWidget()
                    self.accountCard.setAttribute(Qt.WA_StyledBackground, True)
                    self.accountCard.setProperty("wid", "card")
                    account_l = QGridLayout(self.accountCard)
                    account_l.setContentsMargins(14, 12, 14, 12)
                    account_l.setHorizontalSpacing(12)
                    account_l.setVerticalSpacing(4)
                    account_l.setColumnMinimumWidth(0, 84)
                    account_l.setColumnStretch(1, 1)

                    self.headIcon = QLabel()
                    self.headIcon.setProperty("wid", "image")
                    self.headIcon.setFixedSize(84, 84)
                    self.headIcon.setStyleSheet("border-radius:42px;")
                    account_l.addWidget(self.headIcon, 0, 0, 2, 1)

                    self.l1_l1w = QWidget()
                    self.l1_l1 = QVBoxLayout(self.l1_l1w)
                    self.l1_l1.setContentsMargins(0, 0, 0, 0)
                    self.l1_l1.setSpacing(4)
                    self.l1_l1.setAlignment(Qt.AlignTop)
                    account_l.addWidget(self.l1_l1w, 0, 1)

                    self.userName = QLabel("User-Name")
                    self.userName.setProperty("wid", "text")
                    self.userName.setStyleSheet("font-size: 22px;")
                    self.userName.setAlignment(Qt.AlignLeft)
                    self.userName.setFixedHeight(28)
                    self.userName.setMinimumWidth(0)
                    self.userName.setSizePolicy(
                        QSizePolicy.Ignored, QSizePolicy.Preferred)
                    self.l1_l1.addWidget(self.userName, 0)

                    self.tokenStatus = StatusLabel()
                    self.tokenStatus.setProperty("wid", "title")
                    self.tokenStatus.setStyleSheet("font-size: 12px;")
                    self.tokenStatus.setAlignment(Qt.AlignLeft)
                    self.tokenStatus.setFixedHeight(18)
                    self.tokenStatus.setMinimumWidth(0)
                    self.tokenStatus.setSizePolicy(
                        QSizePolicy.Ignored, QSizePolicy.Preferred)
                    self.l1_l1.addWidget(self.tokenStatus, 0)
                    self.l1_l1.addStretch(1)

                    self.tokenStack = QStackedWidget()
                    self.tokenStack.setFixedSize(120, 28)
                    account_l.addWidget(self.tokenStack, 0, 2, Qt.AlignTop)

                    self.loginW = QWidget()
                    self.loginL = QHBoxLayout(self.loginW)
                    self.loginL.setContentsMargins(0, 0, 0, 0)
                    self.loginBtn = QPushButton()
                    self.loginBtn.setProperty("wid", "btn")
                    self.loginBtn.setFixedSize(120, 28)
                    self.loginBtn.clicked.connect(self._login)
                    self.loginL.addWidget(self.loginBtn, 0)
                    self.tokenStack.addWidget(self.loginW)

                    self.tokenDisplayW = QWidget()
                    self.tokenDisplayL = QHBoxLayout(self.tokenDisplayW)
                    self.tokenDisplayL.setContentsMargins(0, 0, 0, 0)
                    self.logoutBtn = QPushButton()
                    self.logoutBtn.setProperty("wid", "btn")
                    self.logoutBtn.setFixedSize(120, 28)
                    self.logoutBtn.clicked.connect(self._logout)
                    self.tokenDisplayL.addWidget(self.logoutBtn, 0)
                    self.tokenStack.addWidget(self.tokenDisplayW)

                    self.layout.addWidget(self.accountCard, 0)

                    # ── 说明 ─────────────────────────────────────────────
                    self.layout.addSpacing(16)
                    self.tokenTips = QWidget()
                    self.tokenTips.setStyleSheet(
                        "QWidget#tokenTips{"
                        "background-color: rgba(255, 255, 0, 50);"
                        "border: 1px solid orange;"
                        "border-radius: 4px;"
                        "}"
                    )
                    self.tokenTips.setObjectName("tokenTips")
                    tips_l = QHBoxLayout(self.tokenTips)
                    tips_l.setContentsMargins(8, 6, 8, 6)
                    tips_l.setSpacing(8)
                    self.tokenTipsIcon = QLabel()
                    self.tokenTipsIcon.setFixedSize(18, 18)
                    self.tokenTipsIcon.setScaledContents(True)
                    tips_l.addWidget(self.tokenTipsIcon, 0, Qt.AlignTop)
                    self.tokenTipsText = QLabel()
                    self.tokenTipsText.setProperty("wid", "text")
                    self.tokenTipsText.setStyleSheet("font-size: 11px;")
                    self.tokenTipsText.setWordWrap(True)
                    tips_l.addWidget(self.tokenTipsText, 1)
                    self.layout.addWidget(self.tokenTips, 0)

                    # ── 连接 ─────────────────────────────────────────────
                    self.layout.addSpacing(20)

                    self.connectionCard = QWidget()
                    self.connectionCard.setAttribute(Qt.WA_StyledBackground, True)
                    self.connectionCard.setProperty("wid", "card")
                    connection_l = QHBoxLayout(self.connectionCard)
                    connection_l.setContentsMargins(14, 10, 14, 10)
                    # connection_l.setHorizontalSpacing(10)
                    # connection_l.setColumnMinimumWidth(0, 72)
                    # connection_l.setColumnStretch(2, 1)

                    self.tokenLatencyBtn = QPushButton()
                    self.tokenLatencyBtn.setProperty("wid", "btn")
                    self.tokenLatencyBtn.setFixedSize(100, 30)
                    self.tokenLatencyBtn.clicked.connect(self._test_latency)
                    connection_l.addWidget(self.tokenLatencyBtn)

                    connection_l.addStretch(1)

                    self.latencyValue = LatencyBadge()
                    connection_l.addWidget(self.latencyValue)
                    self.layout.addWidget(self.connectionCard, 0)

                    # ── API 配额 ─────────────────────────────────────────
                    self.layout.addSpacing(20)
                    self.rateTitle = QLabel()
                    self.rateTitle.setProperty("wid", "text")
                    self.rateTitle.setStyleSheet(
                        "font-size: 13px; font-weight: bold;")
                    self.rateTitle.setFixedSize(480, 20)
                    self.layout.addWidget(self.rateTitle, 0)
                    self.layout.addSpacing(8)

                    self.rateCard = QWidget()
                    self.rateCard.setAttribute(Qt.WA_StyledBackground, True)
                    self.rateCard.setProperty("wid", "card")
                    rate_l = QGridLayout(self.rateCard)
                    rate_l.setContentsMargins(14, 8, 14, 8)
                    rate_l.setHorizontalSpacing(12)
                    rate_l.setVerticalSpacing(6)
                    rate_l.setColumnMinimumWidth(0, 72)
                    rate_l.setColumnStretch(1, 1)

                    self.rateCoreLabel = QLabel()
                    self.rateCoreLabel.setProperty("wid", "text")
                    self.rateCoreLabel.setStyleSheet("font-size: 13px;")
                    self.rateCoreLabel.setFixedSize(72, 26)
                    rate_l.addWidget(self.rateCoreLabel, 0, 0)

                    self.rateCoreValue = QLabel()
                    self.rateCoreValue.setProperty("wid", "title")
                    self.rateCoreValue.setStyleSheet("font-size: 12px;")
                    self.rateCoreValue.setFixedHeight(26)
                    self.rateCoreValue.setMinimumWidth(0)
                    self.rateCoreValue.setWordWrap(True)
                    self.rateCoreValue.setSizePolicy(
                        QSizePolicy.Ignored, QSizePolicy.Preferred)
                    rate_l.addWidget(self.rateCoreValue, 0, 1)

                    rate_line = QWidget()
                    rate_line.setFixedHeight(1)
                    rate_line.setProperty("wid", "line")
                    rate_line.setAttribute(Qt.WA_StyledBackground, True)
                    rate_l.addWidget(rate_line, 1, 0, 1, 2)

                    self.rateSearchLabel = QLabel()
                    self.rateSearchLabel.setProperty("wid", "text")
                    self.rateSearchLabel.setStyleSheet("font-size: 13px;")
                    self.rateSearchLabel.setFixedSize(72, 26)
                    rate_l.addWidget(self.rateSearchLabel, 2, 0)

                    self.rateSearchValue = QLabel()
                    self.rateSearchValue.setProperty("wid", "title")
                    self.rateSearchValue.setStyleSheet("font-size: 12px;")
                    self.rateSearchValue.setFixedHeight(26)
                    self.rateSearchValue.setMinimumWidth(0)
                    self.rateSearchValue.setWordWrap(True)
                    self.rateSearchValue.setSizePolicy(
                        QSizePolicy.Ignored, QSizePolicy.Preferred)
                    rate_l.addWidget(self.rateSearchValue, 2, 1)

                    self.layout.addWidget(self.rateCard, 0)

                    self.layout.addStretch(1)

                def langing(self):
                    self.tokenTipsIcon.setPixmap(change_color(getPath(ACT_TIPS), QColor(255, 165, 0)).pixmap(QSize(18, 18)))
                    self.tokenTipsText.setText(events.lang.get("core.github.settings.tokenTips"))
                    self.loginBtn.setText(events.lang.get("core.github.settings.login"))
                    self.logoutBtn.setText(events.lang.get("core.github.settings.logout"))
                    self.tokenLatencyBtn.setText(events.lang.get("core.github.settings.testLatency"))
                    self.rateTitle.setText(events.lang.get("core.github.settings.rateTitle"))
                    self.rateCoreLabel.setText(events.lang.get("core.github.settings.rateCore"))
                    self.rateSearchLabel.setText(events.lang.get("core.github.settings.rateSearch"))
                    self._refresh_ui()

                def showEvent(self, event):
                    super().showEvent(event)
                    self._refresh_ui()

                def _refresh_ui(self):
                    self._update_user_section()
                    self._update_token_section()
                    self._update_rate_section()

                def _update_user_section(self):
                    user = events.settings["github"]["user"]
                    name = user.get("name") if user else None
                    headurl = user.get("headurl") if user else None

                    if name:
                        self.userName.setText(name)
                        self.tokenStatus.setText("")
                        if headurl:
                            self._load_avatar(headurl)
                        else:
                            self.headIcon.clear()
                    elif events.githubAPI.hasToken() and events.settings["github"]["useful"] is False:
                        self.userName.setText(events.lang.get("core.github.settings.notLoggedIn"))
                        self.tokenStatus.setText(events.lang.get("core.github.settings.tokenStatus.invalid"))
                        self.headIcon.clear()
                    elif events.githubAPI.hasToken():
                        self.userName.setText(events.lang.get("core.text.loading"))
                        self.tokenStatus.setText("")
                        self.headIcon.clear()
                    else:
                        self.userName.setText(events.lang.get("core.github.settings.notLoggedIn"))
                        self.tokenStatus.setText(events.lang.get("core.github.settings.tokenStatus.none"))
                        self.headIcon.clear()

                def _avatar_cache_file(self):
                    """头像缓存文件：固定一个路径，放 BML/cache。

                    不按 url 哈希命名：换账号/换头像就会留下一个新文件，
                    攒久了全是没人用的旧头像。固定名 + 内容变了才覆盖，
                    盘上永远只有一张最新的。
                    """
                    folder = getPath("BML/cache")
                    os.makedirs(folder, exist_ok=True)
                    return os.path.join(folder, "github_avatar.png")

                def _load_avatar(self, url):
                    """头像：先读本地缓存，没有才联网，拿到就存一份。

                    用户名和头像地址本来就存在 settings["github"]["user"] 里；
                    这里补的是图片本身 —— 每次开面板都去 avatars.githubusercontent.com
                    抓一遍既慢又浪费，断网时还会变成空白。
                    """
                    cache = None
                    cached_data = None
                    try:
                        cache = self._avatar_cache_file()
                        marker = cache + ".url"
                        if os.path.isfile(cache) and os.path.isfile(marker):
                            with open(marker, "r", encoding="utf-8") as f:
                                cached_url = f.read().strip()
                            if cached_url == url:
                                with open(cache, "rb") as f:
                                    cached_data = f.read()
                    except Exception:
                        cache = None            # 缓存不可用就别挡着联网这条路
                        cached_data = None

                    def _fetch():
                        try:
                            session = events.githubAPI
                            sess = getattr(session, "_session", None)
                            if sess is not None:
                                resp = sess.get(url, timeout=10)
                            else:
                                import requests as _req
                                resp = _req.get(url, timeout=10)
                            if resp.status_code == 200:
                                return resp.content
                        except Exception:
                            pass
                        return None
                    def _apply_avatar(data):
                        if not isValid(self.headIcon) or not events.githubAPI.hasToken():
                            return
                        user = events.settings["github"].get("user") or {}
                        if user.get("headurl") != url:
                            return
                        # 主线程创建 QPixmap（QPixmap 是 GUI 类，禁止在子线程创建）
                        if not data:
                            return
                        pix = QPixmap()
                        if not pix.loadFromData(data):
                            return
                        scaled = pix.scaled(78, 78, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                        round_pix = QPixmap(78, 78)
                        round_pix.fill(Qt.transparent)
                        painter = QPainter(round_pix)
                        painter.setRenderHint(QPainter.Antialiasing)
                        path = QPainterPath()
                        path.addEllipse(0, 0, 78, 78)
                        painter.setClipPath(path)
                        offset_x = (78 - scaled.width()) // 2
                        offset_y = (78 - scaled.height()) // 2
                        painter.drawPixmap(offset_x, offset_y, scaled)
                        painter.end()
                        self.headIcon.setPixmap(round_pix)
                        if cache and data != cached_data:
                            try:
                                with open(cache, "wb") as f:
                                    f.write(data)
                                with open(cache + ".url", "w", encoding="utf-8") as f:
                                    f.write(url)
                            except Exception:
                                pass
                    if cached_data:
                        _apply_avatar(cached_data)
                    QThTimer.task(0, lambda e,_url=url: _fetch(), result_callback=_apply_avatar, dedicated=True)

                def _update_token_section(self):
                    if events.githubAPI.hasToken():
                        self.tokenStack.setCurrentIndex(1)
                    else:
                        self.tokenStack.setCurrentIndex(0)

                def _status(self, text="", detail="", level="info"):
                    """界面只留短状态；详细原因进 tooltip 和 logger，不再摆成大段 label。"""
                    if text and isValid(self.tokenStatus):
                        self.tokenStatus.setText(text)
                    if detail:
                        if isValid(self.loginBtn):
                            self.loginBtn.setToolTip(detail)
                        logger = getattr(events, "logger", None)
                        if logger is not None:
                            getattr(logger, level, logger.info)(
                                f"[github] {detail}")

                def _latency_status(self, text, level="success", bars=None):
                    if isValid(self.latencyValue):
                        self.latencyValue.set_status(text, level, bars)
                        self.latencyValue.setToolTip(text)

                def _on_auth_changed(self):
                    self._refresh_ui()

                def _on_auth_expired(self):
                    """凭据被判死：切回未登录页 + 提示重新登录，按钮恢复可点。"""
                    if not isValid(self.tokenStatus):
                        return
                    self._authing = False
                    self.loginBtn.setEnabled(True)
                    self.deviceFinished.emit()
                    self._refresh_ui()
                    self._status(
                        events.lang.get("core.github.settings.authExpired"),
                        "access token expired", "warning")

                def _on_device_code(self, code, url):
                    """设备码流程：界面只提示等待，验证码交给二级浮层。"""
                    if not isValid(self.tokenStatus):
                        return
                    self.deviceCode.emit(code, url)
                    self._status("等待验证", f"device code {code}", "info")

                def _update_rate_section(self):
                    rate = events.githubAPI.rate
                    core = rate.get("core", {})
                    search = rate.get("search", {})

                    core_rem = core.get("remaining")
                    search_rem = search.get("remaining")
                    core_reset = core.get("reset", [])
                    search_reset = search.get("reset", [])

                    if core_rem is not None:
                        reset_str = ""
                        if len(core_reset) == 6:
                            reset_str = f"{core_reset[0]}-{core_reset[1]:02d}-{core_reset[2]:02d} {core_reset[3]:02d}:{core_reset[4]:02d}:{core_reset[5]:02d}"
                        self.rateCoreValue.setText(
                            f"{events.lang.get('core.github.settings.rateRemaining')}: {core_rem}   "
                            f"{events.lang.get('core.github.settings.rateReset')}: {reset_str}"
                        )
                    else:
                        self.rateCoreValue.setText("")

                    if search_rem is not None:
                        reset_str = ""
                        if len(search_reset) == 6:
                            reset_str = f"{search_reset[0]}-{search_reset[1]:02d}-{search_reset[2]:02d} {search_reset[3]:02d}:{search_reset[4]:02d}:{search_reset[5]:02d}"
                        self.rateSearchValue.setText(
                            f"{events.lang.get('core.github.settings.rateRemaining')}: {search_rem}   "
                            f"{events.lang.get('core.github.settings.rateReset')}: {reset_str}"
                        )
                    else:
                        self.rateSearchValue.setText("")

                def _login(self):
                    """点「登录 GitHub」：开浏览器授权，回来刷新面板。

                    authorize() 要一直阻塞到用户在浏览器里点完（最多三分钟），
                    所以整段丢给后台线程；主线程只负责把「正在等待」画出来。
                    """
                    if self._authing:
                        return
                    self._authing = True
                    self.loginBtn.setEnabled(False)
                    self._status(
                        events.lang.get("core.github.settings.authWaiting"),
                        "authorization started", "info")

                    def _done(result):
                        self.deviceFinished.emit()
                        # 面板可能在等待期间被关掉（控件已 deleteLater）：先确认它还活着
                        if not isValid(self.loginBtn):
                            return
                        self._authing = False
                        self.loginBtn.setEnabled(True)
                        ok, message, _blob = (result if isinstance(result, tuple)
                                              and len(result) == 3
                                              else (False, "授权流程返回了意外的结果", None))
                        if not ok:
                            self._status("登录失败", str(message), "warning")
                            return
                        self._check_after_login()

                    QThTimer.task(
                        0,
                        lambda e: events.githubAPI.authorize(events.settings),
                        result_callback=_done,
                        dedicated=True
                    )

                def _check_after_login(self):
                    """登录后补一次 checkToken（拿余量）再取用户信息（头像/用户名）。"""
                    def _on_checked(result):
                        ok, error_type, data = result
                        if ok:
                            sync_rate_from_api()
                            events.settings["github"]["useful"] = True
                            events.saveSettings()
                        elif error_type == "auth":
                            clear_token_data()
                            events.saveSettings()

                        if not isValid(self.tokenStatus):
                            return
                        self._refresh_ui()
                        if ok:
                            self._fetch_user()
                            self._status(events.lang.get("core.github.settings.authSuccess"),
                                         "", "info")
                        elif error_type == "network":
                            # 网络不通不代表凭据有问题 —— 保留登录状态
                            self._status(
                                events.lang.get("core.github.settings.latencyConnError"),
                                str(data), "warning")
                        elif error_type == "auth":
                            self._status(
                                events.lang.get("core.github.settings.authExpired"),
                                str(data), "warning")
                        else:
                            self._status(
                                events.lang.get("core.github.settings.tokenStatus.invalid"),
                                str(data), "warning")

                    QThTimer.task(
                        0,
                        lambda e: events.githubAPI.checkToken(),
                        result_callback=_on_checked,
                        dedicated=True
                    )

                def _logout(self):
                    """退出登录：清 token（含 settings 落盘），面板回到未登录态。"""
                    clear_token_data()
                    events.saveSettings()
                    self._authing = False
                    self._refresh_ui()

                def _test_latency(self):
                    # 延迟测试跟登录无关：没登录也能测到 GitHub 的网络延迟
                    self.tokenLatencyBtn.setEnabled(False)
                    self._latency_status("-ms", "checking")
                    def _done(latency):
                        self.tokenLatencyBtn.setEnabled(True)
                        if latency > 0:
                            if latency < 100:
                                level, bars = "success", 4
                            elif latency < 200:
                                level, bars = "warning", 3
                            elif latency < 300:
                                level, bars = "warning", 2
                            else:
                                level, bars = "danger", 1
                            shown = min(int(latency), 999)
                            text = "999+ms" if latency > 999 else f"{shown}ms"
                            self._latency_status(text, level, bars)
                        elif latency == -2:
                            self._latency_status("Timeout", "danger", 1)
                        elif latency == -3:
                            self._latency_status("error", "danger", 1)
                        elif latency == -4:
                            self._latency_status("SSL error", "danger", 1)
                        else:
                            self._latency_status("error", "danger", 1)
                    QThTimer.task(
                        0,
                        lambda e: events.githubAPI.checkConnection(),
                        result_callback=_done,
                        dedicated=True
                    )

                def _fetch_user(self):
                    def _on_user(result):
                        if not events.githubAPI.hasToken():
                            return
                        ok, data = result
                        if ok:
                            body = data.get("body", {})
                            events.settings["github"]["user"] = {
                                "name": body.get("login"),
                                "headurl": body.get("avatar_url")
                            }
                            events.saveSettings()
                        else:
                            # 获取用户信息失败，但不影响 token 有效性
                            events.settings["github"]["user"] = {"name": None, "headurl": None}
                        if not isValid(self.tokenStatus):
                            return
                        self._refresh_ui()
                        if ok:
                            self._status(events.lang.get("core.github.settings.authSuccess"),
                                         "", "info")
                    QThTimer.task(
                        0,
                        lambda e: events.githubAPI.getUser(),
                        result_callback=_on_user,
                        dedicated=True
                    )


def register():
    """把 GitHub 设置页交给 core.overlays。由 pages/builtin.py 调用一次。

    标题是品牌名（各语言都不译），所以直接写字面量 —— 跟面板自己那个
    QLabel("GitHub") 一个口径。
    """
    registry.add("core.overlays", "core.githubSetting",
                 init=lambda b: GithubSetting(b.parent), title="GitHub")
