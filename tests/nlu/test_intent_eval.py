"""意图评测测试：数据集合法性、槽位核对、指标统计与基线校验（不调真实接口）。"""

from __future__ import annotations

import json

import pytest

from drpaper.eval.intent_eval import (
    IntentCase,
    check_targets,
    load_cases,
    render_report,
    run_intent_eval,
)
from drpaper.nlu.schemas import INTENTS


class CannedClient:
    """按原文回放预置 JSON 的假理解层；未预置的输入返回空（触发失败口径）。"""

    def __init__(self, replies: dict[str, str]) -> None:
        self.replies = replies
        self.inputs: list[str] = []

    def complete(self, messages, callbacks=None) -> str:
        content = messages[-1]["content"]
        self.inputs.append(content)
        return self.replies.get(content, "")


def reply(intent: str, topic=None, word_count=None, clarify=False) -> str:
    return json.dumps(
        {
            "intent": intent,
            "slots": {"topic": topic, "doc_type": None, "word_count": word_count,
                      "constraints": [], "paper_text_present": False},
            "confidence": "high",
            "missing_required": ["topic"] if clarify else [],
            "clarification": {"question": "课题是什么？"} if clarify else None,
        },
        ensure_ascii=False,
    )


# ---- 数据集加载 ----


def test_load_builtin_dataset():
    cases = load_cases()
    # 规划要求 40~60 条
    assert 40 <= len(cases) <= 60
    # 期望意图均在枚举内；至少覆盖 6 种意图与澄清/指代用例
    assert all(c.intent is None or c.intent in INTENTS for c in cases)
    kinds = {c.intent for c in cases if c.intent}
    assert {"draft", "review", "polish", "novelty", "lit_review", "guidance",
            "qa", "chit_chat"} <= kinds
    assert any(c.clarify for c in cases)
    assert any(c.given for c in cases)


def test_load_cases_rejects_bad_intent(tmp_path):
    path = tmp_path / "cases.yaml"
    path.write_text("cases:\n  - input: 你好\n    intent: nonsense\n", encoding="utf-8")
    with pytest.raises(ValueError, match="intent 非法"):
        load_cases(path)


def test_load_cases_rejects_missing_input(tmp_path):
    path = tmp_path / "cases.yaml"
    path.write_text("cases:\n  - intent: draft\n", encoding="utf-8")
    with pytest.raises(ValueError, match="缺 input"):
        load_cases(path)


# ---- 打分逻辑 ----


def test_run_intent_eval_scores_hits_and_clarify():
    cases = [
        IntentCase(input="写篇RAG的论文", intent="draft",
                   slots={"topic": "RAG缓解幻觉", "word_count": 5000}),
        IntentCase(input="帮我写一篇论文", intent="draft", clarify=True),
        IntentCase(input="你好", intent="chit_chat"),
    ]
    client = CannedClient({
        "写篇RAG的论文": reply("draft", topic="RAG缓解幻觉", word_count=5000),
        "帮我写一篇论文": reply("draft", clarify=True),
        "你好": reply("chit_chat"),
    })
    metrics = run_intent_eval(client, cases)
    assert metrics["intent_rate"] == 1.0
    assert metrics["slot_rate"] == 1.0
    assert metrics["false_clarify_rate"] == 0.0
    assert metrics["failures"] == []


def test_run_intent_eval_records_misses_and_false_clarify():
    cases = [
        IntentCase(input="大模型还有什么方向", intent="guidance"),
        IntentCase(input="写篇论文", intent="draft", slots={"topic": "幻觉"}),
        IntentCase(input="今天天气怎么样", intent="chit_chat"),
    ]
    client = CannedClient({
        # intent 误判为 novelty 且触发澄清：intent 未命中 + 误澄清
        "大模型还有什么方向": reply("novelty", clarify=True),
        "写篇论文": reply("draft", topic="别的课题"),  # 槽位不匹配
        "今天天气怎么样": "",  # 理解层失败：意图未命中
    })
    metrics = run_intent_eval(client, cases)
    # 用例 2 intent 命中但槽位不匹配；用例 1 intent 误判 + 误澄清；用例 3 理解层失败
    assert metrics["intent_hits"] == 1
    assert metrics["slot_hits"] == 0
    assert metrics["false_clarifies"] == 1
    assert len(metrics["failures"]) == 3
    assert metrics["failures"][0]["got_intent"] == "novelty"
    assert metrics["failures"][2]["got_intent"] == ""


