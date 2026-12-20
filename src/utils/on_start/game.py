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
"""启动时未完成的 mdt 游戏下载续传。"""

from ..QDownloader import QDownloader
from ..gameDownload import resume_game_download
from ..utils import t


def resume_mdt_downloads(root):
    """恢复未完成的游戏任务。单条坏记录不影响其他实例。"""
    # 上次取消时线程还卡在网络请求里，临时目录没能当场删干净（标记文件在）。
    # 那些线程已经随进程消失，这里正好一次清掉，后面就不会再被当成待续传任务。
    try:
        QDownloader.clean_cancelled_tasks()
    except Exception:
        pass
    try:
        downloading = root.mdtManager.getDownloadingMdts() or {}
    except Exception as e:
        root.logger.warning(t(root.langer.get("core.log.warning.dlMdtScanError"), repr(e)))
        return
    if not downloading:
        return
    for name, info in downloading.items():
        try:
            if resume_game_download(root, name, info):
                root.logger.info(t(root.langer.get("core.log.info.dlMdtResumeStart"),
                                   name, bool(info.get("paused"))))
        except Exception as e:
            root.logger.warning(t(root.langer.get("core.log.warning.dlMdtResumeError"),
                                  name, repr(e)))
