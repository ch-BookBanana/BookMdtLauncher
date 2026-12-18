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

游戏页。顶部是分组筛选条（「全部」+ 多选分组），下面是操作行与实例卡片网格。
"""

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetrics, QIcon, QTransform
from PySide6.QtWidgets import (QApplication, QComboBox, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QSizePolicy, QSpacerItem,
                               QVBoxLayout, QWidget)

from src.BMLCore import registrar
from ..events import events
from ..jarImport import version_text
from ..mdtManager import mdtManager
from ..options.items import Input
from ..options.scrolls import Scroll
from ..options.tabBar import MultiTabBar
from ..resources import ACT_CANCEL, ACT_REDO, ACT_TRASH, BTN_GAME, NAV_BACK
from ..utils import change_color, theme_icon
from ..path_utils import getPath
from ..registry import Box, registry

from ._init import *
from .Modal._init import OverlayCard


class ElidedLabel(QLabel):
    """放不下时自动省略：``aaaaaa`` → ``aaa...``。

    宽度变化和字体变化（主题 qss 会改 font-size）都要重算，所以 resizeEvent 与
    FontChange 各刷一次。tooltip 由使用方统一设置。
    尺寸策略设成水平 Ignored：让布局按剩余空间给宽度，不反过来被文本撑大。
    """

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._full = ""
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setText(text)

    def setText(self, text):
        self._full = text or ""
        self._apply()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.FontChange:
            self._apply()

    def _apply(self):
        fm = QFontMetrics(self.font())
        super().setText(fm.elidedText(self._full, Qt.ElideRight, max(0, self.width())))


class ClickableLabel(QLabel):
    """可点击的图标标签；拖动时发 drag*，不触发 clicked。"""

    clicked = Signal()
    dragPressed = Signal(object)
    dragMoved = Signal(object)
    dragReleased = Signal(object)

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self._press_global = None
        self._dragging = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if getattr(self, "selection_bar", None) is not None:
            self.selection_bar.setGeometry(8, max(0, self.height() - 7),
                                           max(0, self.width() - 16), 3)
            if self.selection_bar.isVisible():
                self.selection_bar.raise_()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._press_global = event.globalPosition().toPoint()
            self._dragging = False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (event.buttons() & Qt.LeftButton) and self._press_global is not None:
            pos = event.globalPosition().toPoint()
            if not self._dragging:
                if ((pos - self._press_global).manhattanLength()
                        < QApplication.startDragDistance()):
                    return
                self._dragging = True
                self.dragPressed.emit(self._press_global)
            self.dragMoved.emit(pos)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            if self._dragging:
                self.dragReleased.emit(event.globalPosition().toPoint())
            elif self._press_global is not None:
                self.clicked.emit()
            self._press_global = None
            self._dragging = False
            event.accept()
            return
        super().mouseReleaseEvent(event)


class GameCard(QWidget):
    """一张实例卡片：图标 + 名字 + 版本 + 选择框。

    图标是引用计数的（mdtManager.get_icon_pixmap / release_icon_pixmap）：
    建卡片时 +1、销毁前 -1，不还回去缓存就永远清不掉。
    """

    dragPressed = Signal(str, object)
    dragMoved = Signal(str, object)
    dragReleased = Signal(str, object)
    deleteRequested = Signal(str)
    moveUpRequested = Signal(str)
    moveDownRequested = Signal(str)

    WIDTH = 196         # 定宽：正文列按「一行 4 张」定，缩放只减列数，不改卡片尺寸
    HEIGHT = 96         # 定高：图标/两行标题 + 底部按钮行

    def __init__(self, game, version, parent=None, selected=False):
        super().__init__(parent)
        self.game = game
        self._held = False
        self._selected = bool(selected)
        self.setProperty("wid", "gamecard")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAttribute(Qt.WA_Hover, True)
        self.setFixedSize(self.WIDTH, self.HEIGHT)

        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(12, 8, 12, 8)
        self.layout.setSpacing(2)

        # 顶部：图标和两行标题一起从顶部对齐，不再让图标落到正中。
        self.top = QWidget()
        self.top.setProperty("wid", "plain")
        self.top.setFixedHeight(40)
        top_l = QHBoxLayout(self.top)
        top_l.setContentsMargins(0, 0, 0, 0)
        top_l.setSpacing(10)
        top_l.setAlignment(Qt.AlignTop)
        self.layout.addWidget(self.top, 0)

        self.icon = ClickableLabel()
        self.icon.setFixedSize(40, 40)
        self.icon.setProperty("wid", "plain")       # 透明底走主题规则，不写局部样式表
        self.icon.clicked.connect(self._open_manager)
        self.icon.dragPressed.connect(
            lambda pos: self.dragPressed.emit(self.game, pos))
        self.icon.dragMoved.connect(
            lambda pos: self.dragMoved.emit(self.game, pos))
        self.icon.dragReleased.connect(
            lambda pos: self.dragReleased.emit(self.game, pos))
        top_l.addWidget(self.icon, 0, Qt.AlignTop)

        self.text = QWidget()
        self.text.setProperty("wid", "plain")
        tl = QVBoxLayout(self.text)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(1)
        tl.setAlignment(Qt.AlignTop)
        top_l.addWidget(self.text, 1, Qt.AlignTop)

        self.name = ElidedLabel(game)
        self.name.setProperty("wid", "cardtitle")
        tl.addWidget(self.name, 0)

        self.version = ElidedLabel(version)
        self.version.setProperty("wid", "cardsub")
        tl.addWidget(self.version, 0)

        # 两个文字 label 共用同一份 tooltip：第一行游戏名，第二行版本。
        tip = f"{game}\n{version}"
        self.name.setToolTip(tip)
        self.version.setToolTip(tip)

        self.layout.addStretch(1)

        # 底部操作行：操作按钮走 core/game.card.actions 注册，先留空。
        self.actions = QWidget()
        self.actions.setProperty("wid", "plain")
        self.actions.setFixedHeight(24)
        self.actions_layout = QHBoxLayout(self.actions)
        self.actions_layout.setContentsMargins(0, 0, 0, 0)
        self.actions_layout.setSpacing(6)
        self.actions_layout.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._action_btns = []
        self.action_buttons = {}
        for e in registry.entries("core/game.card.actions"):
            btn = e.init(Box(parent=self, entry=e))
            if btn is not None:
                self.actions_layout.addWidget(btn, 0)
                self._action_btns.append(btn)
                self.action_buttons[getattr(e, "name", e.key)] = btn
        self.layout.addWidget(self.actions, 0)
        self.actions.hide()

        # 卡片选中态：底部紫色横条，和模组列表的紫条同一语义，但适配卡片比例。
        self.selection_bar = QWidget(self)
        self.selection_bar.setStyleSheet(
            "background: rgb(110, 65, 151); border-radius: 1px;")
        self.selection_bar.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.selection_bar.setVisible(bool(self._selected))
        self.setProperty("selected", bool(self._selected))

        self.acquire()

    def enterEvent(self, event):
        if hasattr(self, "actions"):
            self.actions.show()
        super().enterEvent(event)

    def leaveEvent(self, event):
        if hasattr(self, "actions"):
            self.actions.hide()
        super().leaveEvent(event)

    def set_order_buttons(self, can_up, can_down):
        """首张隐藏上移，末张隐藏下移。"""
        up = self.action_buttons.get("moveUp")
        down = self.action_buttons.get("moveDown")
        if up is not None:
            up.setVisible(bool(can_up))
        if down is not None:
            down.setVisible(bool(can_down))

    def set_selected(self, selected):
        selected = bool(selected)
        if self._selected == selected and self.property("selected") == selected:
            return
        self._selected = selected
        self.setProperty("selected", selected)
        self.style().unpolish(self)
        self.style().polish(self)
        self.selection_bar.setVisible(selected)
        if selected:
            self.selection_bar.raise_()
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if getattr(self, "selection_bar", None) is not None:
            self.selection_bar.setGeometry(8, max(0, self.height() - 7),
                                           max(0, self.width() - 16), 3)
            if self.selection_bar.isVisible():
                self.selection_bar.raise_()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            event.accept()
            self.dragPressed.emit(self.game, event.globalPosition().toPoint())
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            event.accept()
            self.dragMoved.emit(self.game, event.globalPosition().toPoint())
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            event.accept()
            self.dragReleased.emit(self.game, event.globalPosition().toPoint())
            return
        super().mouseReleaseEvent(event)

    def _open_manager(self):
        """点击游戏图标：打开对应实例的 GameManager 浮层。"""
        try:
            open_overlay("core.gameManager", self, game=self.game)
        except Exception as e:
            try:
                events.logger.warning(f"open game manager failed: {e}")
            except Exception:
                pass

    def acquire(self):
        if self._held:
            return
        pix = mdtManager.get_icon_pixmap(self.game, 40)
        self._held = True
        if not pix.isNull():
            self.icon.setPixmap(pix)

    def release(self):
        """归还图标引用（-1，归零自动清缓存）；卡片销毁前调用。"""
        if self._held:
            mdtManager.release_icon_pixmap(self.game)
            self._held = False
            self.icon.clear()


def _game_card_move_button(b, signal_name, angle, tip):
    btn = QPushButton()
    btn.setFixedSize(22, 22)
    btn.setProperty("wid", "btn-text")
    btn.setAttribute(Qt.WA_StyledBackground, True)
    btn.setCursor(Qt.PointingHandCursor)
    base = change_color(
        getPath(b.icon),
        theme_icon(bool(events.settings.get("theme")), strong=True))
    pix = base.pixmap(14, 14)
    if angle:
        pix = pix.transformed(QTransform().rotate(angle),
                              Qt.SmoothTransformation)
    btn.setIcon(QIcon(pix))
    btn.setIconSize(QSize(14, 14))
    btn.setToolTip(tip)
    btn.clicked.connect(
        lambda: getattr(b.parent, signal_name).emit(b.parent.game))
    return btn


@registrar("core/game.card.actions").add(
    "moveUp", title="上移", icon=NAV_BACK)
def _game_card_move_up(b):
    # nav/back 是左箭头；顺时针 90° → 上
    return _game_card_move_button(b, "moveUpRequested", 90, "上移")


@registrar("core/game.card.actions").add(
    "moveDown", title="下移", icon=NAV_BACK)
def _game_card_move_down(b):
    # 逆时针 90° → 下
    return _game_card_move_button(b, "moveDownRequested", -90, "下移")


@registrar("core/game.card.actions").add(
    "delete", title="core.text.delete", icon=ACT_TRASH)
def _game_card_delete(b):
    """游戏卡片底部删除按钮；暂不接逻辑。"""
    btn = QPushButton()
    btn.setFixedSize(22, 22)
    btn.setProperty("wid", "btn-text")
    btn.setAttribute(Qt.WA_StyledBackground, True)
    btn.setCursor(Qt.PointingHandCursor)
    btn.setIcon(change_color(
        getPath(b.icon),
        theme_icon(bool(events.settings.get("theme")), strong=True)))
    btn.setIconSize(QSize(14, 14))
    btn.setToolTip(events.lang.get(b.title))
    btn.clicked.connect(
        lambda: b.parent.deleteRequested.emit(b.parent.game))
    return btn


class ChangeGroupCard(OverlayCard):
    """统一的分组选择浮层：只返回选择结果，不执行任何移动逻辑。

    初始化可配置：
      groups   要显示的分组键；None 表示 settings["gameList"] 全部
      enabled  白名单；只有这些能选
      disabled 黑名单；这些显示但不可选
      current  初始选中分组
      games    随结果带出的实例名列表

    确定后发 result({"group": ..., "games": [...]})，调用方自己决定要不要移动。
    """

    WIDTH = 380
    HEIGHT = 190
    TITLE_KEY = "core.wid.pages.gameManage.group"

    result = Signal(dict)
    NEW_GROUP = "__new_group__"

    def __init__(self, parent=None, groups=None, enabled=None, disabled=(),
                 current=None, games=None, show_new=True):
        self._groups = list(groups) if groups is not None else list(
            events.settings["gameList"].keys())
        self._enabled = None if enabled is None else set(enabled)
        self._disabled = set(disabled or ())
        self._current = current
        self.games = list(games or ())
        self._show_new = bool(show_new)
        self._selectable = []
        super().__init__(parent)

    def _label(self, key):
        if key == mdtManager.DEFAULT_GROUP:
            return events.lang.get("core.text.default")
        return key

    def init_body(self, layout):
        self.tip = QLabel()
        self.tip.setProperty("wid", "text")
        self.tip.setStyleSheet("font-size: 14px;")
        self.tip.setWordWrap(True)
        layout.addWidget(self.tip, 0)

        self.combo = QComboBox()
        self.combo.setFixedHeight(30)
        self._populate_combo()
        self.combo.activated.connect(self._on_combo_activated)
        layout.addWidget(self.combo, 0)

        layout.addStretch(1)
        self.bottom = QWidget()
        self.bottom.setProperty("wid", "plain")
        layout.addWidget(self.bottom, 0)
        bottom_l = QHBoxLayout(self.bottom)
        bottom_l.setContentsMargins(0, 0, 0, 0)
        bottom_l.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.btn_ok = QPushButton()
        self.btn_ok.setProperty("wid", "btn")
        self.btn_ok.setFixedSize(80, 30)
        self.btn_ok.clicked.connect(self._on_ok)
        bottom_l.addWidget(self.btn_ok, 0)

    def _populate_combo(self):
        self.combo.blockSignals(True)
        self.combo.clear()
        self._selectable = []
        for key in self._groups:
            allowed = (self._enabled is None or key in self._enabled)
            allowed = allowed and key not in self._disabled
            self.combo.addItem(self._label(key), key)
            if not allowed:
                self.combo.model().item(self.combo.count() - 1).setEnabled(False)
            else:
                self._selectable.append(key)
        if self._show_new:
            self.combo.insertSeparator(self.combo.count())
            self.combo.addItem("＋ 新建分组", self.NEW_GROUP)
        target = self._current
        if target not in self._selectable:
            target = self._selectable[0] if self._selectable else None
        if target is not None:
            self.combo.setCurrentIndex(self.combo.findData(target))
        self.combo.blockSignals(False)

    def _on_combo_activated(self, index):
        data = self.combo.itemData(index)
        if data == self.NEW_GROUP:
            # 新选项只是入口，不当作目标分组；先恢复上一个有效选择。
            target = self._current
            if target not in self._selectable:
                target = self._selectable[0] if self._selectable else None
            self.combo.blockSignals(True)
            if target is not None:
                self.combo.setCurrentIndex(self.combo.findData(target))
            self.combo.blockSignals(False)
            self._open_new_group()
        elif data in self._selectable:
            self._current = data

    def _open_new_group(self):
        card = GroupNameCard(self, mode="add")
        card.saved.connect(self._on_group_created)
        events.emit("overlayRequested", card)

    def _on_group_created(self, name):
        if name not in self._groups:
            self._groups.append(name)
        if name not in self._selectable:
            self._selectable.append(name)
        self._current = name
        self._populate_combo()

    def _group_name_error(self, name, old=None):
        text = (name or "").strip()
        if text and text == events.lang.get("core.text.default"):
            return "dup"
        return events.mdtManager.group_name_error(text, old)

    def _save_group(self, mode, old, name):
        if mode == "rename":
            err = events.mdtManager.rename_group(old, name)
        else:
            err = events.mdtManager.add_group(name)
        return None if not err else f"core.wid.pages.game.addGroup.{err}"

    def langing(self):
        super().langing()
        self.tip.setText(events.lang.get("core.wid.pages.gameManage.group.tip"))
        self.btn_ok.setText(events.lang.get("core.text.yes"))
        self.btn_ok.setEnabled(bool(self._selectable))

    def _on_ok(self):
        if not getattr(self, "btn_ok", None) or not self.btn_ok.isEnabled():
            return
        group = self.combo.currentData()
        if group not in self._selectable:
            return
        payload = {"group": group, "games": list(self.games)}
        # 先关闭浮层，再由调用方处理返回数据。
        self._close()
        self.result.emit(payload)


def open_change_group(parent, *, groups=None, enabled=None, disabled=(),
                      current=None, games=None, show_new=True):
    """打开统一的分组选择浮层，返回卡片；调用方连接 result 读取数据。"""
    card = ChangeGroupCard(parent, groups=groups, enabled=enabled,
                           disabled=disabled, current=current, games=games,
                           show_new=show_new)
    events.emit("overlayRequested", card)
    return card


class GroupNameCard(OverlayCard):
    """新建 / 重命名分组：输入框 + 即时校验 + 确定。

    走叠加浮层（overlayRequested），不用系统输入框：宿主里所有弹窗都是这套
    面板，主题、遮罩、文案一处管。
    """

    WIDTH = 380
    HEIGHT = 190

    saved = Signal(str)

    def __init__(self, parent=None, mode="add", old=""):
        self.mode = mode
        self.old = old
        self.TITLE_KEY = ("core.wid.pages.game.renameGroup" if mode == "rename"
                          else "core.wid.pages.game.addGroup")
        super().__init__(parent)

    def init_body(self, layout):
        self.hint = QLabel()
        self.hint.setProperty("wid", "title")
        self.hint.setStyleSheet("font-size: 12px;")
        layout.addWidget(self.hint, 0)

        self.input = Input()
        self.input.setProperty("wid", "input")
        self.input.setFixedHeight(32)
        self.input.setClearButtonEnabled(True)
        self.input.setMaxLength(24)
        if self.old:
            self.input.setText(self.old)
        layout.addWidget(self.input, 0)

        self.tip = QLabel()
        self.tip.setProperty("wid", "text")
        self.tip.setStyleSheet("font-size: 12px; color: rgb(214, 62, 62);")
        self.tip.setWordWrap(True)
        layout.addWidget(self.tip, 0)
        layout.addStretch(1)

        self.bottom = QWidget()
        self.bottom.setProperty("wid", "plain")
        layout.addWidget(self.bottom, 0)
        row = QHBoxLayout(self.bottom)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.btn_ok = QPushButton()
        self.btn_ok.setProperty("wid", "btn")
        self.btn_ok.setFixedSize(80, 30)
        self.btn_ok.clicked.connect(self._on_ok)
        row.addWidget(self.btn_ok, 0)

        self.input.textChanged.connect(self._validate)
        self.input.returnPressed.connect(self._on_ok)
        self._validate()

    def langing(self):
        super().langing()
        self.hint.setText(events.lang.get("core.wid.pages.game.addGroup.tip"))
        self.btn_ok.setText(events.lang.get("core.text.yes"))
        self._validate()

    def _validate(self, *_):
        err = self.parent._group_name_error(self.input.text(), self.old)
        self.tip.setText(
            events.lang.get(f"core.wid.pages.game.addGroup.{err}") if err else "")
        self.btn_ok.setEnabled(err is None)

    def _on_ok(self):
        if self.parent._group_name_error(self.input.text(), self.old):
            return
        name = self.input.text().strip()
        err = self.parent._save_group(self.mode, self.old, name)
        if err:
            self.tip.setText(events.lang.get(err))
            return
        self.saved.emit(name)
        self._close()


class GroupDeleteCard(OverlayCard):
    """删除分组确认：警示文案 + 红底白字确认按钮。"""

    WIDTH = 380
    HEIGHT = 170
    TITLE_KEY = "core.wid.pages.game.delGroup"

    def __init__(self, parent=None, groups=()):
        self.groups = list(groups)
        super().__init__(parent)

    def init_body(self, layout):
        self.warn = QLabel()
        self.warn.setProperty("wid", "text")
        self.warn.setStyleSheet("font-size: 13px;")
        self.warn.setWordWrap(True)
        layout.addWidget(self.warn, 0)
        layout.addStretch(1)

        self.bottom = QWidget()
        self.bottom.setProperty("wid", "plain")
        layout.addWidget(self.bottom, 0)
        row = QHBoxLayout(self.bottom)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.btn_ok = QPushButton()
        self.btn_ok.setProperty("wid", "btn")
        self.btn_ok.setFixedSize(80, 30)
        # 删除是危险操作，不吃确定按钮那套配色
        self.btn_ok.setStyleSheet(
            "background-color: rgb(214, 62, 62); color: white; border: none;")
        self.btn_ok.clicked.connect(self._on_ok)
        row.addWidget(self.btn_ok, 0)

    def langing(self):
        super().langing()
        tip = events.lang.get("core.wid.pages.game.delGroup.tip")
        names = " / ".join(self.parent._label(k) for k in self.groups)
        self.warn.setText(f"{tip}\n{names}")
        self.btn_ok.setText(events.lang.get("core.text.delete"))

    def _on_ok(self):
        self.parent._delete_groups(self.groups)
        self._close()


@registrar("core/pages").add("game")
class Game(Page):
    name = "core.wid.pages.game"
    icon = BTN_GAME
    order = 30

    def __init__(self, btn=None):
        super().__init__(btn)

    class Main(Mainw):
        CARD_W = GameCard.WIDTH
        CARD_GAP = 12       # 卡片之间的间隔
        EDGE = 12           # 卡片与滚动区边缘的间隔（四周）
        MAX_WIDTH = CARD_W * 4 + CARD_GAP * 3 + EDGE * 2   # 一排 4 张 + 两侧边距
        PAD = 8             # 整页外边界：四周留白，卡片 / 页签不贴窗口边
        ACTION_H = 38       # 操作行（添加分组 / 删除分组）
        SELECT_H = 78       # 多选悬浮操作栏

        def __init__(self, parent=None):
            super().__init__(parent)
            self.init_wid()

        def init_wid(self):
            self.layout = QVBoxLayout(self)
            self.layout.setContentsMargins(self.PAD, self.PAD, self.PAD, self.PAD)
            self.layout.setSpacing(0)

            # 正文列限宽居中：列宽正好一排 4 张卡，窗口再宽也不铺满。
            # 居中靠 resizeEvent 补左右边距做 —— 交给布局的 AlignHCenter 的话，
            # 列会缩到内容宽度，分割线和下面的卡片跟着一起窄。
            self.column = QWidget()
            self.column.setMaximumWidth(self.MAX_WIDTH)
            col = QVBoxLayout(self.column)
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(0)
            self.layout.addWidget(self.column, 1)

            # ── 顶部：分组筛选条（和下页签一样高 35px）──
            self.top = self.Top(self)
            col.addWidget(self.top, 0)

            # ── 筛选条与内容之间的分割线 ──
            self.line = QWidget()
            self.line.setProperty("wid", "line")
            self.line.setAttribute(Qt.WA_StyledBackground, True)
            self.line.setFixedHeight(1)
            col.addWidget(self.line, 0)

            # ── 内容区：操作行 + 卡片网格 ──
            self.content = QWidget()
            content_l = QVBoxLayout(self.content)
            content_l.setContentsMargins(0, 0, 0, 0)
            content_l.setSpacing(0)
            col.addWidget(self.content, 1)

            self.actions = QWidget()
            self.actions.setFixedHeight(self.ACTION_H)
            action_l = QHBoxLayout(self.actions)
            action_l.setContentsMargins(0, 5, 0, 5)
            action_l.setSpacing(6)
            action_l.setAlignment(Qt.AlignLeft)
            self.add_group_btn = self._action_btn("core.wid.pages.game.addGroup",
                                                 self._on_add_group)
            self.rename_group_btn = self._action_btn("core.wid.pages.game.renameGroup",
                                                     self._on_rename_group)
            self.del_group_btn = self._action_btn("core.wid.pages.game.delGroup",
                                                  self._on_del_group)
            # 默认在「全部」：没选中自定义分组，改名与删除都无从谈起
            self.rename_group_btn.hide()
            self.del_group_btn.hide()
            action_l.addWidget(self.add_group_btn, 0)
            action_l.addWidget(self.rename_group_btn, 0)
            action_l.addWidget(self.del_group_btn, 0)
            self.select_all_btn = QPushButton("全选")
            self.select_all_btn.setProperty("wid", "btn-action")
            self.select_all_btn.setFixedHeight(28)
            self.select_all_btn.setMinimumWidth(96)
            self.select_all_btn.clicked.connect(self._toggle_select_all)
            action_l.addWidget(self.select_all_btn, 0)
            action_l.addStretch(1)
            content_l.addWidget(self.actions, 0)

            self.scroll = Scroll(self)
            content_l.addWidget(self.scroll, 1)

            self._init_select_bar()

            self.host = QWidget()
            # 滚动区底色用窗口默认色 c1，不再铺一层 panel-alt。
            self.host.setProperty("wid", "plain")
            self.host.setAttribute(Qt.WA_StyledBackground, True)
            self.grid = QGridLayout(self.host)
            # 卡片不贴滚动区边缘：四周留一圈 EDGE，和卡片之间的间隔同宽
            self.grid.setContentsMargins(self.EDGE, self.EDGE, self.EDGE, self.EDGE)
            self.grid.setSpacing(self.CARD_GAP)
            # 卡片始终在容器内左对齐；居中的是承载卡片的滚动容器本身。
            self.grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
            self.scroll.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
            self.select_spacer = QSpacerItem(
                0, 0, QSizePolicy.Minimum, QSizePolicy.Fixed)
            self.scroll.add(self.host)

            # 卡片缓存（重建时换一批）、当前铺开的签名、上次算出来的列数
            self.cards = []
            self._selected_games = set()
            self._drag_active = False
            self._drag_start = 0
            self._drag_end = 0
            self._drag_value = False
            self._members = {}
            self._sig = None
            self._cols = 0

            # 选中结果（空列表 = 全部）
            self.selected_groups = []
            self.top.tabs.selectionChanged.connect(self._on_selection)
            events.mdtManager.on_game_changed.connect(self._on_game_changed)
            events.lang.changed.connect(self._on_lang_changed)
            # 直接写 settings 的路径（插件、别的页面）不走 mdtManager 的事件，
            # 再订一份存储变更；页面销毁时把订阅摘掉，watchers 里不留死引用。
            watch = self._on_settings_changed
            self._settings_watch = watch
            events.settings.watch(watch)
            # 闭包只捕获 watch，不在销毁过程中再摸 self（那会儿包装对象已经失效）
            self.destroyed.connect(lambda *_: events.settings.unwatch(watch))
            self.refresh()

        class Top(QWidget):
            """筛选条：一条多选页签，横向装不下时可滚轮 / 拖拽。"""

            def __init__(self, parent=None):
                super().__init__(parent)
                self.parent = parent
                self.setFixedHeight(35)
                self.layout = QHBoxLayout(self)
                self.layout.setContentsMargins(0, 0, 0, 0)
                self.layout.setSpacing(0)
                self.tabs = MultiTabBar(self, scroll=True)
                self.layout.addWidget(self.tabs)

        # ─────────────────── 操作行 ───────────────────

        def _action_btn(self, key, slot):
            btn = QPushButton(events.lang.get(key))
            btn.setProperty("wid", "btn-action")
            btn.setProperty("lang", key)
            btn.setFixedHeight(28)
            btn.setMinimumWidth(96)
            btn.clicked.connect(slot)
            return btn

        # ─────────────────── 数据 ───────────────────

        @staticmethod
        def _label(key):
            """默认分组在表里是符号键，显示前过一遍 i18n；自定义组名原样显示。"""
            if key == mdtManager.DEFAULT_GROUP:
                return events.lang.get("core.text.default")
            return key

        def _snapshot(self):
            """把实例按分组归堆：返回 ([(key, 文案, 个数)], {key: [实例]}, 实例总数)。

            分组表从 mdtManager.groups() 取（增删分组也在那边），顺序**严格按表里
            存的顺序**——组内按该组列表的先后，组与组之间按键顺序。不跟目录扫描
            结果走：getMdts() 给的是文件系统顺序，每次可能不一样，界面会自己跳。

            扫描到的新实例在建表时就已登记，不存在「表外实例」；表里还剩、目录已删
            的名字过掉，不占位也不计数。空分组也留着：刚建的空组收起就找不到了。
            """
            installed = set(events.mdtManager.getMdts())
            members = {key: [name for name in names if name in installed]
                       for key, names in events.mdtManager.groups()}

            # 表里的分组全留，但空的默认组不占位置
            order = [k for k in members
                     if k != mdtManager.DEFAULT_GROUP or members.get(k)]
            rows = [(k, self._label(k), len(members.get(k, ()))) for k in order]
            return rows, members, len(installed)

        # ─────────────────── 刷新 ───────────────────

        def refresh(self):
            rows, members, total = self._snapshot()
            self._members = members
            self.top.tabs.set_tabs(rows, events.lang.get("core.text.all"), total)
            self._sync_cards()
            self._sync_del_btn()

        def _sync_cards(self):
            """按当前筛选取实例铺卡片；列表没变就不重建（切页、扫描都会走到这）。"""
            selected = self.selected_groups or list(self._members)
            rows = []
            for key in selected:
                for name in self._members.get(key, ()):
                    info = events.mdtManager.getMdtMsg(name) or {}
                    # 图标路径也进签名：换了自定义图标但版本号没变时也要重建
                    rows.append((name, key, version_text(info), info.get("icon") or ""))
            sig = tuple(rows)
            if sig == self._sig:
                return
            self._sig = sig

            for card in self.cards:
                card.release()
                card.setParent(None)
                card.deleteLater()
            self.cards.clear()

            valid = {n for names in self._members.values() for n in names}
            self._selected_games &= valid
            positions = {}
            for key in selected:
                names = self._members.get(key, ())
                for i, name in enumerate(names):
                    positions[name] = (i, len(names))
            for name, _key, version, _icon in rows:
                card = GameCard(name, version, self.host,
                                selected=name in self._selected_games)
                pos, count = positions.get(name, (0, 1))
                card.set_order_buttons(pos > 0, pos < count - 1)
                card.dragPressed.connect(self._drag_press)
                card.dragMoved.connect(self._drag_move)
                card.dragReleased.connect(self._drag_release)
                card.deleteRequested.connect(self._request_delete)
                card.moveUpRequested.connect(
                    lambda name: self._move_game(name, -1))
                card.moveDownRequested.connect(
                    lambda name: self._move_game(name, 1))
                self.cards.append(card)
            self._update_select_bar()
            self._cols = 0                  # 列数跟着新卡片重算
            self._reflow()

        def _reflow(self):
            """按可用宽度算一行放几张，再重新摆位。卡片尺寸固定，只动位置。

            用页面自身宽度反推列宽，不读 content.width()：resizeEvent 里子控件
            的几何还没跟上，读到的会是上一次的宽度（列数慢一拍）。
            """
            width = self.width()
            if width <= 0:
                return
            avail = max(0, width - 2 * self._side_margin())
            inner = max(0, avail - 2 * self.EDGE)   # 扣掉卡片区四周的边距（列按内容算）
            cols = max(1, (inner + self.CARD_GAP) // (self.CARD_W + self.CARD_GAP))
            cols = min(cols, 4)             # 再宽也是一行 4 张
            if cols == self._cols:
                return
            self._cols = cols

            for card in self.cards:
                self.grid.removeWidget(card)
            for i, card in enumerate(self.cards):
                self.grid.addWidget(card, i // cols, i % cols)
            self.grid.removeItem(self.select_spacer)
            if self._selected_games:
                rows = (len(self.cards) + cols - 1) // cols
                self.grid.addItem(self.select_spacer, rows, 0, 1, cols)

        def _side_margin(self):
            """左右留白：宽时把正文列居中，窄时先保住 8px 边界。"""
            return max(self.PAD, (self.width() - self.MAX_WIDTH) // 2)

        def _apply_margins(self):
            side = self._side_margin()
            self.layout.setContentsMargins(side, self.PAD, side, self.PAD)

        def _sync_del_btn(self):
            """改名只对单个自定义分组开放；删除对选中的自定义分组开放。

            全部（空选）与默认分组都不给改名/删除：默认分组是符号键，改不了名。
            """
            selected = self.selected_groups
            custom = [k for k in selected if k != mdtManager.DEFAULT_GROUP]
            self.rename_group_btn.setVisible(len(custom) == 1 and len(selected) == 1)
            self.del_group_btn.setVisible(bool(custom) and len(custom) == len(selected))

        # ─────────────────── 增 / 删分组 ───────────────────

        def _on_add_group(self):
            card = GroupNameCard(self, mode="add")
            card.saved.connect(self._on_group_saved)
            events.emit("overlayRequested", card)

        def _on_rename_group(self):
            custom = [k for k in self.selected_groups
                      if k != mdtManager.DEFAULT_GROUP]
            if len(custom) != 1 or len(self.selected_groups) != 1:
                return
            card = GroupNameCard(self, mode="rename", old=custom[0])
            card.saved.connect(self._on_group_saved)
            events.emit("overlayRequested", card)

        def _on_group_saved(self, name):
            """改名 / 新建成功：重铺页签，选中跟到这个名字上。"""
            self.refresh()
            self.top.tabs.select_groups([name])

        def _group_name_error(self, name, old=None):
            """界面层的名字规则：管理器那条 + 「别叫默认」。

            后者是译文，只有界面知道当前叫「默认」「Default」还是「本設」。
            """
            text = (name or "").strip()
            if text and text == events.lang.get("core.text.default"):
                return "dup"
            return events.mdtManager.group_name_error(text, old)

        def _save_group(self, mode, old, name):
            """落表；成功返回 None，失败返回错误用的语言键。"""
            if mode == "rename":
                err = events.mdtManager.rename_group(old, name)
            else:
                err = events.mdtManager.add_group(name)
            return None if not err else f"core.wid.pages.game.addGroup.{err}"

        def _on_del_group(self):
            groups = [k for k in self.selected_groups
                      if k != mdtManager.DEFAULT_GROUP]
            if not groups:
                return
            events.emit("overlayRequested", GroupDeleteCard(self, groups))

        def _delete_groups(self, groups):
            """删掉指定分组（成员移回默认组由 mdtManager.delete_group 负责）。"""
            for key in groups:
                events.mdtManager.delete_group(key)
            self.top.tabs.select_all()      # 选中的组没了，回到「全部」
            self.refresh()

        # ─────────────────── 信号 ───────────────────

        def _card_index(self, game):
            for i, card in enumerate(self.cards):
                if card.game == game:
                    return i
            return None

        def _cell_at_global(self, global_pos):
            """按网格坐标算指针落在第几行第几列，而不是遍历卡片找最近。"""
            if not self.cards or self._cols <= 0:
                return 0, 0
            pt = self.host.mapFromGlobal(global_pos)
            x = pt.x() - self.EDGE
            y = pt.y() - self.EDGE
            col = (x + self.CARD_GAP) // (GameCard.WIDTH + self.CARD_GAP)
            row = (y + self.CARD_GAP) // (GameCard.HEIGHT + self.CARD_GAP)
            rows = max(1, (len(self.cards) + self._cols - 1) // self._cols)
            col = max(0, min(self._cols - 1, int(col)))
            row = max(0, min(rows - 1, int(row)))
            return row, col

        def _index_at_global(self, global_pos):
            if not self.cards or self._cols <= 0:
                return 0
            row, col = self._cell_at_global(global_pos)
            return max(0, min(len(self.cards) - 1,
                              row * self._cols + col))

        def _drag_press(self, game, global_pos):
            idx = self._card_index(game)
            if idx is None:
                return
            self._drag_active = True
            self._drag_start = idx
            self._drag_end = idx
            self._drag_value = game not in self._selected_games
            self._drag_apply()

        def _drag_move(self, game, global_pos):
            if not self._drag_active:
                return
            self._drag_end = self._index_at_global(global_pos)
            self._drag_apply()

        def _drag_apply(self):
            lo, hi = sorted((self._drag_start, self._drag_end))
            for i, card in enumerate(self.cards):
                if lo <= i <= hi:
                    card.set_selected(self._drag_value)
                else:
                    card.set_selected(card.game in self._selected_games)

        def _drag_release(self, game, global_pos):
            if not self._drag_active:
                return
            self._drag_end = self._index_at_global(global_pos)
            lo, hi = sorted((self._drag_start, self._drag_end))
            for i in range(lo, hi + 1):
                name = self.cards[i].game
                if self._drag_value:
                    self._selected_games.add(name)
                else:
                    self._selected_games.discard(name)
            self._drag_active = False
            self._apply_selection()

        def _init_select_bar(self):
            self.select_bar = QWidget(self.content)
            self.select_bar.setObjectName("gameSelectBar")
            self.select_bar.setProperty("wid", "panel-alt")
            self.select_bar.setAttribute(Qt.WA_StyledBackground, True)
            self.select_bar.setStyleSheet(
                "QWidget#gameSelectBar { border-radius: 10px; }")
            self.select_bar.setFixedHeight(self.SELECT_H)
            self.select_bar.hide()

            layout = QVBoxLayout(self.select_bar)
            layout.setContentsMargins(8, 6, 8, 6)
            layout.setSpacing(4)
            row1 = QHBoxLayout()
            row1.setContentsMargins(0, 0, 0, 0)
            row1.setSpacing(6)
            self.invert_btn = QPushButton()
            self.invert_btn.setFixedSize(28, 28)
            self.invert_btn.setProperty("wid", "btn-text")
            self.invert_btn.setAttribute(Qt.WA_StyledBackground, True)
            self.invert_btn.setIconSize(QSize(18, 18))
            self.invert_btn.setToolTip("反选")
            self.invert_btn.clicked.connect(self._invert_selection)
            row1.addWidget(self.invert_btn, 0)
            row1.addStretch(1)
            self.clear_select_btn = QPushButton()
            self.clear_select_btn.setFixedSize(28, 28)
            self.clear_select_btn.setProperty("wid", "btn-text")
            self.clear_select_btn.setAttribute(Qt.WA_StyledBackground, True)
            self.clear_select_btn.setIconSize(QSize(18, 18))
            self.clear_select_btn.setToolTip("取消选中")
            self.clear_select_btn.clicked.connect(self._clear_selection)
            row1.addWidget(self.clear_select_btn, 0)
            layout.addLayout(row1)

            row2 = QHBoxLayout()
            row2.setContentsMargins(0, 0, 0, 0)
            row2.setSpacing(6)
            self.change_group_btn = QPushButton("更改分组")
            self.change_group_btn.setProperty("wid", "btn-action")
            self.change_group_btn.setFixedHeight(28)
            self.change_group_btn.clicked.connect(self._change_group_selected)
            row2.addWidget(self.change_group_btn, 1)
            self.delete_all_btn = QPushButton("删除选中")
            self.delete_all_btn.setProperty("wid", "btn-danger")
            self.delete_all_btn.setFixedHeight(28)
            self.delete_all_btn.clicked.connect(self._delete_selected)
            row2.addWidget(self.delete_all_btn, 1)
            layout.addLayout(row2)

            self._style_select_bar(bool(events.settings.get("theme")))
            events.theme.changed.connect(self._style_select_bar)

        def _move_game(self, game, delta):
            """在所属分组内前移/后移一位，保存并刷新。"""
            for names in events.settings["gameList"].values():
                if game not in names:
                    continue
                index = names.index(game)
                target = index + delta
                if target < 0 or target >= len(names):
                    return
                names[index], names[target] = names[target], names[index]
                events.saveSettings()
                self.refresh()
                return

        def _request_delete(self, game):
            self._request_delete_games([game])

        def _delete_selected(self):
            self._request_delete_games(list(self._selected_games))

        def _request_delete_games(self, games):
            games = list(dict.fromkeys(games or ()))
            if not games:
                return
            # 复用 GameManager 的删除二级警示页；这里只提供待删除列表。
            from .Stack.GameManager.gameSettings import GameSettings
            events.emit("overlayRequested",
                        GameSettings.Top.Delete(self, games=games))

        def _selected_group(self, names):
            groups = events.mdtManager.groups()
            for name in names:
                for key, members in groups:
                    if name in members:
                        return key
                break
            return None

        def _change_group_selected(self):
            names = list(self._selected_games)
            if not names:
                return
            groups = events.mdtManager.groups()
            current = None
            if names:
                for key, members in groups:
                    if names[0] in members:
                        current = key
                        break
            card = open_change_group(
                self, current=current, games=names, show_new=True)
            card.result.connect(self._on_group_change_result)

        def _on_group_change_result(self, data):
            if not isinstance(data, dict):
                return
            group = data.get("group")
            games = data.get("games") or []
            if not group or not games:
                return
            result = events.mdtManager.batch_group(games, group)
            for name, ok, error in result:
                if not ok:
                    events.logger.warning(
                        f"更改分组失败: {name} -> {group}: {error}")
            self._selected_games.clear()
            self.refresh()

        def _style_select_bar(self, light):
            for btn, path in ((self.invert_btn, ACT_REDO),
                              (self.clear_select_btn, ACT_CANCEL)):
                icon = change_color(getPath(path), theme_icon(light))
                btn.setIcon(QIcon(icon.pixmap(18, 18)))

        def _visible_games(self):
            return {card.game for card in self.cards}

        def _toggle_select_all(self):
            visible = self._visible_games()
            if visible and self._selected_games >= visible:
                self._selected_games -= visible
            else:
                self._selected_games |= visible
            self._apply_selection()

        def _invert_selection(self):
            visible = self._visible_games()
            self._selected_games = (self._selected_games - visible) | (visible - self._selected_games)
            self._apply_selection()

        def _clear_selection(self):
            self._selected_games.clear()
            self._apply_selection()

        def _apply_selection(self):
            for card in self.cards:
                card.set_selected(card.game in self._selected_games)
            self._update_select_bar()

        def _update_select_spacer(self):
            if not hasattr(self, "select_spacer"):
                return
            height = self.SELECT_H + 10 if self._selected_games else 0
            self.select_spacer.changeSize(
                0, height, QSizePolicy.Minimum, QSizePolicy.Fixed)
            self.grid.removeItem(self.select_spacer)
            if self._selected_games:
                cols = self._cols or 1
                rows = (len(self.cards) + cols - 1) // cols
                self.grid.addItem(self.select_spacer, rows, 0, 1, cols)
            self.grid.invalidate()

        def _place_select_bar(self):
            if not hasattr(self, "select_bar"):
                return
            self.select_bar.setGeometry(
                5, max(0, self.content.height() - self.SELECT_H - 5),
                max(0, self.content.width() - 10), self.SELECT_H)
            self.select_bar.raise_()

        def _update_select_bar(self):
            if not hasattr(self, "select_bar"):
                return
            visible = self._visible_games()
            if hasattr(self, "select_all_btn"):
                self.select_all_btn.setText(
                    "取消全选" if visible and self._selected_games >= visible else "全选")
            self._update_select_spacer()
            if not self._selected_games:
                self.select_bar.hide()
                return
            self.select_bar.show()
            self._place_select_bar()
            self.select_bar.raise_()

        def _on_selection(self, keys):
            self.selected_groups = list(keys)
            self._sync_cards()
            self.scroll.bar().setValue(0)
            self._sync_del_btn()
            self._update_select_bar()

        def _on_game_changed(self, *_):
            self.refresh()

        def _on_settings_changed(self, path, *_):
            """gameList 被直接改写（建组 / 删组 / 插件写入）时重铺一遍。"""
            if path == "gameList" or path.startswith("gameList."):
                self.refresh()

        def _on_lang_changed(self, *_):
            self._sig = None                # 组名 / 版本文案都会变，强制重建
            for btn in (self.add_group_btn, self.del_group_btn):
                btn.setText(events.lang.get(btn.property("lang")))
            self.refresh()

        def resizeEvent(self, event):
            # 外边界与定宽：窗口宽时把 600 的列居中，窄时先保 PAD 的留白
            # （留白优先于定宽 —— 列可以缩，贴边不行）
            super().resizeEvent(event)
            if getattr(self, "layout", None) is None or getattr(self, "grid", None) is None:
                return                                  # 构造期还没建布局 / 卡片区
            self._apply_margins()
            self._reflow()
            self._place_select_bar()

        def showEvent(self, event):
            # 切回本页时补一次：扫描到新实例不一定发 on_game_changed。
            # 注意构造期也会进来一次（Mainw 先把页面挂进可见的页栈，再调 init_wid），
            # 那时 top 还没建，直接返回。
            super().showEvent(event)
            if getattr(self, "top", None) is None:
                return
            self._apply_margins()      # 构造时若已定尺寸，resizeEvent 不会再补边距
            self._reflow()
            self.refresh()
