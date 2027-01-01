"""指标库测试：摘要数字逐字校验抽取、模糊匹配与†单元格台账。"""

from __future__ import annotations

import json

from drpaper.paper.metrics import MetricStore, expected_cell_errors
from tests.fake_llm import FakeLLM, paper

QUOTE = "achieves 84.2 accuracy on SST-2"
ABSTRACT = f"Our method {QUOTE} benchmark. Baseline reaches 80.0."


def make_store() -> MetricStore:
    return MetricStore()


def test_extract_verbatim_quote_required(tmp_path):
    """摘要中的实测数字须逐字引用才能入库；编造数字被丢弃。"""
    store = make_store()
    llm = FakeLLM(chat_reply=json.dumps([
        {  # 合法：quote 在摘要中逐字出现
            "uid": "p1", "dataset": "SST-2", "metric": "Accuracy",
            "method": "Ours", "value": 84.2, "quote": QUOTE,
        },
        {  # 编造：quote 不在摘要中 → 丢弃
            "uid": "p1", "dataset": "SST-2", "metric": "Accuracy",
            "method": "Fake", "value": 99.9, "quote": "achieves 99.9 on SST-2",
        },
    ]))
    store.ensure_extracted(llm, [paper(uid="p1", abstract=ABSTRACT)])
    matched, available = store.match("SST2", "accuracy")  # 模糊匹配容忍写法差异
    assert len(matched) == 1 and matched[0].value == 84.2
    assert "SST-2 / Accuracy" in available


def test_extract_unparsable_reply_raises_for_retry(tmp_path):
    """解析失败抛 ValueError：上层把错误喂回模型重试，不静默丢数据。"""
    import pytest

    store = make_store()
    llm = FakeLLM(chat_reply="不是 JSON")
    with pytest.raises(ValueError, match="不是合法 JSON"):
        store.ensure_extracted(llm, [paper(uid="p1", abstract=ABSTRACT)])


def test_each_paper_extracted_once(tmp_path):
    store = make_store()
    llm = FakeLLM(chat_reply="[]")
    p = paper(uid="p1", abstract=ABSTRACT)
    store.ensure_extracted(llm, [p])
    store.ensure_extracted(llm, [p])
    assert len(llm.prompts) == 1  # 第二次调用不再触发抽取


def test_expected_cell_errors_flags_unexpected_cells():
    """†单元格必须原样来自 estimate_metric 的台账；改动数字即报错。"""
    issued = ["80.0~83.0†"]
    assert expected_cell_errors(["80.0~83.0†", "90.0"], issued) == []
    errors = expected_cell_errors(["81.0~83.0†"], issued)  # 改动了区间
    assert len(errors) == 1
