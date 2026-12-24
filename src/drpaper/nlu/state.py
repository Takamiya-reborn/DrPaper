"""对话状态跟踪：跨轮槽位记忆与增量消解。

新输入的槽位覆盖状态中对应槽位（完整新指令），未提及的槽位沿用旧值
（「换个方向」「字数改为 8000」等指代只改单一槽位，其余保留）。
合并结果以变化说明（delta）与延续槽位（carried）形式随 <user_intent>
注块一并提供；状态随会话快照持久化，断点恢复后槽位不丢。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from drpaper.nlu.schemas import IntentAnalysis, Slots


@dataclass
class ConversationState:
    """跨轮槽位记忆：只记用户明确给出过的值，模型不确定的值不入状态。"""

    topic: str | None = None
    doc_type: str | None = None
    word_count: int | None = None
    constraints: list[str] = field(default_factory=list)

    def to_json(self) -> dict:
        return {
            "topic": self.topic,
            "doc_type": self.doc_type,
            "word_count": self.word_count,
            "constraints": list(self.constraints),
        }

    @classmethod
    def from_json(cls, data: object) -> ConversationState:
        """从快照恢复；坏块返回空白状态，不带病恢复。"""
        if not isinstance(data, dict):
            return cls()
        constraints = [c for c in data.get("constraints") or [] if isinstance(c, str)]
        word_count = data.get("word_count")
        topic = data.get("topic")
        doc_type = data.get("doc_type")
        return cls(
            topic=topic if isinstance(topic, str) and topic else None,
            doc_type=doc_type if isinstance(doc_type, str) and doc_type else None,
            word_count=word_count if isinstance(word_count, int) else None,
            constraints=constraints,
        )


def render_state(state: ConversationState) -> str:
    """紧凑单行状态摘要，供理解层提示词与状态块使用；空状态返回空串。"""
    parts = []
    if state.topic:
        parts.append(f"topic={state.topic}")
    if state.doc_type:
        parts.append(f"doc_type={state.doc_type}")
    if state.word_count is not None:
        parts.append(f"word_count={state.word_count}")
    if state.constraints:
        parts.append("constraints=" + "；".join(state.constraints))
    return "; ".join(parts)


def update_state(
    state: ConversationState, analysis: IntentAnalysis
) -> tuple[list[str], str]:
    """把本轮理解结果合并进状态，返回（变化说明行, 延续槽位行）。

    置信度低时不合并（错误的覆盖会污染后续轮次），延续槽位照常返回；
    constraints 做并集累积，覆盖式撤回（如「这次要批注」）交给主模型处理。
    """
    if analysis.confidence == "low":
        # 本轮抽取值不可信，延续项按完整状态给出（不能按本轮 slots 过滤）
        return [], _carry(state, Slots())
    deltas: list[str] = []
    slots = analysis.slots
    if slots.topic and slots.topic != state.topic:
        deltas.append(
            f"topic: 换为「{slots.topic}」(原: {state.topic})"
            if state.topic
            else f"topic: {slots.topic}"
        )
        state.topic = slots.topic
    if slots.doc_type and slots.doc_type != state.doc_type:
        deltas.append(
            f"doc_type: {slots.doc_type} (原: {state.doc_type})"
            if state.doc_type
            else f"doc_type: {slots.doc_type}"
        )
        state.doc_type = slots.doc_type
    if slots.word_count is not None and slots.word_count != state.word_count:
        deltas.append(
            f"word_count: {slots.word_count} (原: {state.word_count})"
            if state.word_count is not None
            else f"word_count: {slots.word_count}"
        )
        state.word_count = slots.word_count
    for constraint in slots.constraints:
        if constraint not in state.constraints:
            state.constraints.append(constraint)
            deltas.append(f"constraints: 新增「{constraint}」")
    return deltas, _carry(state, slots)


def _carry(state: ConversationState, slots: Slots) -> str:
    """本轮未提及、从状态延续的槽位，供主模型在指代不完整时参考。"""
    parts = []
    if not slots.topic and state.topic:
        parts.append(f"topic={state.topic}")
    if not slots.doc_type and state.doc_type:
        parts.append(f"doc_type={state.doc_type}")
    if slots.word_count is None and state.word_count is not None:
        parts.append(f"word_count={state.word_count}")
    remaining = [c for c in state.constraints if c not in slots.constraints]
    if remaining:
        parts.append("constraints=" + "；".join(remaining))
    return "; ".join(parts)
