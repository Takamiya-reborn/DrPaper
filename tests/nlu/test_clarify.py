"""澄清轮测试：必填槽位校准、回答合并与 agent 级澄清流程。"""

from __future__ import annotations

import json

from drpaper.nlu.clarify import (
    PendingClarify,
    compute_missing,
    ensure_clarification,
    is_cancel,
    resolve_clarification,
)
from drpaper.nlu.schemas import parse_analysis


def analysis_of(intent: str = "draft", **slots):
    payload = {
        "intent": intent,
        "slots": {"topic": None, "doc_type": None, "word_count": None,
                  "constraints": [], "paper_text_present": False, **slots},
        "confidence": "high",
        "missing_required": [],
        "clarification": None,
    }
    return json.dumps(payload, ensure_ascii=False)


def test_compute_missing_for_topic_intents():
    assert compute_missing("draft", parse_analysis(analysis_of("draft")).slots) == ["topic"]
    assert compute_missing("novelty", parse_analysis(analysis_of("novelty")).slots) == ["topic"]
    assert compute_missing("review", parse_analysis(analysis_of("review")).slots) == []


def test_ensure_clarification_generates_fallback_question():
    result = ensure_clarification(parse_analysis(analysis_of()))
    assert result.missing_required == ["topic"]
    assert result.clarification is not None
    assert "研究主题" in result.clarification.question
    assert result.clarification.options == []


def test_ensure_clarification_keeps_model_question_and_clears_when_complete():
    raw = analysis_of(topic="RAG缓解幻觉").replace(
        '"clarification": null',
        '"clarification": {"question": "论文要写多少字左右？", "options": ["3000 字", "5000 字"]}',
    )
    result = ensure_clarification(parse_analysis(raw))
    # 信息已全：撤掉模型多余的澄清
    assert result.missing_required == []
    assert result.clarification is None


def test_resolve_merges_answer_into_topic():
    analysis = ensure_clarification(parse_analysis(analysis_of()))
    pending = PendingClarify(original_input="写篇论文", analysis=analysis)
    result = resolve_clarification(pending, "检索增强生成缓解大模型幻觉")
    assert result.slots.topic == "检索增强生成缓解大模型幻觉"
    assert result.missing_required == []
    assert result.clarification is None


def test_resolve_parses_word_count_variants():
    # word_count 非必填，走该分支需显式指定缺失槽位
    analysis = parse_analysis(analysis_of(topic="RAG缓解幻觉"))
    analysis.missing_required = ["word_count"]
    pending = PendingClarify(original_input="写篇论文", analysis=analysis)
    result = resolve_clarification(pending, "1.5万吧")
    assert result.slots.word_count == 15000


def test_resolve_falls_back_to_constraints():
    # review 不缺必填槽位：回答归入 constraints
    analysis = parse_analysis(analysis_of("review", paper_text_present=False))
    pending = PendingClarify(original_input="帮我看看", analysis=analysis)
    result = resolve_clarification(pending, "重点放在方法节")
    assert result.slots.constraints == ["重点放在方法节"]


def test_is_cancel():
    assert is_cancel("算了")
    assert is_cancel("取消 ")
    assert not is_cancel("检索增强生成缓解大模型幻觉")
