# 插件开发文档

> **怎么读**：每篇开头的 `>` 引用块 = 「容易踩的坑 / 和直觉不一样的地方」，
> 正文是正常说明。看不懂时优先信 `>` 里的内容。

这份文档分两部分：

- **[一.插件基础](一.插件基础/README.md)** —— 怎么写插件：清单、类型、注册、生命周期、设置、信号
  - [1.目录与清单](一.插件基础/1.%20目录与清单.md)
  - [2.类型系统](一.插件基础/2.%20类型系统.md)
  - [3.注册语法](一.插件基础/3.%20注册语法.md)
  - [4.生命周期](一.插件基础/4.%20生命周期.md)
  - [5.设置与存储](一.插件基础/5.%20设置与存储.md)
  - [6.信号与事件](一.插件基础/6.%20信号与事件.md)
  - [7.内置服务](一.插件基础/7.%20内置服务.md)
  - [8.加载失败与停用](一.插件基础/8.%20加载失败与停用.md)
- **[二.主程序扩展点](二.主程序扩展点/README.md)** —— 宿主提供哪些位置可以挂东西：接口/字段/约定
  - [1.页面](二.主程序扩展点/1.%20页面.md)
  - [2.浮层](二.主程序扩展点/2.%20浮层.md)
  - [3.设置页](二.主程序扩展点/3.%20设置页.md)
  - [4.下载页](二.主程序扩展点/4.%20下载页.md)
  - [5.游戏管理](二.主程序扩展点/5.%20游戏管理.md)
  - [6.内置信号](二.主程序扩展点/6.%20内置信号.md)
  - [7.托盘与样式](二.主程序扩展点/7.%20托盘与样式.md)

## 最小插件（30 行以内）

```
BML/plugins/hello/
├── data.hjson
└── main.py
```

```hjson
// data.hjson
{
  id: example_hello
  name: Hello
  version: 1.0.0
  api: 2.x
  entry: main.Hello
}
```

```python
# main.py
from BMLCore import BMLPlugin, register


class Hello(BMLPlugin):
    id = "example_hello"

    def __init__(self, host):
        super().__init__(host)
        me = register()                                # 自己的点
        parts = me.add("parts", type="core/point", entry="core/value")
        parts.add("greeting").set("你好")

    def on_ready(self):
        register("core/log").info("Hello 已加载")       # 内置服务
```

复制到 `BML/plugins/` 下、启动启动器即可加载。

## 推荐阅读路径

- **只想加一个页面/设置项/托盘项** → 先看[扩展点](二.主程序扩展点/README.md)对应那篇，再看[注册语法](一.插件基础/3.%20注册语法.md)
- **想写完整插件（依赖、设置、信号、资源）** → 从[目录与清单](一.插件基础/1.%20目录与清单.md)按顺序读
- **调试加载失败** → [加载失败与停用](一.插件基础/8.%20加载失败与停用.md)

## 接口约定

两套存储，分工固定：

| 你要放的 | 放哪儿 | 写法 |
| --- | --- | --- |
| 服务与值：日志、翻译、主题、设置、自己的点 | btypes 点图 | `register()` / `register("core/log")` |
| 宿主界面扩展点：页面、浮层、托盘、下载源、设置分组 | `registry`（`utils/registry.py`） | `@registrar("core/pages").add(...)` |

- 界面扩展点要构造控件、要覆盖栈、卸载后要按名字对账，那套机器在 `registry` 里；
  **`register()` 拿不到它们**，加页面请照[扩展点](二.主程序扩展点/README.md)的写法。
- `registrar(...)` 解析不到时**直接报错**，错误里写明该查 btypes 还是 `registry`。
- 主题 / 语言变化用 `@registrar("core/theme.changed").connect()` /
  `@registrar("core/lang.changed").connect()` 订阅；取色用 `core/theme`
  （角色名见[内置服务](一.插件基础/7.%20内置服务.md)）
