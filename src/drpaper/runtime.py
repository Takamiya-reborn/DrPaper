"""运行环境：目录定位（用户资源 + 运行工作区的公共基建）。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# 工作区覆盖环境变量：MCP 宿主（CherryStudio 等）启动子进程的 cwd 不可控，
# 需要显式指定工作区时设置 DRPAPER_WORKSPACE（与 Offibot 的 OFFIBOT_WORKSPACE 同款）
_ENV_WORKSPACE = "DRPAPER_WORKSPACE"


def user_resource_dir() -> Path:
    """用户资源根目录：打包运行取 exe 同级目录，源码运行取 ~/.drpaper/。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path.home() / ".drpaper"


def user_resource_path(name: str) -> Path:
    """用户资源路径（文件或目录）：user_resource_dir() / name。"""
    return user_resource_dir() / name


def workspace_dir() -> Path:
    """运行工作区目录（.drpaper/）：运行期暂存文件统一放这里。

    DRPAPER_WORKSPACE 环境变量优先（指向工作区根目录，.drpaper/ 与 .output/
    都在其下）；未设置时学习 Claude Code 在项目内建 .claude/ 的做法：跟着程序
    走，不进用户目录——打包运行取 exe 同级目录，源码运行取当前工作目录。
    """
    override = os.getenv(_ENV_WORKSPACE, "").strip()
    if override:
        return Path(override) / ".drpaper"
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / ".drpaper"
    return Path.cwd() / ".drpaper"


def ensure_workspace_dir() -> Path:
    """确保工作区目录存在并返回；暂存文件写入前调用。"""
    path = workspace_dir()
    path.mkdir(parents=True, exist_ok=True)
    return path
