"""理解层数据契约：意图/槽位结构、抽取结果的解析与校验。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

INTENTS = (
    "draft",      # 起草论文
    "review",     # 论文诊断
    "polish",     # 学术润色
    "novelty",    # 课题查新
    "lit_review", # 文献综述
    "guidance",   # 研究指导
    "qa",         # 写作方法提问
    "chit_chat",  # 闲聊
)
_CONFIDENCE = ("high", "medium", "low")


@dataclass
class Slots:
    """用户输入中抽到的槽位；topic 一律原文摘录，不翻译不改写。"""

    topic: str | None = None
    doc_type: str | None = None
    word_count: int | None = None
    constraints: list[str] = field(default_factory=list)
    paper_text_present: bool = False


@dataclass
class Clarification:
    """封闭式澄清：问题 + 0~4 个选项（开放问题选项为空）。"""

    question: str
    options: list[str] = field(default_factory=list)


@dataclass
class IntentAnalysis:
    """一条用户输入的理解结果。"""

    intent: str
    slots: Slots
    confidence: str = "medium"
    missing_required: list[str] = field(default_factory=list)
    clarification: Clarification | None = None


def parse_analysis(raw: str) -> IntentAnalysis:
    """从模型输出中解析理解结果；解析失败或结构非法时抛 ValueError。"""
    data = _extract_json(raw)
    raw_slots = data.get("slots") or {}
    clarification = data.get("clarification") or None
    return IntentAnalysis(
        intent=data.get("intent") if data.get("intent") in INTENTS else "qa",
        slots=Slots(
            topic=_clean_str(raw_slots.get("topic")),
            doc_type=_clean_doc_type(raw_slots.get("doc_type")),
            word_count=_clean_int(raw_slots.get("word_count")),
            constraints=_clean_str_list(raw_slots.get("constraints")),
            paper_text_present=bool(raw_slots.get("paper_text_present")),
        ),
        confidence=data.get("confidence") if data.get("confidence") in _CONFIDENCE else "medium",
        missing_required=_clean_str_list(data.get("missing_required")),
        clarification=_parse_clarification(clarification),
    )


def _extract_json(text: str) -> dict:
    """定位首尾大括号截取 JSON；模型偶发包裹解释文字或代码围栏时仍可解析。"""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError(f"模型输出中没有 JSON 对象: {text[:120]!r}")
    data = json.loads(text[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("理解结果不是 JSON 对象")
    return data


def _parse_clarification(raw: object) -> Clarification | None:
    """解析澄清字段；问题为空视为未生成。"""
    if not isinstance(raw, dict):
        return None
    question = str(raw.get("question") or "").strip()
    if not question:
        return None
    return Clarification(question=question, options=_clean_str_list(raw.get("options")))


def _clean_str(value: object) -> str | None:
    """清洗字符串槽位：空串归 None，原文逐字保留。"""
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def _clean_doc_type(value: object) -> str | None:
    """doc_type 的「未指定」归 None，避免注块携带噪声。"""
    text = _clean_str(value)
    return None if text in (None, "未指定") else text


def _clean_int(value: object) -> int | None:
    """字数槽位收敛为整数；非法值归 None。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return None
    return None


def _clean_str_list(value: object) -> list[str]:
    """清洗字符串列表槽位：剔除空白项与非字符串项。"""
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]
