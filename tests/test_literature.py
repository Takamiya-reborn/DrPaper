"""文献层测试：NCPSSD 检索源映射与聚合器定向检索。"""

from __future__ import annotations

import pytest

from drpaper.literature.aggregator import LiteratureAggregator
from drpaper.literature.base import SourceThrottled
from drpaper.literature.sources import ncpssd
from drpaper.literature.sources_config import SourceConfig
from tests.fakes import FakeProvider, paper


# ---- NCPSSD 结果行映射 ----

def _ncpssd_row(**overrides) -> dict:
    row = {
        "data_id": "GQGL2025008045",
        "ik_title": "视觉<font color='red'><b>语言</b></font><b>模型</b>",
        "title": "视觉语言模型",
        "creator": "张三[1];李四",
        "ik_creator": "张三;李四",
        "years": "2025",
        "ik_remark": "本文提出<b>视觉语言模型</b>框架。",
        "remark": None,
        "cbw_name": "国企管理",
        "encryptedUrl": "abcDEF123/",
    }
    row.update(overrides)
    return row


def test_ncpssd_maps_row_fields(monkeypatch):
    captured = {}

    def fake_post_form(url, *, data, headers):
        captured.update(data=data)
        return {"data": {"rows": [_ncpssd_row()]}}

    monkeypatch.setattr(ncpssd, "post_form", fake_post_form)
    papers = ncpssd.NcpssdProvider().search("视觉语言模型", max_results=5)

    assert len(papers) == 1
    p = papers[0]
    assert p.uid == "GQGL2025008045"
    assert p.title == "视觉语言模型"  # 高亮标签已剥离
    assert p.authors == ["张三", "李四"]  # 机构序号标记已清理
    assert p.year == 2025
    assert p.abstract == "本文提出视觉语言模型框架。"
    assert p.venue == "国企管理"
    assert p.citations == 0
    assert p.url == ncpssd._DETAIL_URL + "abcDEF123/"
    # 检索式用双引号包裹题名/关键词字段
    assert captured["data"]["search"] == '(IKTE="视觉语言模型" OR IKST="视觉语言模型")'
    assert captured["data"]["pageSize"] == "5"


def test_ncpssd_multi_word_query_builds_grouped_and(monkeypatch):
    captured = {}

    def fake_post_form(url, *, data, headers):
        captured.update(search=data["search"])
        return {"data": {"rows": []}}

    monkeypatch.setattr(ncpssd, "post_form", fake_post_form)
    assert ncpssd.NcpssdProvider().search('检索增强 生成 "幻觉"', max_results=5) == []
    # 按词拆分、引号剥离、组间 AND
    assert captured["search"] == (
        '(IKTE="检索增强" OR IKST="检索增强") AND '
        '(IKTE="生成" OR IKST="生成") AND (IKTE="幻觉" OR IKST="幻觉")'
    )


def test_ncpssd_handles_missing_and_dirty_fields(monkeypatch):
    monkeypatch.setattr(
        ncpssd, "post_form", lambda *a, **k: {"data": {"rows": [
            _ncpssd_row(data_id=None, id="FALLBACK1", ik_title=None,
                        creator=None, ik_creator=None, years=None),
        ]}}
    )
    (p,) = ncpssd.NcpssdProvider().search("任意", max_results=1)
    assert p.uid == "FALLBACK1"
    assert p.title == "视觉语言模型"  # 兜底用 ik_title 之外的 title 字段
    assert p.authors == []
    assert p.year == 0


def test_ncpssd_empty_query_returns_empty(monkeypatch):
    monkeypatch.setattr(
        ncpssd, "post_form",
        lambda *a, **k: pytest.fail("空查询不应发起请求"),
    )
    assert ncpssd.NcpssdProvider().search('"""', max_results=5) == []


def test_ncpssd_genuine_no_hit_returns_empty(monkeypatch):
    # 真无命中的合法形状：succee=True、total=0、rows=[] —— 不抛限流
    monkeypatch.setattr(ncpssd, "post_form", lambda *a, **k: {
        "code": 200, "succee": True, "data": {"total": 0, "rows": []}
    })
    assert ncpssd.NcpssdProvider().search("不存在的词", max_results=3) == []


