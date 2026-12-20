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
"""
版本信息见上方英文，以下为中文摘要：
本程序为自由软件，您可以根据GNU通用公共许可证的条款重新分发和修改它，许可证版本为3或（由您选择）更高版本。
本程序的发布目的是希望它能有用，但不提供任何保证，包括但不限于适销性或特定用途的适用性的隐含保证。有关更多细节，请参阅GNU通用公共许可证。
您应该已经收到GNU通用公共许可证的副本，如果没有，请访问http://www.gnu.org/licenses/。
"""

init = {
    "version": "26-T1220",
    "BuildCode": "10000.06"
}

from PySide6.QtCore import Qt, QObject, QEvent, QTimer, QSize, QByteArray, Signal
from PySide6.QtGui import (
    QColor, QPixmap, QIcon, QFont, QCursor, QAction, QPainter, QPainterPath,
    QPalette
)
from PySide6.QtWidgets import (
    QWidget, QScrollBar, QApplication, QHBoxLayout, QVBoxLayout, QStackedWidget, QPushButton, QLabel,
    QButtonGroup,QSystemTrayIcon, QMenu, QDialog, QTextEdit
)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
import sys, os, winreg, logging, locale, shutil, traceback, webbrowser
from datetime import datetime
import ctypes
import ctypes.wintypes
from shiboken6 import isValid


def _safe_fmt_exc(exc=None, limit=None):
    """把异常格式化成字符串 —— 连格式化都炸时退回最朴素的写法。

    why：traceback 要回读源码（linecache），而取源码本身还得 import。万一崩的
    正是 import 机制（插件那个替换 builtins.__import__ 的闸门撞上别人家的钩子
    出过这种事），format_exc() 会二次崩溃：下面那个「启动失败」弹窗还没弹，
    进程就先没了，用户只看到一串裸栈。报错的路子自己不能先倒。
    """
    try:
        return traceback.format_exc(limit=limit)
    except BaseException:
        pass
    if exc is None:
        exc = sys.exc_info()[1]
    if exc is None:
        return "（异常信息也取不到了）"
    try:
        return "".join(traceback.format_exception_only(type(exc), exc))
    except BaseException:
        return "%s: %s" % (type(exc).__name__, exc)


def _native_startup_error(err_msg):
    """Qt 都起不来时的最后兜底：直接用 Win32 消息框，不再碰 Qt。"""
    try:
        ctypes.windll.user32.MessageBoxW(
            None, err_msg, "Book MDT Launcher - Error", 0x10)
        return True
    except BaseException:
        try:
            sys.stderr.write(err_msg + "\n")
            sys.stderr.flush()
        except BaseException:
            pass
        return False


def _report_startup_error(err_msg):
    """启动期异常的统一出口。

    Main 的类定义/注册阶段就可能抛异常，此时 QApplication 还不存在；
    先补一个临时 QApplication，再建错误对话框。连 Qt 都不可用时退回
    Win32 MessageBox，保证不会只留一个无窗口进程。
    """
    App = globals().get("QApplication")
    app = None
    try:
        if App is not None:
            app = App.instance()
        if app is None and App is not None:
            app = App(sys.argv)
    except BaseException:
        app = None

    if app is None:
        _native_startup_error(err_msg)
        return

    try:
        dialog = QDialog()
        dialog.setWindowTitle("Book MDT Launcher - Error")
        dialog.setMinimumSize(550, 400)
        dialog.setWindowFlags(
            dialog.windowFlags() & ~Qt.WindowContextHelpButtonHint)

        layout = QVBoxLayout(dialog)
        layout.setSpacing(10)
        layout.setContentsMargins(15, 15, 15, 15)

        info_label = QLabel(
            "启动器貌似出现了一点问题，请带上下面这段错误信息前往 "
            "https://github.com/ch-BookBanana/BookMdtLauncher/issues 提交反馈\n\n"
            "The launcher seems to have encountered a problem. Please take the"
            "following error message and submit feedback at "
            "https://github.com/ch-BookBanana/BookMdtLauncher/issues \n"
        )
        info_label.setWordWrap(True)
        info_label.setStyleSheet("font-size: 13px;")
        layout.addWidget(info_label)

        text_edit = QTextEdit()
        text_edit.setReadOnly(True)
        text_edit.setPlainText(err_msg)
        text_edit.setStyleSheet(
            "font-family: Consolas, 'Courier New', monospace; font-size: 12px;")
        layout.addWidget(text_edit, 1)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        skip_btn = QPushButton("跳转 Skip")
        skip_btn.setFixedWidth(120)
        skip_btn.clicked.connect(lambda: webbrowser.open(
            "https://github.com/ch-BookBanana/BookMdtLauncher/issues"
        ))
        btn_layout.addWidget(skip_btn)

        cancel_btn = QPushButton("取消 Cancel")
        cancel_btn.setFixedWidth(120)
        cancel_btn.clicked.connect(dialog.reject)
        btn_layout.addWidget(cancel_btn)

        layout.addLayout(btn_layout)

        dialog.rejected.connect(app.quit)
        dialog.exec()
    except BaseException:
        _native_startup_error(err_msg)


app = None
if __name__ == "__main__":
    # 先把 QApplication 放出来：后面 Main 的类定义/注册阶段也可能抛错，
    # 那时必须已经有一个 QApplication 才能用 PySide6 弹错误框。
    try:
        app = QApplication(sys.argv)
    except BaseException:
        _native_startup_error(_safe_fmt_exc())
        os._exit(1)