def test_slot_matching_norms_quotes_and_case():
    cases = [IntentCase(input="课题：大模型幻觉", intent="draft",
                        slots={"topic": "「大模型幻觉」", "word_count": "8000"})]
    client = CannedClient({"课题：大模型幻觉": reply("draft", topic="大模型幻觉。", word_count=8000)})
    metrics = run_intent_eval(client, cases)
    # 引号/句末标点/大小写差异不扣分；int("8000") 与字符串型期望值可比
    assert metrics["slot_rate"] == 1.0


def test_given_state_is_passed_to_understand():
    cases = [IntentCase(input="字数改为8000", slots={"word_count": 8000},
                        given={"topic": "多模态幻觉", "doc_type": "论文"})]
    client = CannedClient({"字数改为8000": reply("draft", word_count=8000)})
    metrics = run_intent_eval(client, cases)
    # 预置状态带入理解层：增量输入不触发澄清，topic 由状态兜底
    assert metrics["false_clarify_rate"] == 0.0
    sent = client.inputs[0]
    assert "<known_slots>" in sent and "topic=多模态幻觉" in sent


# ---- 基线校验 ----


def test_check_targets_flags_violations():
    good = {"intent_rate": 0.92, "slot_rate": 0.86, "false_clarify_rate": 0.05}
    assert check_targets(good) == []
    bad = {"intent_rate": 0.80, "slot_rate": 0.86, "false_clarify_rate": 0.20}
    assert check_targets(bad) == ["intent_rate=80.00% < 90%", "false_clarify_rate=20.00% > 10%"]
    assert check_targets({"intent_rate": 0.9, "slot_rate": None, "false_clarify_rate": 0.0}) == [
        "slot_rate(无数据)"
    ]


# ---- 报告渲染 ----


def test_render_report_summarizes_and_lists_failures():
    metrics = {
        "intent_hits": 8,
        "intent_scored": 10,
        "intent_rate": 0.8,
        "slot_hits": 5,
        "slot_checks": 6,
        "slot_rate": 0.8333,
        "false_clarifies": 1,
        "non_clarify_cases": 10,
        "false_clarify_rate": 0.1,
        "failures": [
            {
                "index": 3,
                "input": "帮我看看这篇论文",
                "expected_intent": "review",
                "got_intent": "draft",
                "expected_slots": {},
                "got_slots": {},
                "expected_clarify": False,
                "got_clarify": True,
                "slot_detail": [{"slot": "topic", "expected": "幻觉", "got": None}],
            }
        ],
    }
    report = render_report(metrics)
    assert "intent 命中 8/10（80.0%）" in report
    assert "槽位抽取 5/6（83.3%）" in report
    assert "误澄清 1/10（10.0%）" in report
    assert "#3 「帮我看看这篇论文」" in report
    assert "intent: 期望 review，实际 draft" in report
    assert "未达基线" in report


def test_render_report_passing_case_has_no_failure_section():
    metrics = {
        "intent_hits": 10,
        "intent_scored": 10,
        "intent_rate": 1.0,
        "slot_hits": 6,
        "slot_checks": 6,
        "slot_rate": 1.0,
        "false_clarifies": 0,
        "non_clarify_cases": 10,
        "false_clarify_rate": 0.0,
        "failures": [],
    }
    report = render_report(metrics)
    assert "全部指标达标" in report
    assert "未达基线" not in report
