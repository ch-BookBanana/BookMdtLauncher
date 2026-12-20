# -*- coding: utf-8 -*-
"""主题 / 语言信号的延迟应用。

- 控件可见时才连接信号，隐藏时直接断开；
- 隐藏期间服务用 revision 记录变化，控件 Show 时只补一次；
- 不再让所有隐藏控件接收并处理主题 / 语言信号。
"""

import inspect

from PySide6.QtCore import QEvent, QObject


class LazyApply(QObject):
    def __init__(self, widget, service, signal, arg_getter, callback):
        super().__init__(widget)
        self.widget = widget
        self.service = service
        self.signal = signal
        self.arg_getter = arg_getter
        self.callback = callback
        self._argcount = self._positional_argcount(callback)
        self._connected = False
        self._revision = getattr(service, "revision", 0)
        widget.installEventFilter(self)
        if widget.isVisible():
            self._connect()

    @staticmethod
    def _positional_argcount(callback):
        try:
            params = inspect.signature(callback).parameters.values()
        except (TypeError, ValueError):
            return None
        if any(p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD) for p in params):
            return None
        return sum(p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
                   for p in params)

    def _call(self, args):
        if self._argcount is None:
            self.callback(*args)
        else:
            self.callback(*args[:self._argcount])

    def _connect(self):
        if not self._connected:
            self.signal.connect(self._on_signal)
            self._connected = True

    def _disconnect(self):
        if self._connected:
            try:
                self.signal.disconnect(self._on_signal)
            except (RuntimeError, TypeError):
                pass
            self._connected = False

    def _on_signal(self, *args):
        if not self.widget.isVisible():
            self._disconnect()
            return
        self._revision = getattr(self.service, "revision", self._revision)
        self._call(args)

    def eventFilter(self, obj, event):
        if obj is not self.widget:
            return False
        if event.type() == QEvent.Show:
            revision = getattr(self.service, "revision", self._revision)
            if revision != self._revision:
                self._revision = revision
                self._call((self.arg_getter(),))
            self._connect()
        elif event.type() == QEvent.Hide:
            self._disconnect()
        return False
