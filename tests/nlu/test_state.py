"""状态跟踪测试：槽位合并、增量消解、低置信度保护、快照往返与上下文注入。"""

from __future__ import annotations

import json

from drpaper.nlu.router import render_block, understand
from drpaper.nlu.schemas import IntentAnalysis, Slots, parse_analysis
from drpaper.nlu.state import ConversationState, render_state, update_state


def analysis_of(
    intent: str = "draft",
    confidence: str = "high",
    topic: str | None = None,
    doc_type: str | None = None,
    word_count: int | None = None,
    constraints: list[str] | None = None,
) -> IntentAnalysis:
    return IntentAnalysis(
        intent=intent,
        slots=Slots(
            topic=topic,
            doc_type=doc_type,
            word_count=word_count,
            constraints=constraints or [],
        ),
        confidence=confidence,
    )


# ---- update_state：合并与增量消解 ----


def test_new_slots_recorded_with_delta():
    state = ConversationState()
    deltas, carried = update_state(state, analysis_of(topic="RAG缓解幻觉", word_count=5000))
    assert state.topic == "RAG缓解幻觉"
    assert state.word_count == 5000
    assert deltas == ["topic: RAG缓解幻觉", "word_count: 5000"]
    assert carried == ""  # 本轮全给到了，没有延续项


def test_partial_input_overrides_single_slot_and_carries_rest():
    state = ConversationState(topic="RAG缓解幻觉", doc_type="论文", word_count=5000)
    deltas, carried = update_state(state, analysis_of(topic="多模态幻觉"))
    # 指代只改单一槽位，其余保留
    assert state.topic == "多模态幻觉"
    assert state.doc_type == "论文"
    assert state.word_count == 5000
    assert deltas == ["topic: 换为「多模态幻觉」(原: RAG缓解幻觉)"]
    assert carried == "doc_type=论文; word_count=5000"


def test_same_value_produces_no_delta():
    state = ConversationState(topic="多模态幻觉")
    deltas, carried = update_state(state, analysis_of(topic="多模态幻觉"))
    assert deltas == []
    assert carried == ""


def test_constraints_accumulate_as_union():
    state = ConversationState(constraints=["不要批注"])
    deltas, _ = update_state(state, analysis_of(constraints=["重点放在方法节", "不要批注"]))
    assert state.constraints == ["不要批注", "重点放在方法节"]
    assert deltas == ["constraints: 新增「重点放在方法节」"]


def test_low_confidence_skips_merge_but_carries_state():
    state = ConversationState(topic="RAG缓解幻觉", word_count=5000)
    deltas, carried = update_state(
        state, analysis_of(topic="错误主题", confidence="low")
    )
    # 低置信度不合并，错误的覆盖不污染状态
    assert state.topic == "RAG缓解幻觉"
    assert deltas == []
    assert carried == "topic=RAG缓解幻觉; word_count=5000"


# ---- render_state / 快照往返 ----


def test_render_state_compact_line():
    state = ConversationState(topic="多模态幻觉", doc_type="综述", word_count=8000,
                              constraints=["不要批注"])
    assert (
        render_state(state)
        == "topic=多模态幻觉; doc_type=综述; word_count=8000; constraints=不要批注"
    )
    assert render_state(ConversationState()) == ""


def test_json_roundtrip_preserves_slots():
    state = ConversationState(topic="多模态幻觉", doc_type="综述", word_count=8000,
                              constraints=["不要批注"])
    restored = ConversationState.from_json(json.loads(json.dumps(state.to_json())))
    assert restored == state


def test_from_json_rejects_bad_blocks():
    assert ConversationState.from_json(None) == ConversationState()
    assert ConversationState.from_json("垃圾") == ConversationState()
    assert ConversationState.from_json({"topic": 123, "word_count": "五千"}).topic is None


# ---- router：状态上下文注入 ----


class FakeClient:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.calls: list[list[dict]] = []

    def complete(self, messages, callbacks=None) -> str:
        self.calls.append(messages)
        return self.reply


def test_understand_injects_known_slots_context():
    client = FakeClient(
        json.dumps({
            "intent": "draft", "slots": {"topic": None, "doc_type": None,
            "word_count": 8000, "constraints": [], "paper_text_present": False},
            "confidence": "high", "missing_required": [], "clarification": None,
        }, ensure_ascii=False)
    )
    state = ConversationState(topic="多模态幻觉")
    result = understand(client, "字数改为 8000", state=state)
    assert result is not None and result.slots.word_count == 8000
    sent = client.calls[0][1]["content"]
    assert "<known_slots>" in sent and "topic=多模态幻觉" in sent
    assert sent.endswith("字数改为 8000")  # 原文在注块下方，逐字不动


def test_render_block_includes_deltas_and_carried():
    block = render_block(
        analysis_of(topic="多模态幻觉"),
        deltas=["topic: 换为「多模态幻觉」(原: RAG缓解幻觉)"],
        carried="doc_type=论文; word_count=5000",
    )
    assert "changed: topic: 换为「多模态幻觉」(原: RAG缓解幻觉)" in block
    assert "carried: doc_type=论文; word_count=5000" in block
