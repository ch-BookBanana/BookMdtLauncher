# -*- coding: utf-8 -*-
"""MindustryX 下载源（登记在 core/download.sources）。"""

import os

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QWidget

from src.utils.events import events
from src.utils.resources import ACT_TIPS, ICON_MDTX
from src.utils.utils import change_color
from src.BMLCore import registrar
from src.utils.path_utils import getPath
from ._init import Template


@registrar("core/download.sources").add("mindustryx")
class MindustryX(Template):
    # ── 下载源元信息（详见 Origin 的说明）──
    title_key   = "MdtX"
    introUrl    = "https://raw.githubusercontent.com/TinyLake/MindustryX/refs/heads/main/README.md"
    releaseRepo = "TinyLake/MindustryX"
    iconPath    = ICON_MDTX
    cache_name  = "mindustryx.json"
    page_size = 100
    cache_categories = {"alpha"}
    fetch_intro = False

    def __init__(self, parent=None, text=None, icon=None):
        self.classs = {}
        super().__init__(parent, text, icon)
        self.init_wid()
        self.setClasss()

    def init_wid(self):
        # beta 提示：mindustryX 的 beta 为时效性版本，不写入缓存
        self.betaTips = QWidget()
        self.betaTips.setStyleSheet(
            "QWidget#betaTips{"
            "background-color: rgba(255, 255, 0, 50);"
            "border: 1px solid orange;"
            "border-radius: 4px;"
            "}"
        )
        self.betaTips.setObjectName("betaTips")
        bt_l = QHBoxLayout(self.betaTips)
        bt_l.setContentsMargins(8, 6, 8, 6)
        bt_l.setSpacing(8)

        self.betaTipsIcon = QLabel()
        self.betaTipsIcon.setFixedSize(20, 20)
        self.betaTipsIcon.setScaledContents(True)
        bt_l.addWidget(self.betaTipsIcon, 0, Qt.AlignTop)

        self.betaTipsText = QLabel()
        self.betaTipsText.setProperty("wid", "text")
        self.betaTipsText.setStyleSheet("font-size: 12px;")
        self.betaTipsText.setWordWrap(True)
        bt_l.addWidget(self.betaTipsText, 1)

        self.betaTips.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        self.betaTips.setMaximumWidth(600)
        try:
            self.betaTipsIcon.setPixmap(change_color(getPath(ACT_TIPS), QColor(255,165,0)).pixmap(QSize(18,18)))
        except Exception:
            pass
        self.betaTipsText.setText(events.lang.get("core.wid.pages.download.mindustryx.betaTips"))

    def langing(self):
        super().langing()
        self.betaTipsText.setText(events.lang.get("core.wid.pages.download.mindustryx.betaTips"))

    def _before_search(self):
        for w in self.classs.values():
            w.deleteLater()
        self.classs.clear()

    def _on_data_changed(self):
        self.setClasss()

    @classmethod
    def _sort_versions(cls, versions):
        order = {"alpha": 0, "beta": 1}
        out = {}
        for cls_key in sorted(versions.keys(), key=lambda k: order.get(k, 99)):
            bucket = versions[cls_key]
            out[cls_key] = {
                n: bucket[n]
                for n in sorted(bucket.keys(), key=lambda n: cls._time_of(bucket[n]), reverse=True)
            }
        return out

    def setClasss(self):
        for w in self.classs.values():
            w.deleteLater()
        self.classs.clear()
        # 清理上次添加的 stretch（遍历移除全部 spacer，防止残留累积）
        self._clear_scroll_stretch()
        icon_pixmap = QPixmap()
        icon_full = getPath(self.iconPath)
        if os.path.exists(icon_full):
            icon_pixmap.load(icon_full)
        # insert beta tip above the first class panel
        try:
            # remove existing if present
            if getattr(self, 'betaTips', None) and self.betaTips.parent() is not None:
                try:
                    self.scroll_layout.removeWidget(self.betaTips)
                except Exception:
                    pass
            if getattr(self, 'betaTips', None):
                self.scroll_layout.insertWidget(0, self.betaTips, 0)
        except Exception:
            pass

        for i, j in self.data["versions"].items():
            clss = self.Classs(self)
            display_name = events.lang.get(f"core.wid.pages.download.{i}")
            clss.setData(display_name, j, icon_pixmap)
            self.classs[i] = clss
            self.scroll_layout.addWidget(clss,0)
        # 尾部 stretch 吸收剩余空间，防止面板被垂直拉伸（挤压在顶部）
        self.scroll_layout.addStretch(1)

    def classify(self, back):
        name_raw = back.get("name") or ""
        time_raw = back.get("published_at")
        assets = self.release_assets(back)
        game_link = self.client_url(assets)
        if "X" in name_raw:
            clss = "alpha"
        elif "B" in name_raw:
            clss = "beta"
        else:
            clss = None
        return {
            "class": clss,
            "name": name_raw,
            "title": name_raw or None,
            "intro": back.get("body"),
            "time": time_raw.replace("T", " ").replace("Z", "") if time_raw else None,
            "releaseUrl": back.get("html_url"),
            "gameLinear": game_link,
            "assets": assets,
        }

