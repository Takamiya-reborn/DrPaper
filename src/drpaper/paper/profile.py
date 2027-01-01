"""文献库质量画像：类型配比、年份分布、相似组与引用分布的确定性统计。

只出统计与软提示，不做判断、不做拦截：预印本占比、综述堆砌、同质文献组
这些信号如实呈现给宿主与用户，去留决策在人。阈值是常量而非配置——画像
错了最坏是多一条提示，不需要用户调参。
"""

from __future__ import annotations

import re
from datetime import date

from drpaper.literature.base import Paper
from drpaper.paper.draft import Section
from drpaper.paper.markdown_parser import extract_citations

# 综述类判定关键词：title 命中即计（大小写不敏感，中文直接匹配）
_SURVEY_KEYWORDS = ("survey", "review", "tutorial", "综述", "述评", "展望")

# 预印本判据：arXiv uid 无 DOI，即未正式发表（国内部分高校不计入参考文献）
_PREPRINT_PREFIX = "arxiv:"

# 标题字符 bigram Jaccard 相似阈值：≥ 判为同质文献候选
_SIMILAR_THRESHOLD = 0.6

# 软提示阈值：占比达到即附提示（统计信号，不拦截）
_PREPRINT_WARN_RATIO = 0.5
_SURVEY_WARN_RATIO = 0.4

# 年份分布的档宽（年）
_YEAR_BUCKET_SIZE = 3


def reference_profile(
    references: list[Paper],
    sections: list[Section],
    *,
    today: date | None = None,
) -> dict:
    """文献库质量画像：给宿主与用户的确定性统计块。

    判型优先级：预印本 > 综述 > 一手研究（一篇 arXiv 综述计入 preprint，
    发表状态是更硬的属性）。today 供测试注入年份锚点，生产不传。
    """
    total = len(references)
    types = {"preprint": 0, "survey": 0, "primary": 0}
    for paper in references:
        types[_classify(paper)] += 1

    years = [p.year for p in references if p.year > 0]
    profile: dict = {
        "total": total,
        "types": types,
        "year_range": _year_profile(years, today or date.today()),
        "cited_stats": {
            "with_citations": sum(1 for p in references if p.citations > 0),
            "max": max((p.citations for p in references), default=0),
        },
        "similar_groups": _similar_groups(references),
        "section_citations": _section_citations(sections),
    }
    cited = {n for ids in profile["section_citations"].values() for n in ids}
    profile["uncited"] = [i for i in range(1, total + 1) if i not in cited]
    profile["warnings"] = _warnings(profile, total)
    return profile


def _classify(paper: Paper) -> str:
    """单篇判型：预印本 / 综述 / 一手研究（按优先级取一类）。"""
    if paper.uid.lower().startswith(_PREPRINT_PREFIX):
        return "preprint"
    title = paper.title.lower()
    if any(keyword in title or keyword in paper.title for keyword in _SURVEY_KEYWORDS):
        return "survey"
    return "primary"


def _year_profile(years: list[int], today: date) -> dict:
    """年份画像：最早/最晚 + 3 年一档分布（锚定当前年份向前分桶）。"""
    if not years:
        return {"oldest": 0, "newest": 0, "buckets": {}}
    current = today.year
    buckets: dict[str, int] = {}
    for year in years:
        # 桶末年 = 当前年 - k*3，桶键形如 "2024-2026"
        end = current - ((current - year) // _YEAR_BUCKET_SIZE) * _YEAR_BUCKET_SIZE
        key = f"{end - _YEAR_BUCKET_SIZE + 1}-{end}"
        buckets[key] = buckets.get(key, 0) + 1
    return {
        "oldest": min(years),
        "newest": max(years),
        "buckets": dict(sorted(buckets.items(), reverse=True)),
    }


def _similar_groups(references: list[Paper]) -> list[list[int]]:
    """标题高度相似的文献组（1 起始编号，组内升序，按首元素排序）。

    字符 bigram Jaccard：token 拆分对中文标题无效（整题无空格成一个
    token），改用相邻字符对集合；并查集聚簇避免链式相似的碎片化分组。
    """
    grams = [_bigrams(p.title) for p in references]
    parent = list(range(len(references)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(references)):
        for j in range(i + 1, len(references)):
            if _jaccard(grams[i], grams[j]) >= _SIMILAR_THRESHOLD:
                parent[find(i)] = find(j)

    clusters: dict[int, list[int]] = {}
    for i in range(len(references)):
        clusters.setdefault(find(i), []).append(i + 1)
    groups = [sorted(v) for v in clusters.values() if len(v) >= 2]
    return sorted(groups, key=lambda g: g[0])


def _bigrams(title: str) -> set[str]:
    """归一化标题的字符 bigram 集合（\\w 保留 CJK 与字母数字）。"""
    cleaned = re.sub(r"[^\w]+", "", title.lower())
    return {cleaned[i:i + 2] for i in range(len(cleaned) - 1)} if len(cleaned) >= 2 else set()


def _jaccard(a: set[str], b: set[str]) -> float:
    """Jaccard 相似度；任一集合为空（标题过短）按 0 处理，避免短题误配。"""
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _section_citations(sections: list[Section]) -> dict[str, list[int]]:
    """各已提交节引用的文献编号（升序去重）；未提交的节不占条目。"""
    result: dict[str, list[int]] = {}
    for section in sections:
        if not section.content:
            continue
        result[section.name] = sorted(set(extract_citations(section.content)))
    return result


def _warnings(profile: dict, total: int) -> list[str]:
    """软提示：统计信号如实呈现，去留由用户决定。"""
    if total == 0:
        return []
    messages: list[str] = []
    preprint = profile["types"]["preprint"]
    if preprint / total >= _PREPRINT_WARN_RATIO:
        messages.append(
            f"预印本（未正式发表）占 {preprint}/{total}——部分高校不计入参考文献，"
            "是否替换为正式发表版由用户决定"
        )
    survey = profile["types"]["survey"]
    if survey / total >= _SURVEY_WARN_RATIO:
        messages.append(
            f"综述类占 {survey}/{total}——综述堆砌易显灌水，建议保留代表性 1~2 篇"
        )
    if profile["similar_groups"]:
        groups = "、".join(f"[{','.join(map(str, g))}]" for g in profile["similar_groups"])
        messages.append(f"库内存在高度相似文献组：{groups}——疑似同质文献，去留由用户决定")
    if profile["uncited"]:
        uncited = "、".join(map(str, profile["uncited"]))
        messages.append(f"文献未被正文引用：[{uncited}]——或补引或移除")
    return messages
