"""改写层测试：中英分流、变体解析、失败降级，以及聚合器的多计划检索。"""

from __future__ import annotations

import json

from drpaper.literature.aggregator import LiteratureAggregator
from drpaper.literature.base import Paper
from drpaper.literature.sources_config import SourceConfig
from drpaper.nlu.rewrite import QueryPlan, rewrite_queries


class FakeRewriteClient:
    """complete 返回预置文本或抛异常，记录调用以断言英文透传不消耗调用。"""

    def __init__(self, reply: str | Exception) -> None:
        self.reply = reply
        self.calls: list[list[dict]] = []

    def complete(self, messages, callbacks=None) -> str:
        self.calls.append(messages)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def rewrite_payload(*queries: dict) -> str:
    return json.dumps({"queries": list(queries)}, ensure_ascii=False)


# ---- rewrite_queries：分流与降级 ----


def test_english_topic_passes_through_without_llm_call():
    client = FakeRewriteClient(ValueError("不应被调用"))
    plans = rewrite_queries("retrieval augmentation hallucination", client)
    assert client.calls == []
    assert plans == [QueryPlan(query="retrieval augmentation hallucination")]


def test_chinese_topic_rewrites_into_english_variants():
    reply = rewrite_payload(
        {"query": '"retrieval augmented generation" AND hallucination',
         "source": "arxiv", "rationale": "布尔组合核心术语"},
        {"query": "LLM hallucination mitigation", "source": "all",
         "rationale": "规范学术表述"},
    )
    plans = rewrite_queries("检索增强生成缓解大模型幻觉", FakeRewriteClient(reply))
    assert [p.query for p in plans] == [
        '"retrieval augmented generation" AND hallucination',
        "LLM hallucination mitigation",
    ]
    assert plans[0].source == "arxiv"


def test_rewrite_failure_falls_back_to_verbatim_topic():
    plans = rewrite_queries("检索增强生成", FakeRewriteClient(RuntimeError("接口错误")))
    assert plans == [QueryPlan(query="检索增强生成")]


def test_rewrite_tolerates_noise_and_cleans_invalid_items():
    reply = "结果如下：```json\n" + rewrite_payload(
        {"query": "hallucination detection", "source": "unknown_source"},  # 非法源归 all
        "不是字典的项",  # 直接跳过
        {"query": ""},  # 空查询跳过
        {"query": "Hallucination  Detection"},  # 与下一条空格不敏感去重
        {"query": "hallucination detection", "source": "openalex"},
        {"query": "factuality evaluation", "rationale": "下位概念"},
    ) + "\n```"
    plans = rewrite_queries("大模型幻觉检测", FakeRewriteClient(reply))
    assert [p.query for p in plans] == ["hallucination detection", "factuality evaluation"]
    assert plans[0].source == "all"


def test_rewrite_caps_at_three_plans():
    reply = rewrite_payload(*[{"query": f"query {i}"} for i in range(5)])
    plans = rewrite_queries("多模态幻觉", FakeRewriteClient(reply))
    assert len(plans) == 3


def test_no_valid_queries_falls_back_to_verbatim_topic():
    plans = rewrite_queries("综述课题", FakeRewriteClient('{"queries": []}'))
    assert plans == [QueryPlan(query="综述课题")]


# ---- 聚合器 search_multi：多计划检索 ----


def paper(uid: str, title: str, citations: int = 0) -> Paper:
    return Paper(uid=uid, title=title, authors=["A"], year=2024,
                 abstract="", url="", citations=citations)


class FakeSource:
    """记录收到的查询并返回预置论文，模拟一个检索源。"""

    def __init__(self, papers: list[Paper]) -> None:
        self.papers = papers
        self.queries: list[str] = []

    def search(self, query: str, max_results: int) -> list[Paper]:
        self.queries.append(query)
        return self.papers[:max_results]


def aggregator(*sources: tuple[FakeSource, str, int]) -> LiteratureAggregator:
    """按 (源, 源名, tier) 组装聚合器；各层 max_results 充足，权重一致。"""
    providers = [
        (src, SourceConfig(name=name, enabled=True, tier=tier, weight=1.0,
                           max_results=10, per_session_calls=10))
        for src, name, tier in sources
    ]
    return LiteratureAggregator(providers=providers, max_total=20, min_authority_score=0)


def test_search_multi_merges_variants_with_cross_plan_dedup():
    arxiv = FakeSource([paper("10.1/a", "RAG Reduces Hallucination", citations=50)])
    openalex = FakeSource([paper("10.1/a", "RAG Reduces Hallucination"),
                           paper("10.2/b", "Survey of LLM Hallucination")])
    agg = aggregator((arxiv, "arxiv", 1), (openalex, "openalex", 1))
    plans = [QueryPlan(query="RAG hallucination", source="arxiv"),
             QueryPlan(query="LLM hallucination survey", source="openalex")]
    results = agg.search_multi(plans, 5)
    # 同 DOI 跨计划去重；两个计划都实际发起过检索
    assert len(results) == 2
    assert arxiv.queries == ["RAG hallucination"]
    assert openalex.queries == ["LLM hallucination survey"]


def test_search_multi_empty_plan_does_not_block_later_plans():
    empty = FakeSource([])
    rich = FakeSource([paper("10.3/c", "Prompting Against Hallucination")])
    agg = aggregator((empty, "arxiv", 1), (rich, "openalex", 1))
    plans = [QueryPlan(query="no hits", source="arxiv"),
             QueryPlan(query="backup variant", source="openalex")]
    results = agg.search_multi(plans, 5)
    assert [p.title for p in results] == ["Prompting Against Hallucination"]
    assert rich.queries == ["backup variant"]  # 前一计划零结果不影响后续计划


def test_search_multi_targeted_source_skips_others():
    arxiv = FakeSource([paper("10.4/d", "Boolean Query Result")])
    openalex = FakeSource([paper("10.5/e", "Should Not Be Called")])
    agg = aggregator((arxiv, "arxiv", 1), (openalex, "openalex", 1))
    results = agg.search_multi([QueryPlan(query='"a" AND "b"', source="arxiv")], 5)
    assert [p.title for p in results] == ["Boolean Query Result"]
    assert openalex.queries == []  # 定向计划不消耗其他源的配额


def test_search_multi_stops_when_target_reached():
    arxiv = FakeSource([paper(f"10.{i}/f", f"Paper {i}") for i in range(3)])
    never = FakeSource([paper("10.9/g", "Never Fetched")])
    agg = aggregator((arxiv, "arxiv", 1), (never, "openalex", 1))
    results = agg.search_multi(
        [QueryPlan(query="q1", source="arxiv"), QueryPlan(query="q2", source="openalex")], 2
    )
    assert len(results) == 2
    assert arxiv.queries == ["q1"]
    assert never.queries == []  # 首计划已达标，变体不再消耗配额


def test_search_multi_accepts_plain_string_plans():
    src = FakeSource([paper("10.6/h", "String Plan Result")])
    agg = aggregator((src, "arxiv", 1))
    results = agg.search_multi(["plain query"], 5)
    assert [p.title for p in results] == ["String Plan Result"]
    assert src.queries == ["plain query"]
