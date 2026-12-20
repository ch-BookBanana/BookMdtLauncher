# -*- coding: utf-8 -*-
"""页面作用域主题样式。

不再把完整 QSS 挂到 QApplication 上；只给已注册的页面 / chrome 根控件
应用完整 QSS。隐藏根控件只记 dirty，等 Show 时再补一次。右键菜单、
托盘菜单、tooltip 这类无法归属页面的浮窗，在 Show 时单独套 popup QSS。
"""

import re

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QApplication, QMenu


def popup_qss(qss):
    """从完整 QSS 里只拆出菜单 / tooltip / 下拉弹层规则。"""
    text = re.sub(r"/\*.*?\*/", "", qss, flags=re.S)
    out = []
    pos = 0
    depth = 0
    selector = ""
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                selector = text[pos:i].strip()
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
            if depth == 0:
                block = text[pos:i + 1].strip()
                if ("QMenu" in selector or "QToolTip" in selector
                        or "QComboBox QAbstractItemView" in selector):
                    out.append(block)
                pos = i + 1
    return "\n".join(out)


class ThemeScope(QObject):
    def __init__(self):
        super().__init__()
        self._app = None
        self._qss = ""
        self._popup_qss = ""
        self._roots = set()
        self._dirty = set()
        self._popups = set()

    def bind(self, app):
        if self._app is app:
            return
        self._app = app
        app.installEventFilter(self)

    def shutdown(self):
        """退出前摘掉全局事件过滤器，避免 Qt 销毁阶段再回调。"""
        app = self._app
        if app is not None:
            try:
                app.removeEventFilter(self)
            except Exception:
                pass
        for root in list(self._roots):
            try:
                root.removeEventFilter(self)
            except Exception:
                pass
        self._roots.clear()
        self._dirty.clear()
        self._popups.clear()
        self._app = None

    def register(self, root):
        if root is None or root in self._roots:
            return
        self._roots.add(root)
        root.installEventFilter(self)
        root.destroyed.connect(lambda *_: self._roots.discard(root))
        if self._qss:
            if root.isVisible():
                root.setStyleSheet(self._qss)
            else:
                self._dirty.add(root)

    @staticmethod
    def _is_popup(obj):
        if isinstance(obj, QMenu):
            return True
        name = obj.metaObject().className()
        return ("Tip" in name or "QComboBoxPrivateContainer" in name)

    @staticmethod
    def _popup_style_for(obj, style):
        name = obj.metaObject().className()
        if "Tip" in name:
            # QToolTip 实际控件是 QTipLabel；在它自己的样式表上必须用 QWidget 才能命中。
            return style.replace("QToolTip", "QWidget")
        if "QComboBoxPrivateContainer" in name:
            return style.replace("QComboBox QAbstractItemView", "QAbstractItemView")
        return style

    def set_theme(self, qss, popup_style):
        self._qss = qss
        self._popup_qss = popup_style
        for root in list(self._roots):
            if root.isVisible():
                root.setStyleSheet(qss)
                self._dirty.discard(root)
            else:
                self._dirty.add(root)
        for popup in list(self._popups):
            if popup.isVisible():
                popup.setStyleSheet(self._popup_style_for(popup, popup_style))

    def eventFilter(self, obj, event):
        etype = event.type()
        if obj in self._roots:
            if etype == QEvent.Show and obj in self._dirty:
                self._dirty.discard(obj)
                obj.setStyleSheet(self._qss)
            return False
        if etype == QEvent.Show and self._is_popup(obj):
            self._popups.add(obj)
            if self._popup_qss:
                obj.setStyleSheet(
                    self._popup_style_for(obj, self._popup_qss))
        elif etype == QEvent.Hide and obj in self._popups:
            self._popups.discard(obj)
        return False


theme_scope = ThemeScope()
