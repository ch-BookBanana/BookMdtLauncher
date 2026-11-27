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

游戏管理浮层：容器 GameManager + 它的功能页（当前只有「设置」这一页）。

GameManager 是纯容器：左栏功能菜单从 core.gameManager.pages 读，右栏装页面，
它不认识任何一个具体页。形态和设置页一样（左栏选、右栏看），区别只在于
它活在浮层里、对象是某一个游戏实例。

    左栏（core.gameManager.pages）        右栏
    ├── 设置  → GameSettings（文件夹 / Java / 改名 / 删除…）
    └── …     将来加 Mods、存档之类

加一页 = 写一个模块 + 在模块级用 @registrar("core/gameManager.pages").add(...)
声明，本文件一行都不用动。容器入口也用装饰器交给 core.stacks。
"""

import os

from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetrics, QIcon, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QSizePolicy, QStackedWidget,
                               QVBoxLayout, QWidget)

from src.utils.events import events
from src.utils.flowLayout import FlowLayout
from src.utils.jarImport import upstream_version, version_text
from src.utils.javaManager import javaManager
from src.utils.mdtManager import mdtManager
from src.utils.options.items import Bool, Combo
from src.utils.options.navBtn import NavBtn
from src.utils.options.scrolls import Scroll
from src.utils.options.tabBar import TabBar
from src.utils.path_utils import getPath
from src.utils.registry import Box, registry
from src.BMLCore import registrar
from src.utils.resources import FILE_FOLDER, TBT_CLOSE, BTN_SETTING
from src.utils.utils import change_color, openFolder, primary_btn_style, t, theme_icon
from ..Modal.exportInstance import ExportInstance

# 条目 key → 那一项的界面参数（原先写在登记里，现在归本文件自己拿）
_FIELDS = {
    "core.gameSettings.folders": {'attr': 'folders', 'spacing': 10},
    "core.gameSettings.java": {'attr': 'java', 'spacing': 20},
}





@registrar("core/stacks").add(
    "gameManager", title="core.wid.pages.gameManager")
class GameManager(QWidget):
    """**指定实例**的游戏管理浮层。

    管哪个实例由打开的人给（见 register 里的 b.game），这里不摸全局默认值：
    摸全局的话这个浮层就只能管默认那一个，想给别的实例开管理没处表达，
    而且「为什么管的是它」会藏进构造函数里 —— 出事时只看得到一个 None。
    """

    def __init__(self, box):
        super().__init__()
        self.parent = box.parent
        self.game = box.game
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.init_wid()

    def init_wid(self):
        self.layout = QHBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(0)

        self.left = QWidget()
        self.left.setFixedWidth(NavBtn.WIDTH)
        self.left.setAttribute(Qt.WA_StyledBackground, True)
        self.left_layout = QVBoxLayout(self.left)
        self.left_layout.setContentsMargins(0, 0, 0, 0)
        self.left_layout.setSpacing(0)

        self.scroll = Scroll(self.left)
        self.left_layout.addWidget(self.scroll)
        self.group = QButtonGroup(self)

        self.line = QWidget()
        self.line.setProperty("wid", "line")
        self.line.setFixedWidth(1)
        self.line.setAttribute(Qt.WA_StyledBackground, True)

        # 右栏：各功能页
        self.pages = QStackedWidget()

        self.layout.addWidget(self.left, 0)
        self.layout.addWidget(self.line, 0)
        self.layout.addWidget(self.pages, 1)

        self._build_pages()

    def _build_pages(self):
        """按 core.gameManager.pages 构建左栏与右栏。

        子页的 init 由各自提供（注册方知道怎么造），这里只备一个 parent
        （就是本浮层，子页要用 self.game 时从 b.parent.game 现取）。
        """
        self.btns = []
        for e in registry.entries("core.gameManager.pages"):
            wid = e.init(Box(parent=self, entry=e))
            self.pages.addWidget(wid)

            # text 传语言键：NavBtn 的 langing 在语言切换时自己重取
            btn = NavBtn(e.title, e.get("icon"), self.left)
            self.scroll.add(btn)
            self.group.addButton(btn)
            btn.clicked.connect(lambda _checked=False, w=wid: self.pages.setCurrentWidget(w))
            self.btns.append(btn)

        if self.btns:
            self.btns[0].click()


def group_of(settings, game):
    """game 登记在 settings["gameList"] 的哪个分组下；没登记（含 game 为空）返回 ""。

    分组只在 settings 里记着（键 = 分组名，值 = 该组的实例名），实例自己的
    BML.json 与 mdt.jar 里都没有归属信息，所以要显示归属只能反查这张表。
    """
    if not game:
        return ""
    for name, games in settings["gameList"].items():
        if game in games:
            return name
    return ""


class _ElideLabel(QLabel):
    """定宽省略标签：正文按控件当前宽度右侧省略，宽度/字体变化时重算。

    QLabel 自己不会省略——要么把字硬切掉半截，要么反过来把整行布局撑宽。
    实例名上限 32 字，22px 字号下足够顶穿顶部这一行，所以在这里收口。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text = ""
        # 水平方向忽略自身 sizeHint：否则长文本会先把布局撑出去，省略就无从谈起
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def setText(self, text):
        self._text = str(text)
        self._apply()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply()

    def changeEvent(self, event):
        # 字体变化（宽高比/字体由 qss 定，样式生效晚于首次 setText）后要重算一次
        super().changeEvent(event)
        if event.type() == QEvent.FontChange:
            self._apply()

    def _apply(self):
        metrics = QFontMetrics(self.font())
        super().setText(metrics.elidedText(self._text, Qt.ElideRight, self.width()))