def test_ncpssd_soft_throttle_payload_raises(monkeypatch):
    # 软限流载荷：succee=False / data 缺失 / rows 非列表，都要与"无命中"区分
    payloads = [
        {"code": 200, "succee": False, "data": None},
        {"code": 500, "succee": True, "data": None},
        {"code": 200, "succee": True, "data": {}},
        {"code": 200, "succee": True, "data": {"total": None}},
    ]
    for payload in payloads:
        monkeypatch.setattr(ncpssd, "post_form", lambda *a, **k: payload)
        with pytest.raises(SourceThrottled):
            ncpssd.NcpssdProvider().search("视觉语言模型", max_results=3)


def test_ncpssd_waf_non_json_response_raises(monkeypatch):
    def boom(*a, **k):
        raise ValueError("Expecting value: line 1 column 1")

    monkeypatch.setattr(ncpssd, "post_form", boom)
    with pytest.raises(SourceThrottled):
        ncpssd.NcpssdProvider().search("视觉语言模型", max_results=3)


# ---- 聚合器定向检索 ----

def _agg() -> LiteratureAggregator:
    a = FakeProvider(name="alpha", papers=[paper(uid="10.1111/aaa", title="Alpha Paper")])
    b = FakeProvider(name="beta", papers=[paper(uid="beta:1", title="Beta Paper")])
    return LiteratureAggregator(
        providers=[
            (a, SourceConfig("alpha", True, 1, 1.0, 10, 9)),
            (b, SourceConfig("beta", True, 2, 0.8, 10, 9)),
        ],
        max_total=10,
        min_authority_score=0.0,
    )


def test_search_source_targets_single_provider():
    agg = _agg()
    names = agg.source_names()
    assert names == ["alpha", "beta"]
    result = agg.search_source("query", "beta", 10)
    assert [p.uid for p in result] == ["beta:1"]


def test_search_source_unknown_source_returns_empty():
    assert _agg().search_source("query", "nope", 10) == []


def test_search_all_still_covers_tiers():
    assert {p.uid for p in _agg().search("query", 10)} == {"10.1111/aaa", "beta:1"}


def test_aggregator_records_throttled_source():
    # 软限流源被记入 last_throttled，其余源不受影响；名单随下次检索重置
    agg = LiteratureAggregator(
        providers=[
            (FakeProvider(name="alpha", throttled=True),
             SourceConfig("alpha", True, 1, 1.0, 10, 9)),
            (FakeProvider(name="beta", papers=[paper(uid="beta:1", title="Beta Paper")]),
             SourceConfig("beta", True, 2, 0.8, 10, 9)),
        ],
        max_total=10,
        min_authority_score=0.0,
    )
    assert [p.uid for p in agg.search("query", 10)] == ["beta:1"]
    assert agg.last_throttled == ["alpha"]
    assert agg.search_source("query", "beta", 10)
    assert agg.last_throttled == []  # beta 正常，名单重置为空


# ---- GB/T 7714 引用行（对齐知网导出风格） ----

def test_reference_line_journal_uses_jol_and_doi():
    p = paper(
        uid="10.12178/1001-0548.2025187",
        title="大语言模型检索增强生成算法综述",
        authors=["刘国东", "谢静曦", "刘斌然", "李四"],
        venue="计算机应用",
        year=2026,
    )
    line = p.reference_line(1)
    assert line.startswith(
        "[1] 刘国东, 谢静曦, 刘斌然, 等. 大语言模型检索增强生成算法综述[J/OL]. 计算机应用, 2026["
    )
    assert "]. https://doi.org/10.12178/1001-0548.2025187." in line


def test_reference_line_web_resource_uses_ebol():
    p = paper(uid="arxiv:1", authors=["Zhixiao Shen", "Jian-Fei Yu"])
    line = p.reference_line(2)
    assert line.startswith("[2] SHEN Z, YU J-F. A Study of Retrieval Augmented Generation[EB/OL]. (2024)[")
    assert line.endswith("https://example.org/arxiv:1.")


def test_reference_line_latin_authors_use_et_al():
    p = paper(authors=["Ada Lovelace", "Bob Dennis", "Carol Fen", "Dan One"])
    assert p.reference_line(1).startswith("[1] LOVELACE A, DENNIS B, FEN C, et al. ")


def test_reference_line_no_authors_still_well_formed():
    p = paper(authors=[""])
    line = p.reference_line(3)
    assert line.startswith("[3] A Study of Retrieval Augmented Generation[EB/OL].")