try:
    from src.utils.langer import Langer
    from src.utils.theme import ThemeService
    from src.utils.logger import Logger
    from src.utils.path_utils import getPath
    from src.utils.pages._init import open_overlay
    from src.utils.settings import Settings
    from src.utils.mdtManager import mdtManager
    from src.utils.mdtLauncher import mdtLauncher, set_tr_func as mdt_set_tr_func
    from src.utils.qthtimer import QThTimer
    from src.utils.api import githubAPI
    from src.utils.api.githubAPI import GithubAPI
    from src.utils.javaManager import javaManager
    from src.utils import javaDownload
    from src.utils.QDownloader import QDownloader, shutdown_all as _qd_shutdown_all
    from src.utils.dropImport import (DropHint, disable_child_drops,
                                      drop_candidates, open_import,
                                      restore_child_drops)
    from src.utils.utils import change_color, t, theme_icon
    from src.utils.events import events
    from src.utils.resources import (ACT_DL_LIST, BRAND_GITHUB, ICON_APP_DARK,
        ICON_APP_LIGHT, TBT_CLOSE, TBT_MAXIMIZE, TBT_MAXIMIZE2,TBT_MINIMIZE,
        app_icon)
    from src.utils.on_start import startup
    from src.utils.on_start.java import attach as _attach_java_ui
    from src.utils.registry import Box, registry
    from src.utils import pluginLoader
    from src.utils.pages.Modal._init import FloatingOverlay
    from src.utils.pages.Stack._init import FloatingStack
    from src.utils.pages import builtin as _builtin_pages
    _builtin_pages.install()    # 契约声明 + 内置条目登记都在这儿，删了启动就崩



    class Main():
        def __init__(self,app):
            self.app = app
            from src.utils.themeScope import theme_scope
            theme_scope.bind(app)
            font = QFont()
            font.setFamily("Microsoft Yahei")
            font.setPointSize(8)
            app.setFont(font)
        
            # 全局拦截滚动条右键菜单
            class _ScrollBarFilter(QObject):
                def eventFilter(self, obj, event):
                    if event.type() == QEvent.ContextMenu and isinstance(obj, QScrollBar):
                        return True
                    return super().eventFilter(obj, event)
            self._scroll_bar_filter = _ScrollBarFilter()
            self.app.installEventFilter(self._scroll_bar_filter)
            os.makedirs(getPath("BML"), exist_ok=True)
            mdtManager.ensure_dirs()
            pluginLoader.ensure_dirs()
            self.signals = events
            events.bind(self)
            self.winreg = self.Winreg(self, self)
            self.logger = Logger()
            self.logger.info("\n------------Book MDT Launcher------------"
                            f"\n-time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]}"
                            f"\n-version: {init['version']}"
                            f"\n-BuildVersion: {init['BuildCode']}"
                            f"\n-logLevel: {logging.getLevelName(self.logger.level)}"
                            "\n-----------------------------------------")
            self.settings = Settings(logger=self.logger)
            self.logger.set_settings(self.settings)
            self._settings_dirty = self._SettingsSaveTrigger()
            self._settings_dirty.fired.connect(self._schedule_settings_save)
            app.aboutToQuit.connect(self.saveSettings)
            self.loadSettings()
            self.langer = Langer(settings=self.settings, logger=self.logger,
                                 winreg=self.winreg, overrides=pluginLoader.plugin_langs,
                                 revision=pluginLoader.langs_revision)
            self.settings.set_tr(self.langer.get)
            # 主题服务：当前深浅 + 调色板取值；登记到 core/theme 给插件用
            self.theme = ThemeService(self.settings)
            self.settings.watch(self._on_settings_changed)
            javaManager.settings = self.settings
            javaDownload.set_tr_func(self.langer.get)
            mdt_set_tr_func(self.langer.get)
            self.logger._cleanup_old_logs()

            self.saveSettings()

            self.launcher = mdtLauncher(self, self.settings)
            self.githubAPI = GithubAPI()
            self.githubAPI.bindSettings(self.settings)
            self.mdtManager = mdtManager(self.settings, parent=None, root=self)
            self.mdtManager.on_game_changed.connect(self._on_game_changed)
            self._register_tools()
            self._register_settings_points()
            auth_blob = githubAPI.read_auth(self.settings)
            if auth_blob:
                self.githubAPI.setAuth(auth_blob)
                QThTimer.task(
                    0,
                    lambda e: self.githubAPI.checkToken(),
                    result_callback=self._on_startup_rate_check,
                    dedicated=True   # 网络任务走独立线程，避免阻塞 QThTimer 共享线程（卡死所有 taskP）
                )


            self.signals.register("tokenVerified", Signal(bool, str, object))
            self.signals.register("overlayRequested", Signal(object))
            self.signals.register("overlayClosed", Signal(object, bool))
            self.signals.register("stackRequested", Signal(object))
            self.signals.register("stackClosed", Signal(object, bool))
            self.signals.register("java_status", Signal(str, object))
            self.signals.register("reload_plugins", Signal())
            self.signals.on("reload_plugins", lambda *_: self.reload_plugins())
            self.signals.register("plugins_changed", Signal())
            self.signals.on("plugins_changed", self._on_plugins_changed)
            self.signals.register("closeRequested", Signal(str))
            self.signals.on("closeRequested", self._on_close_requested)
            # 宿主信号桥进 v3 的 core/signals（插件侧：@registrar("core/signals&名字").connect()）
            self._bridge_signals()
            self.plugins = pluginLoader.load_all()
            self.langer.load(self.langer.current_lang)

            self.tray = self.Tray(self, self)
            self.window = self.Window(self, self)
            self.githubAPI.loginCompleted.connect(self._focus_after_login)

            QThTimer.task(100, lambda event: self.mdtManager.preload_all())

            # Java 候选表常驻轮询：和 mdtManager 的 preload_all 同一思路 ——
            # 谁也不用操心「现在有没有人在看」，界面一打开就有最新数据。
            # watch() 是引用计数，页面级再 watch/unwatch 不会把它关掉。
            try:
                javaManager.watch()
            except Exception as e:
                self.logger.warning(f"Java 候选表轮询启动失败：{e}")

            app.aboutToQuit.connect(self._cleanup_on_quit)

            _attach_java_ui(self)

            startup.register(self)

            # 等窗口/下载页都构造并订阅完之后，再发起第一次资源库同步。
            # settings 会记住上次成功时间，间隔未到则跳过。
            from src.utils.mdtResourceLibrary import resourceLibrary
            resourceLibrary.bind_settings(self.settings)
            resourceLibrary.start()

        def _focus_after_login(self):
            """登录完成后把启动器拉到前台。"""
            try:
                win = getattr(self, "window", None)
                if win is None:
                    return
                if hasattr(win, "force_activate"):
                    win.force_activate()
                else:
                    if win.isMinimized():
                        win.showNormal()
                    elif not win.isVisible():
                        win.show()
                    win.raise_()
                    win.activateWindow()
            except Exception as e:
                try:
                    self.logger.warning(f"focus after login failed: {e}")
                except Exception:
                    pass

        def _register_tools(self):
            """宿主工具登记到 v3 注册点 core/tools。

            插件侧：register().get("core/tools").get("mdtManager").get() 拿活对象。
            """
            from src.BMLCore import register
            point = register().add("core/tools", type="core/point",
                                   entry="core/value")
            for name, tool in (("mdtManager", self.mdtManager),
                               ("launcher", self.launcher),
                               ("githubAPI", self.githubAPI)):
                try:
                    entry = point.add(name)
                    entry.set(tool)
                except Exception as e:
                    self.logger.warning(f"工具 {name} 登记失败：{e}")

        def _register_settings_points(self):
            """启动器内置功能登记到 v3 点体系。

            插件侧直接用：
                register("core/log").info("…")
                register("core/lang").get("键")
                register("core/settings").get("theme")
            过渡期旧 registrar 的设置点也补上（内置示例插件还在用旧写法）。
            """
            from src.BMLCore import register
            root = register()          # 宿主自己的点（core）
            # log / lang / theme / settings：单实例，直接当条目登记
            try:
                root.add("core/log", type="core/log", logger=self.logger)
                root.add("core/lang", type="core/lang", tr=self.langer.get,
                         source=self.langer)
                root.add("core/theme", type="core/theme", service=self.theme)
                root.add("core/settings", type="core/settings", settings=self.settings)
            except Exception as e:
                self.logger.warning(f"内置服务登记失败：{e}")
            # signals：多条子项，留一个子点
            try:
                root.add("core/signals", type="core/point", entry="core/signal")
            except Exception as e:
                self.logger.warning(f"注册点 core/signals 登记失败：{e}")

        def _bridge_signals(self):
            """把宿主事件总线上的信号桥进 core/signals（核心信号名 → BEventSignal 条目）。"""
            from src.BMLCore import register
            try:
                point = register().get("core/signals")
            except Exception:
                return
            point.point = tuple(dict.fromkeys(tuple(point.point) + ("core/eventsignal",)))
            for name in self.signals.names():
                if point.has(name):
                    continue
                try:
                    point.add(name, type="core/eventsignal", events_name=name)
                except Exception as e:
                    self.logger.debug(f"信号 {name} 桥接失败：{e}")

        def _on_game_changed(self, data):
            """mdtManager 事件回调（主线程）。

            newGame/deleteGame/nameChanged/groupChanged → gameList 变化，落盘；
            iconChanged → 图标文件变化，失效 QPixmaps 缓存（下次引用重新加载）。
            事件明细属于排查用信息，走 DEBUG：仅在 `--log=debug` 启动时输出，
            避免日常日志被游戏目录变化刷屏。
            """
            self.logger.debug(f"on_game_changed: {data}")
            etype = data.get("type")
            if etype in ("newGame", "deleteGame", "nameChanged", "groupChanged"):
                self.saveSettings()
            elif etype == "iconChanged":
                mdtManager.invalidate_icon_pixmap(data.get("game"))

        def _cleanup_on_quit(self):
            """应用退出前的统一清理（aboutToQuit 时执行）。

            顺序：隐藏托盘 → 结束游戏进程 → 停止下载线程 → 停止 QThTimer 后台线程
            → 清理图片缓存。QThTimer.shutdown() 在模块内也连接了 aboutToQuit，重复调用是幂等的。
            """
            try:
                self.tray.hide()
            except Exception:
                pass
            try:
                self.launcher.kill_game(blocking=True)
            except Exception:
                pass
            # 停掉 Java 下载/解压流程，但**保留** javaDownload.json：关掉启动器
            # 不是放弃下载，下次启动该接着下（用户主动取消才丢，那走 flow.cancel()）
            try:
                self._java_cancel_all(persist=False)
            except Exception:
                pass
            try:
                _qd_shutdown_all()
            except Exception:
                pass
            try:
                from src.utils.themeScope import theme_scope
                theme_scope.shutdown()
            except Exception:
                pass
            try:
                QThTimer.shutdown()
            except Exception:
                pass
            # 删除 markdown 图片缓存（mdimg），下次渲染时重新下载
            try:
                mdimg = getPath("BML/.tmp/mdimg")
                if os.path.isdir(mdimg):
                    shutil.rmtree(mdimg, ignore_errors=True)
            except Exception:
                pass


        def _on_startup_rate_check(self, result):
            """启动时那一次凭据校验的结果（只在真的有授权包时才走到）。

            error_type == "auth" 说明这份凭据已经不能用了 —— 注意 checkToken
            在报 auth 之前已经试过「用 refresh_token 换一块新的再重试」，
            所以这里不需要再猜「是不是过期了」：能让它走到这一步的，只有
            refresh 也被 GitHub 拒了（或被撤销/超过 6 个月）。清掉授权包，
            界面上回到「未登录」，用户去设置面板重新授权即可。
            """
            ok, error_type, data = result
            if ok:
                rate = self.githubAPI.rate
                s = self.settings["github"]
                s["rate"]["core"] = {"remaining": rate["core"]["remaining"], "reset": rate["core"]["reset"]}
                s["rate"]["search"] = {"remaining": rate["search"]["remaining"], "reset": rate["search"]["reset"]}
                s["useful"] = True
            elif error_type == "auth":
                # logout 把授权包（含老格式的 token 键）、rate、user 一次清干净
                self.githubAPI.logout(self.settings)
                self.settings["github"]["useful"] = False
                try:
                    self.logger.warning("GitHub 登录已过期，请重新登录")
                except Exception:
                    pass
            self.saveSettings()
            self.signals.emit("tokenVerified", ok, error_type, data)

        def setTheme(self,theme):
            self.settings["theme"] = 1 if theme else 0
            self.apply_theme()


        @property
        def defsettings(self):
            """默认值表（= schema）。出处是 src/utils/settings.py 的 DEFAULT_SCHEMA。"""
            return self.settings.schema

        class _SettingsSaveTrigger(QObject):
            """把「设置有改动」从任意线程送到 GUI 线程。

            写入方可能在工作线程（rate 同步、下载收尾），而 QTimer 不能在那儿
            start（QObject::startTimer: Timers cannot be started from another
            thread）。信号跨线程是排队投递的，所以只借它转一道手。
            """

            fired = Signal()

        def _on_settings_changed(self, path, old, new):
            """设置一改就告诉主线程一声（可能在任意线程被调用）。

            原先「谁改谁记得调 saveSettings」散在十几处，漏一个就是悄悄丢配置；
            现在挂在这条通知上。
            """
            self._settings_dirty.fired.emit()

        def _schedule_settings_save(self):
            """（主线程）排一次防抖存盘：500ms 合并高频写，比如拖滑块。"""
            timer = getattr(self, "_settings_save_timer", None)
            if timer is None:
                # Main 不是 QObject，给不了父对象，所以自己攥着这个引用
                timer = self._settings_save_timer = QTimer()
                timer.setSingleShot(True)
                timer.timeout.connect(self.saveSettings)
            timer.start(500)

        def loadSettings(self):
            """读 settings.json：合并进 schema；读不了就备份原文件再回默认值。"""
            self.settings.load()

        def saveSettings(self):
            """写 settings.json（原子替换，写不进去只记日志）。"""
            self.settings.save()

        def reload_plugins(self, retry=True):
            """重载插件层：全部卸载 → 重走一遍 → 界面按注册表对账。

            什么时候用：手动装了 / 删了 / 改了插件之后，不必重启启动器；
            或者某个插件上次加载失败被标注停用了，用户改好后想再试一次
            （retry=True 会连停用名单里的一起重试；失败就再标回去）。

            界面（页面 / 托盘 / 样式 / 语言）不在这里逐个收拾 —— 它们各自挂在
            plugins_changed 上对账。整段包成一个批次：不包的话每卸一个插件都会
            触发一次全量重算（重读语言、重建样式表、重建托盘、页面重新对账），
            插件多的时候重载会肉眼可见地卡与闪。
            """
            try:
                pluginLoader.begin_batch()
                for info in list(pluginLoader.loaded()):
                    pluginLoader.unload(info)
                infos = pluginLoader.load_all(retry_disabled=retry)
                ok = [i for i in infos if i.ok]
                bad = [i for i in infos if not i.ok]
                self.logger.info(
                    "插件已重载：%d 个加载成功%s"
                    % (len(ok), "，%d 个失败（已标注停用）" % len(bad) if bad else ""),
                    name="Plugin")
                return infos
            except Exception:
                self.logger.error("重载插件失败：\n" + traceback.format_exc(limit=6),
                                  name="Plugin")
                return []
            finally:
                pluginLoader.end_batch()

        def _on_close_requested(self, mode):
            """关闭询问浮层的答复：藏到托盘 / 退出启动器。

            设置存不存由浮层自己决定（它那儿有「保存到设置」那个勾），
            这里只管动手 —— 一处执行，两条路（直接点 × 与浮层选择）行为一致。
            """
            if mode == "tray":
                self.window.hide()
            else:
                self.window.close()

        def ask_close(self):
            """弹一层「隐藏到托盘 / 退出启动器」。

            走 key 不 import 控件：这条是 core.overlays 里的条目（core.closeAsk，
            见 settings.py 的 register），谁都能拿同名条目盖掉它，换成别的问法
            或别的样式；挂到哪一层也由那条条目自己声明，这里不必记。
            """
            open_overlay("core.closeAsk", self.window)

        def _on_plugins_changed(self):
            """插件集合变了：把它盖过的三样收回来。

            插件能盖的三样，各自的重算入口宿主本来就有：
              * 语言包 —— plugin_langs 是 load 时合并进去的，重载一次就没了它；
              * 样式片段 —— apply_theme 每次重新收 core.qss；
              * 托盘菜单项 —— 托盘照 core.tray.menu 重建。

            页面（core.pages）不在这里：页容器自己订了这条事件，收到就按注册表
            对账（sync_pages）—— 它才知道怎么拆自己的按钮与三栏控件。

            启动期（窗口还没建）也会收到这条：那时 theme/lang 的最终状态还由启动
            流程自己定，所以这里做守卫。
            """
            try:
                self.langer.load(self.langer.current_lang)
            except Exception as e:
                try:
                    self.logger.warning(f"插件变更后重载语言失败：{e}")
                except Exception:
                    pass
            if getattr(self, "window", None) is not None:
                try:
                    self.apply_theme()
                except Exception:
                    pass
            tray = getattr(self, "tray", None)
            if tray is not None:
                try:
                    tray.reload_plugin_items()
                except Exception:
                    pass

        def apply_theme(self):
            is_light = bool(self.settings["theme"])
            theme_file = "light.qss" if is_light else "dark.qss"

            # 开始：停止窗口绘制，避免切换过程中的闪烁与中间态
            self.window.setUpdatesEnabled(False)
            try:
                qss = ""
                with open(getPath(f"src/resources/styles/{theme_file}"), "r", encoding="utf-8") as f:
                    qss = f.read()

                extra = [e.qss for e in registry.entries("core.qss")
                         if e.get("theme") is None
                         or bool(e.get("theme")) == is_light]
                if extra:
                    qss = qss.rstrip() + "\n\n" + "\n\n".join(x.strip() for x in extra) + "\n"

                from src.utils.themeScope import theme_scope, popup_qss
                # 完整样式只应用到页面/chrome 根控件；QMenu / QToolTip /
                # QComboBox 弹层等顶层浮窗在 Show 时单独套 popup_qss。
                theme_scope.set_theme(qss, popup_qss(qss))

                # 广播主题变化：控件的 lighting 接在 ThemeService.changed 上；
                # qss 已经刷完，此刻广播新主题（插件侧走 core/theme）
                self.theme.set(is_light)
                pal = self.window.palette()
                pal.setColor(QPalette.Window, QColor(self.theme.get("panel_alt")))
                self.window.setPalette(pal)
                self.window.setAutoFillBackground(True)
                self.logger.info(t(self.langer.get("core.log.info.themeChange"), "light" if is_light else "dark"))
            finally:
                # 完成：重新启用绘制（异常也保证恢复，避免窗口卡在不绘制状态）
                self.window.setUpdatesEnabled(True)

        class Window(QWidget):
            def __init__(self, parent=None, root=None):
                super().__init__()
                self.parent = parent
                self.root = root



                self.server = QLocalServer(self)
                QLocalServer.removeServer("BookMdtLauncherMI")
                if self.server.listen("BookMdtLauncherMI"):
                    self.server.newConnection.connect(self.showS)



                self.root.logger.debug("init QW.window")
                self.root.window = self
                self.setMinimumSize(QSize(600, 450))

                self.installEventFilter(self)

                self._last_window_state = Qt.WindowNoState
                # 无边框窗口拖动状态：由 drag_begin/drag_move/drag_end 维护（Logo 与叠加浮层遮罩共用）
                self._drag_pressed = False
                self._drag_moving = False
                self._drag_winpos = None
                self._drag_mousepos = None

                self.init_ui()
                self.init_wid()

                self.root.apply_theme()

                self.root.logger.info(self.root.langer.get("core.log.info.windowLoad"))

            def init_ui(self):
                self.setWindowTitle("Book MDT Launcher")
                self.setWindowFlags(Qt.FramelessWindowHint)
                self.setGeometry(50, 50, 700, 500)
                # 整窗都是导入的落点：文件从桌面拖到哪儿都行，不必对准某个按钮
                self.setAcceptDrops(True)

            def changeEvent(self, event):
                if event.type() == QEvent.WindowStateChange:
                    if not self.isMinimized():
                        self._last_window_state = self.windowState()
                        try:
                            tbt = self.main.top.tbt_max
                            maximized = self.isMaximized()
                            self.root.logger.debug(f"window state changed, maximized={maximized}")
                            tbt.setLogo(1 if maximized else 0)
                        except Exception:
                            pass
                super().changeEvent(event)

            def force_activate(self):
                """把窗口真正提到前台；单靠 activateWindow() 在 Windows 上
                经常只闪任务栏，尤其是从浏览器授权回来的时候。"""
                if self.isMinimized():
                    if self._last_window_state == Qt.WindowMaximized:
                        self.showMaximized()
                    else:
                        self.showNormal()
                elif not self.isVisible():
                    self.show()
                self.raise_()
                self.activateWindow()

                if sys.platform != "win32":
                    return
                try:
                    hwnd = int(self.winId())
                    user32 = ctypes.windll.user32
                    user32.GetForegroundWindow.restype = ctypes.wintypes.HWND
                    user32.GetWindowThreadProcessId.argtypes = [
                        ctypes.wintypes.HWND,
                        ctypes.POINTER(ctypes.wintypes.DWORD)]
                    user32.GetWindowThreadProcessId.restype = ctypes.wintypes.DWORD
                    user32.AttachThreadInput.argtypes = [
                        ctypes.wintypes.DWORD, ctypes.wintypes.DWORD,
                        ctypes.wintypes.BOOL]
                    user32.ShowWindow.argtypes = [
                        ctypes.wintypes.HWND, ctypes.c_int]
                    user32.BringWindowToTop.argtypes = [ctypes.wintypes.HWND]
                    user32.SetForegroundWindow.argtypes = [ctypes.wintypes.HWND]
                    user32.SetWindowPos.argtypes = [
                        ctypes.wintypes.HWND, ctypes.wintypes.HWND,
                        ctypes.c_int, ctypes.c_int, ctypes.c_int,
                        ctypes.c_int, ctypes.c_uint]
                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                    fg = user32.GetForegroundWindow()
                    fg_tid = 0
                    if fg:
                        pid = ctypes.wintypes.DWORD()
                        fg_tid = user32.GetWindowThreadProcessId(
                            fg, ctypes.byref(pid))
                    cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
                    attached = False
                    if fg_tid and fg_tid != cur_tid:
                        attached = bool(user32.AttachThreadInput(
                            cur_tid, fg_tid, True))
                    user32.BringWindowToTop(hwnd)
                    user32.SetForegroundWindow(hwnd)
                    user32.SetWindowPos(
                        hwnd, 0, 0, 0, 0, 0,
                        0x0001 | 0x0002 | 0x0040)  # NOSIZE|NOMOVE|SHOWWINDOW
                    if attached:
                        user32.AttachThreadInput(cur_tid, fg_tid, False)
                except Exception as e:
                    try:
                        self.root.logger.debug(f"force_activate failed: {e}")
                    except Exception:
                        pass

            def restore_from_tray(self):
                self.force_activate()

            def openGithubSetting(self):
                """打开 GitHub 设置页：现建一个并入叠。

                遮罩与居中由叠加浮层统一提供。原先窗口自己攥着一个常驻实例，
                关掉再开看到的还是旧状态；现在每次现建，读到的就是当前配置。
                """
                open_overlay("core.githubSetting", self)

            def showS(self):
                conn = self.server.nextPendingConnection()
                if conn:
                    conn.readyRead.connect(self._on_read_data)
                    conn.disconnected.connect(conn.deleteLater)

            def _on_read_data(self):
                conn = self.sender()
                data = conn.readAll()
                if data == QByteArray(b"MAINWINSHOW"):
                    self.restore_from_tray()
                conn.disconnectFromServer()
                conn.deleteLater()

            def init_wid(self):
                self.floatingStack = FloatingStack(self)
                self.root.logger.debug("init QW.window.left")
                self.left = self.Left(self, self.root)
                self.root.logger.debug("init QW.window.lline")
                self.lline = self.LLine(self, self.root)

                self.root.logger.debug("init QW.windowL")
                self.layout = QHBoxLayout(self)
                self.layout.setAlignment(Qt.AlignLeft)
                self.layout.setSpacing(0)
                self.layout.setContentsMargins(0, 0, 0, 0)

                self.root.logger.debug("init QW.windowL.stren")
                self.stren = QWidget()
                self.stren.setFixedWidth(41)
                self.layout.addWidget(self.stren, 0)

                self.root.logger.debug("init QW.windowL.main")
                self.main = self.Main(self, self.root, nav=self.left.pagebtns)
                self.layout.addWidget(self.main, 1)

                self.left.raise_()
                self.lline.raise_()

                self.floatingStack.raise_()

                self.floatingOverlay = FloatingOverlay(self)

                _sig = self.root.signals
                _sig.connect("overlayRequested", self.floatingOverlay.add_page)
                _sig.connect("overlayClosed", self.floatingOverlay.pop_page)
                _sig.connect("stackRequested", self.floatingStack.add_page)
                _sig.connect("stackClosed", self.floatingStack.pop_page)

                # 遮罩层盖住整个窗口，鼠标事件到不了标题栏，它按事件请求拖动窗口
                _sig.register("dragRequested", Signal(str, object))
                _sig.connect("dragRequested", self._on_drag_requested)

                # 拖放导入的提示层：平时隐藏，文件拖进窗口时铺满盖住一切。
                # 放在最后建，层序天然在浮层之上（它显示时浮层一定是关着的）。
                self._dropHint = DropHint(self)
                self._dropHint.setGeometry(0, 0, self.width(), self.height())

                from src.utils.themeScope import theme_scope
                for root in (self.left, self.lline, self.stren,
                             self.main.top, self.main.tline):
                    theme_scope.register(root)

            def _on_drag_requested(self, phase, event):
                """遮罩层请求拖动无边框窗口：转给窗口自己那套 drag_begin/move/end。"""
                handler = getattr(self, "drag_" + str(phase), None)
                if handler is not None:
                    handler(event)

            def eventFilter(self, obj, event):
                if obj is self and event.type() == QEvent.Resize:
                    new_width = self.left.width()  # 假设宽度固定，或者从配置读取
                    self.left.setGeometry(0, 0, new_width, self.height())
                    self.lline.init_ui()

                    self.root.logger.debug(f"Window resized via filter: {self.width()}x{self.height()}")

                return super().eventFilter(obj, event)

            def nativeEvent(self, eventType, message):
                """
                拦截 Windows 原生消息
                """
                if eventType in (b"windows_generic_MSG", "windows_generic_MSG"):
                    # PySide6: message 已是 int（内存地址）；PyQt5 是 sip.voidptr，int() 两者通用
                    msg = ctypes.wintypes.MSG.from_address(int(message))

                    #
                    if msg.message == 0x0084:
                        if not self.isMaximized() and not self.floatingOverlay.isVisible():
                            # 获取鼠标在屏幕上的坐标
                            pos = self.mapFromGlobal(QCursor.pos())
                            x, y = pos.x(), pos.y()
                            w, h = self.width(), self.height()

                            border_width = 5
                            result = 1

                            if x < border_width:
                                if y < border_width:
                                    result = 13
                                elif y > h - border_width:
                                    result = 16
                                else:
                                    result = 10
                            elif x > w - border_width:
                                if y < border_width:
                                    result = 14
                                elif y > h - border_width:
                                    result = 17
                                else:
                                    result = 11
                            elif y < border_width:
                                result = 12
                            elif y > h - border_width:
                                result = 15

                            return True, result

                    # 托盘主题切换
                    elif msg.message in (0x001A, 0x0320):
                        QTimer.singleShot(100, self.root.tray.setIcon_)

                    # 最大化检测
                    elif msg.message == 0x0005:
                        if msg.wParam == 2:
                            self.root.logger.debug("window maximized")
                            self.main.top.tbt_max.setLogo(1)
                        elif msg.wParam == 0:
                            self.root.logger.debug("window unmaximized")
                            self.main.top.tbt_max.setLogo(0)

                # 3. 其他消息交给默认处理
                return super().nativeEvent(eventType, message)

            def resizeEvent(self, event):
                super().resizeEvent(event)
                self.floatingStack.setGeometry(0,40,self.width(),self.height()-40)
                self.floatingOverlay.setGeometry(0,0,self.width(),self.height())
                # init_ui 里的 setGeometry 可能早于 init_wid 触发一次 resize
                hint = getattr(self, "_dropHint", None)
                if hint is not None:
                    hint.setGeometry(0,0,self.width(),self.height())

            # ---------- 拖放导入 ----------

            def _drop_page(self):
                """栈顶是导入浮层就返回它 —— 拖第二个文件时换掉它的文件。

                「能收一个路径」的浮层只要实现 set_path 就自动接入，不必让窗口
                认识 ImportJar 这个类；将来别的面板想接拖放，加这个方法即可。
                """
                pages = getattr(getattr(self, "floatingOverlay", None), "_pages", [])
                if not pages:
                    return None
                top = pages[-1]
                return top if hasattr(top, "set_path") else None

            def _drop_blocked(self):
                """有别的浮层开着时不受理拖放。

                此刻用户正对着某个面板（设置、游戏管理…）操作，再叠一层只会让人
                分不清哪个在前。导入浮层是例外：它本身就是拖放的目的地。
                """
                stack = getattr(self, "floatingStack", None)
                if stack is not None and stack.isVisible():
                    return True          # 整页浮层压在窗口上（游戏管理、下载列表）
                pages = getattr(getattr(self, "floatingOverlay", None), "_pages", [])
                if not pages:
                    return False
                return not hasattr(pages[-1], "set_path")

            def _drop_desc(self, paths):
                """提示卡片第二行：一个文件报类型，多个文件说明只取第一个。"""
                if len(paths) > 1:
                    return self.root.langer.get("core.wid.dropHint.multi")
                return self.root.langer.get("core.wid.dropHint.desc")

            def dragEnterEvent(self, event):
                # 子控件（控制台、输入框）默认接受拖放，会把文件当成待插入的
                # 文本吃掉。每次进入时校准一遍，浮层里后建的控件也覆盖得到。
                disable_child_drops(self)
                paths = [] if self._drop_blocked() else drop_candidates(event.mimeData())
                if not paths:
                    self._dropHint.hide_hint()
                    event.ignore()
                    return
                self._dropHint.show_hint(
                    bool(self.root.settings.get("theme")),
                    self.root.langer.get("core.wid.dropHint.title"),
                    self._drop_desc(paths))
                event.acceptProposedAction()

            def dragMoveEvent(self, event):
                # 必须一路 accept，否则 Qt 认为这里不是落点，drop 根本不会来
                if not self._drop_blocked() and drop_candidates(event.mimeData()):
                    event.acceptProposedAction()
                else:
                    event.ignore()

            def dragLeaveEvent(self, event):
                # 拖出窗口或按 Esc 都会走这里，提示得收掉；子控件的拖放也跟着还原
                # （这次拖动可能不是文件、也可能中途放弃，别把它们一直关着）
                self._dropHint.hide_hint()
                restore_child_drops()
                super().dragLeaveEvent(event)

            def dropEvent(self, event):
                self._dropHint.hide_hint()
                restore_child_drops()
                paths = [] if self._drop_blocked() else drop_candidates(event.mimeData())
                if not paths:
                    event.ignore()
                    return
                event.acceptProposedAction()
                # 多个文件只导第一个：一次导入只产出一个实例，静默忽略其余的
                # 比弹一句「只能拖一个」省事，提示卡片已经提前说明过。
                try:
                    page = self._drop_page()
                    if page is not None:
                        page.set_path(paths[0])
                    else:
                        open_import(self, paths[0])
                    self.root.logger.info("拖放导入: %s" % paths[0])
                except Exception as e:
                    self.root.logger.error("拖放导入失败: %r" % e)

            def drag_begin(self, event):
                # 拖动开始：记录窗口与鼠标起点
                self._drag_pressed = True
                self._drag_moving = False
                self._drag_winpos = self.pos()
                self._drag_mousepos = event.globalPosition().toPoint()

            def drag_move(self, event):
                # 拖动中：按鼠标位移移动窗口（越界限制在多屏可用桌面内）
                if not self._drag_pressed or self._drag_mousepos is None:
                    return
                if self.isMaximized():
                    self.showNormal()
                self._drag_moving = True
                # 多屏：取所有屏幕可用区域的并集，避免用主屏尺寸把窗口夹在单屏内
                area = None
                for screen in QApplication.screens():
                    g = screen.availableGeometry()
                    area = g if area is None else area.united(g)
                if area is None:
                    area = QApplication.primaryScreen().availableGeometry()
                # 至少保留 40px 在桌面范围内，防止窗口被拖出视野
                min_x, max_x = area.left(), area.right() + 1 - 40
                min_y, max_y = area.top(), area.bottom() + 1 - 40
                movpos = self._drag_winpos + event.globalPosition().toPoint() - self._drag_mousepos
                movpos.setX(max(min_x, min(movpos.x(), max_x)))
                movpos.setY(max(min_y, min(movpos.y(), max_y)))
                self.move(movpos)

            def drag_end(self, event=None):
                # 拖动结束：返回本次是否真的移动过，调用方据此区分“单击”
                moved = self._drag_pressed and self._drag_moving
                if moved:
                    self.root.logger.debug(t("Window moved via filter: ($1,$2)", self.pos().x(), self.pos().y()))
                self._drag_pressed = False
                self._drag_moving = False
                self._drag_winpos = None
                self._drag_mousepos = None
                return moved
                

            class Left(QWidget):
                def __init__(self, parent=None, root=None):
                    super().__init__(parent)
                    self.parent = parent
                    self.root = root
                    self.isfold = True
                    self.init_ui()
                    self.init_wid()

                def init_ui(self):
                    self.setGeometry(0, 0, 40, self.parent.height())
                    self.setAttribute(Qt.WA_StyledBackground, True)

                def init_wid(self):
                    self.root.logger.debug("init QW.window.leftL")
                    self.layout = QVBoxLayout(self)
                    self.layout.setContentsMargins(0, 0, 0, 0)
                    self.layout.setSpacing(0)
                    self.layout.setAlignment(Qt.AlignTop)

                    self.root.logger.debug("init QW.window.leftL.tline")
                    self.tline = self.TLine(self, self.root)
                    self.root.logger.debug("init QW.window.leftL.logo")
                    self.logo = self.Logo(self, self.root)
                    self.layout.addWidget(self.logo, 0)
                    self.layout.addWidget(self.tline, 0)

                    self.root.logger.debug("init QW.window.leftL.pages")
                    self.pagebtns = self.PageBtns(self, self.root)
                    self.layout.addWidget(self.pagebtns, 1)

                def fold(self, text=None):
                    if text is None:
                        text = not self.isfold
                    width = 40 if text else 180
                    self.setGeometry(0, 0, width, self.height())
                    self.root.window.lline.init_ui()
                    self.root.logger.debug(f"Window left fold: {self.isfold}")
                    self.isfold = text

                class Logo(QWidget):
                    def __init__(self, parent=None, root=None):
                        super().__init__(parent)
                        self.parent = parent
                        self.root = root

                        self.init_ui()
                        self.init_wid()
                        events.lazy_theme(self, self.lighting)

                    def init_ui(self):
                        self.setFixedSize(180, 40)
                        self.setAttribute(Qt.WA_StyledBackground, True)
                        # 整块可拖动：悬停/按下都是食指手，只有拖动中换成四向移动
                        self._cursor_shape = Qt.PointingHandCursor
                        self.setCursor(self._cursor_shape)

                    def init_wid(self):
                        self.root.logger.debug("init QW.window.leftL.logoL")
                        self.layout = QHBoxLayout(self)
                        self.layout.setContentsMargins(0, 0, 0, 0)
                        self.layout.setSpacing(5)
                        self.layout.setAlignment(Qt.AlignLeft)

                        self.logo = QLabel(self)

                        self.logo.setFixedSize(40, 40)
                        self.logo.setScaledContents(True)
                        self.layout.addWidget(self.logo, 0)

                        self.label = QLabel(self)
                        self.label.setText('Book MDT Launcher')
                        self.label.setFixedWidth(140)
                        self.label.setProperty('wid', 'title')
                        self.layout.addWidget(self.label, 1)

                    def lighting(self, light: bool):
                        logo = getPath(app_icon(light))
                        pix = QPixmap(logo)
                        if pix.isNull():
                            self.root.logger.error(f"Logo image not found: {logo}")
                        self.logo.setPixmap(pix)

                    def _set_cursor(self, shape):
                        """切换光标形状；拖动时 mouseMove 高频触发，同形状不重复设。"""
                        if self._cursor_shape != shape:
                            self._cursor_shape = shape
                            self.setCursor(shape)

                    def _over_icon(self, event):
                        """鼠标是否落在 40x40 的 logo 图上：图标本身可点，光标保持悬停时的食指手。"""
                        return self.logo.geometry().contains(event.position().toPoint())

                    def mousePressEvent(self, event):
                        # 只认左键：右键（含中键）在这里不触发任何操作——既不拖动窗口，也不折叠侧栏
                        if event.button() == Qt.LeftButton:
                            self.root.window.drag_begin(event)
                        elif not self._over_icon(event):
                            # 右键按在标题文字上：按住没任何反应，光标换回普通箭头
                            self._set_cursor(Qt.ArrowCursor)
                        super().mousePressEvent(event)

                    def mouseMoveEvent(self, event):
                        if self.root.window._drag_pressed:
                            self.root.window.drag_move(event)
                            # 按住后 drag_move 立刻置位 _drag_moving（无位移阈值），光标随即换成四向移动
                            if self.root.window._drag_moving:
                                self._set_cursor(Qt.SizeAllCursor)
                        elif event.buttons() & Qt.RightButton:
                            # 右键按住移动：跨过图标边界时实时切换
                            self._set_cursor(Qt.PointingHandCursor if self._over_icon(event) else Qt.ArrowCursor)
                        super().mouseMoveEvent(event)

                    def mouseReleaseEvent(self, event):
                        if event.button() == Qt.LeftButton:
                            if self.root.window._drag_pressed and not self.root.window.drag_end(event):
                                self.parent.fold()
                        # 松开时鼠标仍在控件上：不论左右键都回到悬停的食指手
                        self._set_cursor(Qt.PointingHandCursor)
                        super().mouseReleaseEvent(event)

                class TLine(QWidget):
                    def __init__(self, parent=None, root=None):
                        super().__init__()
                        self.root = root
                        self.parent = parent

                        self.init_ui()
                        self.init_wid()

                    def init_ui(self):
                        self.setFixedHeight(1)
                        self.setAttribute(Qt.WA_StyledBackground, True)

                    def init_wid(self):
                        self.line = QWidget(self)
                        self.line.setAttribute(Qt.WA_StyledBackground, True)
                        self.line.setProperty("wid", "line")

                    def resizeEvent(self, event):
                        """
                        当 TLine 的大小发生变化时（由布局管理器决定），
                        重新计算内部 line 的位置和宽度
                        """
                        super().resizeEvent(event)

                        # 获取当前 TLine 的实际宽度
                        current_width = self.width()

                        # 确保宽度足够减去两边的 5px
                        if current_width > 10:
                            new_width = current_width - 10
                            new_x = 5
                        else:
                            new_width = current_width
                            new_x = 0

                        # 更新内部 line 的几何形状
                        self.line.setGeometry(new_x, 0, new_width, 1)

                class PageBtns(QWidget):
                    def __init__(self, parent=None, root=None):
                        super().__init__(parent)
                        self.parent = parent
                        self.root = root
                        self._btn = None
                        self.init_ui()
                        self.init_wid()

                    def init_ui(self):
                        self.setAttribute(Qt.WA_StyledBackground, False)
                        self.setFixedWidth(180)

                    def init_wid(self):
                        self.layout = QVBoxLayout(self)
                        self.layout.setContentsMargins(0, 0, 0, 0)
                        self.layout.setSpacing(0)
                        self.layout.setAlignment(Qt.AlignTop)

                        self.btsGroup = QButtonGroup(self)
                        self.btns_ = []

                        self.chooser = QWidget(self)
                        self.chooser.setAttribute(Qt.WA_StyledBackground, True)
                        self.chooser.setStyleSheet("background: #6e4197;")
                        self.chooser.setFixedSize(3, 40)
                        self.chooser.move(-10, 0)

                        self.btsGroup.buttonClicked.connect(self.someone_clicked)

                    def someone_clicked(self, btn):
                        if self._btn is not btn:
                            self.chooser.setGeometry(btn.x(), btn.y(), 3, 40)
                            self.root.logger.debug(t("Page changed to: $1", self.root.langer.get(btn.text_)))
                            self._btn = btn

                    def add_btn(self, text=None, logo=None):
                        btn = self.Btns(logo, text, self, self.root)
                        self.btns_.append(btn)
                        self.layout.addWidget(btn)
                        self.btsGroup.addButton(btn)
                        return btn

                    def remove_btn(self, btn):
                        """摘掉一颗按钮（插件页面被卸掉时）。

                        三处都要摘：按钮组（否则它还占着互斥）、布局、以及
                        「当前选中」那个记录 —— 不然后面点别人时 chooser 会跳错位置。
                        """
                        if btn in self.btns_:
                            self.btns_.remove(btn)
                        self.btsGroup.removeButton(btn)
                        self.layout.removeWidget(btn)
                        btn.setParent(None)
                        btn.deleteLater()
                        if self._btn is btn:
                            self._btn = None

                    class Btns(QPushButton):
                        def __init__(self, logo=None, text=None, parent=None, root=None):
                            super().__init__(parent)
                            self.parent = parent
                            self.root = root
                            self.logo_ = logo
                            self.text_ = text
                            self.init_ui()
                            self.init_wid()
                            events.lazy_theme(self, self.lighting)
                            events.lazy_lang(self, self.langing)

                        def init_ui(self):
                            self.setFixedSize(180, 40)
                            self.setAttribute(Qt.WA_StyledBackground, False)
                            self.setProperty("wid", "btn-text")
                            self.setCheckable(True)

                        def init_wid(self):
                            self.layout = QHBoxLayout(self)
                            self.layout.setContentsMargins(3, 0, 0, 0)
                            self.layout.setSpacing(5)

                            self.logo = QLabel(self)
                            self.logo.setFixedSize(40, 40)
                            self.logo.setAttribute(Qt.WA_StyledBackground, False)
                            self.logo.setProperty("wid", "btn-text")
                            self.logo.setScaledContents(False)
                            self.layout.addWidget(self.logo)

                            self.text = QLabel(self)
                            self.text.setAttribute(Qt.WA_StyledBackground, False)
                            self.text.setFixedSize(140, 40)
                            self.text.setProperty("wid", "btn-text")
                            self.langing()
                            self.layout.addWidget(self.text)

                        def lighting(self, light: bool):
                            if self.logo_ is not None:
                                color = theme_icon(light)
                                logo = change_color(self.logo_, color)
                                pixmap = logo.pixmap(56,56)

                                if not pixmap.isNull():
                                    smooth_pixmap = pixmap.scaled(
                                        30, 30,
                                        Qt.KeepAspectRatio,
                                        Qt.FastTransformation
                                    )
                                    self.logo.setPixmap(smooth_pixmap)
                                else:
                                    self.root.logger.warning(f"Failed to load pixmap for {self.logo_}")

                        def langing(self):
                            if self.text_ is not None:
                                self.text.setText(self.root.langer.get(self.text_))
                                self.setToolTip(self.root.langer.get(self.text_))

                        def setText(self, _text):
                            self.text_ = _text
                            self.langing()

                        def setLogo(self, _logo):
                            self.logo_ = _logo
                            self.lighting()

            class LLine(QWidget):
                def __init__(self, parent=None, root=None):
                    super().__init__(parent)
                    self.parent = parent
                    self.root = root
                    self.init_ui()

                def init_ui(self):
                    self.setProperty("wid", "line")
                    self.setAttribute(Qt.WA_StyledBackground, True)
                    self.setGeometry(self.parent.left.width(), 0, 1, self.parent.height())


            class Main(QWidget):
                def __init__(self, parent=None, root=None, nav=None):
                    super().__init__()
                    self.parent = parent
                    self.root = root
                    self.nav = nav          # 左栏导航按钮组，由 Window 注入
                    self.init_ui()
                    self.init_wid()

                def init_ui(self):
                    pass

                def init_wid(self):
                    self.root.logger.debug("init QW.windowL.mainL")
                    self.layout = QVBoxLayout(self)
                    self.layout.setAlignment(Qt.AlignTop)
                    self.layout.setSpacing(0)
                    self.layout.setContentsMargins(0, 0, 0, 0)

                    self.root.logger.debug("init QW.windowL.mainL.top")
                    self.top = self.Top(self, self.root)
                    self.layout.addWidget(self.top, 0)

                    self.root.logger.debug("init QW.windowL.mainL.tline")
                    self.tline = self.TLine(self, self.root)
                    self.layout.addWidget(self.tline)

                    self.root.logger.debug("init QW.windowL.mainL.main")
                    self.main = self.Main(self, self.root, nav=self.nav)
                    self.layout.addWidget(self.main, 1)

                class Top(QWidget):
                    def __init__(self, parent=None, root=None):
                        super().__init__()
                        self.parent = parent
                        self.root = root
                        self.init_ui()
                        self.init_wid()

                    def init_ui(self):
                        self.setFixedHeight(40)

                    def init_wid(self):
                        self.root.logger.debug("init QW.windowL.mainL.topL")
                        self.layout = QHBoxLayout(self)
                        self.layout.setContentsMargins(7, 0, 5, 0)
                        self.layout.setSpacing(0)
                        self.layout.setAlignment(Qt.AlignRight)

                        self.github = self.GitHub(self, self.root)
                        self.layout.addWidget(self.github)

                        self.layout.addSpacing(8)

                        self.dlList = self.DlList(self, self.root)
                        self.layout.addWidget(self.dlList)

                        self.layout.addStretch(1)

                        self.root.logger.debug("init QW.windowL.mainL.topL.tbt_mini")
                        self.tbt_mini = self.TriBtn([getPath(TBT_MINIMIZE)], self, self.root)
                        self.tbt_mini.clicked.connect(lambda: self.root.window.showMinimized())
                        self.layout.addWidget(self.tbt_mini)
                        self.layout.addSpacing(5)

                        self.root.logger.debug("init QW.windowL.mainL.topL.tbt_max")
                        self.tbt_max = self.TriBtn(
                            [
                                getPath(TBT_MAXIMIZE),
                                getPath(TBT_MAXIMIZE2)
                            ],
                            self, self.root)
                        self.tbt_max.clicked.connect(self.maxmize)
                        self.layout.addWidget(self.tbt_max)
                        self.layout.addSpacing(5)

                        self.root.logger.debug("init QW.windowL.mainL.topL.tbt_close")
                        self.tbt_close = self.TriBtn([getPath(TBT_CLOSE)], self, self.root)
                        self.tbt_close.clicked.connect(lambda: self.close_())
                        self.tbt_close.setStyleSheet("QPushButton:hover{background: red;}")
                        self.layout.addWidget(self.tbt_close)


                    def maxmize(self):
                        if self.root.window.isMaximized():
                            self.root.window.showNormal()
                        else:
                            self.root.window.showMaximized()

                    def close_(self):
                        """右上角那个 ×：藏到托盘、退出，或者先问一句。

                        closeByTray 三态（见 settings.DEFAULT_SCHEMA）：
                        True 直接藏、False 直接退、None（默认）弹一层问 ——
                        问了才定下来的那种，是用户在浮层里勾了「保存到设置」。
                        """
                        mode = self.root.settings["closeByTray"]
                        if mode is None:
                            self.root.ask_close()
                        elif mode:
                            self.root.window.hide()
                        else:
                            self.root.window.close()

                    def mousePressEvent(self, event):
                        self.root.window.drag_begin(event)
                        super().mousePressEvent(event)

                    def mouseMoveEvent(self, event):
                        self.root.window.drag_move(event)
                        super().mouseMoveEvent(event)

                    def mouseReleaseEvent(self, event):
                        self.root.window.drag_end(event)
                        super().mouseReleaseEvent(event)

                    class GitHub(QPushButton):
                        def __init__(self, parent=None, root=None):
                            super().__init__()
                            self.parent = parent
                            self.root = root
                            self._hover_pending = False
                            self._light = False
                            self._avatar_fetching_url = None
                            self._avatar_url = None
                            self._user_fetching = False
                            self._auth_generation = 0
                            self.init_ui()
                            events.lazy_theme(self, self.lighting)
                            self.clicked.connect(self.root.window.openGithubSetting)
                            self.root.githubAPI.refreshed.connect(self._update_tooltip)
                            self.root.githubAPI.authChanged.connect(self._refresh_icon)
                            self.root.githubAPI.authChanged.connect(self._update_tooltip)
                            self.root.githubAPI.authExpired.connect(self._refresh_icon)
                            self.root.githubAPI.authExpired.connect(self._update_tooltip)
                            self.root.githubAPI.loginCompleted.connect(self._on_login_completed)
                            self._refresh_icon()

                        def init_ui(self):
                            self.setFixedSize(28, 28)
                            self.setAttribute(Qt.WA_StyledBackground, False)
                            self.setStyleSheet("QPushButton {border-radius: 15px;}")

                        def lighting(self, light):
                            self._light = light
                            self._refresh_icon()

                        def _brand_icon(self):
                            return change_color(
                                getPath(BRAND_GITHUB),
                                theme_icon(self._light, strong=True))

                        def _avatar_cache(self):
                            folder = getPath("BML/cache")
                            os.makedirs(folder, exist_ok=True)
                            return os.path.join(folder, "github_avatar.png")

                        def _on_login_completed(self):
                            """新登录先作废旧账号头像，等 getUser/新头像回来。"""
                            self._auth_generation += 1
                            self._user_fetching = False
                            self._avatar_fetching_url = None
                            self._avatar_url = None
                            try:
                                cache = self._avatar_cache()
                                for path in (cache, cache + ".url"):
                                    if os.path.isfile(path):
                                        os.remove(path)
                            except Exception:
                                pass
                            try:
                                self.root.settings["github"]["user"] = {
                                    "name": None,
                                    "headurl": None,
                                }
                                events.saveSettings()
                            except Exception:
                                pass
                            self.setIcon(self._brand_icon())
                            self.setIconSize(QSize(28, 28))
                            self._fetch_user()

                        def _refresh_icon(self):
                            """未登录用品牌图标；已登录只认当前 headurl 对应的头像。"""
                            try:
                                if not self.root.githubAPI.hasToken():
                                    self._avatar_url = None
                                    self.setIcon(self._brand_icon())
                                    self.setIconSize(QSize(28, 28))
                                    return

                                user = self.root.settings["github"].get("user") or {}
                                url = user.get("headurl")
                                if not url:
                                    self.setIcon(self._brand_icon())
                                    self.setIconSize(QSize(28, 28))
                                    self._fetch_user()
                                    return
                                self._show_avatar(url)
                            except Exception:
                                self.setIcon(self._brand_icon())
                                self.setIconSize(QSize(28, 28))

                        def _show_avatar(self, url):
                            if self._avatar_url == url:
                                return
                            cache = self._avatar_cache()
                            marker = cache + ".url"
                            try:
                                with open(marker, "r", encoding="utf-8") as f:
                                    cached_url = f.read().strip()
                            except Exception:
                                cached_url = ""
                            if cached_url == url and os.path.isfile(cache):
                                pix = QPixmap(cache)
                                if not pix.isNull():
                                    self._apply_avatar_pixmap(pix, url)
                            # 和设置页一致：先显示缓存，但始终再拉一次最新头像。
                            self._fetch_avatar(url)

                        def _fetch_user(self):
                            if self._user_fetching or not self.root.githubAPI.hasToken():
                                return
                            self._user_fetching = True

                            generation = self._auth_generation

                            def _done(result):
                                self._user_fetching = False
                                if not isValid(self) or not self.root.githubAPI.hasToken():
                                    return
                                if generation != self._auth_generation:
                                    return
                                if not isinstance(result, tuple) or len(result) != 2:
                                    return
                                ok, data = result
                                if not ok:
                                    return
                                body = data.get("body", {}) if isinstance(data, dict) else {}
                                self.root.settings["github"]["user"] = {
                                    "name": body.get("login"),
                                    "headurl": body.get("avatar_url"),
                                }
                                events.saveSettings()
                                self._refresh_icon()

                            QThTimer.task(
                                0, lambda e: self.root.githubAPI.getUser(),
                                result_callback=_done, dedicated=True)

                        def _fetch_avatar(self, url):
                            if self._avatar_fetching_url == url:
                                return
                            self._avatar_fetching_url = url

                            def _fetch(event=None):
                                try:
                                    sess = getattr(self.root.githubAPI, "_session", None)
                                    if sess is not None:
                                        resp = sess.get(url, timeout=10)
                                    else:
                                        import requests as _req
                                        resp = _req.get(url, timeout=10)
                                    if resp.status_code == 200:
                                        return resp.content
                                except Exception:
                                    pass
                                return None

                            def _done(data):
                                self._avatar_fetching_url = None
                                if not isinstance(data, (bytes, bytearray, memoryview)) or not data:
                                    return
                                if not isValid(self) or not self.root.githubAPI.hasToken():
                                    return
                                user = self.root.settings["github"].get("user") or {}
                                if user.get("headurl") != url:
                                    return
                                pix = QPixmap()
                                if not pix.loadFromData(data):
                                    return
                                cache = self._avatar_cache()
                                try:
                                    with open(cache, "wb") as f:
                                        f.write(data)
                                    with open(cache + ".url", "w", encoding="utf-8") as f:
                                        f.write(url)
                                except Exception:
                                    pass
                                self._apply_avatar_pixmap(pix, url)

                            QThTimer.task(0, _fetch, result_callback=_done, dedicated=True)

                        def _apply_avatar_pixmap(self, pix, url):
                            size = 28
                            scaled = pix.scaled(size, size, Qt.KeepAspectRatioByExpanding,
                                                Qt.SmoothTransformation)
                            round_pix = QPixmap(size, size)
                            round_pix.fill(Qt.transparent)
                            painter = QPainter(round_pix)
                            painter.setRenderHint(QPainter.Antialiasing)
                            path = QPainterPath()
                            path.addEllipse(0, 0, size, size)
                            painter.setClipPath(path)
                            painter.drawPixmap((size - scaled.width()) // 2,
                                               (size - scaled.height()) // 2, scaled)
                            painter.end()
                            icon = QIcon(round_pix)
                            if icon.isNull():
                                self.setIcon(self._brand_icon())
                            else:
                                self._avatar_url = url
                                self.setIcon(icon)
                            self.setIconSize(QSize(size, size))

                        def _update_tooltip(self):
                            """仅更新 tooltip 文本，不触发网络请求。"""
                            has_auth = self.root.githubAPI.hasToken()
                            live_rate = self.root.githubAPI.rate
                            rate = self.root.settings["github"]["rate"]

                            def _fmt_reset(entry):
                                r = entry.get("reset", [])
                                if len(r) == 6:
                                    return f"{r[3]:02d}:{r[4]:02d}:{r[5]:02d}"
                                return "-"

                            def _get(entry, key, fallback_entry=None):
                                v = entry.get(key)
                                if v is not None and v != []:
                                    return v
                                if fallback_entry is not None:
                                    v = fallback_entry.get(key)
                                    if v is not None and v != []:
                                        return v
                                return None

                            core_rem = _get(rate["core"], "remaining", live_rate["core"])
                            search_rem = _get(rate["search"], "remaining", live_rate["search"])
                            core_reset = _fmt_reset(
                                rate["core"] if rate["core"].get("reset") else live_rate["core"]
                            )
                            search_reset = _fmt_reset(
                                rate["search"] if rate["search"].get("reset") else live_rate["search"]
                            )

                            if self.root.settings["github"]["useful"] is False:
                                key = "core.github.token.error"
                            elif not has_auth:
                                key = "core.github.token.none"
                            else:
                                key = "core.github.token"
                            #   $1=通用剩余 $2=通用刷新 $3=搜索剩余 $4=搜索刷新（与文案顺序一致）
                            self.setToolTip(str(t(
                                self.root.langer.get(key),
                                core_rem, core_reset, search_rem, search_reset
                            )))

                        def _maybe_fetch_rate(self):
                            """hover 时数据缺失才触发一次 checkToken（防抖 2s）。"""
                            if self._hover_pending:
                                return
                            live = self.root.githubAPI.rate
                            core_rem = live["core"].get("remaining")
                            search_rem = live["search"].get("remaining")
                            if core_rem is not None and search_rem is not None:
                                return
                            self._hover_pending = True
                            QThTimer.task(0, lambda e: self.root.githubAPI.checkToken(), dedicated=True)
                            # 2 秒后允许下次 hover 触发
                            QTimer.singleShot(2000, lambda: setattr(self, '_hover_pending', False))

                        def enterEvent(self, event):
                            super().enterEvent(event)
                            self._update_tooltip()
                            if self.root.githubAPI.hasToken():
                                self._maybe_fetch_rate()

                    class DlList(QPushButton):
                        def __init__(self, parent=None, root=None):
                            super().__init__()
                            self.parent = parent
                            self.root = root
                            self.init_ui()
                            events.lazy_theme(self, self.lighting)
                            self.shown = True
                            self.hide()
                            self._active_state = None
                            self._dl_timer = QThTimer.taskP(
                                1000, self._check_state, [lambda v: self._apply_visible(v)]
                            )
                            self.destroyed.connect(self._stop_dl_timer)
                            self.clicked.connect(self._on_click)

                        def _on_click(self):
                            """打开下载列表浮层。

                            页面本身在 pages/dlList.py 里按 core.overlays 登记；
                            这里只发个请求，把**自己**当 parent 交出去 —— 本页靠
                            parent.shown / update_shown 反过来告诉这颗图标「列表开着，
                            先别藏」。那是两者之间仅有的约定。
                            """
                            open_overlay("core.dlList", self)

                        def _check_state(self, event):
                            """子线程：读取任务表，与本地状态比对，变化才 emit。

                            已点取消、但线程还卡在网络请求里的任务不算「在下载」：
                            它们已经从列表消失，图标还亮着会让人以为没取消掉。
                            """
                            cur = any(not getattr(t, "_is_cancelled", False)
                                      for t in QDownloader.get_active_tasks().values())
                            if cur != self._active_state:
                                self._active_state = cur
                                event.lambdas[0].emit(cur)

                        def _apply_visible(self, visible):
                            """主线程：仅状态变化时被调用，更新 UI。"""
                            try:
                                self.setVisible(visible and self.shown)
                            except Exception:
                                pass

                        def update_shown(self):
                            """shown 变化（DlListPage 打开/关闭）后立即刷新，不等下一个周期。"""
                            try:
                                self.setVisible(self._active_state and self.shown)
                            except Exception:
                                pass

                        def _stop_dl_timer(self):
                            # 自身销毁时停掉周期任务，避免对已删除对象回调
                            try:
                                timer = getattr(self, "_dl_timer", None)
                                if timer is not None:
                                    timer.destroy()
                                    self._dl_timer = None
                            except Exception:
                                pass

                        def init_ui(self):
                            self.setFixedSize(30,30)
                            self.setAttribute(Qt.WA_StyledBackground, False)
                            self.setStyleSheet("QPushButton {border-radius: 15px;}")

                        def lighting(self, light):
                            self.setIcon(QIcon(change_color(getPath(ACT_DL_LIST),theme_icon(light, strong=True))))
                            self.setIconSize(QSize(30,30))

                    class TriBtn(QPushButton):
                        def __init__(self, logo: list, parent=None, root=None):
                            super().__init__()
                            self.parent = parent
                            self.root = root
                            self.logo_ = logo
                            self.setLogo_ = 0
                            self.init_ui()
                            events.lazy_theme(self, self.lighting)

                        def init_ui(self):
                            self.setFixedSize(30,30)
                            self.setAttribute(Qt.WA_StyledBackground, False)
                            self.setProperty("wid", "btn-tool")

                        def setLogo(self, l):
                            self.setLogo_ = l
                            self.lighting(self.root.settings["theme"])

                        def lighting(self, light: bool):
                            color = theme_icon(light)
                            logo = change_color(self.logo_[self.setLogo_], color)
                            pixmap = QIcon(logo.pixmap(48,48))

                            self.setIcon(pixmap)

                class TLine(QWidget):
                    def __init__(self, parent=None, root=None):
                        super().__init__()
                        self.parent = parent
                        self.root = root
                        self.init_ui()
                        self.init_wid()

                    def init_ui(self):
                        self.setProperty("wid", "line")
                        self.setFixedHeight(1)
                        self.setAttribute(Qt.WA_StyledBackground, True)

                    def init_wid(self):
                        pass

                class Main(QWidget):
                    def __init__(self, parent=None, root=None, nav=None):
                        super().__init__()
                        self.parent = parent
                        self.root = root
                        self.nav = nav          # 左栏导航按钮组，由 Window 注入
                        self.pages = []         # 建好的页面，与 btns 一一对应
                        self.btns = []          # 对应的左栏按钮（内置页面上 pages[i].btn 也是它；
                                                # 插件页没有 btn 属性，按钮只归装配方管）
                        self._page_keys = {}    # core.pages 的 key -> (page, btn)，对账用
                        self.init_wid()
                        default = self.default_page or (self.pages[0] if self.pages else None)
                        if default is not None:
                            default_btn = self._page_btn(default)
                            if default_btn is not None:
                                default_btn.click()
                            else:
                                self._apply_page(default)

                    def init_wid(self):
                        self.layout = QHBoxLayout(self)
                        self.layout.setContentsMargins(0, 0, 0, 0)
                        self.layout.setSpacing(0)
                        self.layout.setAlignment(Qt.AlignTop)

                        self.left = self.Left_(self,self.root)
                        self.layout.addWidget(self.left,0)
                        self.main = self.Main_(self,self.root)
                        self.layout.addWidget(self.main,1)
                        self.right = self.Right_(self,self.root)
                        self.layout.addWidget(self.right,0)

                        registry.declare("core/shell", registrant="core",
                                         fields=("init",),
                                         required=("init",),
                                         built=("obj",),
                                         doc="宿主体（三栏页容器）：left / main / right")
                        registry.provide("core.shell", "core.shell.workspace", self)

                        self.default_page = None
                        self.sync_pages()

                        events.on("plugins_changed", self.sync_pages)

                    @staticmethod
                    def _page_sig(e):
                        """一条页面条目的身份：决定「这一页长什么样」的那几个字段。

                        只比 key 是不够的：条目可以被别家 set 顶掉、顶的人走了再回退
                        （见 registry 的覆盖记录），这时 key 没变而提供者换了 ——
                        照 key 对账会继续用着上一个提供者建的那一页。
                        """
                        return (e.init, e.get("title"), e.get("icon"))

                    def sync_pages(self):
                        """按 core.pages 对账：没建的补上、不在表里的摘掉、换过提供者的重建。

                        为什么是对账而不是整体重建：整体重建会把所有页面的状态
                        （滚动位置、正在走的任务、控制台内容）一起清掉，而且每次
                        插件变动都重建一遍内置页很浪费。对账只动变化的那几个。
                        """
                        want = registry.entries("core.pages")
                        keys = [e.key for e in want]
                        sigs = {e.key: self._page_sig(e) for e in want}

                        for key in [k for k in self._page_keys if k not in keys]:
                            self._drop_page(key)
                        for key, built in list(self._page_keys.items()):
                            if built[2] != sigs[key]:
                                self._drop_page(key)

                        # 再补：按注册表顺序插到该在的位置
                        for index, e in enumerate(want):
                            if e.key not in self._page_keys:
                                self._build_page(e, index)

                        # 默认页跟着注册表走
                        self.default_page = next(
                            (self._page_keys[e.key][0] for e in want if e.get("default")),
                            None)

                    def _build_page(self, e, index):
                        """建一页并插到 index（左栏按钮、三栏控件、注册表产物一起）。"""
                        btn = self.nav.add_btn(e.title, e.get("icon"))
                        page = e.init(Box(parent=self, entry=e, btn=btn))
                        self.pages.insert(index, page)
                        self.btns.insert(index, btn)
                        self._page_keys[e.key] = (page, btn, self._page_sig(e))
                        if (not callable(getattr(page, "changePage", None))
                                and getattr(page, "main", None) is None):
                            self.main.addWidget(page)
                        btn.clicked.connect(lambda _=False, p=page: self._apply_page(p))
                        setattr(self, e.name, page)
                        # 页面与配套按钮在注册表里有唯一出处，后续按 key 就能取到
                        registry.bind("core.pages", e.key, main=page, btn=btn)
                        return page

                    def _page_btn(self, page):
                        """页面 -> 左栏按钮（对账表里存着，不用页面自己反过来找）。"""
                        for built, btn, _sig in self._page_keys.values():
                            if built is page:
                                return btn
                        return None

                    def _apply_page(self, page):
                        """把某一页摆到界面上（按钮的点击也走这里）。

                        页面的能力只有两种协议：
                          - 有 changePage()：三栏页（内置页 / 插件自实现），
                            它自己负责把 left/main/right 切到当前；
                          - 没有：就是一张普通控件，装配方已经把它放进主栏栈，
                            这里切主栏即可，左右两栏保持不动。
                        """
                        change = getattr(page, "changePage", None)
                        if callable(change):
                            change()
                            return
                        self.main.setCurrentWidget(page)

                    def _drop_page(self, key):
                        """拆一页：三栏控件、左栏按钮、挂在本容器上的属性一起摘。

                        注册表那边不用管 —— 条目已经先被摘掉 / 换掉了，
                        所以这里拿不到（也不需要）Entry。
                        """
                        page, btn = self._page_keys.pop(key)[:2]
                        # 三栏页有 main；整页控件就是它自己（见 _build_page）
                        main_wid = getattr(page, "main", None)
                        if main_wid is None and not callable(getattr(page, "changePage", None)):
                            main_wid = page
                        was_current = main_wid is not None and self.main.currentWidget() is main_wid

                        for stack, wid in ((self.left, getattr(page, "left", None)),
                                           (self.main, main_wid),
                                           (self.right, getattr(page, "right", None))):
                            if wid is None:
                                continue
                            stack.removeWidget(wid)
                            wid.deleteLater()
                        self.nav.remove_btn(btn)
                        if page in self.pages:
                            self.pages.remove(page)
                        if btn in self.btns:
                            self.btns.remove(btn)

                        # setattr(self, e.name, page) 挂上去的那个属性也要摘
                        attr = key.replace("/", ".").rpartition(".")[2]
                        if getattr(self, attr, None) is page:
                            delattr(self, attr)

                        # 当前页被拆了：切到还在的第一页，别停在一个已经删掉的控件上
                        if was_current and self.pages:
                            fallback = self.pages[0]
                            fallback_btn = self._page_btn(fallback)
                            if fallback_btn is not None:
                                fallback_btn.click()
                            else:
                                self._apply_page(fallback)

                    class Left_(QStackedWidget):
                        def __init__(self, parent=None, root=None):
                            super().__init__(parent)
                            self.parent = parent
                            self.root = root


                    class Main_(QStackedWidget):
                        def __init__(self, parent=None, root=None):
                            super().__init__(parent)
                            self.parent = parent
                            self.root = root

                    class Right_(QStackedWidget):
                        def __init__(self,parent=None, root=None):
                            super().__init__(parent)
                            self.parent = parent
                            self.root = root

        class Tray(QSystemTrayIcon):
            def __init__(self, parent=None, root=None):
                super().__init__()
                self.parent = parent
                self.root = root
                self.theme = None
                self.init_ui()
                self.init_wid()
                self.activated.connect(self.on_tray_activated)
                self.root.logger.info(self.root.langer.get("core.log.info.trayLoad"))

            def on_tray_activated(self, reason):
                if reason == QSystemTrayIcon.ActivationReason.Trigger:
                    self.root.logger.debug("Tray clicked by L-mouse button")
                    self.root.window.restore_from_tray()

            def init_ui(self):
                self.setToolTip("Book Mdt Launcher")
                if not QSystemTrayIcon.isSystemTrayAvailable():
                    self.root.logger.warning(
                        self.root.langer.get("core.log.warning.trayUnavailable"))
                self.setIcon_()

            def init_wid(self):
                self.menu = QMenu()

                self.menu_title = QAction("Book Mdt Launcher", self)
                self.menu_title.triggered.connect(lambda: QTimer.singleShot(0, self.root.window.restore_from_tray))
                self.menu.addAction(self.menu_title)

                self.menu.addSeparator()  # 添加分隔线

                self._plugin_actions = []
                self._plugin_sep = self.menu.addSeparator()

                self.menu_close = QAction("", self)
                self.menu_close.triggered.connect(QApplication.quit)
                self.menu.addAction(self.menu_close)

                self.reload_plugin_items()
                self.langing()
                self.setContextMenu(self.menu)
                self.show()
                # singleShot 只传一个临时 bound method，实测有时不落地；用
                # Tray 自己持有的 QTimer，保证 1.5s 后一定检查一次注册结果。
                self._tray_timer = QTimer(self)
                self._tray_timer.setSingleShot(True)
                self._tray_timer.timeout.connect(self._check_tray)
                self._tray_timer.start(1500)

            def _check_tray(self):
                hwnd, rect, hr = self.root.winreg.tray_icon_rect()
                if hr == 0 and rect is not None:
                    self.root.logger.info(t(
                        self.root.langer.get("core.log.info.trayRegistered"),
                        f"0x{hwnd:X}", str(rect)))
                    return
                self.root.logger.warning(t(
                    self.root.langer.get("core.log.warning.trayRegisterFailed"),
                    f"0x{hwnd:X}", f"0x{hr & 0xFFFFFFFF:08X}"))

            def reload_plugin_items(self):
                """按 core.tray.menu 重建扩展项。

                插在「关闭」之前；没有扩展项时兜底那条分隔线自己藏起来，
                免得菜单里留一条孤零零的横线。
                """
                for act, _e in self._plugin_actions:
                    self.menu.removeAction(act)
                    act.deleteLater()
                self._plugin_actions = []
                for e in registry.entries("core.tray.menu"):
                    act = e.init(Box(parent=self, entry=e))
                    self.menu.insertAction(self.menu_close, act)
                    self._plugin_actions.append((act, e))
                self._plugin_sep.setVisible(bool(self._plugin_actions))
                self.langing()

            def langing(self):
                self.menu_close.setText(self.root.langer.get("core.text.close"))
                for act, e in getattr(self, "_plugin_actions", ()):
                    act.setText(self.root.langer.get(e.title))

            def setIcon_(self):
                """根据系统主题设置托盘图标"""
                theme = "light" if self.root.winreg.taskbar_theme() == "dark" else "dark"
                if self.theme != theme:
                    self.theme = theme
                    icon_path = getPath(ICON_APP_LIGHT if theme == "light" else ICON_APP_DARK)

                    # 检查文件是否存在，防止路径错误导致无图标
                    if not os.path.exists(icon_path):
                        self.root.logger.warning(t(self.root.langer.get("core.log.warning.trayIconPath"), icon_path))

                    icon = QIcon(icon_path)
                    self.setIcon(icon)
                    if hasattr(self, "menu") and not self.isVisible():
                        self.show()
                    self.root.logger.info(t(self.root.langer.get("core.log.info.trayTheme"), "light" if theme == "light" else "dark"))

        class Winreg():
            def __init__(self, parent=None, root=None):
                self.parent = parent
                self.root = root

            def display_language(self):
                try:
                    dll = ctypes.windll.kernel32
                    langId = dll.GetUserDefaultUILanguage()
                    langStr = locale.windows_locale.get(langId)
                    if langStr:
                        return langStr.replace("_", "-")
                except Exception as e:
                    self.root.logger.error(f"Failed to get language, using en-US: {e}")
                return "en-US"

            def taskbar_theme(self):
                """
                获取 Windows 系统外壳主题颜色 (light/dark)
                """
                try:
                    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                        r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
                    value, _ = winreg.QueryValueEx(key, "SystemUsesLightTheme")
                    return "light" if value == 1 else "dark"
                except Exception as e:
                    self.root.logger.warning(f"Failed to get system theme: {e}")
                    return "light"

            def tray_icon_rect(self):
                """查 shell 里本进程托盘图标的矩形，返回 (hwnd, rect, hr)。

                QSystemTrayIcon 不暴露 Shell_NotifyIcon 的返回值；没注册成功时
                它照样 isVisible() == True，所以只能拿 Shell_NotifyIconGetRect
                反查。Win32 结构统一放在这里，Tray 只消费结果。
                """
                wintypes = ctypes.wintypes
                user32 = ctypes.WinDLL("user32")
                shell = ctypes.WinDLL("shell32")

                class GUID(ctypes.Structure):
                    _fields_ = [("d1", wintypes.DWORD), ("d2", wintypes.WORD),
                                ("d3", wintypes.WORD), ("d4", ctypes.c_ubyte * 8)]

                class NID(ctypes.Structure):
                    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND),
                                ("uID", wintypes.UINT), ("guidItem", GUID)]

                class RECT(ctypes.Structure):
                    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

                hwnds = []
                pid = os.getpid()
                CB = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

                def visit(hwnd, _lparam):
                    proc_id = wintypes.DWORD()
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(proc_id))
                    if proc_id.value == pid:
                        name = ctypes.create_unicode_buffer(256)
                        user32.GetClassNameW(hwnd, name, 256)
                        if "Tray" in name.value:
                            hwnds.append(hwnd)
                    return True

                user32.EnumWindows(CB(visit), 0)
                if not hwnds:
                    # E_FAIL：没有托盘消息窗口，和 GetRect 失败一样按失败上报
                    return 0, None, -2147467259

                shell.Shell_NotifyIconGetRect.argtypes = [
                    ctypes.POINTER(NID), ctypes.POINTER(RECT)]
                shell.Shell_NotifyIconGetRect.restype = ctypes.c_long
                last_hr = 0
                for hwnd in hwnds:
                    nid = NID()
                    nid.cbSize = ctypes.sizeof(NID)
                    nid.hWnd = hwnd
                    nid.uID = 0
                    rect = RECT()
                    hr = shell.Shell_NotifyIconGetRect(
                        ctypes.byref(nid), ctypes.byref(rect))
                    last_hr = hr
                    if hr == 0:
                        return hwnd, (rect.left, rect.top, rect.right, rect.bottom), 0
                return 0, None, last_hr

    if __name__ == "__main__":
        socket = QLocalSocket()
        socket.connectToServer("BookMdtLauncherMI")

        if socket.waitForConnected(200):
            socket.write(b"MAINWINSHOW")
            socket.flush()
            socket.waitForBytesWritten(300)
            socket.disconnectFromServer()
            sys.exit(0)
        else:
            socket.deleteLater()

            main = Main(app)
            # --no-open：启动后不弹出窗口（后台/托盘运行，点托盘图标再显示）
            if "--no-open" not in sys.argv[1:]:
                main.window.show()
            code = app.exec()
            try:
                sys.stdout.flush()
                sys.stderr.flush()
            except Exception:
                pass
            # 不要让进程在 Qt/shiboken 仍加载时被 os._exit 强制终止：
            # Windows 会进入 DLL detach，PySide6 的 shiboken6 曾在这里崩溃。
            # 正常退出让 Python/Qt 自己完成清理；aboutToQuit 已停掉后台线程。
            sys.exit(code)


except Exception as e:
    err_msg = _safe_fmt_exc(e)
    print(err_msg)
    _report_startup_error(err_msg)
    # 出错分支同样强制退出，避免残留线程导致挂起/崩溃弹窗
    os._exit(1)
