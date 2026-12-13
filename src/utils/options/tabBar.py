# -*- coding: utf-8 -*-
"""页签按钮组：下载页的来源页签、Mods 页的分页栏、游戏页的分组多选共用。

TabBar 管互斥（一次看一个页签），MultiTabBar 管多选（一次看几个分组）。
"""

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


class MultiTabBar(QWidget):
    """多选页签：一个「全部」+ 若干可同时选中的分组（游戏页的分组筛选）。

    和 TabBar 的分工：TabBar 互斥，一次看一个页签；这个允许多选，一次看几个分组。
    两条约定：

      * 「全部」与分组互斥 —— 点「全部」清空分组，点任一分组自动取消「全部」；
        最后一个分组**不允许取消**（再点它不响应），要回到「全部」只能点「全部」。
        这样「当前在看哪些分组」始终是明确的，不存在「一个都没勾」的中间态。
      * selectionChanged 发的是被选中的**分组 key 列表**，空列表代表「全部」。
        调用方只有一条判据（列表空 = 不筛选），不必再拿分组数量比一遍。

    分组是动态的（改名 / 新增 / 删除），统一走 set_tabs() 整表重建：选中项
    按 key 保留，重建不会把用户刚点的那几个丢掉；数据没变时直接跳过重建。
    """

    selectionChanged = Signal(list)

    def __init__(self, parent=None, scroll=True):
        super().__init__(parent)
        self.layout = QHBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(6)
        self.layout.setAlignment(Qt.AlignLeft)

        self.pairs = []              # [(key, TabButton)]，按铺开的顺序
        self._all_text = "全部"
        self._all_count = None
        self._sig = None             # 上次铺的数据，用来跳过无意义的重建

        self.scroll = None
        self._stretch = None
        if scroll:
            self.scroll = Scroll(self, horizontal=True, drag=True, spacing=6)
            self.layout.addWidget(self.scroll)
        else:
            self._stretch = self.layout.addStretch(1)

        # 「全部」常驻：分组全被删光时它还在，界面不会剩一条空栏
        self.all_btn = self._mk_btn(None)
        self.all_btn.clicked.connect(self._on_all)

    # ─────────────────────── 布局 ───────────────────────

    def _place(self, btn):
        if self.scroll is not None:
            self.scroll.add(btn)
        else:
            self.layout.insertWidget(self.layout.count() - 1, btn)

    def _mk_btn(self, text):
        btn = TabButton(text, None, self)
        self._place(btn)
        return btn

    def _drop(self, btn):
        if self.scroll is not None:
            self.scroll.scroll_layout.removeWidget(btn)
        else:
            self.layout.removeWidget(btn)
        btn.setParent(None)
        btn.deleteLater()

    @staticmethod
    def _fmt(label, count):
        return label if count is None else f"{label}({count})"

    # ─────────────────────── 对外 ───────────────────────

    def set_tabs(self, groups, all_text=None, all_count=None):
        """整表铺开：groups = [(key, 文案, 计数), ...]；计数 None 不显示括号。"""
        all_text = self._all_text if all_text is None else all_text
        all_count = self._all_count if all_count is None else all_count
        sig = (all_text, all_count, tuple(groups))
        if sig == self._sig:
            return

        chosen = set(self.selected())
        for _, btn in self.pairs:
            self._drop(btn)
        self.pairs.clear()

        self._all_text, self._all_count = all_text, all_count
        self.all_btn.setText(self._fmt(all_text, all_count))

        for key, label, count in groups:
            btn = self._mk_btn(self._fmt(label, count))
            btn.clicked.connect(lambda _=False, k=key: self._on_group(k))
            self.pairs.append((key, btn))

        keep = [k for k, _ in self.pairs if k in chosen]
        for key, btn in self.pairs:
            btn.setChecked(key in keep)
        self.all_btn.setChecked(not keep)
        self._sig = sig

    def selected(self):
        """被选中的分组 key；空列表 = 「全部」。"""
        return [key for key, btn in self.pairs if btn.isChecked()]

    def select_all(self):
        """回到「全部」（不筛选）。"""
        self._on_all()

    def select_groups(self, keys):
        """按 key 选中若干分组（空 = 回到「全部」）。

        给「改名后把选中跟到新名字」这类程序化操作留的口子：直接 setChecked
        绕开点击路径，最后统一发一次 selectionChanged。
        """
        keys = set(keys or ())
        for key, btn in self.pairs:
            btn.setChecked(key in keys)
        self.all_btn.setChecked(not keys)
        self.selectionChanged.emit(self.selected())

    # ─────────────────────── 交互 ───────────────────────

    def _on_all(self):
        # 已经选中时再点，Qt 会把它反勾掉 —— 这里强制勾回来，「全部」点不空
        for _, btn in self.pairs:
            btn.setChecked(False)
        self.all_btn.setChecked(True)
        self.selectionChanged.emit([])

    def _on_group(self, key):
        self.all_btn.setChecked(False)
        chosen = self.selected()
        if not chosen:
            # 最后一个分组不可取消：把它勾回去，什么都不发。
            # 要回到「全部」只能点「全部」，避免误点一下就从「看一个组」变成「看全部」。
            for k, btn in self.pairs:
                if k == key:
                    btn.setChecked(True)
                    break
            return
        self.selectionChanged.emit(chosen)
