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

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from src.BMLCore import registrar
from ..events import events
from ..jarImport import version_text
from ..mdtManager import mdtManager
from ..options.items import Input
from ..options.scrolls import Scroll
from ..options.tabBar import MultiTabBar
from ..resources import BTN_GAME

from ._init import *
from .Modal._init import OverlayCard


class ElidedLabel(QLabel):
    """放不下时自动省略：``aaaaaa`` → ``aaa...``。

    宽度变化和字体变化（主题 qss 会改 font-size）都要重算，所以 resizeEvent 与
    FontChange 各刷一次；完整文本留在 tooltip 里，鼠标悬停能看到全名。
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
        self.setToolTip(self._full)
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


class GameCard(QWidget):
    """一张实例卡片：图标 + 名字 + 版本。

    图标是引用计数的（mdtManager.get_icon_pixmap / release_icon_pixmap）：
    建卡片时 +1、销毁前 -1，不还回去缓存就永远清不掉。
    """

    WIDTH = 196         # 定宽：正文列按「一行 4 张」定，缩放只减列数，不改卡片尺寸
    HEIGHT = 88         # 定高

    def __init__(self, game, version, parent=None):
        super().__init__(parent)
        self.game = game
        self._held = False
        self.setProperty("wid", "gamecard")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAttribute(Qt.WA_Hover, True)
        self.setFixedSize(self.WIDTH, self.HEIGHT)

        self.layout = QHBoxLayout(self)
        self.layout.setContentsMargins(12, 10, 12, 10)
        self.layout.setSpacing(10)

        self.icon = QLabel()
        self.icon.setFixedSize(40, 40)
        self.icon.setProperty("wid", "plain")       # 透明底走主题规则，不写局部样式表
        self.layout.addWidget(self.icon, 0)

        self.text = QWidget()
        self.text.setProperty("wid", "plain")
        tl = QVBoxLayout(self.text)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(1)
        self.layout.addWidget(self.text, 1)

        self.name = ElidedLabel(game)
        self.name.setProperty("wid", "cardtitle")
        tl.addWidget(self.name, 0)

        self.version = ElidedLabel(version)
        self.version.setProperty("wid", "cardsub")
        tl.addWidget(self.version, 0)
        tl.addStretch(1)

        self.acquire()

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
            action_l.addStretch(1)
            content_l.addWidget(self.actions, 0)

            self.scroll = Scroll(self)
            content_l.addWidget(self.scroll, 1)

            self.host = QWidget()
            # 卡片区底色 c2（panel-alt）：和下载页 / 启动页的游戏区同一层色。
            # 上色走 wid：主题 qss 里有现成规则，局部 setStyleSheet 的裸规则会
            # 蔓延到所有子控件（卡片会被刷成透明）。真要写局部样式，用 wid_ 作用域。
            self.host.setProperty("wid", "panel-alt")
            self.host.setAttribute(Qt.WA_StyledBackground, True)
            self.grid = QGridLayout(self.host)
            # 卡片不贴滚动区边缘：四周留一圈 EDGE，和卡片之间的间隔同宽
            self.grid.setContentsMargins(self.EDGE, self.EDGE, self.EDGE, self.EDGE)
            self.grid.setSpacing(self.CARD_GAP)
            self.grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
            self.scroll.add(self.host)

            # 卡片缓存（重建时换一批）、当前铺开的签名、上次算出来的列数
            self.cards = []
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

            for name, _key, version, _icon in rows:
                self.cards.append(GameCard(name, version, self.host))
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

        def _on_selection(self, keys):
            self.selected_groups = list(keys)
            self._sync_cards()
            self._sync_del_btn()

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
