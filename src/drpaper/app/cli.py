"""命令行入口：默认（不带子命令）启动 MCP 服务器；tools / skills 为只读调试子命令。"""

from __future__ import annotations

import argparse
import sys

from drpaper.agent.schemas import TOOL_SCHEMAS
from drpaper.skills.manager import SkillManager
from drpaper.workflows import WorkflowManager


def cmd_mcp(_: argparse.Namespace) -> int:
    from drpaper.mcp_server import main as serve

    serve()
    return 0


def cmd_tools(_: argparse.Namespace) -> int:
    """列出全部 MCP 工具与一句话说明（不加载 .env，不启动检索源）。"""
    for schema in TOOL_SCHEMAS:
        fn = schema["function"]
        desc = fn["description"].splitlines()[0] if fn["description"] else ""
        print(f"- {fn['name']}: {desc}")
    return 0


def cmd_skills(_: argparse.Namespace) -> int:
    """列出可用 skills 与触发时机（含用户自定义目录，同名覆盖内置）。"""
    print(SkillManager().index_prompt())
    print()
    print("内置 workflow：")
    print(WorkflowManager().index_prompt())
    return 0


def main(argv: list[str] | None = None) -> int:
    # Windows 控制台默认 GBK,强制 UTF-8 避免中文乱码
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, OSError):
            pass

    parser = argparse.ArgumentParser(
        prog="drpaper",
        description="DrPaper —— 中文学术写作 MCP 服务器",
    )
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("mcp", help="启动 MCP 服务器(默认)").set_defaults(func=cmd_mcp)
    sub.add_parser("tools", help="查看已注册工具").set_defaults(func=cmd_tools)
    sub.add_parser("skills", help="查看可用技能与 workflow").set_defaults(func=cmd_skills)

    args = parser.parse_args(argv)
    if args.command is None:  # 不带子命令时默认启动 MCP 服务器
        args.func = cmd_mcp
    return args.func(args)
