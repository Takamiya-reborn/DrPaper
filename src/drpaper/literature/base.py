"""文献层公开接口：论文数据模型与检索源协议。"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

_CJK = re.compile(r"[\u4e00-\u9fff]")
_DOI = re.compile(r"^10\.\d{4,9}/\S+$")


class SourceThrottled(Exception):
    """检索源软限流/反爬拦截：HTTP 层正常但载荷不是合法检索结果。

    与"无命中"是两回事：无命中是合法载荷（total=0、rows=[]），限流是
    异常载荷（succee=False、字段缺失、WAF 页面等）。上游必须区分——
    空结果不加限流标记会被模型误读为"该查询无文献"。
    """

    def __init__(self, source: str, detail: str = "") -> None:
        self.source = source
        super().__init__(detail or f"source {source} throttled or blocked")


def normalize_ws(text: str) -> str:
    """连续空白折叠为单个空格（API 返回的标题/摘要常有换行污染）。"""
    return " ".join(text.split())


def clean_authors(names: Iterable[str]) -> list[str]:
    """去除空作者名并 strip。"""
    return [name.strip() for name in names if name and name.strip()]


def _latin_name(name: str) -> str:
    """西文姓名转 GB/T 7714 著录（姓全大写 + 名首字母）：
    'Zhixiao Shen' → 'SHEN Z'，连字符名 'Jian-Fei Yu' → 'YU J-F'。"""
    tokens = [t for t in re.split(r"[\s.\-]+", name.strip()) if t]
    if len(tokens) <= 1:
        return name.upper()
    initials = "-".join(t[0].upper() for t in tokens[:-1])
    return f"{tokens[-1].upper()} {initials}"


def _gb_authors(names: Iterable[str]) -> str:
    """GB/T 7714 作者著录：≤3 位全列，>3 位取前 3 位加 '等'/'et al'。"""
    clean = [n.strip() for n in names if n and n.strip()]
    if not clean:
        return ""
    western = all(not _CJK.search(n) for n in clean)
    shown = [_latin_name(n) for n in clean[:3]] if western else clean[:3]
    if len(clean) <= 3:
        return ", ".join(shown)
    return ", ".join(shown) + (", et al" if western else ", 等")


@dataclass(frozen=True)
class Paper:
    """一条文献的元数据（检索 API 或用户外接文献文件均可；预期性内容只要明确标注即可用于引导实验方向）。"""

    uid: str  # 唯一标识，如 arXiv ID、DOI 或 local:<hash>
    title: str
    authors: list[str]
    year: int
    abstract: str
    url: str
    tags: list[str] = field(default_factory=list)
    citations: int = 0  # 被引次数，权威度评分用；检索源未提供时为 0
    venue: str = ""  # 期刊/会议名，预印本或源未提供时为空
    origin: str = ""  # "user" = 用户外接文献库，空串 = 在线检索源

    def reference_line(self, index: int) -> str:
        """生成 GB/T 7714-2015 顺序编码制条目（对齐知网导出风格）。

        有刊名按网络首发式著录 [J/OL]（本服务器无卷期页数据，依标准可省）；
        无刊名作纯联机资源 [EB/OL]。获取路径 DOI 优先，联机条目附当天 [引用日期]。
        """
        authors = _gb_authors(self.authors)
        head = f"[{index}] " + (f"{authors}. " if authors else "")
        cited = f"[{date.today():%Y-%m-%d}]"
        path = self.access_path()
        if self.venue:
            meta = f"{self.venue}, {self.year}" if self.year > 0 else self.venue
            return f"{head}{self.title}[J/OL]. {meta}{cited}. {path}."
        if self.year > 0:
            return f"{head}{self.title}[EB/OL]. ({self.year}){cited}. {path}."
        return f"{head}{self.title}[EB/OL]. {cited}. {path}."

    def access_path(self) -> str:
        """获取路径：DOI 形态的 uid 优先，否则退回检索源给的 url。"""
        if _DOI.match(self.uid):
            return f"https://doi.org/{self.uid}"
        return self.url

    def verify_hint(self) -> str:
        """验真方式：告诉用户如何逐条核验这条文献并获取原文。"""
        if _DOI.match(self.uid):
            return (
                f"DOI 核验：打开 https://doi.org/{self.uid}，应跳转到出版方页面，"
                "核对题名、作者、年份一致后下载原文"
            )
        if self.url:
            return (
                f"链接核验：打开 {self.url} 核对题名、作者、年份一致后下载原文；"
                "链接失效时按题名在知网等平台人工检索"
            )
        return f"人工核验：按题名「{self.title}」与作者在知网/Google Scholar 检索原文"


class SearchProvider(Protocol):
    """文献检索源协议：新增数据源（如 OpenAlex）实现此协议即可。"""

    name: str

    def search(self, query: str, max_results: int) -> list[Paper]:
        """按关键词检索，返回真实元数据列表。"""
        ...
