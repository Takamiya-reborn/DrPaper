"""MCP 服务器层测试：schema 转换、工具分发与错误兜底（不走 stdio，直接调 async 函数）。"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import mcp.types as types

from drpaper.agent.schemas import TOOL_SCHEMAS
from drpaper.agent.service import DrPaperService
from drpaper import mcp_server
from tests.fakes import make_toolbox


def _install_service(monkeypatch, tmp_path):
    """用离线 ToolBox 替换惰性单例，避免测试触碰真实检索源。"""
    tb = make_toolbox(tmp_path, papers=[paper_obj()])
    monkeypatch.setattr(mcp_server, "_service", DrPaperService(toolbox=tb, library_warnings=[]))
    return tb


def paper_obj():
    from tests.fakes import paper

    return paper()


def _call(name: str, arguments: dict | None = None) -> types.CallToolResult:
    params = types.CallToolRequestParams(
        method="tools/call", name=name, arguments=arguments or {}
    )
    return asyncio.run(mcp_server._call_tool(None, params))


def test_mcp_tools_converts_all_schemas():
    tools = mcp_server.mcp_tools()
    assert [t.name for t in tools] == [
        s["function"]["name"] for s in TOOL_SCHEMAS
    ]
    for tool, schema in zip(tools, TOOL_SCHEMAS):
        assert tool.description == schema["function"]["description"]
        assert tool.input_schema == schema["function"]["parameters"]


def test_call_unknown_tool_returns_text_error(monkeypatch, tmp_path):
    _install_service(monkeypatch, tmp_path)
    result = _call("nonexistent_tool")
    assert "未注册的工具" in result.content[0].text


def test_call_valid_tool_returns_json_text(monkeypatch, tmp_path):
    _install_service(monkeypatch, tmp_path)
    result = _call("get_session_state")
    data = json.loads(result.content[0].text)
    assert data["status"] == "ok"


def test_call_bad_arguments_returns_hint_text(monkeypatch, tmp_path):
    _install_service(monkeypatch, tmp_path)
    # 非整数 target_chars：handler 返回 error JSON 而非抛异常
    # （工具结果尾部可能附带 workflow 阶段文档，按分隔符截断后解析）
    result = _call("set_target_chars", {"target_chars": "abc"})
    data = json.loads(result.content[0].text.split("\n\n---\n\n", 1)[0])
    assert "error" in data


def test_handler_exception_becomes_text(monkeypatch, tmp_path):
    tb = _install_service(monkeypatch, tmp_path)

    def boom(_args):
        raise RuntimeError("内部错误")

    tb._search_literature = boom
    # handlers() 每次重建包装，需要换掉包装层看到的原函数
    monkeypatch.setattr(type(tb), "_search_literature", lambda self, args: (_ for _ in ()).throw(RuntimeError("内部错误")))
    result = _call("search_literature", {"query": "x"})
    assert "工具执行出错" in result.content[0].text
    assert "内部错误" in result.content[0].text


def test_search_roundtrip_through_mcp_layer(monkeypatch, tmp_path):
    """端到端最小链路：MCP 调用 → ToolBox 检索登记 → JSON 结果可解析。"""
    _install_service(monkeypatch, tmp_path)
    result = _call("search_literature", {"query": "retrieval augmented generation"})
    # 工具结果尾部可能附带 workflow 阶段文档，按分隔符截断后解析
    data = json.loads(result.content[0].text.split("\n\n---\n\n", 1)[0])
    assert data["results"] and data["results"][0]["index"] == 1
