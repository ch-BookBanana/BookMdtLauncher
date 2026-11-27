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

from ._init import *
from .base import SettingItem
from ..events import events
from ..resources import (ACT_INTRO, ACT_OFF, ACT_ON, ACT_TIPS)
from PySide6.QtCore import QTimer
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QLineEdit


class Input(QLineEdit):
    """单行输入框：获得焦点时全选，切回后直接输入即覆盖旧值。"""

    def focusInEvent(self, event):
        super().focusInEvent(event)
        # 鼠标点击的落点会晚于 focusIn，延迟到事件循环末尾再全选
        QTimer.singleShot(0, self.selectAll)



class Bool(SettingItem, QWidget):
    push = Signal(bool)
    def __init__(self, parent=None, text=None):
        super().__init__()
        self.parent = parent
        self.text_ = text
        self.intro_ = ""
        self.tips_ = ""
        self.btnpix = [QPixmap(),QPixmap()]
        self.introable = False
        self.tipsable = False
        self.init_wid()
        events.theme.changed.connect(self.lighting)
        events.lang.changed.connect(self.langing)

    def init_wid(self):
        self.setFixedHeight(40)
        self.layout = QHBoxLayout(self)
        self.layout.setAlignment(Qt.AlignVCenter)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(5)

        self.btn = QPushButton()
        self.btn.setProperty("wid","btn-check")
        self.btn.setFixedSize(20,20)
        self.btn.setCheckable(True)
        self.layout.addWidget(self.btn,0)

        self.text = QLabel()
        self.text.setProperty("wid","text")
        self.text.setStyleSheet("font-size: 17px;")
        self.text.setAlignment(Qt.AlignVCenter)
        self.layout.addWidget(self.text,0)
        self.text.setFixedHeight(30)

        self.layout.addStretch(1)

        self.intro = QLabel()
        self.layout.addWidget(self.intro)
        self.intro.hide()
        self.intro.setFixedSize(20,20)

        intr = self.intro.sizePolicy()
        intr.setRetainSizeWhenHidden(True)
        self.intro.setSizePolicy(intr)

        self.tips = QLabel()
        self.layout.addWidget(self.tips)
        self.tips.hide()
        self.tips.setFixedSize(20,20)

        tip = self.tips.sizePolicy()
        tip.setRetainSizeWhenHidden(True)
        self.tips.setSizePolicy(tip)

        self.langing()
        self.lighting(events.settings["theme"])
        self.btn.toggled.connect(self.btnEvent)
        self.btn.setIcon(QIcon(self.btnpix[0]))

    def btnEvent(self,booll):
        self.push.emit(booll)
        self.btn.setIcon(QIcon(self.btnpix[1 if booll else 0]))

    # ── 设置项接口（options/base.py）：开关的值就是勾没勾 ──
    def value(self):
        return bool(self.btn.isChecked())

    def set_value(self, value):
        checked = bool(value)
        if self.btn.isChecked() != checked:
            # 静音改：外部灌值不该再发一次 push（否则回写绕成环）
            self.btn.blockSignals(True)
            self.btn.setChecked(checked)
            self.btn.blockSignals(False)
            self.btn.setIcon(QIcon(self.btnpix[1 if checked else 0]))
        return checked

    def setToolBar(self,wid,shown=None,text=None):
        if wid == "intro":
            if shown is not None:
                self.introable = shown
                self.intro.setVisible(shown)
            if text is not None: self.intro_ = text
        if wid == "tips":
            if shown is not None:
                self.tipsable = shown
                self.tips.setVisible(shown)
            if text is not None: self.tips_ = text
            self.lighting(events.settings["theme"])
            self.langing()

    def langing(self):
        self.text.setText(events.lang.get(self.text_))
        self.intro.setToolTip(events.lang.get(self.intro_))
        self.tips.setToolTip(events.lang.get(self.tips_))

    def lighting(self,light):
        self.btnpix =[change_color(getPath(ACT_ON),theme_icon(light, strong=True)).pixmap(QSize(35,35)),change_color(getPath(ACT_OFF),theme_icon(light, strong=True)).pixmap(QSize(35,35))]
        if self.introable:
            self.intro.setPixmap(change_color(getPath(ACT_INTRO),theme_icon(light, strong=True)).pixmap(QSize(20,20)))
        if self.tipsable:
            self.tips.setPixmap(change_color(getPath(ACT_TIPS),theme_icon(light, strong=True)).pixmap(QSize(20,20)))


