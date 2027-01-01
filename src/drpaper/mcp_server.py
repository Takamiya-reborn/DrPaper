"""MCP 服务器入口：把 ToolBox 工具暴露为 MCP 工具（stdio 传输）。

镜像 Offibot 的 mcp_server 模式：官方 mcp 包 low-level Server，工具报错以
文本结果返回让宿主模型自行修正，而不是抛 MCP 协议错误终止调用。
差异点：DrPaper 的会话有状态（草稿/文献库/清单），首个工具调用时惰性装配
ToolBox 并恢复上次会话；工具契约直接复用 TOOL_SCHEMAS，转换为 MCP inputSchema。
注意:stdio 模式下 stdout 是协议通道,任何日志只能写 stderr。
"""

from __future__ import annotations

import asyncio
import sys

import mcp.types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from drpaper.agent.prompts import build_server_instructions
from drpaper.agent.schemas import TOOL_SCHEMAS
from drpaper.agent.service import DrPaperService, create_toolbox
from drpaper.agent.tools import ToolBox
from drpaper.skills.manager import SkillManager
from drpaper.workflows import WorkflowManager

_service: DrPaperService | None = None  # 惰性单例：首个工具调用时装配并恢复会话


def _get_toolbox() -> ToolBox:
    """惰性装配会话（读 .env、建检索源、恢复快照）；配置问题抛 SystemExit。"""
    global _service
    if _service is None:
        _service = create_toolbox()
        for warning in _service.library_warnings:
            print(f"[警告] {warning}", file=sys.stderr)
    return _service.toolbox


def mcp_tools() -> list[types.Tool]:
    """TOOL_SCHEMAS（OpenAI function 格式）→ MCP Tool 列表。"""
    return [
        types.Tool(
            name=schema["function"]["name"],
            description=schema["function"]["description"],
            inputSchema=schema["function"]["parameters"],
        )
        for schema in TOOL_SCHEMAS
    ]


async def _list_tools(_: object, __: object) -> types.ListToolsResult:
    return types.ListToolsResult(tools=mcp_tools())


async def _call_tool(_: object, params: types.CallToolRequestParams) -> types.CallToolResult:
    # 工具报错时把错误文本作为结果返回，让宿主侧模型看到后自行修正，
    # 而不是直接抛 MCP 协议错误终止调用
    name = params.name
    try:
        toolbox = _get_toolbox()
    except SystemExit as exc:  # .env 缺失等配置问题：提示文本而非进程退出
        message = str(exc.args[0]) if exc.args else str(exc)
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=f"配置错误：{message}")]
        )
    handler = toolbox.handlers().get(name)
    if handler is None:
        result = f"错误: 未注册的工具 '{name}'"
    else:
        try:
            result = handler(params.arguments or {})
        except TypeError as exc:
            result = f"工具参数不匹配({exc}),请核对工具的参数定义后重试。"
        except Exception as exc:  # noqa: BLE001 - 异常转文本结果，保持会话可用
            result = f"工具执行出错: {type(exc).__name__}: {exc}"
    return types.CallToolResult(content=[types.TextContent(type="text", text=result)])


def build_instructions() -> str:
    """组装 server instructions：铁律 + workflow / skill 索引（启动时确定）。"""
    return build_server_instructions(
        skill_index=SkillManager().index_prompt(),
        workflow_index=WorkflowManager().index_prompt(),
    )


def app() -> Server:
    return Server(
        "drpaper",
        instructions=build_instructions(),
        on_list_tools=_list_tools,
        on_call_tool=_call_tool,
    )


async def _serve() -> None:
    server = app()
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


def main() -> None:
    # Windows 控制台默认 GBK,强制 UTF-8 避免协议/中文乱码
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, OSError):
            pass
    asyncio.run(_serve())
