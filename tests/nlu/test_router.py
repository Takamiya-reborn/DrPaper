"""理解层测试：意图/槽位解析、注块渲染、接续放行与失败降级。"""

from __future__ import annotations

import json

import pytest

from drpaper.nlu.router import render_block, understand
from drpaper.nlu.schemas import parse_analysis


class FakeNLUClient:
    """complete 返回预置文本或抛异常，记录调用以断言跳过逻辑。"""

    def __init__(self, reply: str | Exception) -> None:
        self.reply = reply
        self.calls: list[list[dict]] = []

    def complete(self, messages, callbacks=None) -> str:
        self.calls.append(messages)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def analysis_of(**slots) -> str:
    payload = {
        "intent": "draft",
        "slots": {"topic": None, "doc_type": None, "word_count": None,
                  "constraints": [], "paper_text_present": False, **slots},
        "confidence": "high",
        "missing_required": [],
        "clarification": None,
    }
    return json.dumps(payload, ensure_ascii=False)


def test_parse_analysis_extracts_slots_verbatim():
    raw = analysis_of(
        topic="检索增强生成缓解大模型幻觉", doc_type="论文", word_count=5000,
        constraints=["不要批注"], paper_text_present=True,
    )
    result = parse_analysis(raw)
    # topic 原文摘录，不翻译不改写
    assert result.slots.topic == "检索增强生成缓解大模型幻觉"
    assert result.slots.word_count == 5000
    assert result.slots.constraints == ["不要批注"]
    assert result.slots.paper_text_present is True
    assert result.intent == "draft"


def test_parse_analysis_tolerates_noise():
    raw = "好的，以下是结果：```json\n" + analysis_of(topic="多模态幻觉") + "\n```"
    result = parse_analysis(raw)
    assert result.slots.topic == "多模态幻觉"
    # 未给出的槽位归空
    assert result.slots.word_count is None
    assert result.slots.doc_type is None


def test_parse_analysis_rejects_non_json():
    with pytest.raises(ValueError):
        parse_analysis("这是一段没有 JSON 的回复")


def test_parse_analysis_unknown_intent_falls_back_to_qa():
    result = parse_analysis(analysis_of().replace("draft", "banana"))
    assert result.intent == "qa"


def test_understand_renders_block():
    llm = FakeNLUClient(analysis_of(topic="RAG缓解幻觉", word_count=5000))
    result = understand(llm, "写篇论文，主题 RAG缓解幻觉，5000 字")
    assert result is not None
    block = render_block(result)
    assert block.startswith("<user_intent>")
    assert "intent: draft (confidence: high)" in block
    assert "topic=RAG缓解幻觉" in block
    assert "word_count=5000" in block


def test_understand_skips_continuation_inputs():
    llm = FakeNLUClient(analysis_of())
    for text in ("继续", "好", "好的", "不要批注", "OK"):
        assert understand(llm, text) is None
    assert llm.calls == []  # 接续输入不消耗理解层调用


def test_understand_degrades_silently_on_error():
    for reply in (RuntimeError("接口超时"), "模型抽风，没有 JSON"):
        llm = FakeNLUClient(reply)
        assert understand(llm, "写篇论文") is None


def test_render_block_low_confidence_note():
    raw = analysis_of(topic="测试").replace("high", "low")
    block = render_block(parse_analysis(raw))
    assert "置信度较低" in block


def test_render_block_empty_without_signals():
    block = render_block(parse_analysis(analysis_of()))
    assert block == ""