@registrar("core/gameManager.pages").add(
    "gameManager.settings", title="core.wid.pages.gameManager.settings",icon=BTN_SETTING)
class GameSettings(Scroll):
    """游戏管理页：整页就是那层滚动区（顶部信息在内），管理项直接挂在 self.scroll_layout 上。

    页面本身铺满，内容列收在 MAX_WIDTH 里居中，跟设置页那条 600px 的正文列对齐。
    """

    MAX_WIDTH = 600     # 内容列最大宽度，与设置页 Page 的 max-width 一致

    def __init__(self, box):
        super().__init__(box.parent, margins=(30, 10, 30, 10), spacing=0,
                         content_align=Qt.AlignHCenter)
        self.main.setMaximumWidth(self.MAX_WIDTH)
        self.parent = box.parent
        self.game = box.parent.game
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.init_wid()

    def init_wid(self):
        self.top = self.Top(self)
        self.scroll_layout.addWidget(self.top, 0)

        self.line = QWidget()
        self.line.setFixedHeight(1)
        self.line.setProperty("wid", "line")
        self.scroll_layout.addWidget(self.line, 0)

        for e in registry.entries("core.gameSettings.sections"):
            wid = e.init(Box(parent=self, entry=e))
            f = _FIELDS.get(e.key.replace("/", "."), {})
            setattr(self, f.get("attr", ""), self.add(wid, f.get("spacing", 0)))

        self.refresh()
        events.mdtManager.on_game_changed.connect(self._on_game_changed)
        events.launcher.game_started.connect(self._sync_running)
        events.launcher.lifecycle_finished.connect(self._sync_running)
        javaManager.watch()
        javaManager.changed.connect(self._on_java_changed)

    def _on_java_changed(self, javas):
        """全局 Java 候选表变了（含首次扫完）：重填本页那行选择。"""
        self.java.fill(javas)

    def refresh(self):
        """按当前实例刷新顶部；没指定实例或实例已失效（msg 为 None）时顶部留空。"""
        msg = events.mdtManager.getMdtMsg(self.game) if self.game else None
        self.top.sets(self.game, msg)
        self.folders.set_enabled(bool(msg))     # 实例都没了，也就没目录可开
        self._sync_running()

    def _sync_running(self, *_):
        """实例运行状态同步到按钮：跑的正是本页这个实例才禁用。"""
        self.top.set_running(self.running())

    def running(self):
        """本页实例是否在跑。启动准备（going=1）也算：那时实例锁已经落下。"""
        launcher = events.launcher
        return bool(launcher.going) and launcher.data.get("mdtName") == self.game

    def _on_game_changed(self, data):
        """实例事件：改名时把 self.game 一起换掉（否则后续操作会拿着旧目录名报 notFound）。

        改名归 nameChanged（比对 old_name）、图标/版本归 iconChanged（比对 game）、
        归属归 groupChanged（比对 game），其余事件（新增、删除）与本页无关。
        """
        etype = data["type"]
        if etype == "nameChanged":
            if data["old_name"] != self.game:
                return
            self.game = data["game"]
        elif etype in ("iconChanged", "groupChanged"):
            if data["game"] != self.game:
                return
        elif etype == "deleteGame":
            if data["game"] == self.game:
                events.emit("stackClosed", self, True)
            return
        else:
            return
        self.refresh()

    def on_close(self):
        """出栈（或被清空）时断开订阅：页面随即被销毁，事件不能再打回来。"""
        mdt_signal = events.mdtManager.on_game_changed
        launcher = events.launcher
        for signal, slot in ((mdt_signal, self._on_game_changed),
                             (javaManager.changed, self._on_java_changed),
                             (launcher.game_started, self._sync_running),
                             (launcher.lifecycle_finished, self._sync_running)):
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        javaManager.unwatch()

    @registrar("core/gameSettings.sections").add(
        "gameSettings.folders")
    class Folders(QWidget):
        """数据 / 蓝图 / 模组三个文件夹入口：点一下就在文件管理器里打开对应目录。

        路径一律找 mdtManager 要（<实例目录>/data/Mindustry 及其 schematics、mods），
        页面只管显示与转发；实例名在点击时才向页面现取，所以改名后照样指向新目录。
        实例运行期间不禁用：进程只用不锁这几个目录，开着看数据是正常操作。
        """

        # 按钮：i18n 词条 + mdtManager.DATA_FOLDERS 里的类别名
        KINDS = (("core.wid.pages.gameManage.folder.data", "data"),
                 ("core.wid.pages.gameManage.folder.blueprint", "blueprint"),
                 ("core.wid.pages.gameManage.folder.mod", "mod"))

        def __init__(self, box):
            super().__init__(box.parent)
            self.parent = box.parent    # 所属页面：实例名从 parent.game 现取
            self.light = None
            self.icon = QIcon()
            self.buttons = []
            self.init_wid()
            self.langing()      # 总线只在切换时广播，首次文案得自己填
            self.lighting(bool(events.settings["theme"]))
            events.theme.changed.connect(self.lighting)
            events.lang.changed.connect(self.langing)

        def init_wid(self):
            self.row = QHBoxLayout(self)
            self.row.setContentsMargins(0, 0, 0, 0)
            self.row.setSpacing(8)
            self.row.setAlignment(Qt.AlignLeft)
            self.row.addSpacing(10)
            for key, kind in self.KINDS:
                button = QPushButton()
                button.setProperty("wid", "btn")
                button.setProperty("lang", key)
                button.setFixedSize(122, 40)
                button.setIconSize(QSize(16, 16))
                button.clicked.connect(lambda _=False, kind=kind: self.open(kind))
                self.row.addWidget(button, 0)
                self.buttons.append(button)

        def open(self, kind):
            """打开本实例的某个数据文件夹；目录不在就建好再打开。"""
            openFolder(mdtManager.getDataFolder(self.parent.game, kind))

        def set_enabled(self, enabled):
            for button in self.buttons:
                button.setEnabled(enabled)

        def langing(self):
            for button in self.buttons:
                button.setText(events.lang.get(button.property("lang")))

        def lighting(self, light):
            """folder.png 是白图，得按主题改色，取色跟着按钮文字走。"""
            if self.light == light:
                return
            self.light = light
            self.icon = change_color(getPath(FILE_FOLDER),
                                     theme_icon(light, strong=True))
            for button in self.buttons:
                button.setIcon(self.icon)

    class Top(QWidget):
        """顶部信息区：l1 是图标与实例信息，l2 是操作按钮行。

        按钮只负责摆位置与显示文案，点击行为待定；实例运行期间整行禁用。
        """

        def __init__(self, parent=None):
            super().__init__(parent)
            self.parent = parent
            self._name = ""     # 当前实例名，语言切换时靠它重查分组
            self.buttons = []
            self.init_ui()
            self.init_wid()
            self.langing()      # 初次文案：总线只在切语言时回调，不会补这一次
            events.lang.changed.connect(self.langing)

        @property
        def game(self):
            """本页管理的实例名（从 GameSettings 现取，改名后自动跟着换）。"""
            return self.parent.game

        def init_ui(self):
            self.setAttribute(Qt.WA_StyledBackground, True)

        def init_wid(self):
            self.layout = QVBoxLayout(self)
            self.layout.setContentsMargins(10, 0, 10, 10)
            self.layout.setSpacing(0)
            # 这里**不能**给布局设对齐（原先写过 AlignLeft|AlignTop）：
            #   - AlignLeft：l2 只拿得到「四颗按钮的宽度」，窗口一窄就被右边缘
            #     切掉，连折行的机会都没有；
            #   - AlignTop：给顶层布局设对齐后，Qt 按**最小尺寸**（148）而不是
            #     实际高度给子项分空间 —— 图标行被压到 64、按钮行也只拿到 64，
            #     第二排按钮溢出布局矩形，末尾多出的 48px 全落在分割线上方，
            #     看起来就是「按钮离分割线老远」（而按钮本身早画到矩形外了）。
            # 不给对齐时，父级已经用 sizeHint 把 Top 定高，布局内部会按实际
            # 高度分：80 / 10 / 96，按钮底边到分割线正好是 10 的边距。

            # l1：图标 + 实例信息（名称 / 分组 ･ 版本）
            self.l1 = QHBoxLayout()
            self.l1.setContentsMargins(0, 0, 0, 0)
            self.l1.setSpacing(0)
            self.l1.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            self.layout.addLayout(self.l1)

            self.icon = QLabel()
            self.icon.setProperty("wid", "image")
            self.icon.setFixedSize(80, 80)
            self.icon.setScaledContents(True)
            self.l1.addWidget(self.icon, 0)

            self.l1.addSpacing(10)

            self.infow = QWidget()
            self.info = QVBoxLayout(self.infow)
            self.info.setContentsMargins(0, 0, 0, 0)
            self.info.setSpacing(0)
            self.l1.addWidget(self.infow, 1)

            self.name = _ElideLabel()
            self.name.setProperty("wid", "text")
            self.name.setFixedHeight(40)
            self.name.setStyleSheet("font-size: 22px;")
            self.info.addWidget(self.name, 0)

            self.versw = QWidget()
            self.versw.setFixedHeight(30)
            self.vers_l = QHBoxLayout(self.versw)
            self.vers_l.setContentsMargins(0, 0, 0, 0)
            self.vers_l.setSpacing(6)
            self.info.addWidget(self.versw, 0)

            self.group = QLabel()
            self.group.setProperty("wid", "text")
            self.group.setStyleSheet("font-size: 16px;")
            self.vers_l.addWidget(self.group, 0)

            self.dot = QLabel("･")
            self.dot.setProperty("wid", "text")
            self.dot.setStyleSheet("font-size: 16px; color: gray;")
            self.vers_l.addWidget(self.dot, 0)

            self.vers = QLabel()
            self.vers.setProperty("wid", "text")
            self.vers.setStyleSheet("font-size: 16px;")
            self.vers_l.addWidget(self.vers, 0)

            # 基座注脚：fork（MindustryX 等）自己的版本号才是「这一版」，但那
            # 一版是从哪个官方版本分出来的同样得看得见 —— 与安卓端同一套口径，
            # 主版本号占主位，基座用灰字缀在后面（「2026.10.X38（基于 160.5）」）。
            # 官方包没有这段，sets() 里按 upstream_version 的返回值显隐。
            self.base = QLabel()
            self.base.setProperty("wid", "text")
            self.base.setStyleSheet("font-size: 16px; color: gray;")
            self.vers_l.addWidget(self.base, 0)

            self.vers_l.addStretch(1)

            self.layout.addSpacing(10)

            # l2：操作按钮行（并排，放不下就折行）。样式沿用左侧栏那套 wid="btn"，
            # 只有删除是危险操作，单独压成红色。文案挂 property，切语言时统一刷。
            #
            # 用 FlowLayout 而不是 QHBoxLayout：四颗定宽 122 的按钮加起来 536，
            # 正文列最宽 600、窗口一窄就只剩 500 出头，横排布局不会折行，只会
            # 把最右边那颗顶出可视区（字还在、边框被切）。折行后最小宽度只剩
            # 一颗按钮，正文列跟着窗口一起缩，行高由布局按实际宽度算。
            self.l2 = FlowLayout(spacing=8, margins=(0, 8, 0, 0))
            self.layout.addLayout(self.l2)

            self.buttons = [
                self._button("core.wid.pages.gameManage.rename", self.Rename),
                self._button("core.wid.pages.gameManage.group", self.Group),
                # 导出插在删除之前：删除不可逆，用户手滑时中间多隔一个按钮
                self._button("core.wid.pages.gameManage.export", ExportInstance),
                self._button("core.wid.pages.gameManage.delete", self.Delete, danger=True)
            ]

        def _button(self, key, page, danger=False):
            """按钮行里的一颗按钮：点击弹出对应的叠加浮层；删除是危险操作，单独压红。

            内容区（表单、确认文字）待定，页面里暂时只有标题栏。
            """
            btn = QPushButton()
            btn.setProperty("wid", "btn")
            btn.setProperty("lang", key)
            btn.setFixedSize(122, 40)
            if danger:
                btn.setStyleSheet("color: rgb(214, 62, 62); border: 1px solid rgb(214, 62, 62);")
            btn.clicked.connect(lambda: self.open_page(page))
            self.l2.addWidget(btn)
            return btn

        def open_page(self, page):
            """把页面实例化后交给叠加浮层：遮罩、居中、叠层都由浮层统一管。"""
            events.emit("overlayRequested", page(self))

        def set_running(self, running):
            """实例运行期间三个按钮全禁：目录被锁，改名/删除必定失败。"""
            for btn in self.buttons:
                btn.setEnabled(not running)

        def sets(self, name, msg):
            """填入实例信息（mdtManager.getMdtMsg 的返回值）；msg 为 None 则全部留空。

            msg 里 icon 是图标文件路径，版本号统一由 jarImport.version_text 拼：
            有 mod.hjson 的改端（MindustryX）用自己的发布版本，其余（官方、CN-ARC
            这类直接改 build 的 fork）用 version.properties 的 build。基座注脚由
            upstream_version 取 build —— 与显示版本相同就返回空串，这里跟着藏掉。
            """
            pm = QPixmap(msg["icon"]) if msg else QPixmap()
            if not pm.isNull():
                pm = pm.scaled(self.icon.width(), self.icon.height(),
                               Qt.KeepAspectRatio, Qt.SmoothTransformation)
            vers = version_text(msg)
            self._base = upstream_version(msg)
            self.icon.setPixmap(pm)
            self.name.setText(name or "")
            self.vers.setText(vers)
            self._name = name or ""
            self._sync_group()
            self._sync_base()

        def _sync_base(self):
            """基座注脚：`（基于 160.5）`。语言切换要重拼，所以单独一个入口。

            只在 fork 声明了基座、且基座与显示的版本不同才有内容 —— 官方包
            两个字段同源同值，缀一句「基于 160.5」只是同义反复。图标悬浮提示
            也跟着这里刷，否则切语言后提示还是旧的说法。
            """
            base = getattr(self, "_base", "")
            text = t(events.lang.get("core.text.basedOn"), base) if base else ""
            self.base.setText(text)
            self.base.setVisible(bool(text))
            self.icon.setToolTip("\n".join(x for x in (self._name, self.vers.text() + text)
                                           if x))

        def _sync_group(self):
            """把分组名落到版本号前面；没有归属（实例无效/没登记）连分隔点一起藏掉。

            默认分组在表里是个符号键，显示前过一遍 i18n，所以语言切换也要重刷这里。
            """
            group = group_of(events.settings, self._name)
            if group == mdtManager.DEFAULT_GROUP:
                group = events.lang.get("core.text.default")
            self.group.setText(group)
            self.group.setVisible(bool(group))
            self.dot.setVisible(bool(group))

        def langing(self):
            self._sync_group()
            self._sync_base()
            for btn in self.buttons:
                btn.setText(events.lang.get(btn.property("lang")))

        class Page(QWidget):
            """按钮弹层的公共底板：标题栏（标题 + ×）+ 分割线 + 内容区。

            遮罩与居中由叠加浮层（FloatingOverlay）提供，这里只画面板。
            内容区交给 init_body()，子类现在只定自己的标题与尺寸。
            """

            WIDTH = 320
            HEIGHT = 190
            TITLE_KEY = ""

            def __init__(self, parent=None):
                super().__init__()
                self.parent = parent
                # 禁用灰按主题取，先落初值再交给 lighting 校准
                self._light = bool(events.settings.get("theme"))
                self.setAttribute(Qt.WA_StyledBackground, True)
                self.init_wid()
                self.langing()
                self.lighting(bool(events.settings.get("theme")))
                events.theme.changed.connect(self.lighting)
                events.lang.changed.connect(self.langing)

            def init_wid(self):
                self.setFixedSize(self.WIDTH, self.HEIGHT)
                self.layout = QVBoxLayout(self)
                self.layout.setSpacing(0)
                self.layout.setContentsMargins(0, 0, 0, 0)
                self.layout.setAlignment(Qt.AlignTop)

                self.top = QWidget()
                self.top.setFixedHeight(30)
                self.layout.addWidget(self.top, 0)
                self.top_l = QHBoxLayout(self.top)
                self.top_l.setContentsMargins(15, 0, 3, 0)
                self.top_l.setSpacing(0)

                self.title = QLabel()
                self.title.setProperty("wid", "title")
                self.title.setStyleSheet("font-size: 16px;")
                self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
                self.top_l.addWidget(self.title, 1)

                self.btn_close = QPushButton()
                self.btn_close.setFixedSize(24, 24)
                self.btn_close.setProperty("wid", "btn-tool")
                self.btn_close.clicked.connect(self._close)
                self.top_l.addWidget(self.btn_close, 0)

                self.line = QWidget()
                self.line.setFixedHeight(1)
                self.line.setProperty("wid", "line")
                self.layout.addWidget(self.line, 0)

                self.body = QWidget()
                self.layout.addWidget(self.body, 1)
                self.body_l = QVBoxLayout(self.body)
                self.body_l.setContentsMargins(15, 0, 15, 15)
                self.body_l.setSpacing(0)
                self.body_l.setAlignment(Qt.AlignTop)
                self.init_body(self.body_l)

            def init_body(self, layout):
                """内容区：子类往这个布局里塞控件（当前留空）。"""
                pass

            @property
            def game(self):
                """目标实例名：从 Top 现取，改名后自动跟着换，浮层不用自己同步。

                原先写的是 self.parent.parent.game —— 一次跨两层，靠「Top 的 parent
                恰好是 GameSettings」这条隐含前提撑着。现在每层只依赖自己的直接 parent。
                """
                return self.parent.game

            def _set_ok_enabled(self, enabled):
                """确定按钮的可用态与配色一起切（禁用时是中性灰，不是压暗的黄）。"""
                self.btn_ok.setEnabled(enabled)
                self.btn_ok.setStyleSheet(primary_btn_style(self._light, enabled))

            def langing(self):
                self.title.setText(events.lang.get(self.TITLE_KEY))
                self.btn_close.setToolTip(events.lang.get("core.wid.top.close"))

            def lighting(self, light):
                # 关闭按钮图标随主题取色（面板其余部分交给全局 qss）
                color = theme_icon(light)
                icon = change_color(TBT_CLOSE, color)
                self.btn_close.setIcon(QIcon(icon.pixmap(24, 24)))
                # 禁用灰是按主题取的；切主题时按钮已存在就按当前可用态重刷一遍
                self._light = bool(light)
                if hasattr(self, "btn_ok"):
                    self._set_ok_enabled(self.btn_ok.isEnabled())

            def _close(self):
                """出叠并销毁（on_close 由浮层在出叠时统一调）。"""
                events.emit("overlayClosed", self, True)

        class Rename(Page):
            """更改名称弹层：输入框 + 校验提示 + 确定。

            规则与下载页命名弹窗同一套：mdtManager.check_name 判字形、
            name_conflict 判占用、unique_name 自动加后缀，连提示词条都复用那几条。
            唯一的差别是重名判定要略过实例自身——改名成自己不算撞名。
            """

            TITLE_KEY = "core.wid.pages.gameManage.rename"

            def init_body(self, layout):
                self._final_name = None

                layout.addStretch(1)

                self.input = QLineEdit()
                self.input.setProperty("wid", "input")
                self.input.setFixedHeight(32)
                self.input.setClearButtonEnabled(True)
                # 名字即目录名，上限与 check_name 同源，超长直接打不进去
                self.input.setMaxLength(mdtManager.MAX_NAME_LEN)
                self.input.setText(self.game)
                self.input.selectAll()      # 打开就是要改名，直接覆盖原名
                layout.addWidget(self.input, 0)

                layout.addStretch(1)

                self.bottom = QWidget()
                self.bottom.setStyleSheet("background: transparent;")
                layout.addWidget(self.bottom, 0)
                self.bottom_l = QHBoxLayout(self.bottom)
                self.bottom_l.setContentsMargins(0, 0, 0, 0)
                self.bottom_l.setSpacing(8)
                self.bottom_l.setAlignment(Qt.AlignVCenter)

                self.tip = QLabel()
                self.tip.setProperty("wid", "text")
                self.tip.setStyleSheet("font-size: 13px;")
                self.tip.setWordWrap(True)
                self.bottom_l.addWidget(self.tip, 1)

                self.btn_ok = QPushButton()
                self.btn_ok.setProperty("wid", "btn")
                self.btn_ok.setFixedSize(80, 30)
                self.btn_ok.clicked.connect(self._on_ok)
                self.bottom_l.addWidget(self.btn_ok, 0)

                # setText 已在前面做过，这里再接变化信号，免得刚建好就白跑一轮
                self.input.textChanged.connect(self._validate)
                self._validate()

            def langing(self):
                super().langing()
                self.btn_ok.setText(events.lang.get("core.text.yes"))
                self._validate()    # 提示与「将改名为」都是译文，得按新语言重算

            def _validate(self, *_):
                """按当前输入重算状态：错误红框 / 重名黄框 + 提示 + 确定可用性。

                最终名落在 self._final_name，None 表示这次输入不可提交。
                重名不直接拒绝：自动加 (1)(2) 后缀后照样能提交，跟下载页一致。
                """
                text = self.input.text().strip()
                langer = events.lang
                final = None
                if not text:
                    state, msg = "empty", ""
                else:
                    error = mdtManager.check_name(text)
                    if error == "dot":
                        state, msg = "dot", langer.get("core.wid.pages.download.item.name.dot")
                    elif error:
                        state, msg = "illegal", langer.get("core.wid.pages.download.item.name.illegal")
                    elif events.mdtManager.name_conflict(text, except_name=self.game):
                        final = events.mdtManager.unique_name(text)
                        state = "dup"
                        msg = t(langer.get("core.wid.pages.download.item.name.willBe"), final)
                    else:
                        state, msg = "ok", ""
                        final = text
                self._final_name = final
                if state in ("illegal", "dot"):
                    self.input.setStyleSheet("border: 1px solid red;")
                    self.tip.setStyleSheet("font-size: 13px; color: red;")
                    self._set_ok_enabled(False)
                elif state == "dup":
                    self.input.setStyleSheet("border: 1px solid yellow;")
                    self.tip.setStyleSheet("font-size: 13px; color: yellow;")
                    self._set_ok_enabled(True)
                else:
                    self.input.setStyleSheet("")
                    self.tip.setStyleSheet("font-size: 13px;")
                    self._set_ok_enabled(state == "ok")
                self.tip.setText(msg)

            def _on_ok(self):
                """提交改名：字形/占用/锁全在 mdtManager.Editor.rename 里判。

                成功后本页出叠；GameSettings 收到 nameChanged 会把实例名连同顶部
                信息一起换掉，浮层这边无需再同步。
                """
                if not self._final_name:
                    return
                editor = events.mdtManager.edit(self.game)
                editor.rename(self._final_name)
                if not editor.ok:
                    self._final_name = None
                    self.input.setStyleSheet("border: 1px solid red;")
                    self.tip.setStyleSheet("font-size: 13px; color: red;")
                    self.tip.setText(events.lang.get("core.wid.pages.gameManage.failed"))
                    self._set_ok_enabled(False)
                    return
                self._close()

        class Group(Page):
            """更改分组弹层：分组列表（互斥单选）+ 确定。

            选项直接取 settings["gameList"] 的键——分组只活在那张表里，
            没有别的地方记着一共有哪些组。条目用设置页那套 Bool（勾选图标 +
            文本），塞进同一个 QButtonGroup 就成了互斥单选。
            比其它弹层高 60%（190 → 304），多出来的高度全给列表滚动用。
            """

            TITLE_KEY = "core.wid.pages.gameManage.group"
            TIP_KEY = "core.wid.pages.gameManage.group.tip"
            HEIGHT = 304            # 其余弹层是 190，这里是它的 1.6 倍

            def init_body(self, layout):
                self._choice = self._current_group()
                self._items = []

                layout.addSpacing(10)

                self.tip = QLabel()
                self.tip.setProperty("wid", "text")
                self.tip.setStyleSheet("font-size: 14px;")
                layout.addWidget(self.tip, 0)

                layout.addSpacing(10)

                self.box = QWidget()
                self.box.setProperty("wid", "panel-alt")
                self.box.setAttribute(Qt.WA_StyledBackground, True)
                self.scroll = Scroll(self, content=self.box,
                                     margins=(10, 5, 10, 5))
                layout.addWidget(self.scroll, 1)

                layout.addSpacing(10)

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
                self.btn_ok.clicked.connect(self._on_ok)
                self.bottom_l.addWidget(self.btn_ok, 0)

                # 互斥靠这一个组：条目只管往里加按钮，选中态由 Qt 自己管
                self.choices = QButtonGroup(self)
                self.choices.setExclusive(True)
                self._build()

            # ---------- 组装 ----------
            def _current_group(self):
                """当前分组；settings 里没登记（含 game 为空）按默认分组算。"""
                return group_of(events.settings, self.game) or mdtManager.DEFAULT_GROUP

            def _label(self, name):
                """条目要显示的文本：默认分组是个符号键，得翻成「默认」。

                别的分组名不是词条，langer.get() 查不到会原样返回，
                所以自定义组名照样显示自己，只有默认组那条会被翻译——
                顺带让它在切语言时自动跟着变。
                """
                if name == mdtManager.DEFAULT_GROUP:
                    return "core.text.default"
                return name

            def _build(self):
                """按 gameList 的键铺一组互斥项，勾上当前分组。"""
                for name in events.settings["gameList"]:
                    item = Bool(self.scroll, self._label(name))
                    item.setStyleSheet("background: transparent;")
                    self.choices.addButton(item.btn)
                    # 只认被勾上的那个；老项被组里自动取消时也会回调，忽略掉
                    item.btn.toggled.connect(
                        lambda checked, name=name: self._pick(name) if checked else None)
                    self.scroll.add(item)
                    self._items.append(item)
                    if name == self._choice:
                        item.btn.setChecked(True)

            def _pick(self, name):
                self._choice = name

            def langing(self):
                super().langing()
                self.tip.setText(events.lang.get(self.TIP_KEY))
                self.btn_ok.setText(events.lang.get("core.text.yes"))

            def _on_ok(self):
                """提交：分组只写在 settings 里，搬表的活交给 Editor.group。

                失败（实例没了 / 磁盘错）就不关窗，把失败摆在提示行上，
                免得用户以为换成功了、退出来发现还在原组。
                """
                editor = events.mdtManager.edit(self.game)
                editor.group(self._choice)
                if not editor.ok:
                    self.tip.setStyleSheet("font-size: 14px; color: red;")
                    self.tip.setText(events.lang.get("core.wid.pages.gameManage.failed"))
                    self._set_ok_enabled(False)
                    return
                self._close()

        class Delete(Page):
            """删除游戏弹层：警示文案 + 红底白字确认按钮。"""

            TITLE_KEY = "core.wid.pages.gameManage.delete"
            TIP_KEY = "core.wid.pages.gameManage.delete.tip"
            CONFIRM_KEY = "core.wid.pages.gameManage.delete.confirm"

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
                # 红底白字：危险操作不吃确定按钮那套黄
                self.btn_ok.setStyleSheet(
                    "background-color: rgb(214, 62, 62); color: white; border: none;")
                self.btn_ok.clicked.connect(self._on_ok)
                self.bottom_l.addWidget(self.btn_ok, 0)

            def langing(self):
                super().langing()
                self.warn.setText(events.lang.get(self.TIP_KEY))
                self.btn_ok.setText(events.lang.get(self.CONFIRM_KEY))

            def _on_ok(self):
                """确认删除：连目录一起删，登记与 defaultGame 由 mdtManager 收拾。

                成功后本页出叠；GameSettings 收到 deleteGame 会自己出栈——
                实例都没了，那一页已经没有可管理的对象。
                """
                editor = events.mdtManager.edit(self.game)
                editor.delete()
                if not editor.ok:
                    # notFound / locked / ioError：把警示换成失败，按钮随即禁掉
                    self.warn.setStyleSheet("font-size: 14px; color: red;")
                    self.warn.setText(events.lang.get("core.wid.pages.gameManage.failed"))
                    self.btn_ok.setEnabled(False)
                    return
                self._close()

    @registrar("core/gameSettings.sections").add(
        "gameSettings.java")
    class Java(Combo):
        """实例的 Java 选择行。

        词条复用设置页那套（wid.pages.setting.launcher.java.select*），只有「跟随全局」
        是本页独有的——设置页本身就是全局，没有这一项。
        对应 BML.json 里 javaPath 的三态（与 mdtManager.getMdtData 的解析一致）：
            mdtManager.FOLLOW - 跟随全局设置
            None              - 自动匹配（字段写 null，启动时挑 Java 17 或最高版本）
            具体路径          - 已选定的 Java
        头两项是固定项（文案随语言刷），其余按全局候选表显示版本号、路径挂 tooltip。
        校验与失败码全交给 mdtManager.edit()，这里只负责把当前值画出来。
        候选表交给 javaManager（有缓存，子线程扫）：changed 一到就重填，本页不自己扫盘。
        """

        AUTO = "auto"   # 「自动匹配」在 combo 里的占位值（写回 BML.json 时落成 null）

        def __init__(self, box):
            self.page = box.parent   # 所属的 GameSettings 页，实例名现取（改名后自动是新名）
            self._none = False       # 一个 Java 也没嗅到：第 0 项文案改挂「无可用 Java」
            super().__init__(box.parent, "core.wid.pages.setting.launcher.java.select")
            self.combo.popupAboutToShow.connect(self.fill)
            self.combo.activated.connect(self._apply)
            QTimer.singleShot(0, self.fill)

        @property
        def game(self):
            """实例名从页面现取：改名时页面自己换过了，这里不用跟着同步。"""
            return self.page.game

        def _current(self):
            """实例 BML.json 里记录的 javaPath 原值（FOLLOW / None / 具体路径）。

            读原值而不经 getMdtData：那里会把 FOLLOW 与 None 都解析成具体路径，
            界面就分不出用户当初选的是「跟随全局」还是「自动匹配」了。
            """
            if not self.game:
                return None
            return events.mdtManager.getMdtRaw(self.game).get("javaPath")

        def fill(self, javas=None):
            """按全局 Java 候选重填一遍，并把实例当前的选择对上去。

            javas 是 javaManager.changed 送来的候选表；不长传就用 settings 里那一份，
            自己削一遍失效项（展开下拉框时走这条）。
            """
            combo = self.combo
            combo.blockSignals(True)
            combo.clear()
            self._none = False
            if not self.game:
                # 实例无效（没指定或已失效）：顶部本来就是空的，这行也不该可点
                combo.setEnabled(False)
            else:
                if javas is None:
                    javas = events.settings["javaPaths"]
                    # 遍历副本：边遍历边 remove 会漏掉紧挨着的元素
                    javas = [java for java in list(javas) if javaManager.isJava(java[0])]
                else:
                    javas = list(javas)
                events.settings["javaPaths"] = javas
                current = self._current()
                self._none = not javas
                combo.setEnabled(True)
                # 头两项固定：跟随全局、自动匹配
                combo.addItem("", events.mdtManager.FOLLOW)
                combo.addItem("", self.AUTO)
                for java in javas:
                    combo.addItem("v%s" % java[1], java[0])
                    combo.setItemData(combo.count() - 1, java[0], Qt.ToolTipRole)
                if current is None:
                    index = combo.findData(self.AUTO)
                elif current == events.mdtManager.FOLLOW:
                    index = combo.findData(events.mdtManager.FOLLOW)
                else:
                    index = combo.findData(current)
                    if index < 0:
                        for i in range(combo.count()):
                            if javaManager.sameJava(combo.itemData(i), current):
                                index = i
                                break
                    if index < 0:
                        combo.addItem("v%s" % (javaManager.getJavaVersion(current) or "?"), current)
                        combo.setItemData(combo.count() - 1, current, Qt.ToolTipRole)
                        index = combo.count() - 1
                combo.setCurrentIndex(index)
            combo.blockSignals(False)
            self._texts()

        def _texts(self):
            """刷那两条固定项的文案：版本号与路径不用翻译，固定项得跟着语言走。"""
            combo = self.combo
            index = combo.findData(events.mdtManager.FOLLOW)
            if index >= 0:
                key = ("core.wid.pages.setting.launcher.java.select.none" if self._none
                       else "core.wid.pages.gameManage.java.follow")
                combo.setItemText(index, events.lang.get(key))
            index = combo.findData(self.AUTO)
            if index >= 0:
                combo.setItemText(index, events.lang.get("core.wid.pages.setting.launcher.java.select.auto"))

        def _apply(self, index):
            """把选中的 Java 写进实例：校验与失败码全在 mdtManager.edit() 里。"""
            data = self.combo.currentData()
            current = self._current()
            if data is None or data == (self.AUTO if current is None else current):
                return
            editor = events.mdtManager.edit(self.game)
            if data == self.AUTO:
                # 自动匹配：字段写 null，getMdtData 认这个值自行挑版本，不跟全局设置
                editor.set("javaPath", None)
            elif data == events.mdtManager.FOLLOW:
                editor.java(None)
            else:
                editor.java(data)
            if not editor.ok:
                self.fill()

        def langing(self):
            super().langing()   # 左侧标题
            self._texts()


@registrar("core/gameManager.pages").add(
    "gameManager.mods", title="Mods"
)
class Mods(QWidget):
    """Mod 管理页（先只有界面，逻辑后接）。"""

    TOP_HEIGHT = 84
    TAB_HEIGHT = 36
    BTN_W = 80
    ACTION_W = 110
    MAX_WIDTH = 600

    def __init__(self, box):
        super().__init__(box.parent)
        self.parent = box.parent
        self.game = box.parent.game
        self.init_wid()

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
        self.search = QLineEdit()
        self.search.setProperty("wid", "input")
        self.search.setFixedHeight(30)
        row1.addWidget(self.search, 1)
        self.search_btn = QPushButton("搜索")
        self.search_btn.setProperty("wid", "btn-action")
        self.search_btn.setFixedSize(self.BTN_W, 30)
        row1.addWidget(self.search_btn, 0)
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
        body_l.addWidget(self.tabbar, 0)

        self.stack = QStackedWidget()
        self.stack.setProperty("wid", "stack")
        self.scroll = Scroll(self)
        self.stack.addWidget(self.scroll)
        body_l.addWidget(self.stack, 1)
        self.content_layout.addWidget(self.body, 1)