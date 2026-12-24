"""检索 query 改写：中文课题 → 英文学术检索词的多变体查询计划。

英文输入原样透传（零额外调用）；中文输入用主模型一次受限补全改写，
失败时退回原文直传——检索永不因改写层中断。改写只发生在 agent 与
聚合器之间，聚合器本身不感知改写细节。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from drpaper.llm.client import LLMClient
from drpaper.nlu.prompts import REWRITE_SYSTEM_PROMPT
from drpaper.nlu.schemas import extract_json

# 查询可定向的源，与 sources.yaml 的源名保持一致
SOURCES = ("all", "arxiv", "openalex", "semantic_scholar")
_MAX_PLANS = 3
_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")


@dataclass(frozen=True)
class QueryPlan:
    """一条检索计划：改写后的查询 + 建议定向的源 + 改写理由。"""

    query: str
    source: str = "all"
    rationale: str = ""


def rewrite_queries(topic: str, llm: LLMClient) -> list[QueryPlan]:
    """把课题改写为检索计划列表；英文透传、改写失败透传，永不返回空列表。"""
    if not _CJK.search(topic):
        return [QueryPlan(query=topic)]
    try:
        raw = llm.complete(
            [
                {"role": "system", "content": REWRITE_SYSTEM_PROMPT},
                {"role": "user", "content": topic},
            ]
        )
        plans = _parse_plans(raw)
    except Exception:  # noqa: BLE001 - 改写失败退回原文直传，不阻断检索
        plans = None
    return plans or [QueryPlan(query=topic)]


def _parse_plans(raw: str) -> list[QueryPlan]:
    """解析模型输出的查询计划：剔除非法项、跨条目去重、上限 3 条。"""
    items = extract_json(raw).get("queries")
    if not isinstance(items, list):
        return []
    plans: list[QueryPlan] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        query = str(item.get("query") or "").strip()
        key = re.sub(r"\s+", "", query.lower())
        if not key or key in seen:
            continue
        seen.add(key)
        source = item.get("source")
        plans.append(
            QueryPlan(
                query=query,
                source=source if source in SOURCES else "all",
                rationale=str(item.get("rationale") or "").strip(),
            )
        )
        if len(plans) >= _MAX_PLANS:
            break
    return plans
