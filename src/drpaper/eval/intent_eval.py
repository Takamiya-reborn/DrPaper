"""意图评测：NLU 理解层回归评测。

对意图回归集逐条跑理解层，统计三个指标：intent 命中率、必填槽位抽取
准确率、误澄清率（信息已全却追问）。指代/增量类用例预置对话状态、
只评槽位与澄清。评测需真实模型调用（每条一次小请求），经 agent 内置
工具 run_intent_eval 按需触发，不进常规测试；目标基线见 INTENT_TARGETS。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from drpaper.nlu.router import understand
from drpaper.nlu.schemas import INTENTS, IntentAnalysis, Slots
from drpaper.nlu.state import ConversationState

# 内置意图回归集（随包分发，同 sources.yaml / baseline.yaml 模式）
INTENT_CASES_PATH = Path(__file__).parent / "intent_cases.yaml"

# 目标基线：全部达标才算通过（规划 P4）
INTENT_TARGETS = {"intent_rate": 0.90, "slot_rate": 0.85, "false_clarify_rate": 0.10}

# 槽位比较时剥掉的引号与句末标点：topic 逐字摘录，模型可能带上原文的引号
_STRIP_CHARS = "「」『』\"'""''。，,. "


@dataclass
class IntentCase:
    """一条回归用例：原文 + 期望意图（可省）+ 期望槽位 + 期望澄清 + 预置状态。"""

    input: str
    intent: str | None = None
    slots: dict[str, Any] = field(default_factory=dict)
    clarify: bool = False
    given: dict[str, Any] = field(default_factory=dict)


def load_cases(path: Path | None = None) -> list[IntentCase]:
    """加载意图回归集；字段类型不合法时抛 ValueError（数据作者的错误）。"""
    data = yaml.safe_load((path or INTENT_CASES_PATH).read_text(encoding="utf-8"))
    rows = (data or {}).get("cases")
    if not isinstance(rows, list) or not rows:
        raise ValueError("intent_cases.yaml 缺少 cases 列表")
    cases: list[IntentCase] = []
    for i, row in enumerate(rows):
        if not isinstance(row, dict) or not str(row.get("input") or "").strip():
            raise ValueError(f"第 {i + 1} 条用例缺 input")
        intent = row.get("intent")
        if intent is not None and intent not in INTENTS:
            raise ValueError(f"第 {i + 1} 条用例 intent 非法: {intent!r}")
        if not isinstance(row.get("slots") or {}, dict):
            raise ValueError(f"第 {i + 1} 条用例 slots 非法")
        if not isinstance(row.get("given") or {}, dict):
            raise ValueError(f"第 {i + 1} 条用例 given 非法")
        cases.append(
            IntentCase(
                input=str(row["input"]),
                intent=intent,
                slots=row.get("slots") or {},
                clarify=row.get("clarify") is True,
                given=row.get("given") or {},
            )
        )
    return cases


def run_intent_eval(
    llm: Any, cases: list[IntentCase] | None = None
) -> dict[str, Any]:
    """逐条执行理解层并打分，返回指标与逐条失败明细。"""
    if cases is None:
        cases = load_cases()
    intent_total = intent_hits = 0
    slot_total = slot_hits = 0
    false_total = false_clarifies = 0
    failures: list[dict[str, Any]] = []
    for index, case in enumerate(cases, start=1):
        state = ConversationState.from_json(case.given)
        analysis = understand(llm, case.input, state=state)
        if analysis is None:  # 理解层失败：意图与槽位按未命中计，视为未澄清
            analysis = IntentAnalysis(intent="", slots=Slots(), confidence="low")
        ok = True

        if case.intent is not None:
            intent_total += 1
            if analysis.intent == case.intent:
                intent_hits += 1
            else:
                ok = False

        matched, total, slot_detail = _match_slots(case.slots, analysis.slots)
        slot_total += total
        slot_hits += matched
        if matched < total:
            ok = False

        clarified = analysis.clarification is not None
        if not case.clarify:
            false_total += 1
            if clarified:
                false_clarifies += 1
                ok = False

        if not ok:
            failures.append(
                {
                    "index": index,
                    "input": case.input,
                    "expected_intent": case.intent,
                    "got_intent": analysis.intent,
                    "expected_slots": case.slots,
                    "got_slots": _slots_dump(analysis.slots),
                    "expected_clarify": case.clarify,
                    "got_clarify": clarified,
                    "slot_detail": slot_detail,
                }
            )
    metrics = {
        "n_cases": len(cases),
        "intent_scored": intent_total,
        "intent_hits": intent_hits,
        "intent_rate": round(intent_hits / intent_total, 4) if intent_total else None,
        "slot_checks": slot_total,
        "slot_hits": slot_hits,
        "slot_rate": round(slot_hits / slot_total, 4) if slot_total else None,
        "non_clarify_cases": false_total,
        "false_clarifies": false_clarifies,
        "false_clarify_rate": (
            round(false_clarifies / false_total, 4) if false_total else None
        ),
        "failures": failures,
    }
    return metrics


def check_targets(metrics: dict[str, Any]) -> list[str]:
    """对照目标基线，返回未达标的指标名列表（空列表 = 全部达标）。"""
    missed = []
    for name, target in INTENT_TARGETS.items():
        value = metrics.get(name)
        if value is None:
            missed.append(f"{name}(无数据)")
        elif name == "false_clarify_rate" and value > target:
            missed.append(f"{name}={value:.2%} > {target:.0%}")
        elif name != "false_clarify_rate" and value < target:
            missed.append(f"{name}={value:.2%} < {target:.0%}")
    return missed


def render_report(metrics: dict[str, Any]) -> str:
    """把评测指标渲染为人类可读报告（内置工具结果与调试共用）。"""
    def line(label: str, hits: int, total: int, rate: float | None) -> str:
        return f"{label} {hits}/{total}（{rate:.1%}）" if rate is not None else f"{label} 无数据"

    lines = [
        line("intent 命中", metrics["intent_hits"], metrics["intent_scored"], metrics["intent_rate"]),
        line("槽位抽取", metrics["slot_hits"], metrics["slot_checks"], metrics["slot_rate"]),
        line(
            "误澄清", metrics["false_clarifies"], metrics["non_clarify_cases"],
            metrics["false_clarify_rate"],
        ),
    ]
    for failure in metrics["failures"]:
        lines.append(f"\n#{failure['index']} 「{failure['input']}」")
        if failure["expected_intent"] != failure["got_intent"]:
            lines.append(f"  intent: 期望 {failure['expected_intent']}，实际 {failure['got_intent']}")
        for miss in failure["slot_detail"]:
            lines.append(f"  {miss['slot']}: 期望 {miss['expected']!r}，实际 {miss['got']!r}")
        if failure["expected_clarify"] != failure["got_clarify"]:
            lines.append(f"  clarify: 期望 {failure['expected_clarify']}，实际 {failure['got_clarify']}")
    missed = check_targets(metrics)
    if missed:
        lines.append(f"\n未达基线：{'; '.join(missed)}")
    else:
        lines.append("\n全部指标达标。")
    return "\n".join(lines)


def _match_slots(
    expected: dict[str, Any], slots: Slots
) -> tuple[int, int, list[dict[str, Any]]]:
    """逐项核对期望槽位，返回（命中数, 总数, 未命中明细）。"""
    got = {
        "topic": slots.topic,
        "doc_type": slots.doc_type,
        "word_count": slots.word_count,
        "constraints": slots.constraints,
        "paper_text_present": slots.paper_text_present,
    }
    matched, total, misses = 0, 0, []
    for key, want in expected.items():
        total += 1
        have = got.get(key)
        if key == "constraints":
            ok = all(_norm(v) in [_norm(c) for c in (have or [])] for v in (want or []))
        elif key in ("topic", "doc_type"):
            ok = have is not None and _norm(have) == _norm(want)
        elif key == "word_count":
            ok = have is not None and int(have) == int(want)
        else:
            ok = bool(have) is bool(want)
        if ok:
            matched += 1
        else:
            misses.append({"slot": key, "expected": want, "got": have})
    return matched, total, misses


def _norm(value: Any) -> str:
    """槽位比较归一化：剥引号/句末标点/空白，英文大小写不敏感。"""
    return "".join(ch for ch in str(value).strip().lower() if ch not in _STRIP_CHARS)


def _slots_dump(slots: Slots) -> dict[str, Any]:
    return {
        "topic": slots.topic,
        "doc_type": slots.doc_type,
        "word_count": slots.word_count,
        "constraints": slots.constraints,
        "paper_text_present": slots.paper_text_present,
    }
