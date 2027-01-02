"""离线测试夹具：假检索源、staging 产物工厂与论文工厂（本仓库测试不做任何模型调用）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from drpaper.agent.session import SessionStore
from drpaper.agent.tools import ToolBox
from drpaper.literature.base import Paper, SearchProvider, SourceThrottled
from drpaper.paper.draft import Draft
from drpaper.skills.manager import SkillManager
from drpaper.workflows import WorkflowManager


@dataclass
class FakeProvider:
    """固定返回预置论文的假检索源（SearchProvider 协议）。"""

    name: str = "fake"
    papers: list[Paper] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    throttled: bool = False  # True = 检索时抛 SourceThrottled（软限流场景）

    def search(self, query: str, max_results: int) -> list[Paper]:
        if self.throttled:
            self.last_throttled = [self.name]
            raise SourceThrottled(self.name)
        self.last_throttled = []
        return list(self.papers)[:max_results]


def paper(
    uid: str = "arxiv:1",
    title: str = "A Study of Retrieval Augmented Generation",
    abstract: str = "We study retrieval augmented generation for question answering.",
    year: int = 2024,
    authors: list[str] | None = None,
    venue: str = "",
    citations: int = 0,
) -> Paper:
    """构造一篇测试论文。"""
    return Paper(
        uid=uid,
        title=title,
        authors=authors if authors is not None else ["Alice", "Bob"],
        year=year,
        abstract=abstract,
        url=f"https://example.org/{uid}",
        venue=venue,
        citations=citations,
    )


def staged_files(tmp_path) -> dict[str, str]:
    """模拟 figbot.render_figure 的 staging 产物（独立 MCP 服务器已渲染完毕的文件）。

    figbot 已在编排中完成渲染与校验：master 测试只关心登记侧，
    这里造出 png/svg 占位文件并返回 files 路径表。
    """
    out = Path(tmp_path) / "staging"
    out.mkdir(parents=True, exist_ok=True)
    png, svg = out / "rendered.png", out / "rendered.svg"
    png.write_bytes(b"PNG")
    svg.write_text("<svg/>", encoding="utf-8")
    return {"png": str(png), "svg": str(svg)}


def make_toolbox(
    tmp_path,
    papers: list[Paper] | None = None,
    workspace_dir: str = "",
    provider: SearchProvider | None = None,
) -> ToolBox:
    """离线 ToolBox：假检索源 + tmp_path 会话落盘（workspace_dir 供 clear_cache 测试）。"""
    return ToolBox(
        provider=provider if provider is not None else FakeProvider(papers=papers or []),
        draft=Draft(),
        output_dir=str(tmp_path),
        workspace_dir=workspace_dir,
        skills=SkillManager(),
        workflows=WorkflowManager(),
        store=SessionStore(str(tmp_path)),
    )
