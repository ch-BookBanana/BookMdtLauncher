# 参与开发

本文档面向希望构建、调试或为 Book MDT Launcher（BML）提交代码的开发者。普通用户请看 [README](README.md)。

## 项目结构

```
BookMDTLauncher/
├── main.py                     # 主程序：Main / Window / Tray / Winreg
├── nuitka.cmd                  # Nuitka 打包脚本（当前使用）
├── pyinstaller.cmd             # PyInstaller 打包脚本（备用）
├── docs/plugin/                # 插件开发文档
└── src/
    ├── BMLCore/                # 插件 API 门面（插件只认这一个入口）
    │   ├── __init__.py         # 导出 Plugin / Widgets / events / registry / Signal 等
    │   ├── Plugin.py           # Plugin / BMLPlugin 基类、Ctx、Service
    │   ├── registrar.py        # 注册装饰器族：page / setting / tray / on / on_ready
    │   └── Widgets.py          # 现成控件（与内置界面同一套）
    ├── assets/                 # 图标资源
    │                           #   actions / backg / brands / buttons / editor / files
    │                           #   icons / mindustry / nav / tribtns
    ├── lang/                   # 语言翻译（zh-CN / zh-TW / en-US / ja-JP / ko-KR / lzh）
    ├── resources/styles/       # 主题样式（dark.qss / light.qss）
    └── utils/                  # 核心工具模块
        ├── settings.py         # L0：设置 schema、读写、合并、变更通知
        ├── logger.py           # L0：日志（按时间戳留存，自动清理）
        ├── langer.py           # L0：语言服务（三级回退，支持插件语言包）
        ├── theme.py            # L0：当前主题 + 调色板入口（core/theme）
        ├── palette.py          # L0：从两份 qss 的 <colors> 块读色
        ├── resources.py        # L0：内置资源路径表
        ├── path_utils.py       # L0：多环境（开发 / PyInstaller / Nuitka）路径解析
        ├── utils.py            # L0：通用工具：翻译取用、图标改色、Markdown 渲染
        ├── events.py           # L1：事件总线（模块级单例，宿主与插件共用）
        ├── registry.py         # L1：扩展点注册中心（声明 / 登记 / 覆盖 / 回退）
        ├── mdtManager.py       # L1：游戏副本扫描、版本解析、实例增删改名
        ├── mdtLauncher.py      # L1：游戏进程启动器（QProcess）
        ├── mdtLocker.py        # L1：游戏实例锁：运行期间禁止改名 / 删除实例
        ├── mdtServer.py        # L1：Mindustry 服务器 UDP 查询（预留，尚未接入界面）
        ├── javaManager.py      # L1：本地 Java 发现与校验（PATH / 常见目录 / 注册表）
        ├── javaDownload.py     # L1：Java 自动下载 / 解压（国内镜像多源竞速）
        ├── QDownloader.py      # L1：多线程断点续传下载器
        ├── gameDownload.py     # 游戏任务的创建、恢复、校验与实例元数据写入
        ├── qthtimer.py         # L1：跨线程定时器框架
        ├── pluginLoader.py     # L2：插件发现 / 加载 / 卸载 / 失败停用
        ├── pluginSettings.py   # L2：插件设置命名空间视图
        ├── options/            # L3：可复用的界面单元（不自插布局，由页面的 add() 挂载）
        │   ├── _init.py        # 公共导入：Qt 控件、getPath、change_color、bus 的汇总出口
        │   ├── items.py        # Bool/Slider/DropBtnCombo/Combo
        │   ├── navBtn.py       # 左栏导航按钮（设置页与游戏管理共用）
        │   ├── scrolls.py      # Scroll：自带浮条的滚动区（横/竖、可选拖动）
        │   ├── sections.py     # Section：设置页的分组容器
        │   └── texts.py        # Title/Line
        ├── api/                # 网络 API 封装
        │   ├── githubAPI.py         # GitHub REST API 封装
        │   ├── wayzer_mapAPI.py     # WayZer 地图站 (www.mindustry.top) API（预留）
        │   └── stng_blueprintAPI.py # STNG 蓝图工坊 (www.stng.pw) API（预留）
        ├── on_start/           # 启动期流程编排
        │   ├── startup.py      # 注册入口
        │   ├── java.py         # Java 检测 / 下载 / 解压流程
        │   └── game.py         # 启动时查找未完成的游戏任务
        └── pages/              # 页面层（三栏框架：Leftw / Mainw / Rightw / Page）
            ├── _init.py        # 页面基类、三栏容器、open_overlay
            ├── builtin.py      # 内置扩展点契约声明 + 各页面 register() 调用
            ├── start.py        # 启动页
            ├── download.py     # 下载页
            ├── game.py         # 游戏页（占位）
            ├── setting.py      # 设置页：Setting（左栏 Left、右栏 Main）及其子页 Launcher
            ├── downloads/
            │   ├── game.py     # 从注册表构建下载来源页签
            │   └── sources/    # 下载源模板与各仓库的版本分类规则
            ├── Modal/          # 叠加层（盖在窗口上、带遮罩居中）
            │   ├── _init.py    # 叠加层容器
            │   └── githubSetting.py  # GitHub 设置页
            └── Stack/          # 浮层栈（整页导航，一页压一页）
                ├── _init.py    # 浮层栈容器
                ├── dlList.py   # 下载列表
                └── gameManager.py  # 游戏管理
```

