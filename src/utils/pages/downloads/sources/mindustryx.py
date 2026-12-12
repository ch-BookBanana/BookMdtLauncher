# -*- coding: utf-8 -*-
"""MindustryX 下载源（登记在 core/download.sources）。"""

from src.BMLCore import registrar
from src.utils.pages.downloads.sources._init import *   # noqa: F401,F403
from src.utils.pages.downloads.sources._init import Template


@registrar("core/download.sources").add("mindustryx")
class MindustryX(Template):
    # ── 下载源元信息（详见 Origin 的说明）──
    title_key   = "MdtX"
    introUrl    = "https://raw.githubusercontent.com/TinyLake/MindustryX/refs/heads/main/README.md"
    releaseRepo = "TinyLake/MindustryX"
    iconPath    = ICON_MDTX
    cache_name  = "mindustryx.json"
    library_name = "mindustryx.json"

    def __init__(self, parent=None, text=None, icon=None):
        self.tmpPath = getPath(f"BML/cache/BMLLib/mdtCore/{self.cache_name}")
        self.classs = {}
        super().__init__(parent, text, icon)
        self.setClasss()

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
        assets_raw = back.get("assets", [])
        game_link = next(
            (a.get("browser_download_url")
                for a in assets_raw
                if "Desktop" in a.get("name", "")),
            None
        )
        assets = {
            a["name"]: {"name": a["name"], "linear": a.get("browser_download_url")}
            for a in assets_raw
            if a.get("name") and a.get("browser_download_url")
        }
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
