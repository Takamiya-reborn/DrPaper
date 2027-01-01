"""检索 query 改写：中文课题 → 英文学术检索词的多变体查询计划。

英文输入原样透传（零额外调用）；中文输入用主模型一次受限补全改写，
失败时退回原文直传——检索永不因改写层中断。改写只发生在调用方与
聚合器之间，聚合器本身不感知改写细节。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from drpaper.llm.client import LLMClient

# 查询可定向的源，与 sources.yaml 的源名保持一致
SOURCES = ("all", "arxiv", "openalex", "semantic_scholar")
_MAX_PLANS = 3
_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")

REWRITE_SYSTEM_PROMPT = """你是 DrPaper 的检索词改写层。你的唯一任务：把用户给出的研究课题（通常是中文）改写成英文学术检索查询，输出一个 JSON 对象。不回答问题、不执行检索、不解释。

## 输出格式（仅输出一个 JSON 对象，禁止任何解释文字）

{
  "queries": [
    {"query": "英文学术检索词", "source": "all | arxiv | openalex | semantic_scholar", "rationale": "一句话说明这条查询覆盖什么"}
  ]
}

## 改写规则

- 输出 2~3 条变体查询，覆盖：核心术语的规范学术表述、术语别名或上下位概念；相似度过高的查询不要重复输出。
- 用学术表述而非直译：换成该领域的规范术语（如「大模型幻觉」对应 hallucination、LLM hallucination、factuality、misinformation）。
- 查询一律英文；保留必要的布尔语法（AND / OR / 引号短语），由 source 决定写法自由度。
- source 定向：布尔语法的精确组合指向 arxiv；宽泛的概念检索用 all；无法确定时默认 all。
- 与用户课题无关的扩展话题不要出现，变体必须围绕同一课题。
"""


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


def extract_json(text: str) -> dict:
    """定位首尾大括号截取 JSON；模型偶发包裹解释文字或代码围栏时仍可解析。"""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError(f"模型输出中没有 JSON 对象: {text[:120]!r}")
    data = json.loads(text[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("模型输出不是 JSON 对象")
    return data
