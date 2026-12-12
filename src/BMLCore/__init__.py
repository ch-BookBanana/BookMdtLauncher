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

插件 API 门面 —— 插件作者只需要认识这一个名字。

一个插件长这样：

    from BMLCore import BMLPlugin, registrar

    class Hello(BMLPlugin):
        id = "you_hello"              # 标识符，建议带作者名；同时是注册表命名空间
        name = "Hello"

        @registrar("core/pages").add("page", title="you_hello.page")
        def page(self, ctx):
            return MyPage(ctx.parent)

为什么中间要有这一层
--------------------
插件一旦 import 到内部模块（src.utils.events、src.utils.registry、main.py…），
内部一重构插件就全断 —— 而内部一定还会接着重构（看看这个分支里搬过多少东西）。
BMLCore 是**承诺稳定**的那一层：里面怎么挪都行，这层的名字与签名尽量不动；
真要动就抬 API_VERSION，加载器按插件声明的 api 范围决定收不收。

只放「插件真的会用到」的东西
----------------------------
门面越薄越守得住：塞进来的每个名字都是一份长期承诺。所以宁可少放、以后再补，
也不要先图方便把内部结构一股脑转出来。现在有这几样：

    API_VERSION  宿主 API 版本（插件按它声明自己兼容的范围；semver）
    Plugin       插件基类（元信息 + 生命周期 + 便捷动作 + 能力句柄）
    BMLPlugin    再加上 settings 视图与 workspace
    registrar    界面扩展点的登记语法：@registrar("core/pages").add(…)
                 （服务与值走 register(...)，两者不是同一件事）
    Widgets      现成控件（Bool / Combo / Title…，和内置界面同一套）
    events       事件总线（signals 全走它，插件间的通知都走它）
    registry     界面扩展点的仓储（一般用 registrar(...) 就够了，需要直连时再用）
    simple       把「签名是 (parent, root, title) 的控件类」变成 init 工厂
    getPath      取自己的资源（${plugin}/…），换 id、换安装位置都不用改代码
    Signal       PySide6 的 Signal 转一道手（插件模块内部自定义 Qt 信号时用；
                 插件间通信统一走 events/registrar("signals")）

另外三个「往宿主界面里伸」的动作挂在插件实例上，不占门面的名字：

    self.add_setting(...)   设置页加一项
    self.add_qss(...)       往全局样式表末尾追加 css（可只对某套主题生效）
    self.add_tray(...)      往系统托盘右键菜单加一项

插件设置不用单独记一个名字：它挂在插件实例上 —— self.settings["key"]，
落在宿主 settings.json 顶层自己那一格（见 utils/pluginSettings.py）。

边界提醒（写插件前务必分清）
----------------------------
通知 / 命令 → 走 events ✓
查询（要返回值）→ 用具名工具，别拿事件当函数调用 —— 信号是单向广播，
硬做请求-响应会让调用方挂在一个永远不返回的 emit 上。
"""

from PySide6.QtCore import Signal

from . import Widgets, registrar as _registrar_mod
from .Plugin import API_VERSION, BMLPlugin, Ctx, Plugin, Service
from ..utils.events import events
from ..utils.path_utils import getPath
from ..utils.registry import registry, simple


from . import btypes as _btypes  # noqa: E402


import inspect


def _is_method(fn):
    """类体里的方法（首参 self/cls）——这类装饰器要等 apply(plugin) 再连。"""
    try:
        params = list(inspect.signature(fn).parameters)
        return bool(params) and params[0] in ("self", "cls")
    except (TypeError, ValueError):
        return False


class _DualScope:
    """registrar(path) 的作用域：解析到**唯一**一个目标，解析不到就报错。

    两套存储各管一件事，这里按声明把它们分开，不靠 try/except 猜：

      * 服务与值（`core/log`、`core/theme.changed`、自己点上的东西）
            → btypes 点图（同目录 btypes.py）
      * 宿主界面扩展点（`core/pages`、`core/tray.menu` …）
            → registry（utils/registry.py；要构造控件、要覆盖栈、卸载后要按
              名字对账，那套机器都在那边）

    回退只在 registry **声明过**该接口时发生，否则抛 KeyError —— 路径写错要
    当场发现，不能表现成「点了没反应」。
    """

    _RUNTIME_ONLY = {"get", "info", "debug", "warning", "error", "entry"}

    def __init__(self, path):
        self.path = path

    # ── 解析 ──

    def _graph(self):
        return _btypes._resolve_dsl(self.path)

    def _ui_declared(self):
        """这个路径是不是界面扩展点仓储（registry）里声明过的接口。"""
        try:
            return bool(registry.declared(self.path))
        except Exception:
            return False

    def _unresolved(self, err):
        """两套存储都没有它 —— 给出能指路的错误。"""
        return KeyError(
            "registrar(%r) 解析不到：既不在 btypes 点图（服务与值），"
            "也不是 registry 里声明过的界面扩展点。界面扩展点要先在 "
            "utils/pages/builtin.py 里 declare；服务/值请用 register(\"路径\")。"
            "原始错误：%s: %s" % (self.path, type(err).__name__, err))

    # ── 装饰器 / 运行期动词 ──

    def connect(self, callback=None, silent=False):
        if callback is not None:
            raise TypeError(
                'registrar(...).connect() 只用于装饰器；运行期请用 '
                'register("路径").connect(callback, silent=…)')

        def deco(fn):
            # 类体里的方法：类还没实例化，先挂标记，apply(plugin) 时再连
            if _is_method(fn):
                return _registrar_mod.Scope(self.path).connect(silent=silent)(fn)
            try:
                target, _name = self._graph()
            except Exception as err:
                if not self._ui_declared():
                    raise self._unresolved(err) from err
                return _registrar_mod.registrar(self.path).connect(
                    fn, silent=silent)
            _btypes._connect_silent(target, fn, silent, _btypes._current_owner())
            return fn

        return deco

    def emit(self, *args):
        try:
            target, _name = self._graph()
        except Exception as err:
            if not self._ui_declared():
                raise self._unresolved(err) from err
            return _registrar_mod.registrar(self.path).emit(*args)
        target.emit(*args)
        return None

    def __getattr__(self, item):
        if item.startswith("__") and item.endswith("__"):
            # copy / pickle / inspect 会探这些：别让它们撞成 KeyError
            raise AttributeError(item)
        if item in self._RUNTIME_ONLY:
            raise AttributeError(
                'registrar(...) 只用于声明/装饰器；运行期请用 register("路径").'
                + item + "()")
        try:
            target, _name = self._graph()
        except Exception as err:
            if not self._ui_declared():
                raise self._unresolved(err) from err
            return getattr(_registrar_mod.registrar(self.path), item)
        return getattr(target, item)


class _Registrar:
    """`registrar` 既当模块（registrar.apply / registrar.collect…），又当工厂。"""

    def __call__(self, path):
        return _DualScope(path)

    def __getattr__(self, name):
        return getattr(_registrar_mod, name)


registrar = _Registrar()

from .btypes import BPoint, BSignal, BType, BTypes, BValue  # noqa: E402
from .btypes import register  # noqa: E402

__all__ = ["API_VERSION", "Plugin", "BMLPlugin", "Ctx", "Service", "registrar",
           "register", "Widgets", "events", "registry", "simple",
           "getPath", "Signal",
           "BTypes", "BType", "BPoint", "BSignal", "BValue"]
