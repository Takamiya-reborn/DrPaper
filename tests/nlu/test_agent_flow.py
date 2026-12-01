"""agent 级理解层流程测试：澄清轮接管、注块注入与失败降级。"""

from __future__ import annotations

import json

from tests.fake_llm import agent_with, chunk


def draft_reply(**slots) -> str:
    payload = {
        "intent": "draft",
        "slots": {"topic": None, "doc_type": None, "word_count": None,
                  "constraints": [], "paper_text_present": False, **slots},
        "confidence": "high",
        "missing_required": [],
        "clarification": None,
    }
    return json.dumps(payload, ensure_ascii=False)


def stub_understanding(agent, reply: str | Exception) -> None:
    """替换理解层用的 complete：主循环仍走 FakeStreamClient。"""

    def complete(messages, callbacks=None) -> str:
        if isinstance(reply, Exception):
            raise reply
        return reply

    agent.llm.complete = complete


def test_missing_topic_triggers_clarification_round(tmp_path):
    agent = agent_with([[chunk("收到，开始起草。", finish="stop")]], tmp_path)
    stub_understanding(agent, draft_reply())
    reply = agent.chat("写篇论文")
    # 本轮不进主 agent：直接返回澄清问题并记入历史
    assert "研究主题" in reply
    assert agent.pending_clarification is not None
    assert agent.messages[-1] == {
        "role": "assistant", "content": agent.pending_clarification
    }


def test_clarification_answer_merges_and_proceeds(tmp_path):
    agent = agent_with([[chunk("收到，开始起草。", finish="stop")]], tmp_path)
    stub_understanding(agent, draft_reply())
    agent.chat("写篇论文")
    reply = agent.chat("检索增强生成缓解大模型幻觉")
    assert reply == "收到，开始起草。"
    user_msg = agent.messages[-2]
    assert user_msg["role"] == "user"
    # 澄清回答合并进槽位；注块在原文上方，原文逐字不动
    assert "<user_intent>" in user_msg["content"]
    assert "topic=检索增强生成缓解大模型幻觉" in user_msg["content"]
    assert user_msg["content"].endswith("写篇论文")
    # 澄清轮已清空，后续输入正常处理
    assert agent.pending_clarification is None


def test_understanding_failure_degrades_to_raw_input(tmp_path):
    agent = agent_with([[chunk("好的。", finish="stop")]], tmp_path)
    stub_understanding(agent, RuntimeError("接口超时"))
    reply = agent.chat("写篇论文")
    assert reply == "好的。"
    assert agent.messages[-2]["content"] == "写篇论文"  # 无注块，行为退回现状


def test_continuation_input_skips_understanding(tmp_path):
    agent = agent_with([[chunk("继续推进。", finish="stop")]], tmp_path)

    def complete(messages, callbacks=None) -> str:
        raise AssertionError("接续输入不应消耗理解层调用")

    agent.llm.complete = complete
    reply = agent.chat("继续")
    assert reply == "继续推进。"
    assert agent.messages[-2]["content"] == "继续"


def test_cancel_word_drops_pending_clarification(tmp_path):
    agent = agent_with([[chunk("好的，已搁置。", finish="stop")]], tmp_path)
    stub_understanding(agent, draft_reply())
    agent.chat("写篇论文")
    assert agent.pending_clarification is not None
    agent.chat("算了")
    assert agent.pending_clarification is None
