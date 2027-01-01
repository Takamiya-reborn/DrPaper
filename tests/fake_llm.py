"""测试共用：假 LLM 与假 ToolBox 装配（离线驱动真实工具层）。"""

from __future__ import annotations

import json
from types import SimpleNamespace

from drpaper.agent.tools import ToolBox
from drpaper.literature.base import Paper, SearchProvider
from drpaper.paper.draft import Draft
from drpaper.skills.manager import SkillManager
from drpaper.workflows import WorkflowManager


# ---- 假流式客户端（驱动真实 LLMClient.chat 循环时用）----


def tool_call(name: str, arguments: dict, index: int = 0) -> SimpleNamespace:
    return SimpleNamespace(
        index=index,
        id=f"call_{index}",
        function=SimpleNamespace(name=name, arguments=json.dumps(arguments, ensure_ascii=False)),
    )


def chunk(content=None, tool_calls=None, finish=None, usage=None) -> SimpleNamespace:
    delta = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(
        usage=usage, choices=[SimpleNamespace(finish_reason=finish, delta=delta)]
    )


def usage(prompt_tokens: int, completion_tokens: int = 10) -> SimpleNamespace:
    """构造流式响应里的用量块（openai 格式），供压缩触发测试用。"""
    return SimpleNamespace(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
    )


class FakeCompletions:
    """每次 create 消耗脚本中的一轮；只剩一轮时重复返回（测轮次上限用）。

    requests 记录每次请求收到的消息历史，供测试核对提示词内容。
    """

    def __init__(self, rounds: list[list[SimpleNamespace]]) -> None:
        self.rounds = rounds
        self.requests: list[list[dict]] = []

    def create(self, **kwargs):
        self.requests.append(kwargs["messages"])
        if len(self.rounds) > 1:
            return iter(self.rounds.pop(0))
        return iter(self.rounds[0])


class FakeStreamClient:
    def __init__(self, rounds: list[list[SimpleNamespace]]) -> None:
        self.chat = SimpleNamespace(completions=FakeCompletions(rounds))


# ---- 假 LLM 与假检索源（装配 ToolBox 用）----


class FakeLLM:
    """ToolBox.llm 的最小替身：实现工具层实际调用的 complete 与 chat。

    reply 是 complete（检索词改写、语言判分等单次补全）的固定回复；
    chat_reply 是 chat（指标抽取等无工具补全）的固定回复，默认 JSON 空数组。
    """

    def __init__(self, reply: str = "", chat_reply: str = "[]") -> None:
        self.reply = reply
        self.chat_reply = chat_reply
        self.prompts: list[list[dict]] = []

    def complete(self, messages, **kwargs) -> str:
        self.prompts.append(messages)
        return self.reply

    def chat(self, messages, tools, handlers, **kwargs) -> str:
        self.prompts.append(messages)
        return self.chat_reply


class FakeProvider:
    """SearchProvider 协议替身：返回预置文献列表。"""

    name = "fake"

    def __init__(self, papers: list[Paper] | None = None) -> None:
        self.papers = papers or []
        self.queries: list[str] = []

    def search(self, query: str, max_results: int) -> list[Paper]:
        self.queries.append(query)
        return self.papers[:max_results]


def paper(uid: str = "arxiv:2401.00001", title: str = "Test Paper", **kwargs) -> Paper:
    """构造一条测试文献；可按需覆盖 year/abstract 等字段。"""
    defaults = dict(
        uid=uid,
        title=title,
        authors=["A. Author"],
        year=2024,
        abstract="This paper studies retrieval augmented generation.",
        url="https://example.org/abs/2401.00001",
    )
    defaults.update(kwargs)
    return Paper(**defaults)


def make_toolbox(tmp_path, papers: list[Paper] | None = None) -> ToolBox:
    """装配一个离线 ToolBox：假检索源 + 假 LLM，不持久化、不触发真实模型。"""
    return ToolBox(
        provider=FakeProvider(papers),
        llm=FakeLLM(),
        draft=Draft(),
        output_dir=str(tmp_path),
        skills=SkillManager(),
        workflows=WorkflowManager(),
        store=None,
    )
