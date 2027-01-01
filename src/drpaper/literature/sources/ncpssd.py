"""NCPSSD（国家哲学社会科学文献中心）检索源实现。

国家公益平台，中文期刊/集刊/学位论文免登录检索；无官方 API，
走站点前端同款检索接口（searchHandler/search，POST 表单返回 JSON）。
本源按会话预算低频调用（用户主动检索，非批量抓取）。
"""

from __future__ import annotations

import re
from typing import Any

from drpaper.literature.base import Paper, SourceThrottled, clean_authors, normalize_ws
from drpaper.literature.sources.http import post_form

# NCPSSD 站内检索端点（前端页面同款，POST 表单返回 JSON）
_API_URL = "https://www.ncpssd.cn/searchHandler/search"

# 检索式模板：IKTE = 题名，IKST = 关键词，二者任一命中即返回。
# 多词查询按词拆分后各组间用 AND 连接（实测同字段多条件 AND 会返回 0），
# 组内用 OR 命中任一字段；实测 "(IKTE='a' OR IKST='a') AND (IKTE='b' OR IKST='b')" 可用
_TERM_GROUP = '(IKTE="{t}" OR IKST="{t}")'

# 参与检索的最大词数：再多会过度收窄结果
_MAX_TERMS = 4

# 结果列表页 URL：接口要求带上，供服务端识别来源
_REFERER = "https://www.ncpssd.cn/Literature/articlelist"

# 详情页 URL 前缀（params 由接口返回的 encryptedUrl 提供）
_DETAIL_URL = "https://www.ncpssd.cn/Literature/secure/articleinfo?params="

# 结果字段中的检索高亮标签
_TAG_RE = re.compile(r"<[^>]+>")

# 作者名后的机构序号标记，如 "王初明[1]"、"马捷[1,2]"
_AFFIL_MARK_RE = re.compile(r"\[[\d,，\s]+\]")


class NcpssdProvider:
    """基于 NCPSSD 站内检索接口的中文文献检索实现（免费、免 key）。"""

    name = "ncpssd"

    def search(self, query: str, max_results: int = 5) -> list[Paper]:
        """按关键词检索 NCPSSD（中文关键词，检索题名与关键词字段）。"""
        expr = _build_expr(query)
        if not expr:
            return []
        try:
            data = post_form(
                _API_URL,
                data={
                    "search": expr,
                    "pageNum": "1",
                    "pageSize": str(max_results),
                    "sort": "",
                    "sType": "0",
                    "ajaxKeys": "",
                },
                headers={"Referer": _REFERER, "X-Requested-With": "XMLHttpRequest"},
            )
        except ValueError as exc:
            # 站方反爬拦截常返回非 JSON 页面（WAF/验证页），与限流同性质
            raise SourceThrottled(self.name, f"non-JSON response: {exc}") from exc
        return [_to_paper(row) for row in _extract_rows(data, self.name)]


def _extract_rows(data: Any, source: str) -> list[Any]:
    """校验响应形状并取出结果行：软限流的异常载荷与"无命中"在此分流。

    实测正常形状：succee=True、data 是 dict、rows 是列表（无命中时
    total=0、rows=[]）。succee=False、data 缺失、rows 非列表都属于
    限流/拦截信号，抛 SourceThrottled 让上层退避重试，而不是伪装成
    "该查询无文献"的空结果。
    """
    if not isinstance(data, dict) or data.get("succee") is False:
        raise SourceThrottled(source, f"abnormal payload: {str(data)[:120]}")
    payload = data.get("data")
    if not isinstance(payload, dict):
        raise SourceThrottled(source, "payload missing data object")
    rows = payload.get("rows")
    if not isinstance(rows, list):
        raise SourceThrottled(source, "payload missing rows list")
    return rows


def _build_expr(query: str) -> str:
    """把查询词组装成 NCPSSD 检索式：拆词 → 各词组内命中题名/关键词 → 组间 AND。

    检索式由双引号包裹词项，剥离查询中的引号避免破坏结构。
    """
    terms = [t for t in query.replace('"', " ").split() if t][: _MAX_TERMS]
    return " AND ".join(_TERM_GROUP.format(t=t) for t in terms)


def _to_paper(row: dict) -> Paper:
    """把 NCPSSD 结果行映射为 Paper（字段缺失时安全兜底）。"""
    encrypted = row.get("encryptedUrl") or ""
    return Paper(
        uid=row.get("data_id") or row.get("id") or "",
        title=_clean(row.get("ik_title")) or _clean(row.get("title")),
        authors=clean_authors(
            _AFFIL_MARK_RE.sub("", name).strip()
            for name in _split_authors(row)
        ),
        year=_to_year(row.get("years")),
        abstract=_clean(row.get("ik_remark")) or _clean(row.get("remark")),
        url=_DETAIL_URL + encrypted,
        tags=[],
        citations=0,  # 接口未提供被引数
        venue=row.get("cbw_name") or "",
    )


def _split_authors(row: dict) -> list[str]:
    """作者字段：单串或分号分隔的多作者串。"""
    raw = row.get("creator") or row.get("ik_creator") or ""
    return raw.replace("；", ";").split(";") if raw else []


def _clean(text: str | None) -> str:
    """剥离 HTML 高亮标签并折叠空白。"""
    return normalize_ws(_TAG_RE.sub("", text)) if text else ""


def _to_year(raw: str | None) -> int:
    """年份字段为字符串，解析失败按 0 处理（权威度评分兼容）。"""
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return 0