## 离线回归测试

在项目根目录用 Python 3.13 运行。下面的命令适用于 Windows cmd，建议使用 python.org 的解释器创建独立环境。

```cmd
python -m venv .venv
.venv\Scripts\python -m pip install PySide6-Essentials requests markdown hjson
.venv\Scripts\python -X utf8 -B -m unittest discover -s tests -v
```

依赖安装完成后，测试使用项目内的临时目录和模拟 HTTP 响应。分片写入、Qt 下载线程、实例包读写和设置迁移实际执行，不需要 GitHub Token 或游戏存档。

## 扩展下载来源

1. 在 `src/utils/pages/downloads/sources/` 新增模块。参照 `origin.py`，继承 `Template`，使用 `@registrar("core/download.sources").add("来源名")` 注册。内置模块在同目录 `__init__.py` 中按显示顺序导入。
2. 设置 `title_key`、`iconPath`、`releaseRepo` 和独立的 `cache_name`。实现 `classify(release)` 返回包含 `class`、`name`、`time`、`gameLinear` 和 `assets` 的字典。没有可展示的版本时可以让 `class` 为 `None`。通过 `_on_data_changed()` 更新列表。
3. 默认增量查询取 50 条，可在类上覆盖 `page_size`。全量查询每页 100 条，遇到短页即停止，最多 10 页。`cache_categories = {"alpha"}` 可以只缓存指定分类，其他分类仍在本次查询中展示。`fetch_intro = False` 可关闭仓库介绍请求。
4. `release_assets()` 和 `client_url()` 负责整理 GitHub 附件和选择桌面 JAR。特殊命名规则可以在子类覆盖。三个下载入口共用 `src/utils/gameDownload.py`，来源页面无需保存下载线程或自行清除 `downloading.json`。

插件通过 `registry.set` 覆盖已有条目时要提供全部必填字段。修改自己已登记的部分字段可用 `registry.update`。插件的设置桶通过 `settings.bucket(id)` 读取，宿主同名键仍通过 `settings[key]` 访问。

## 构建

项目使用 Python 3.13 + PySide6，通过 **Nuitka** 打包为单文件 exe。

### 环境要求

| 项 | 要求 |
| --- | --- |
| Python | 3.13（推荐 python.org 安装版） |
| 依赖 | `python -m pip install nuitka` |
| C 编译器 | MSVC —— Visual Studio Build Tools，需勾选 C++ 工作负载 |

### 打包

```cmd
nuitka.cmd
```

> `nuitka.cmd` 中的 `set PYTHON=` 指向作者本机的解释器路径，请改为你自己的 Python，或直接改成 `python`（已在 PATH 中时）。

等价于：

```cmd
python -m nuitka ^
  --onefile ^
  --enable-plugin=pyside6 ^
  --include-qt-plugins=all ^
  --include-data-dir=src=src ^
  --windows-console-mode=attach ^
  --msvc=latest ^
  --output-filename="Book Mindustry Launcher.exe" ^
  main.py
```

产物为单文件 `Book Mindustry Launcher.exe`；发布到 Release 时以 `BookMindustryLauncher.exe` 为名上传。

### ⚠️ 必须强制 MSVC，禁止 zig

`--msvc=latest` 是**强制**参数。Nuitka 不能可靠地自动探测 VS Build Tools——本机已装 VS 2026 Build Tools（MSVC 14.5），Nuitka 仍静默回退到 zig。

