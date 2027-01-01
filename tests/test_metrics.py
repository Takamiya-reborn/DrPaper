"""指标库测试：宿主抽取记录的逐字校验、入库去重、模糊匹配与†单元格台账。"""

from __future__ import annotations

from drpaper.paper.metrics import MetricStore, expected_cell_errors, verified_record
from tests.fakes import paper

QUOTE = "achieves 84.2 accuracy on SST-2"
ABSTRACT = f"Our method {QUOTE} benchmark. Baseline reaches 80.0."

GOOD = {
    "uid": "p1", "dataset": "SST-2", "metric": "Accuracy",
    "method": "Ours", "value": 84.2, "quote": QUOTE,
}


def test_verbatim_quote_required():
    """摘要中的实测数字须逐字引用才能入库；编造数字、编造 quote、坏 uid 一律拒绝。"""
    abstracts = {"p1": ABSTRACT}
    record = verified_record(GOOD, abstracts)
    assert record is not None and record.value == 84.2
    assert verified_record({**GOOD, "value": 99.9, "quote": "achieves 99.9 on SST-2"}, abstracts) is None
    assert verified_record({**GOOD, "quote": "completely made up sentence"}, abstracts) is None
    assert verified_record({**GOOD, "uid": "unknown"}, abstracts) is None
    assert verified_record({**GOOD, "value": "abc"}, abstracts) is None
    assert verified_record({**GOOD, "dataset": ""}, abstracts) is None


def test_store_add_and_fuzzy_match():
    """入库后的记录按归一化名称模糊匹配，容忍大小写与连字符写法差异。"""
    store = MetricStore()
    store.add_record(verified_record(GOOD, {"p1": ABSTRACT}))
    matched, available = store.match("SST2", "accuracy")
    assert len(matched) == 1 and matched[0].value == 84.2
    assert "SST-2 / Accuracy" in available


def test_add_record_dedupes():
    """同一记录重复提交不重复入库（重复重调不会放大统计样本）。"""
    store = MetricStore()
    record = verified_record(GOOD, {"p1": ABSTRACT})
    assert store.add_record(record) is True
    assert store.add_record(record) is False
    assert len(store.match("SST-2", "Accuracy")[0]) == 1


def test_unextracted_then_marked():
    """未核验论文下发摘要；核验标记后不再下发（含无数字论文）。"""
    store = MetricStore()
    p = paper(uid="p1", abstract=ABSTRACT)
    assert store.unextracted([p]) == [p]
    store.mark_extracted(["p1"])  # 宿主看过后即使没有数字也标记，避免反复下发
    assert store.unextracted([p]) == []


def test_expected_cell_errors_flags_unexpected_cells():
    """†单元格必须原样来自 estimate_metric 的台账；改动数字即报错。"""
    issued = ["80.0~83.0†"]
    assert expected_cell_errors(["80.0~83.0†", "90.0"], issued) == []
    errors = expected_cell_errors(["81.0~83.0†"], issued)  # 改动了区间
    assert len(errors) == 1
