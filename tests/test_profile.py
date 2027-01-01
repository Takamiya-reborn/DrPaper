"""文献库质量画像测试：判型、年份分桶、相似组、引用分布与软提示阈值。"""

from __future__ import annotations

from datetime import date

from drpaper.paper.draft import Section
from drpaper.paper.profile import reference_profile
from tests.fakes import paper


def _ref(uid: str, title: str, year: int = 2024, citations: int = 0, venue: str = ""):
    return paper(uid=uid, title=title, year=year, citations=citations, venue=venue)


def _profile(refs, sections=()):
    # 固定年份锚点：分桶不随测试运行日期漂移
    return reference_profile(refs, list(sections), today=date(2026, 1, 1))


# ---- 判型 ----


def test_types_classification_with_preprint_priority():
    refs = [
        _ref("10.18653/v1/2026.acl-long.1", "Scaling a RAG System"),  # 正式发表一手
        _ref("arxiv:2605.1", "A Survey of Retrieval Augmented Generation"),  # arXiv 综述
        _ref("10.1016/j.ins.2026.1", "Hallucination Review: 综述"),  # DOI 综述
    ]
    types = _profile(refs)["types"]
    # 判型优先级：预印本 > 综述 > 一手（arXiv 综述计入 preprint，发表状态更硬）
    assert types == {"preprint": 1, "survey": 1, "primary": 1}


# ---- 年份分布 ----


def test_year_buckets_anchor_to_current_year():
    refs = [
        _ref("a:1", "Paper One", year=2026),
        _ref("a:2", "Paper Two", year=2025),
        _ref("a:3", "Paper Three", year=2019),
    ]
    year_range = _profile(refs)["year_range"]
    assert (year_range["oldest"], year_range["newest"]) == (2019, 2026)
    # 3 年一档、锚定当前年份：2024-2026 两篇，2018-2020 一篇
    assert year_range["buckets"]["2024-2026"] == 2
    assert year_range["buckets"]["2018-2020"] == 1


def test_year_zero_paper_excluded_from_buckets():
    profile = _profile([_ref("a:1", "Paper", year=0)])
    assert profile["year_range"] == {"oldest": 0, "newest": 0, "buckets": {}}


# ---- 相似组 ----


def test_similar_group_detects_chinese_near_duplicates():
    refs = [
        _ref("a:1", "基于知识图谱的智能问答方法研究"),
        _ref("a:2", "基于知识图谱的智能问答方法设计与实现"),
        _ref("a:3", "大语言模型幻觉缓解综述"),
    ]
    assert _profile(refs)["similar_groups"] == [[1, 2]]


def test_distinct_titles_not_grouped():
    refs = [
        _ref("a:1", "基于知识图谱的智能问答方法研究"),
        _ref("a:2", "Retrieval Augmented Generation for Document Understanding"),
    ]
    assert _profile(refs)["similar_groups"] == []


# ---- 引用分布 ----


def test_section_citations_and_uncited():
    refs = [_ref(f"a:{i}", f"Paper {i}") for i in range(1, 5)]
    sections = [
        Section(name="1 引言", budget=0, content="现有方法[1]与[2,3]存在不足。"),
        Section(name="2 方法", budget=0, content="本文方法基于[2]。"),
        Section(name="3 结论", budget=0, content=""),  # 未提交节不占条目
    ]
    profile = _profile(refs, sections)
    assert profile["section_citations"] == {"1 引言": [1, 2, 3], "2 方法": [2]}
    assert profile["uncited"] == [4]


# ---- 软提示 ----


def test_warnings_fire_at_thresholds():
    refs = [
        _ref("arxiv:1", "Novel Method for RAG", year=2026),  # 预印本（一手）
        _ref("arxiv:2", "Another Method for Agents", year=2026),  # 预印本（一手）
        _ref("10.1/x1", "A Survey of Retrieval Augmented Generation Methods", year=2026),
        _ref("10.1/x2", "A Survey of Retrieval Augmented Generation Techniques", year=2026),
    ]
    sections = [Section(name="1 引言", budget=0, content="引言[3]。")]
    profile = _profile(refs, sections)
    warnings = " ".join(profile["warnings"])
    assert "预印本" in warnings  # 2/4 达 50% 阈值
    assert "综述类" in warnings  # 2/4 达 40% 阈值
    assert "高度相似文献组" in warnings
    assert "未被正文引用" in warnings  # [1][2][4] 未引用


def test_no_warnings_for_healthy_library():
    refs = [
        _ref("10.1/x1", "A Study of RAG", year=2020, citations=120),
        _ref("10.1/x2", "Another Method Paper", year=2025, citations=8),
        _ref("10.1/x3", "Third Empirical Work", year=2026, citations=3),
    ]
    sections = [Section(name="1 引言", budget=0, content="现有研究[1][2][3]。")]
    profile = _profile(refs, sections)
    assert profile["warnings"] == []
    assert profile["cited_stats"] == {"with_citations": 3, "max": 120}


def test_empty_library_gives_clean_profile():
    profile = _profile([])
    assert profile["total"] == 0 and profile["warnings"] == []
