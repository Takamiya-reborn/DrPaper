"""意图与槽位抽取：每轮一次受限补全，产出 <user_intent> 注块。

软路由：注块只给主模型参考，用户原文逐字不动；调用失败或解析失败时
静默返回 None，行为退回无理解层的现状。
"""

from __future__ import annotations

from drpaper.llm.client import LLMClient
from drpaper.nlu.clarify import ensure_clarification
from drpaper.nlu.prompts import NLU_SYSTEM_PROMPT
from drpaper.nlu.schemas import IntentAnalysis, parse_analysis
from drpaper.nlu.state import ConversationState, render_state

# 短而明确的接续输入直接放行，不消耗理解层调用
_SKIP_INPUTS = {
    "继续", "接着写", "接着来", "好", "好的", "嗯", "嗯嗯", "行", "可以",
    "是的", "对的", "对", "ok", "okk", "收到", "同意", "不要批注", "不用了",
    "谢谢", "再见",
}


def understand(
    llm: LLMClient, user_input: str, state: ConversationState | None = None
) -> IntentAnalysis | None:
    """抽取意图与槽位；接续输入或失败时返回 None（不注块，直接放行）。

    state 非空时把已确认槽位作为上下文带给理解层，支持增量消解
    （「换个方向」「字数改为 8000」只改对应槽位，未提及的沿用旧值）。
    """
    if _is_continuation(user_input):
        return None
    content = user_input
    known = render_state(state) if state else ""
    if known:
        content = (
            f"<known_slots>\n{known}\n"
            "（以上为此前各轮已确认的槽位。只抽取本条输入中明确给出或修改的槽位，"
            "本条未提及的槽位填 null，不要照抄旧值；本条不是新课题时不判必填缺失。）\n"
            "</known_slots>\n"
            f"{user_input}"
        )
    try:
        raw = llm.complete(
            [
                {"role": "system", "content": NLU_SYSTEM_PROMPT},
                {"role": "user", "content": content},
            ]
        )
        return ensure_clarification(parse_analysis(raw), state)
    except Exception:  # noqa: BLE001 - 理解层失败不阻断对话，退回主模型自行判断
        return None


def render_block(
    analysis: IntentAnalysis, deltas: list[str] | None = None, carried: str = ""
) -> str:
    """渲染 <user_intent> 注块，附在用户原文上方；无可注内容返回空串。

    deltas 是状态合并的变化说明（如 topic: 换为「多模态幻觉」(原: ...)），
    carried 是本轮未提及、从状态延续的槽位。
    """
    lines = [f"intent: {analysis.intent} (confidence: {analysis.confidence})"]
    slots = analysis.slots
    slot_parts = []
    if slots.topic:
        slot_parts.append(f"topic={slots.topic}")
    if slots.doc_type:
        slot_parts.append(f"doc_type={slots.doc_type}")
    if slots.word_count is not None:
        slot_parts.append(f"word_count={slots.word_count}")
    if slots.paper_text_present:
        slot_parts.append("paper_text=已附带论文文本")
    if slot_parts:
        lines.append("slots: " + "; ".join(slot_parts))
    if slots.constraints:
        lines.append("constraints: " + "；".join(slots.constraints))
    if deltas:
        lines.append("changed: " + "；".join(deltas))
    if carried:
        lines.append("carried: " + carried)
    if analysis.confidence == "low":
        lines.append("note: 理解层置信度较低，请以用户原文为准，必要时向用户确认。")
    if len(lines) == 1:
        return ""
    return "<user_intent>\n" + "\n".join(lines) + "\n</user_intent>"


def _is_continuation(user_input: str) -> bool:
    """短而明确的接续输入（继续/好/不要批注等）跳过理解层。"""
    return user_input.strip().lower() in _SKIP_INPUTS