zig 不传 `-target` / `-mcpu`，默认按**构建机 CPU** 生成指令。同一份源码：

| 编译器 | exe 中的 AVX / AVX2 / FMA / BMI 指令数 |
| --- | --- |
| zig | 5089 |
| MSVC | 0（基线 x86-64） |

因此 zig 产物要求运行机器支持 AVX2。在没有 AVX2 的 CPU 上（Windows on ARM 的 x64 模拟、2011 年前的 Intel 等），解释器启动阶段即触发非法指令 `0xC000001D`，窗口尚未创建就报「已停止工作」。同样的字节在不同机器上结果不同，所以现象看起来像"挑机器"，实际是编译目标不同。

**发布前验收（必做）**：

```cmd
python nuitka_bisect\scan_isa.py "<exe 路径>"
```

必须输出 `AVX/AVX2/FMA  : 0`，否则不要发布。

核对某次构建实际使用的编译器：查看 `<name>.build\scons-report.txt` 中的 `CC=`，应为 `cl.exe`，不能是 `ziglang\zig.exe`。

### 其他说明

- `--windows-console-mode=attach`：双击运行时无控制台窗口；从 cmd 启动则日志输出到该 cmd 窗口（cmd 不会等待进程结束）。调试时改用 `=force`，否则启动期的 traceback 会被静默丢弃。
- `--enable-plugin=pyside6` 自动收集 Qt 插件与 DLL；`--include-data-dir=src=src` 打包语言包、主题、图标等非代码资源（`.py` 按代码编译，不复制）。
- `BML/` 不参与打包，它是 exe 同目录下的运行时用户数据（settings.json、logs、下载缓存），由 `getPath()` 的「非 src 路径 → exe 目录」分支解析。
- 首次编译较慢，后续构建复用缓存。构建产物 `main.build/`、`main.dist/`、`main.onefile-build/` 已加入 `.gitignore`。

> `pyinstaller.cmd` 保留作备用。历史版本 `V10000.01` 曾因 Nuitka 打包故障临时切回 PyInstaller（产物约 51 MB，Nuitka 约 26 MB），自 `v10000.02` 起已恢复 Nuitka。

## wid 命名

qss 用动态属性 `wid` 选控件，取值统一为**小写 kebab-case 的语义角色**：

`panel-alt` / `plain` / `line` / `shadow` / `title` / `text` / `btn` / `btn-text` /
`btn-tool` / `btn-check` / `input` / `image` / `console` / `progress` / `badge` /
`stack` / `slider`

- 改一个值要同时改 qss 与 `setProperty("wid", …)`；值里只用小写字母、数字、连字符；
- 按钮类走 `btn-*`（`btn-text` 是文字型/导航项，`btn-tool` 是标题栏图标钮），
  容器类走 `panel*` / `plain`，别再写 `lbtn` / `tbtn` / `color2` 这种缩写；
- `wid_` 是给内联 `setStyleSheet` 用的**作用域属性**：选择器写成
  `QWidget[wid_="名字"]{…}`，这条样式只命中这个控件，不会顺着父级/自身的级联
  染到子控件上（子控件没有这个属性）；主题 qss 只认 `wid`，所以它同时也不吃主题规则；
- 新增角色前先找现成的变体；两份 qss 里的键集必须一致。

## 参与贡献

欢迎提交 Issue 与 Pull Request！

- 功能建议 / Bug 反馈：请在 [Issues](https://github.com/ch-BookBanana/BookMdtLauncher/issues) 中提出；
- 翻译补充：直接修改 `src/lang/` 下对应语言的 JSON 文件；
- 代码风格：模块职责清晰、保持 `src/utils/` 各模块独立可复用。

## 贡献者

| 资源 | 贡献者 | 来源 |
| --- | --- | --- |
| 原版游戏 | [Anuken](https://github.com/Anuken) | [GitHub](https://github.com/Anuken/Mindustry) |
| MindustryX | [wayzer](https://github.com/Way-zer) | [GitHub](https://github.com/TinyLake/MindustryX) |
| MindustryARC | [squi2rel](https://github.com/squi2rel) | [GitHub](https://github.com/squi2rel/MindustryARC) |
| Mindustry地图站(未集成) | [wayzer](https://github.com/Way-zer) | [Mindustry地图站](https://www.mindustry.top/) |
| STNG 蓝图工坊(未集成) | --- | [STNG 蓝图工坊](https://www.stng.pw/) |