class Slider(SettingItem, QWidget):
    push = Signal(int)
    def __init__(self, parent=None, text=None):
        super().__init__()
        self.parent = parent
        self.text_ = text
        self.intro_ = ""
        self.tips_ = ""
        self.val = lambda i: str(i)
        self.introable = False
        self.tipsable = False
        self.init_wid()
        events.theme.changed.connect(self.lighting)
        events.lang.changed.connect(self.langing)

    def init_wid(self):
        class Slid(QSlider):
            def _get_handle_rect(self):
                opt = QStyleOptionSlider()
                self.initStyleOption(opt)
                return self.style().subControlRect(
                    QStyle.CC_Slider, opt, QStyle.SC_SliderHandle, self
                )

            def _pos_to_value(self, pos):
                handle_rect = self._get_handle_rect()

                if self.orientation() == Qt.Horizontal:
                    span = self.width() - handle_rect.width()
                    if span <= 0: return self.minimum()
                    pos_in_span = pos.x() - handle_rect.width() / 2.0
                    pos_in_span = max(0.0, min(span, pos_in_span))
                    ratio = pos_in_span / span
                else:
                    span = self.height() - handle_rect.height()
                    if span <= 0: return self.minimum()
                    pos_in_span = (self.height() - pos.y()) - handle_rect.height() / 2.0
                    pos_in_span = max(0.0, min(span, pos_in_span))
                    ratio = pos_in_span / span
                return self.minimum() + round(ratio * (self.maximum() - self.minimum()))

            def mousePressEvent(self, event):
                if event.button() == Qt.LeftButton:
                    self.setValue(self._pos_to_value(event.pos()))
                    self.sliderPressed.emit()
                    self.sliderMoved.emit(self.value())
                    event.accept()
                else: super().mousePressEvent(event)

            def mouseMoveEvent(self, event):
                if event.buttons() & Qt.LeftButton:
                    self.setValue(self._pos_to_value(event.pos()))
                    self.sliderMoved.emit(self.value())
                    event.accept()
                    return
                super().mouseMoveEvent(event)

        self.setFixedHeight(40)
        self.layout = QHBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(5)
        self.scroll = Slid(Qt.Horizontal)
        self.scroll.setProperty("wid","slider")
        self.scroll.setFixedHeight(30)
        self.layout.addWidget(self.scroll)
        self.scroll.valueChanged.connect(self.pushEvent)

        self.intro = QLabel()
        self.layout.addWidget(self.intro)
        self.intro.hide()
        self.intro.setFixedSize(20,20)

        intr = self.intro.sizePolicy()
        intr.setRetainSizeWhenHidden(True)
        self.intro.setSizePolicy(intr)

        self.tips = QLabel()
        self.layout.addWidget(self.tips)
        self.tips.hide()
        self.tips.setFixedSize(20,20)

        tip = self.tips.sizePolicy()
        tip.setRetainSizeWhenHidden(True)
        self.tips.setSizePolicy(tip)

        self.lay2 = QHBoxLayout(self.scroll)
        self.lay2.setContentsMargins(5, 0, 5, 0)
        self.lay2.setSpacing(0)
        self.lay2.setAlignment(Qt.AlignVCenter)

        self.text = QLabel()
        self.text.setProperty("wid","text")
        self.text.setStyleSheet("font-size: 17px;")
        self.text.setAlignment(Qt.AlignVCenter)
        self.text.setFixedHeight(30)
        self.lay2.addWidget(self.text)
        self.text.setAttribute(Qt.WA_TranslucentBackground)

        self.lay2.addStretch(1)

        self.lbl_value = QLabel()
        self.lbl_value.setProperty("wid","text")
        self.lbl_value.setStyleSheet("font-size: 17px;")
        self.lbl_value.setAlignment(Qt.AlignVCenter)
        self.lbl_value.setFixedHeight(30)
        self.lay2.addWidget(self.lbl_value)
        self.lbl_value.setAttribute(Qt.WA_TranslucentBackground)

        self.langing()

    def lighting(self,light):
        if self.introable:
            self.intro.setPixmap(change_color(getPath(ACT_INTRO),theme_icon(light, strong=True)).pixmap(QSize(20,20)))
        if self.tipsable:
            self.tips.setPixmap(change_color(getPath(ACT_TIPS),theme_icon(light, strong=True)).pixmap(QSize(20,20)))

    def langing(self):
        self.text.setText(events.lang.get(self.text_))
        self.intro.setToolTip(events.lang.get(self.intro_))
        self.tips.setToolTip(events.lang.get(self.tips_))
        self.lbl_value.setText(self.val(self.scroll.value()))

    def pushEvent(self, i):
        self.push.emit(i)
        self.lbl_value.setText(self.val(i))

    # ── 设置项接口（options/base.py）：滑块的值是整数 ──
    def value(self):
        return int(self.scroll.value())

    def set_value(self, value):
        try:
            number = int(value)
        except (TypeError, ValueError):
            number = self.scroll.minimum()
        number = max(self.scroll.minimum(), min(self.scroll.maximum(), number))
        if self.scroll.value() != number:
            self.scroll.blockSignals(True)
            self.scroll.setValue(number)
            self.scroll.blockSignals(False)
        self.lbl_value.setText(self.val(number))
        return number

    def setToolBar(self,wid,shown=None,text=None):
        if wid == "intro":
            if shown is not None:
                self.introable = shown
                self.intro.setVisible(shown)
            if text is not None: self.intro_ = text
        if wid == "tips":
            if shown is not None:
                self.tipsable = shown
                self.tips.setVisible(shown)
            if text is not None: self.tips_ = text
            self.lighting(events.settings["theme"])
            self.langing()


