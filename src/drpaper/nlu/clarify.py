"""结构化澄清：必填槽位缺失时的封闭式追问与回答合并。

澄清轮是理解层唯一强制接管的场景：本轮不进主 agent，直接把问题
返回给用户；回答合并进槽位后，带着注块进入正常流程。
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from drpaper.nlu.schemas import Clarification, IntentAnalysis, Slots
from drpaper.nlu.state import ConversationState

# 这些 intent 缺少对应槽位时强制澄清；review/polish 缺文本依赖主模型兜底追问，
# 避免多轮指代（「改一下刚才那篇」）造成误澄清
REQUIRED_SLOTS: dict[str, tuple[str, ...]] = {
    "draft": ("topic",),
    "novelty": ("topic",),
    "lit_review": ("topic",),
}

_SLOT_LABELS = {
    "topic": "研究主题/课题",
    "doc_type": "文档类型",
    "word_count": "目标字数",
}

_CANCEL_WORDS = {"算了", "取消", "不用了", "不写了", "不搞了"}


@dataclass
class PendingClarify:
    """待回答的澄清轮：原始输入 + 当前抽取结果，回答到达后合并。"""

    original_input: str
    analysis: IntentAnalysis


def compute_missing(
    intent: str, slots: Slots, state: ConversationState | None = None
) -> list[str]:
    """按 intent 计算缺失的必填槽位（代码侧兜底，不信任模型自报）。

    state 非空时把跨轮槽位一并计入：增量输入（「字数改为 8000」）未带
    topic 不算缺失，否则会触发多余的澄清轮。
    """
    return [
        slot
        for slot in REQUIRED_SLOTS.get(intent, ())
        if not _slot_filled(slot, slots) and not _state_filled(slot, state)
    ]


def ensure_clarification(
    analysis: IntentAnalysis, state: ConversationState | None = None
) -> IntentAnalysis:
    """校准缺失槽位与澄清问题：信息已全则撤掉澄清，缺失且模型没给问题则生成兜底问题。"""
    missing = compute_missing(analysis.intent, analysis.slots, state)
    if not missing:
        return replace(analysis, missing_required=[], clarification=None)
    clarification = analysis.clarification
    if clarification is None:
        clarification = Clarification(question=_fallback_question(missing))
    return replace(analysis, missing_required=missing, clarification=clarification)


def is_cancel(answer: str) -> bool:
    """用户在澄清轮表达放弃（算了/取消等）时不再合并答案。"""
    return answer.strip() in _CANCEL_WORDS


def resolve_clarification(pending: PendingClarify, answer: str) -> IntentAnalysis:
    """把澄清回答合并进槽位并清空澄清轮；回答按缺失槽位类型归位。"""
    analysis = pending.analysis
    text = answer.strip()
    missing = analysis.missing_required or compute_missing(analysis.intent, analysis.slots)
    target = missing[0] if missing else None
    if target == "word_count":
        count = _parse_count(text)
        if count is not None:
            analysis.slots.word_count = count
        else:
            analysis.slots.constraints.append(text)
    elif target == "topic":
        analysis.slots.topic = text
    elif target == "doc_type":
        analysis.slots.doc_type = text
    elif text:
        analysis.slots.constraints.append(text)
    return replace(
        analysis, confidence="high", missing_required=[], clarification=None
    )


def _slot_filled(slot: str, slots: Slots) -> bool:
    if slot == "topic":
        return bool(slots.topic)
    if slot == "doc_type":
        return bool(slots.doc_type)
    if slot == "word_count":
        return slots.word_count is not None
    return False


def _state_filled(slot: str, state: ConversationState | None) -> bool:
    if state is None:
        return False
    if slot == "topic":
        return bool(state.topic)
    if slot == "doc_type":
        return bool(state.doc_type)
    if slot == "word_count":
        return state.word_count is not None
    return False


def _fallback_question(missing: list[str]) -> str:
    """模型没给澄清问题时的兜底：直接点名缺失的槽位。"""
    names = "、".join(_SLOT_LABELS.get(slot, slot) for slot in missing)
    return f"请补充一下你的{names}，用一句话描述即可。"


def _parse_count(text: str) -> int | None:
    """从澄清回答里解析字数：「8000」「1.5万」「五千字」→ 整数，解析不了为 None。"""
    digits = "".join(ch for ch in text if ch.isdigit() or ch == ".")
    if digits:
        try:
            value = float(digits)
        except ValueError:
            return None
        if "万" in text:
            return int(value * 10000)
        if "千" in text:
            return int(value * 1000)
        return int(value)
    cn = {"一": 1000, "二": 2000, "三": 3000, "五": 5000, "八": 8000}
    for ch, value in cn.items():
        if ch in text:
            return value * (10000 if "万" in text else 1)
    return None
