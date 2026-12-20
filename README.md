<div align="center">

# Book MDT Launcher

![License](https://img.shields.io/badge/License-GPLv3-blue.svg)
![Platform](https://img.shields.io/badge/Platform-Windows-blue)
![Language](https://img.shields.io/badge/Language-Python%20%2B%20PySide6-green)
[![Version](https://img.shields.io/badge/dynamic/xml?url=https%3A%2F%2Fgithub.com%2Fch-BookBanana%2FBookMdtLauncher%2Freleases.atom&query=%2F%2F*%5Blocal-name()%3D%27entry%27%5D%5B1%5D%2F*%5Blocal-name()%3D%27title%27%5D&label=Version&color=green)](https://github.com/ch-BookBanana/BookMdtLauncher/releases)
[![QQ群](https://img.shields.io/badge/QQ群-337396920-blue.svg)](https://qm.qq.com/q/JoZzCNH0SQ)

**基于 PySide6 的 Windows 桌面端 Mindustry 启动器**

</div>

---

## 简介

Book MDT Launcher（简称 **BML**）是一款面向 Windows 的 Mindustry 启动器，帮助玩家下载、管理游戏与模组，并管理存档数据。

> 项目处于快速构建迭代期，未来可能会出现部分兼容性问题，请理性使用

## 功能特性

- **多来源下载**：原版 / MindustryX / MindustryARC，点进详情页命名并下载，也可下载仓库附件
- **游戏页**：按分组筛选，卡片展示实例；支持添加 / 重命名 / 删除分组
- **多版本并存**：每份副本独立目录，启动时可自由切换
- **实例导入 / 导出**：本地 JAR、实例包、拖放导入；导出可脱敏
- **游戏与模组管理**：改名、换分组、删除，模组启用 / 禁用 / 安装
- **Java 自动管理**：自动检测并下载 JDK 17
- **GitHub 设备码登录**：提升 API 限额
- **插件系统**：放进 `BML/plugins` 即加载，详见 [插件文档](docs/plugin/README.md)
- **其他**：深浅主题、六种界面语言、开机启动

## 支持的游戏来源

| 来源 | 仓库 | 说明 |
| --- | --- | --- |
| 原版 | [Anuken/Mindustry](https://github.com/Anuken/Mindustry) | 按版本号分类（如 v5 / v6 等） |
| MindustryX | [TinyLake/MindustryX](https://github.com/TinyLake/MindustryX) | 名称含 `X` 为 alpha、含 `B` 为 beta |
| MindustryARC | [Jackson11500/Mindustry-CN-ARC-Builds](https://github.com/Jackson11500/Mindustry-CN-ARC-Builds) | 无分类 |

## 版本号规则

- **版本名**：`V26-T1220`，前两位为年份，后为构建日期（12 月 20 日）
- **版本标识**：`T` 为测试版（Pre-release），`B` 为正式版
- **构建码**：`10000.06` 对应 tag `v10000.06`

## 快速开始

从 [Releases](https://github.com/ch-BookBanana/BookMdtLauncher/releases) 下载最新版可执行文件（`BookMindustryLauncher.exe`，Nuitka 单文件打包），双击运行即可。程序为绿色便携式，数据保存在 exe 同目录的 `BML/` 下。

> ⚠️ 游戏数据源依赖 GitHub，网络不佳时建议配置代理。

1. 启动器自动创建数据目录，检测系统语言与 Java（缺失时提示下载）
2. 进入「下载」页选择来源与版本 → 点进详情页 → 命名并下载
3. 在「游戏」页按分组管理并启动

建议在设置页登录 GitHub（设备码），可提高 API 请求限额。

## 参与贡献

欢迎提交 Issue 与 Pull Request。构建方式、项目结构与贡献者名单见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## Star History

<a href="https://www.star-history.com/?repos=ch-BookBanana%2FBookMdtLauncher&type=date&legend=top-left">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/chart?repos=ch-BookBanana/BookMdtLauncher&type=date&theme=dark&legend=top-left&sealed_token=Ks5X78jKPBYIG8rvUTdHhdGXcZ-TOmeAJnAAQi0ZMkXjtOxvSmmrUaBs_QC04gesyX0YtsWGHxGAwUQFLrtpC0gBW24RAUUccHxNQcANodzoIa1EkVBDtg" />
   <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/chart?repos=ch-BookBanana/BookMdtLauncher&type=date&theme=dark&legend=top-left&sealed_token=Ks5X78jKPBYIG8rvUTdHhdGXcZ-TOmeAJnAAQi0ZMkXjtOxvSmmrUaBs_QC04gesyX0YtsWGHxGAwUQFLrtpC0gBW24RAUUccHxNQcANodzoIa1EkVBDtg" />
   <img alt="Star History Chart" src="https://api.star-history.com/chart?repos=ch-BookBanana/BookMdtLauncher&type=date&legend=top-left&sealed_token=Ks5X78jKPBYIG8rvUTdHhdGXcZ-TOmeAJnAAQi0ZMkXjtOxvSmmrUaBs_QC04gesyX0YtsWGHxGAwUQFLrtpC0gBW24RAUUccHxNQcANodzoIa1EkVBDtg" />
 </picture>
</a>


## 许可证

本项目基于 **GNU General Public License v3.0** 开源，详见 [LICENSE](LICENSE)。