class DropBtnCombo(QComboBox):
    """只在点击下拉箭头时弹出下拉框"""
    def mousePressEvent(self, event):
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        drop_rect = self.style().subControlRect(
            QStyle.CC_ComboBox, opt, QStyle.SC_ComboBoxArrow, self
        )
        if drop_rect.contains(event.pos()):
            self.showPopup()
        else:
            super().mousePressEvent(event)


class Combo(SettingItem, QWidget):
    push = Signal(str)

    class _QComboBox(QComboBox):
        popupAboutToShow = Signal()

        def __init__(self, parent=None):
            super().__init__(parent)
            self._arrow = QColor(200, 200, 200)
            self._open = False

        def set_arrow_color(self, color):
            self._arrow = QColor(color)
            self.update()

        def showPopup(self):
            self.popupAboutToShow.emit()
            # 条目比控件宽时别把文字截掉：弹出层至少容得下最长的一条
            try:
                width = self.view().sizeHintForColumn(0) + 20
                self.view().setMinimumWidth(max(self.width(), width))
            except Exception:
                pass
            self._open = True
            self.update()
            super().showPopup()

        def hidePopup(self):
            self._open = False
            self.update()
            super().hidePopup()

        def paintEvent(self, event):
            super().paintEvent(event)
            # 原生箭头在深色下几乎看不见，用主题灰自己画一个 V
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setPen(QPen(self._arrow, 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            cx = self.width() - 9
            cy = self.height() / 2.0
            if self._open:
                p.drawLine(cx - 4, int(cy + 2), cx, int(cy - 2))
                p.drawLine(cx, int(cy - 2), cx + 4, int(cy + 2))
            else:
                p.drawLine(cx - 4, int(cy - 2), cx, int(cy + 2))
                p.drawLine(cx, int(cy + 2), cx + 4, int(cy - 2))

        def wheelEvent(self, event):
            event.ignore()
            if self.parent():
                self.parent().wheelEvent(event)

    def __init__(self, parent=None, text=None):
        super().__init__()
        self.parent = parent
        self.text_ = text
        self.intro_ = ""
        self.tips_ = ""
        self.introable = False
        self.tipsable = False
        self.init_wid()
        events.theme.changed.connect(self.lighting)
        events.lang.changed.connect(self.langing)

    def init_wid(self):
        self.setFixedHeight(40)
        self.layout = QHBoxLayout(self)
        self.layout.setAlignment(Qt.AlignVCenter)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(5)

        self.layout.addSpacing(28)

        self.text = QLabel()
        self.text.setProperty("wid","text")
        self.text.setStyleSheet("font-size: 17px;")
        self.text.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        self.layout.addWidget(self.text,0)
        self.text.setFixedHeight(30)

        self.layout.addStretch(1)

        self.combo = self._QComboBox()
        self.combo.setObjectName("combo")
        self.combo.setFixedHeight(25)
        self.combo.setFixedWidth(150)
        self.layout.addWidget(self.combo,0)
        self.combo.set_arrow_color(theme_icon(bool(events.settings.get("theme"))))

        self.intro = QLabel()
        self.layout.addWidget(self.intro)
        self.intro.hide()
        self.intro.setFixedSize(20,20)

        intr = self.intro.sizePolicy()
        intr.setRetainSizeWhenHidden(True)
        self.intro.setSizePolicy(intr)

        self.tips = QLabel()
        self.layout.addWidget(self.tips)
        self.tips.hide()
        self.tips.setFixedSize(20,20)

        tip = self.tips.sizePolicy()
        tip.setRetainSizeWhenHidden(True)
        self.tips.setSizePolicy(tip)

        self.langing()

    def setToolBar(self,wid,shown=None,text=None):
        if wid == "intro":
            if shown is not None:
                self.introable = shown
                self.intro.setVisible(shown)
            if text is not None: self.intro_ = text
        if wid == "tips":
            if shown is not None:
                self.tipsable = shown
                self.tips.setVisible(shown)
            if text is not None: self.tips_ = text
            self.lighting(events.settings["theme"])
            self.langing()

    def langing(self):
        self.text.setText(events.lang.get(self.text_))
        self.intro.setToolTip(events.lang.get(self.intro_))
        self.tips.setToolTip(events.lang.get(self.tips_))

    def lighting(self,light):
        self.combo.set_arrow_color(theme_icon(light))
        if self.introable:
            self.intro.setPixmap(change_color(getPath(ACT_INTRO),theme_icon(light, strong=True)).pixmap(QSize(20,20)))
        if self.tipsable:
            self.tips.setPixmap(change_color(getPath(ACT_TIPS),theme_icon(light, strong=True)).pixmap(QSize(20,20)))

    # ── 设置项接口（options/base.py）：值取 itemData，认不出再按文字找 ──
    def value(self):
        data = self.combo.currentData()
        return self.combo.currentText() if data is None else data

    def set_value(self, value):
        index = self.combo.findData(value)
        if index < 0:
            index = self.combo.findText(str(value))
        if index >= 0 and index != self.combo.currentIndex():
            self.combo.blockSignals(True)
            self.combo.setCurrentIndex(index)
            self.combo.blockSignals(False)
        return self.value()

