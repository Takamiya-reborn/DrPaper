"""服务装配：把检索源、LLM、skills、workflows 与 ToolBox 组装成可服务状态。

MCP 入口（mcp_server）在首个工具调用时调用 create_toolbox() 惰性建会话；
本模块承接原 PaperAgent.__post_init__ 的装配职责：资源构建、会话快照
恢复与断点续跑提示块生成。
"""

from __future__ import annotations

import sys
from dataclasses import dataclass

from drpaper.agent.compaction import Compactor, context_window
from drpaper.agent.prompts import build_resume_block
from drpaper.agent.session import SessionStore
from drpaper.agent.tools import ToolBox
from drpaper.app.config import load_config
from drpaper.literature.aggregator import default_aggregator
from drpaper.llm.client import LLMClient
from drpaper.paper.draft import Draft
from drpaper.runtime import ensure_workspace_dir
from drpaper.skills.manager import SkillManager
from drpaper.workflows import WorkflowManager


@dataclass
class DrPaperService:
    """一个 MCP 服务器实例的会话状态：ToolBox 与启动提示。"""

    toolbox: ToolBox
    library_warnings: list[str]  # 文献文件加载警告，随首个工具结果提醒宿主


def output_dir() -> str:
    """会话产出目录：工作区下的 .output/（用户文献库、评分卡、PPT 大纲都落这里）。"""
    return str(ensure_workspace_dir().parent / ".output")


def create_toolbox() -> DrPaperService:
    """装配 ToolBox 并恢复上次会话快照；配置缺失抛 SystemExit 由 MCP 层转错误文本。"""
    config = load_config()
    llm = LLMClient(
        provider=config.provider,
        api_key=config.api_key,
        base_url=config.base_url,
        model=config.model,
    )
    skills = SkillManager()
    workflows = WorkflowManager()
    provider = default_aggregator()
    toolbox = ToolBox(
        provider=provider,
        llm=llm,
        draft=Draft(),
        output_dir=output_dir(),
        skills=skills,
        workflows=workflows,
        store=SessionStore(output_dir()),
    )
    # 上下文压缩器：子代理各自带历史，共用一个无记忆压缩器实例
    toolbox.compactor = Compactor(llm=llm, window_tokens=context_window())
    toolbox.resume_notice = _restore_session(toolbox)
    return DrPaperService(toolbox=toolbox, library_warnings=list(provider.warnings))


def _restore_session(toolbox: ToolBox) -> str:
    """读取磁盘会话快照恢复状态，返回断点恢复提示块（无可续任务时为空串）。"""
    store: SessionStore = toolbox.store
    assert store is not None
    state = store.load()
    if not state:
        return ""
    try:
        toolbox.restore(state)
    except Exception as exc:  # noqa: BLE001 - 快照损坏时不带病恢复，重新开始
        print(f"[警告] 会话状态恢复失败，已重新开始: {exc}", file=sys.stderr)
        return ""
    todo = toolbox.todo
    if not todo.steps or todo.done == todo.total:
        return ""
    draft = toolbox.draft
    if draft.title:
        done = len(draft.sections) - len(draft.missing_sections())
        confirmed = "提纲已确认" if toolbox._outline_confirmed else "提纲待用户确认"
        draft_summary = (
            f"已恢复草稿「{draft.title}」：大纲共 {len(draft.sections)} 节、"
            f"已完成 {done} 节（{confirmed}），文献库 {len(draft.references)} 条。"
        )
    else:
        draft_summary = "上次会话尚未提交提纲。"
    return build_resume_block(todo.render(), todo.progress(), draft_summary)
