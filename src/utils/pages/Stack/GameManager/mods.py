# -*- coding: utf-8 -*-
"""游戏管理 → Mods 页：发现、启用/禁用、安装、拖选与批量删除。"""

import os
from html import escape

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QIcon, QPixmap
from PySide6.QtWidgets import (QApplication, QFileDialog, QHBoxLayout,
                               QLabel, QLineEdit, QMessageBox, QPushButton,
                               QSizePolicy, QStackedWidget, QVBoxLayout,
                               QWidget)

from src.utils.events import events
from src.utils.mdtManager import mdtManager
from src.utils.modManager import (delete_mods, install_mod, list_mods,
                                  mods_dir, search_mods, set_enabled,
                                  set_enabled_many)
from src.utils.options.items import Input
from src.utils.options.scrolls import Scroll
from src.utils.options.tabBar import TabBar
from src.utils.path_utils import getPath
from src.utils import palette
from src.utils.registry import Box
from src.BMLCore import registrar
from src.utils.resources import (TBT_CLOSE, NAV_BOOK, NAV_BACK,
                                 ACT_REDO, ACT_CANCEL, ACT_CHECK)
from src.utils.utils import change_color, openFolder, theme_icon
from .gameSettings import GameSettings



@registrar("core/gameManager.pages").add(
    "gameManager.mods", title="core.text.mods", icon=NAV_BOOK
)
class Mods(QWidget):
    """Mod 管理页（先只有界面，逻辑后接）。"""

    TOP_HEIGHT = 84
    TAB_HEIGHT = 36
    BTN_W = 80
    ACTION_W = 110
    MAX_WIDTH = 600
    ITEM_H = 62
    ITEM_ROW_H = 50
    LIST_MARGIN = 10
    SELECT_H = 78

    def __init__(self, box):
        super().__init__(box.parent)
        self.parent = box.parent
        self.game = getattr(box, "game", None) or box.parent.game
        self._drag_active = False
        self._drag_start = 0
        self._drag_end = 0
        self._drag_value = False
        self._drag_pos = None
        self._search_active = False
        self._tab_enabled = None
        self._mod_signature_cache = {}
        self.init_wid()
        self._drag_timer = QTimer(self)
        self._drag_timer.setInterval(30)
        self._drag_timer.timeout.connect(self._drag_tick)
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(3000)
        self._poll_timer.timeout.connect(self._poll_mods)

    def init_wid(self):
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(5, 5, 5, 5)
        self.layout.setSpacing(0)
        self.layout.setAlignment(Qt.AlignHCenter)

        # 正文列和设置页一样限宽居中
        self.content = QWidget()
        self.content.setMaximumWidth(self.MAX_WIDTH)
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(0)
        self.layout.addWidget(self.content, 1)

        # ── A：定高筛选区 ──
        self.top = QWidget()
        self.top.setFixedHeight(self.TOP_HEIGHT)
        top_l = QVBoxLayout(self.top)
        top_l.setContentsMargins(0, 0, 0, 0)
        top_l.setSpacing(8)

        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.setSpacing(6)
        self.search = Input()
        self.search.setProperty("wid", "input")
        self.search.setPlaceholderText("搜索 Mod 名称 / 文件名")
        self.search.setFixedHeight(30)
        row1.addWidget(self.search, 1)
        self.search_btn = QPushButton("搜索")
        self.search_btn.setProperty("wid", "btn-action")
        self.search_btn.setFixedSize(self.BTN_W, 30)
        row1.addWidget(self.search_btn, 0)
        self.search_btn.clicked.connect(self._do_search)
        self.search.returnPressed.connect(self._do_search)
        top_l.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(6)
        row2.setAlignment(Qt.AlignLeft)
        self.action_btns = []
        for text in ("打开文件夹", "从文件安装"):
            btn = QPushButton(text)
            btn.setProperty("wid", "btn-action")
            btn.setFixedSize(self.ACTION_W, 28)
            row2.addWidget(btn, 0)
            self.action_btns.append(btn)

        self.select_all_btn = QPushButton("全选")
        self.select_all_btn.setProperty("wid", "btn-action")
        self.select_all_btn.setFixedSize(self.ACTION_W, 28)
        row2.addWidget(self.select_all_btn, 0)
        self.action_btns.append(self.select_all_btn)
        row2.addStretch(1)
        top_l.addLayout(row2)
        self.content_layout.addWidget(self.top, 0)

        self.action_btns[0].clicked.connect(self._open_mods_folder)
        self.action_btns[1].clicked.connect(self._install_mod)
        self.select_all_btn.clicked.connect(self._toggle_select_all)

        self.line = QWidget()
        self.line.setProperty("wid", "line")
        self.line.setFixedHeight(1)
        self.line.setAttribute(Qt.WA_StyledBackground, True)
        self.content_layout.addWidget(self.line, 0)

        # ── B：分页栏 + 页面栈 ──
        self.body = QWidget()
        body_l = QVBoxLayout(self.body)
        body_l.setContentsMargins(0, 0, 0, 0)
        body_l.setSpacing(0)

        self.tabbar = TabBar(self, scroll=False)
        self.tabbar.setFixedHeight(self.TAB_HEIGHT)
        self.tab_all = self.tabbar.add("全部")
        self.tab_enabled = self.tabbar.add("已启用")
        self.tab_disabled = self.tabbar.add("已禁用")
        self.tabbar.currentChanged.connect(self._on_tab_changed)
        body_l.addWidget(self.tabbar, 0)

        self.search_head = QWidget()
        self.search_head.setFixedHeight(self.TAB_HEIGHT)
        head_l = QHBoxLayout(self.search_head)
        head_l.setContentsMargins(0, 0, 0, 0)
        head_l.setSpacing(8)
        self.search_back_btn = QPushButton()
        self.search_back_btn.setProperty("wid", "btn-text")
        self.search_back_btn.setFixedSize(28, 28)
        self.search_back_btn.setIconSize(QSize(18, 18))
        self.search_back_btn.setToolTip("返回")
        self.search_back_btn.clicked.connect(self._exit_search)
        head_l.addWidget(self.search_back_btn, 0)
        self.search_result_label = QLabel()
        self.search_result_label.setProperty("wid", "text")
        self.search_result_label.setStyleSheet("font-size: 13px;")
        head_l.addWidget(self.search_result_label, 0)
        head_l.addStretch(1)
        self.search_head.hide()
        body_l.addWidget(self.search_head, 0)

        self.stack = QStackedWidget()
        self.stack.setProperty("wid", "stack")
        self.scroll = Scroll(self, layout=False)
        self.list_main = self.scroll.main
        self.list_main.setMinimumWidth(0)
        self.scroll.bar().valueChanged.connect(self._sync_items)
        self.scroll.viewport().installEventFilter(self)
        self.stack.addWidget(self.scroll)

        self.search_page = QWidget()
        search_l = QVBoxLayout(self.search_page)
        search_l.setContentsMargins(0, 0, 0, 0)
        search_l.setSpacing(0)
        self.search_scroll = Scroll(
            self.search_page, margins=(10, 10, 10, 10), spacing=12)
        search_l.addWidget(self.search_scroll)
        self.stack.addWidget(self.search_page)

        self.empty_page = QWidget()
        empty_l = QVBoxLayout(self.empty_page)
        empty_l.setContentsMargins(0, 0, 0, 0)
        empty_l.setAlignment(Qt.AlignCenter)
        self.empty_label = QLabel("你还没有安装模组哦")
        self.empty_label.setProperty("wid", "title")
        self.empty_label.setStyleSheet("font-size: 16px;")
        self.empty_label.setAlignment(Qt.AlignCenter)
        empty_l.addWidget(self.empty_label)
        self.stack.addWidget(self.empty_page)
        body_l.addWidget(self.stack, 1)
        self.content_layout.addWidget(self.body, 1)
        self._init_select_bar()

        self.items = []
        self.rows = []
        self._mods = []
        self._selected = set()
        self.reload_mods()

    def _init_select_bar(self):
        self.select_bar = QWidget(self.stack)
        self.select_bar.setObjectName("modSelectBar")
        self.select_bar.setProperty("wid", "panel-alt")
        self.select_bar.setAttribute(Qt.WA_StyledBackground, True)
        self.select_bar.setStyleSheet(
            "QWidget#modSelectBar { border-radius: 10px; }")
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
        self.invert_btn.setIconSize(QSize(18, 18))
        self.invert_btn.setToolTip("反选")
        row1.addWidget(self.invert_btn, 0)
        row1.addStretch(1)

        self.clear_btn = QPushButton()
        self.clear_btn.setFixedSize(28, 28)
        self.clear_btn.setProperty("wid", "btn-text")
        self.clear_btn.setIconSize(QSize(18, 18))
        self.clear_btn.setToolTip("取消选中")
        row1.addWidget(self.clear_btn, 0)
        layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(6)
        self.enable_all_btn = QPushButton("全部启用")
        self.disable_all_btn = QPushButton("全部禁用")
        self.delete_all_btn = QPushButton("全部删除")
        for btn in (self.enable_all_btn, self.disable_all_btn):
            btn.setProperty("wid", "btn-action")
            btn.setFixedHeight(28)
            row2.addWidget(btn, 1)
        self.delete_all_btn.setProperty("wid", "btn-danger")
        self.delete_all_btn.setFixedHeight(28)
        row2.addWidget(self.delete_all_btn, 1)
        layout.addLayout(row2)

        self.invert_btn.clicked.connect(self._invert_selection)
        self.clear_btn.clicked.connect(self._clear_selection)
        self.enable_all_btn.clicked.connect(
            lambda: self._set_selected_enabled(True))
        self.disable_all_btn.clicked.connect(
            lambda: self._set_selected_enabled(False))
        self.delete_all_btn.clicked.connect(self._delete_selected)

        self._style_select_bar(bool(events.settings["theme"]))
        events.theme.changed.connect(self._style_select_bar)

    def _style_select_bar(self, light):
        for btn, path in ((self.invert_btn, ACT_REDO),
                          (self.clear_btn, ACT_CANCEL),
                          (self.enable_all_btn, ACT_CHECK),
                          (self.disable_all_btn, ACT_CANCEL),
                          (self.search_back_btn, NAV_BACK)):
            icon = change_color(getPath(path), theme_icon(light))
            btn.setIcon(QIcon(icon.pixmap(18, 18)))
        for btn in (self.enable_all_btn, self.disable_all_btn):
            btn.setIconSize(QSize(14, 14))

    def _on_item_selected(self, mod_id, selected):
        if selected:
            self._selected.add(mod_id)
        else:
            self._selected.discard(mod_id)
        self._update_select_bar()

    def _apply_selection(self):
        for row in self.rows:
            row.set_edit_selected(row._id in self._selected)
        self._update_select_bar()

    def _invert_selection(self):
        all_ids = {m.name for m in self._visible_mods()}
        self._selected = all_ids - self._selected
        self._apply_selection()

    def _toggle_select_all(self):
        all_ids = {m.name for m in self._visible_mods()}
        if all_ids and self._selected >= all_ids:
            self._selected.clear()
        else:
            self._selected = set(all_ids)
        self._apply_selection()

    def _do_search(self):
        query = self.search.text().strip()
        if not query:
            self._exit_search()
            return
        self._search_active = True
        self._search_query = query
        self.tabbar.hide()
        self.search_head.show()
        self.stack.setCurrentWidget(self.search_page)
        self.search_scroll.bar().setValue(0)
        self._fill_search()

    def _exit_search(self):
        self._search_active = False
        self.search_head.hide()
        if self._mods:
            self.tabbar.show()
            self.stack.setCurrentWidget(self.scroll)
        else:
            self.tabbar.hide()
            self.stack.setCurrentWidget(self.empty_page)
        self.scroll.bar().setValue(0)
        self._update_select_bar()

    def _fill_search(self):
        results = search_mods(self._mods, self._search_query)
        self.search_result_label.setText(
            f'"{self._search_query}"搜索到{len(results)}个结果')
        layout = self.search_scroll.scroll_layout
        while layout.count():
            item = layout.takeAt(0)
            wid = item.widget()
            if wid is not None:
                wid.setParent(None)
                wid.deleteLater()
        self._search_rows = []
        for m in results:
            row = self.Item(self.search_scroll.main)
            row.set_data(self._mod_data(m))
            row.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            row.toggleRequested.connect(self._toggle_mod)
            row.dragPressed.connect(self._on_search_item_pressed)
            row.refreshRequested.connect(self._refresh_item_state)
            layout.addWidget(row)
            self._search_rows.append(row)
        self.search_scroll.barShow()

    def _on_search_item_pressed(self, mod_id, _global_pos):
        if mod_id in self._selected:
            self._selected.discard(mod_id)
        else:
            self._selected.add(mod_id)
        for row in self._search_rows:
            row.set_edit_selected(row._id in self._selected)
        self._update_select_bar()

    def _open_mods_folder(self):
        openFolder(mods_dir(self.game))

    def _install_mod(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "安装模组", "",
            "Mindustry 模组 (*.jar *.zip)")
        if not path:
            return
        overwrite = False
        dest = os.path.join(mods_dir(self.game), os.path.basename(path))
        if os.path.exists(dest):
            answer = QMessageBox.question(
                self, "覆盖模组",
                f"{os.path.basename(path)} 已存在，是否覆盖？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                return
            overwrite = True
        if install_mod(self.game, path, overwrite=overwrite):
            self.reload_mods()
        else:
            events.logger.warning(f"安装模组失败: {path}")

    def _clear_selection(self):
        self._selected.clear()
        self._apply_selection()

    def _index_at(self, global_pos):
        if not self.items:
            return 0
        viewport = self.scroll.viewport()
        pt = viewport.mapFromGlobal(global_pos)
        y = pt.y() + self.scroll.bar().value() - self.LIST_MARGIN
        idx = int(y // self.ITEM_H)
        return max(0, min(len(self.items) - 1, idx))

    def _drag_press(self, mod_id, global_pos):
        idx = self._id_index.get(mod_id)
        if idx is None:
            return
        self._drag_start = idx
        self._drag_end = idx
        self._drag_value = mod_id not in self._selected
        self._drag_active = True
        self._drag_pos = global_pos
        self._drag_apply(global_pos)
        self._drag_timer.start()
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

    def _drag_move(self, global_pos):
        if not self._drag_active:
            return
        self._drag_pos = global_pos
        self._drag_apply(global_pos)

    def _drag_apply(self, global_pos):
        self._drag_end = self._index_at(global_pos)
        lo, hi = sorted((self._drag_start, self._drag_end))
        for row in self.rows:
            idx = self._id_index.get(row._id)
            if idx is not None and lo <= idx <= hi:
                row.set_virtual_selected(self._drag_value)
            else:
                row.set_virtual_selected(None)

    def _drag_tick(self):
        if not self._drag_active:
            self._drag_timer.stop()
            return
        self._drag_pos = QCursor.pos()
        viewport = self.scroll.viewport()
        y = viewport.mapFromGlobal(self._drag_pos).y()
        bar = self.scroll.bar()
        if y < 24:
            bar.setValue(bar.value() - 12)
        elif y > viewport.height() - 24:
            bar.setValue(bar.value() + 12)
        self._drag_apply(self._drag_pos)

    def _drag_release(self):
        if not self._drag_active:
            return
        self._drag_timer.stop()
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        lo, hi = sorted((self._drag_start, self._drag_end))
        for i in range(lo, hi + 1):
            mod_id = self.items[i]["id"]
            if self._drag_value:
                self._selected.add(mod_id)
            else:
                self._selected.discard(mod_id)
        self._drag_active = False
        self._drag_pos = None
        for row in self.rows:
            row.set_virtual_selected(None)
            row.set_edit_selected(row._id in self._selected)
        self._update_content_height()
        self._update_select_bar()

    def _set_selected_enabled(self, enabled):
        names = [m.name for m in self._mods if m.name in self._selected]
        if not names:
            return
        if set_enabled_many(self.game, names, enabled):
            self.reload_mods()
        else:
            events.logger.warning("批量切换模组启用状态失败")

    def _delete_selected(self):
        mods = [m for m in self._mods if m.name in self._selected]
        if not mods:
            return
        events.emit("overlayRequested", self.Delete(self, mods))

    class Delete(GameSettings.Top.Page):
        """删除模组确认：与删除游戏同一套警示浮层，红色确认按钮。"""

        WIDTH = 320
        HEIGHT = 180

        def __init__(self, parent, mods):
            self.mods = mods
            super().__init__(parent)

        def init_body(self, layout):
            layout.addStretch(1)

            self.warn = QLabel()
            self.warn.setProperty("wid", "text")
            self.warn.setStyleSheet("font-size: 14px;")
            self.warn.setWordWrap(True)
            layout.addWidget(self.warn, 0)

            layout.addStretch(1)

            self.bottom = QWidget()
            self.bottom.setStyleSheet("background: transparent;")
            layout.addWidget(self.bottom, 0)
            self.bottom_l = QHBoxLayout(self.bottom)
            self.bottom_l.setContentsMargins(0, 0, 0, 0)
            self.bottom_l.setSpacing(8)
            self.bottom_l.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

            self.btn_ok = QPushButton()
            self.btn_ok.setProperty("wid", "btn")
            self.btn_ok.setFixedSize(80, 30)
            self.btn_ok.setStyleSheet(
                "background-color: rgb(214, 62, 62); color: white; border: none;")
            self.btn_ok.clicked.connect(self._on_ok)
            self.bottom_l.addWidget(self.btn_ok, 0)

        def langing(self):
            self.title.setText("删除模组")
            self.btn_close.setToolTip(events.lang.get("core.text.close"))
            self.warn.setText(
                f"确定删除选中的 {len(self.mods)} 个模组文件？此操作不可撤销。")
            self.btn_ok.setText("删除")

        def lighting(self, light):
            self._light = bool(light)
            icon = change_color(TBT_CLOSE, theme_icon(light))
            self.btn_close.setIcon(QIcon(icon.pixmap(24, 24)))

        def _on_ok(self):
            if delete_mods(self.parent.game, self.mods):
                self.parent._selected.clear()
                self.parent.reload_mods()
                self._close()
            else:
                self.warn.setStyleSheet("font-size: 14px; color: red;")
                self.warn.setText("删除失败")
                self.btn_ok.setEnabled(False)

    def _place_select_bar(self):
        if not self._selected:
            self.select_bar.hide()
            return
        viewport = self.stack
        width = max(0, viewport.width() - 10)
        self.select_bar.setGeometry(
            5, max(0, viewport.height() - self.SELECT_H - 5),
            width, self.SELECT_H)
        self.select_bar.raise_()
        self.select_bar.show()

    def _update_select_bar(self):
        all_ids = {m.name for m in self._visible_mods()}
        if hasattr(self, "select_all_btn"):
            self.select_all_btn.setText(
                "取消全选" if all_ids and self._selected >= all_ids else "全选")
        self._update_content_height()
        if not self._selected:
            self.select_bar.hide()
            return
        self._place_select_bar()

    def _mod_data(self, mod):
        return {
            "id": mod.name,
            "name": mod.display_name,
            "version": f"v{mod.version}" if mod.version else "",
            "file": mod.file_name,
            "enabled": mod.enabled,
            "failed": mod.failed,
            "selected": mod.name in self._selected,
            "icon": mod.icon,
        }

    def _visible_mods(self):
        if self._tab_enabled is None:
            return self._mods
        return [m for m in self._mods if m.enabled is self._tab_enabled]

    def _update_tab_counts(self):
        enabled = sum(1 for m in self._mods if m.enabled)
        disabled = len(self._mods) - enabled
        self.tab_all.setText(f"全部({len(self._mods)})")
        self.tab_enabled.setText(f"已启用({enabled})")
        self.tab_disabled.setText(f"已禁用({disabled})")
        total = len(self._mods)
        self.tab_enabled.setVisible(
            self._tab_enabled is True or (0 < enabled < total))
        self.tab_disabled.setVisible(
            self._tab_enabled is False or disabled > 0)

    def _on_tab_changed(self, index):
        self._tab_enabled = (None, True, False)[index] if index in (0, 1, 2) else None
        self._refresh_list()

    def _refresh_list(self, reset_scroll=True):
        self._update_tab_counts()
        self.set_items([self._mod_data(m) for m in self._visible_mods()])
        if reset_scroll:
            self.scroll.bar().setValue(0)
        self._update_select_bar()
        if self._search_active:
            self.tabbar.hide()
        elif self._mods:
            self.tabbar.show()
            self.stack.setCurrentWidget(self.scroll)
        else:
            self.tabbar.hide()
            self.stack.setCurrentWidget(self.empty_page)

    def _poll_mods(self):
        """定时刷新模组文件与启用状态。"""
        if self._drag_active:
            return
        if self._mod_signature() != self._mod_signature_cache:
            self.reload_mods()
            return
        if not self._mods:
            return
        settings = mdtManager.getSettings(self.game)
        changed = False
        for mod in self._mods:
            enabled = bool(settings.get(f"mod-{mod.name}-enabled", True))
            failed = bool(settings.get(f"mod-{mod.name}-failed", False))
            if mod.enabled != enabled or mod.failed != failed:
                mod.enabled = enabled
                mod.failed = failed
                changed = True
        if not changed:
            return
        if self._search_active:
            self._fill_search()
        else:
            self._refresh_list(reset_scroll=False)

    def _mod_signature(self):
        try:
            return {
                name: (st.st_mtime_ns, st.st_size)
                for name in os.listdir(mods_dir(self.game))
                for st in (os.stat(os.path.join(mods_dir(self.game), name)),)
            }
        except OSError:
            return {}

    def _refresh_item_state(self, mod_id):
        mod = next((m for m in self._mods if m.name == mod_id), None)
        if mod is None:
            return
        settings = mdtManager.getSettings(self.game)
        mod.enabled = bool(settings.get(f"mod-{mod_id}-enabled", True))
        mod.failed = bool(settings.get(f"mod-{mod_id}-failed", False))
        self._update_tab_counts()
        data = self._mod_data(mod)
        for row in list(self.rows) + list(getattr(self, "_search_rows", [])):
            if row._id == mod_id:
                row.set_data(data)
                row.set_edit_selected(mod_id in self._selected)

    def reload_mods(self):
        self._mods = list_mods(self.game)
        self._mod_signature_cache = self._mod_signature()
        valid = {m.name for m in self._mods}
        self._selected &= valid
        self._refresh_list()
        if self._search_active:
            self._fill_search()

    def _toggle_mod(self, mod_id):
        for mod in self._mods:
            if mod.name == mod_id:
                if set_enabled(self.game, mod.name, not mod.enabled):
                    self.reload_mods()
                else:
                    events.logger.warning(
                        f"切换模组启用状态失败: {mod.name}")
                return

    def set_items(self, items):
        """设置列表数据（界面占位，真实数据后接）。"""
        self.items = list(items)
        self._id_index = {it.get("id"): i for i, it in enumerate(self.items)}
        self._update_content_height()
        self._sync_items()

    def _update_content_height(self):
        height = len(self.items) * self.ITEM_H
        if height:
            height += 2 * self.LIST_MARGIN
        if self._selected and self.items:
            height += self.SELECT_H + 10   # 给底部悬浮面板留位
        self.list_main.setFixedHeight(height)

    def _sync_items(self, *_):
        if not self.items:
            for row in self.rows:
                row.hide()
            return
        viewport = self.scroll.viewport()
        viewport_h = viewport.height() or 400
        need = max(1, (viewport_h - 2 * self.LIST_MARGIN) // self.ITEM_H + 3)
        while len(self.rows) < need:
            row = self.Item(self.list_main)
            row.toggleRequested.connect(self._toggle_mod)
            row.selectionChanged.connect(self._on_item_selected)
            row.dragPressed.connect(self._drag_press)
            row.dragMoved.connect(self._drag_move)
            row.dragReleased.connect(self._drag_release)
            row.refreshRequested.connect(self._refresh_item_state)
            row.hide()
            self.rows.append(row)
        while len(self.rows) > need:
            row = self.rows.pop()
            row.setParent(None)
            row.deleteLater()

        first = max(0, (self.scroll.bar().value() - self.LIST_MARGIN) // self.ITEM_H)
        for i, row in enumerate(self.rows):
            idx = first + i
            if idx >= len(self.items):
                row.hide()
                continue
            row.set_data(self.items[idx])
            row.set_edit_selected(row._id in self._selected)
            if self._drag_active:
                lo, hi = sorted((self._drag_start, self._drag_end))
                row.set_virtual_selected(
                    self._drag_value if lo <= idx <= hi else None)
            else:
                row.set_virtual_selected(None)
            row.setGeometry(self.LIST_MARGIN,
                            self.LIST_MARGIN + idx * self.ITEM_H,
                            max(0, viewport.width() - 2 * self.LIST_MARGIN),
                            self.ITEM_ROW_H)
            row.show()
        self._update_select_bar()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_items()

    def showEvent(self, event):
        super().showEvent(event)
        self.reload_mods()
        self.search.setFocus()
        self.search.selectAll()
        self._poll_timer.start()

    def hideEvent(self, event):
        self._poll_timer.stop()
        super().hideEvent(event)

    def eventFilter(self, obj, event):
        if self._drag_active:
            if event.type() == QEvent.MouseMove:
                self._drag_move(event.globalPosition().toPoint())
            elif event.type() == QEvent.MouseButtonRelease:
                self._drag_release()
                # 不能吞掉 release，否则 Qt 的鼠标抓取和 hover 状态不会复位
        if obj is self.scroll.viewport() and event.type() == QEvent.Resize:
            self._sync_items()
        return super().eventFilter(obj, event)

    class Item(QWidget):
        """单条 Mod：布局和下载列表项同一套（图标 + 标题/副标题 + 右侧操作）。"""

        toggleRequested = Signal(str)
        selectionChanged = Signal(str, bool)
        dragPressed = Signal(str, object)
        dragMoved = Signal(object)
        dragReleased = Signal()
        refreshRequested = Signal(str)

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setFixedHeight(Mods.ITEM_ROW_H)
            self.setAttribute(Qt.WA_StyledBackground, True)
            self.setProperty("wid", "panel-alt")
            self.setObjectName("modItem")
            self.setStyleSheet("QWidget#modItem { border-radius: 10px; }")
            self.init_wid()

            self.edit_bar = QWidget(self)
            self.edit_bar.setStyleSheet(
                "background: rgb(110, 65, 151); border-radius: 2px;")
            self.edit_bar.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            self.edit_bar.hide()

            self.icon_mask = QWidget(self.icon)
            self.icon_mask.setGeometry(0, 0, 30, 30)
            self.icon_mask.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            self.icon_mask.setStyleSheet(
                "background: rgba(30, 30, 30, 0.5);")
            self.icon_mask.hide()

            self.badge = QLabel(self.icon)
            self.badge.setFixedSize(14, 14)
            self.badge.setAttribute(Qt.WA_StyledBackground, True)
            self.badge.setAlignment(Qt.AlignCenter)
            self.badge.move(16, 16)
            self.badge.hide()

            self._edit_selected = False
            self._virtual_selected = None
            self._enabled = True
            self._name = ""
            self._version = ""
            self._file = ""
            self._id = ""
            self._icon_raw = None
            self.lighting(bool(events.settings["theme"]))

        def init_wid(self):
            self.layout = QHBoxLayout(self)
            self.layout.setContentsMargins(16, 0, 10, 0)
            self.layout.setSpacing(0)
            self.layout.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)

            self.icon = QLabel()
            self.icon.setFixedSize(30, 30)
            self.icon.setAttribute(Qt.WA_StyledBackground, False)
            self.layout.addWidget(self.icon, 0)

            self.layout.addSpacing(10)

            self.l1w = QWidget()
            self.l1w.setStyleSheet("background: transparent")
            self.layout.addWidget(self.l1w, 1)
            self.l1 = QVBoxLayout(self.l1w)
            self.l1.setContentsMargins(0, 0, 0, 0)
            self.l1.setSpacing(0)

            self.title = QLabel()
            self.title.setProperty("wid", "text")
            self.title.setTextFormat(Qt.RichText)
            self.title.setStyleSheet("font-size: 16px;")
            self.title.setFixedHeight(30)
            self.l1.addWidget(self.title, 0)

            self.desc = QLabel()
            self.desc.setProperty("wid", "title")
            self.desc.setStyleSheet("font-size: 12px;")
            self.desc.setFixedHeight(20)
            self.l1.addWidget(self.desc, 0)

            self.layout.addStretch(1)

            self.state = QLabel()
            self.state.setProperty("wid", "title")
            self.layout.addWidget(self.state, 0)

            self.action_btn = QPushButton()
            self.action_btn.setFixedSize(20, 20)
            self.action_btn.setProperty("wid", "btn-text")
            self.action_btn.setAttribute(Qt.WA_StyledBackground, True)
            self.action_btn.setIconSize(QSize(18, 18))
            self.action_btn.hide()
            self.action_btn.clicked.connect(
                lambda: self.toggleRequested.emit(self._id))
            self.layout.addWidget(self.action_btn, 0)
            events.theme.changed.connect(self.lighting)

        def showEvent(self, event):
            super().showEvent(event)
            if self._id:
                self.refreshRequested.emit(self._id)

        def set_data(self, data):
            self._id = data.get("id", "")
            self._name = data.get("name") or data.get("title", "")
            self._version = data.get("version", "")
            self._file = data.get("file") or data.get("desc", "")
            self.desc.setText(self._file)
            self.state.setText(data.get("state", ""))
            self.set_edit_selected(data.get("selected", False))
            self.set_enabled(data.get("enabled", True))
            self._set_icon(data.get("icon"))

        def _render_title(self):
            light = bool(events.settings.get("theme"))
            name_color = palette.get("text", light)
            gray = palette.get("text_dim", light)
            if not self._enabled:
                name_color = gray
            name = escape(self._name)
            if not self._enabled:
                name = f"<s>{name}</s>"
            html = f'<span style="color:{name_color}">{name}</span>'
            if self._version:
                html += (f'<span style="color:{gray}"> | '
                         f'{escape(self._version)}</span>')
            self.title.setText(html)

        def _set_icon(self, raw):
            self._icon_raw = raw
            pixmap = QPixmap()
            if raw:
                pixmap.loadFromData(raw)
            if pixmap.isNull():
                light = bool(events.settings.get("theme"))
                color = QColor("#333333") if light else theme_icon(False)
                icon = change_color(getPath(NAV_BOOK), color)
                pixmap = icon.pixmap(30, 30)
            if pixmap.isNull():
                self.icon.clear()
                return
            self.icon.setPixmap(pixmap.scaled(
                30, 30, Qt.KeepAspectRatio, Qt.SmoothTransformation))

        def set_edit_selected(self, selected, emit=False):
            """实选：松开鼠标后真正生效的选中状态。"""
            selected = bool(selected)
            self._edit_selected = selected
            self._refresh_select_bar()
            if emit:
                self.selectionChanged.emit(self._id, selected)

        def set_virtual_selected(self, selected):
            """虚选：拖拽过程中的预览，优先级高于实选。"""
            self._virtual_selected = None if selected is None else bool(selected)
            self._refresh_select_bar()

        def _refresh_select_bar(self):
            selected = (self._virtual_selected
                        if self._virtual_selected is not None
                        else self._edit_selected)
            self.edit_bar.setVisible(selected)
            if selected:
                self.edit_bar.raise_()

        def mousePressEvent(self, event):
            if event.button() == Qt.LeftButton:
                self.dragPressed.emit(
                    self._id, event.globalPosition().toPoint())
                event.accept()
                return
            super().mousePressEvent(event)

        def mouseMoveEvent(self, event):
            if event.buttons() & Qt.LeftButton:
                self.dragMoved.emit(event.globalPosition().toPoint())
                event.accept()
                return
            super().mouseMoveEvent(event)

        def mouseReleaseEvent(self, event):
            if event.button() == Qt.LeftButton:
                self.dragReleased.emit()
                event.accept()
                return
            super().mouseReleaseEvent(event)

        def set_enabled(self, enabled):
            """启用状态：禁用时名称灰显+删除线，图标挂蒙版和禁用标志。"""
            self._enabled = bool(enabled)
            self._render_title()
            self.icon_mask.setVisible(not self._enabled)
            self.badge.setVisible(not self._enabled)
            if not self._enabled:
                self.badge.raise_()
            self._sync_action_btn(bool(events.settings["theme"]))

        def _sync_action_btn(self, light):
            # 图标表示“点下去会发生什么”：已启用 → 禁用(cancel)，已禁用 → 启用(check)
            path = ACT_CANCEL if self._enabled else ACT_CHECK
            icon = change_color(getPath(path), theme_icon(light))
            self.action_btn.setIcon(QIcon(icon.pixmap(18, 18)))
            self.action_btn.setToolTip("禁用" if self._enabled else "启用")

        def lighting(self, light):
            self._sync_action_btn(light)
            badge = change_color(getPath("src/assets/mindustry/none.png"),
                                 palette.get("danger", light))
            self.badge.setPixmap(badge.pixmap(14, 14))
            self.badge.setStyleSheet(
                f"background: {palette.get('panel', light)};"
                "border-radius: 7px;")
            self._set_icon(self._icon_raw)

        def enterEvent(self, event):
            self.action_btn.show()
            super().enterEvent(event)

        def leaveEvent(self, event):
            self.action_btn.hide()
            super().leaveEvent(event)

        def resizeEvent(self, event):
            super().resizeEvent(event)
            self.edit_bar.setGeometry(8, 8, 4, max(0, self.height() - 16))
