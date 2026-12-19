# -*- coding: utf-8 -*-
"""Windows 开机启动（HKCU Run）。

开机启动时带 ``--no-open``，启动器只驻留托盘，不主动弹主窗口。
不判断开发/打包环境；无法写注册表时由调用方处理失败。
"""

import os
import sys
import winreg

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "BookMdtLauncher"


def command():
    """当前进程对应的开机启动命令（含 --no-open）。"""
    script = os.path.abspath(sys.argv[0] or "")
    if script.lower().endswith((".py", ".pyw")):
        exe = sys.executable
        gui_exe = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.isfile(gui_exe):
            exe = gui_exe
        return f'"{exe}" "{script}" --no-open'
    # PyInstaller 下 sys.argv[0] 可能是相对路径，原始 exe 用 sys.executable 更稳；
    # Nuitka onefile 下 sys.argv[0] 才是原始 exe（已实测），sys.executable 指向临时解包目录。
    if getattr(sys, "frozen", False):
        script = os.path.abspath(sys.executable)
    return f'"{script}" --no-open'


def set_enabled(enabled, logger=None):
    """写入 / 删除 Run 项；成功返回 True。"""
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            if enabled:
                winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, command())
            else:
                try:
                    winreg.DeleteValue(key, VALUE_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError as exc:
        if logger is not None:
            logger.warning(f"开机启动设置失败: {exc}")
        return False
