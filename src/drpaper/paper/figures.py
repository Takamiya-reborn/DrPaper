"""图表注册表与交付门禁：handle 铸造、注册-引述双向一致性校验。

编号权归 master（figbot 把 handle 当不透明 token）：handle 由注册表按
章内顺序铸造（fig<章>-<序> / tab<章>-<序>）。spec schema 版本、图型白名单
与 handle/嵌入行格式的契约定义在 DrPaperSeed docs/contracts/figbot-interface.md，
本模块是 master 侧实现；figbot 侧各自实现校验，失配即响亮失败（无共享运行时依赖）。

论文侧规则全部在这里机械校验：每张图被引述且先引述后出现、嵌入行与
注册记录逐字一致、表格 spec 与正文表格逐字对账、无图题/未注册的表一律拦下。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from drpaper.paper.markdown_parser import (
    FigureNode,
    HeadingNode,
    ParagraphNode,
    TableNode,
    parse,
)

# spec schema 版本（契约 figbot-interface.md §3/§4；figbot 侧各持同值，失配响亮失败）
SCHEMA_FIGURE = "figbot/figure@0.1"
SCHEMA_TABLE = "figbot/table@0.1"

# 图型白名单（无逃生舱：缺图型是显性 feature request，不是绕过校验的理由）
FIGURE_KINDS = ("bar", "line", "scatter", "box", "violin", "heatmap")

# handle 格式：<fig|tab><章号>-<章内序号>，如 fig2-1 / tab3-2（天然是安全文件名 stem）
HANDLE_FORMAT = re.compile(r"(?:fig|tab)\d+-\d+")


def is_safe_handle(handle: str) -> bool:
    """handle 是否符合家族格式（全匹配）。"""
    return bool(HANDLE_FORMAT.fullmatch(handle))


def figure_embed_line(caption: str, handle: str) -> str:
    """图嵌入行原文：master 铸造，宿主原样粘贴进正文，禁止手写路径。"""
    return f"![图 {handle[3:]} {caption}](figures/{handle}.png)"


def table_caption_line(caption: str, handle: str) -> str:
    """表题行原文（GB/T 7713.2：表题在表上方）。"""
    return f"表 {handle[3:]}：{caption}"


# 正文引述：如「图 2-1」（嵌入行的 alt 由嵌入行规则单独校验，不靠本模式）
FIGURE_MENTION = re.compile(r"图\s*(\d+-\d+)")

# 表题行：如「表 2-1：各方法性能对比」（markdown_parser 的表题行识别是它的宽前缀）
TABLE_CAPTION = re.compile(r"^表\s*(\d+-\d+)\s*[:：]\s*(.+)$")


@dataclass
class FigureEntry:
    """一张已注册图：figbot 渲染产物已转存落盘、台账已登记。"""

    handle: str
    chapter: int
    section: str
    caption: str  # 图题正文（不含编号）
    spec: dict  # 渲染所用完整 spec（含 master 铸的 handle/caption）
    data_sha: str  # 数据载荷指纹（figbot 报告的不透明值）：数据变更须重渲染


@dataclass
class TableEntry:
    """一张已注册表：spec 经 figbot 规范化（宿主转交）并落盘，待 Offibot 构建 docx 三线表。"""

    handle: str
    chapter: int
    section: str
    caption: str  # 表题正文（不含编号）
    spec: dict  # 规范化后的完整 spec
    data_sha: str


@dataclass
class FigRegistry:
    """会话内图表注册表：handle 铸造与注册状态（随会话快照持久化）。"""

    figures: dict[str, FigureEntry] = field(default_factory=dict)
    tables: dict[str, TableEntry] = field(default_factory=dict)
    _counters: dict[int, int] = field(default_factory=dict)  # 章 → 已铸序号

    def mint(self, kind: str, chapter: int) -> str:
        """铸造章内下一序号的 handle（fig2-1 / tab3-2），图与表序号独立、各自单调递增。"""
        prefix = "fig" if kind == "figure" else "tab"
        key = f"{prefix}:{chapter}"
        seq = self._counters.get(key, 0) + 1
        self._counters[key] = seq
        return f"{prefix}{chapter}-{seq}"

    def dump_state(self) -> dict[str, Any]:
        """会话快照：注册表与铸造计数全部落盘。"""
        return {
            "figures": [vars(e) for e in self.figures.values()],
            "tables": [vars(e) for e in self.tables.values()],
            "counters": {str(k): v for k, v in self._counters.items()},
        }

    def load_state(self, state: object) -> None:
        """从快照恢复；坏块逐条跳过，尽可能多恢复。"""
        if not isinstance(state, dict):
            return
        for item in state.get("figures") or []:
            if isinstance(item, dict) and isinstance(item.get("handle"), str):
                self.figures[item["handle"]] = FigureEntry(
                    handle=item["handle"],
                    chapter=int(item.get("chapter", 0)),
                    section=str(item.get("section", "")),
                    caption=str(item.get("caption", "")),
                    spec=item.get("spec") or {},
                    data_sha=str(item.get("data_sha", "")),
                )
        for item in state.get("tables") or []:
            if isinstance(item, dict) and isinstance(item.get("handle"), str):
                self.tables[item["handle"]] = TableEntry(
                    handle=item["handle"],
                    chapter=int(item.get("chapter", 0)),
                    section=str(item.get("section", "")),
                    caption=str(item.get("caption", "")),
                    spec=item.get("spec") or {},
                    data_sha=str(item.get("data_sha", "")),
                )
        for key, value in (state.get("counters") or {}).items():
            if isinstance(key, str) and key.count(":") == 1:
                try:
                    self._counters[key] = int(value)
                except (TypeError, ValueError):
                    continue


# ---- 交付门禁（finish_draft 调用，返回逐条问题） ----

def figure_gate_errors(markdown: str, registry: FigRegistry) -> list[str]:
    """图门禁：嵌入行与注册一致、每图被引述且先引述后出现、注册图必须嵌入。"""
    errors: list[str] = []
    embedded: set[str] = set()
    mentioned_anywhere: set[str] = set()
    for node in parse(markdown):
        if isinstance(node, (ParagraphNode, HeadingNode)):
            mentioned_anywhere |= set(FIGURE_MENTION.findall(node_text(node)))
        elif isinstance(node, FigureNode):
            handle = _handle_from_src(node.src)
            if handle is None:
                errors.append(f"图嵌入行路径不合法「{node.src}」，应使用 register_figure 返回的嵌入行原文")
                continue
            entry = registry.figures.get(handle)
            if entry is None:
                errors.append(f"嵌入图 {handle} 未注册：先 register_figure 再用返回的嵌入行原文")
                continue
            expected_alt = f"图 {handle[3:]} {entry.caption}"
            if node.alt != expected_alt:
                errors.append(f"嵌入图 {handle} 的图题与注册记录不一致，应使用嵌入行原文：{expected_alt}")
            expected_src = f"figures/{handle}.png"
            if node.src != expected_src:
                errors.append(f"嵌入图 {handle} 的路径应为 {expected_src}（禁止手写路径）")
            if handle[3:] not in mentioned_anywhere:
                errors.append(f"图 {handle[3:]} 未在正文引述即嵌入：先写「如图 {handle[3:]} 所示」再放嵌入行")
            if handle in embedded:
                errors.append(f"图 {handle[3:]} 被重复嵌入")
            embedded.add(handle)
    for handle in registry.figures:
        if handle not in embedded:
            errors.append(f"已注册图 {handle[3:]} 未嵌入正文：把注册时返回的嵌入行放入对应节")
    return errors


def table_gate_errors(markdown: str, registry: FigRegistry) -> list[str]:
    """表门禁：表题带编号、有注册 spec、与正文表格逐字对账、注册表必须出现。"""
    errors: list[str] = []
    seen: set[str] = set()
    for node in parse(markdown):
        if not isinstance(node, TableNode):
            continue
        caption = node.caption.strip()
        match = TABLE_CAPTION.match(caption)
        if match is None:
            errors.append("表格缺表题或表题未带编号，格式应为「表 N-M：题名」")
            continue
        number, title = match.group(1), match.group(2).strip()
        handle = f"tab{number}"
        entry = registry.tables.get(handle)
        if entry is None:
            errors.append(f"表 {number} 未注册：先 register_table 提交 spec 再正文引用")
            continue
        if title != entry.caption:
            errors.append(f"表 {number} 的表题与注册记录不一致（注册题名：{entry.caption}）")
        if handle in seen:
            errors.append(f"表 {number} 出现多次")
        seen.add(handle)
        errors.extend(table_cells_mismatch(handle, entry.spec, node))
    for handle, entry in registry.tables.items():
        if handle not in seen:
            errors.append(f"已注册表 {handle[3:]} 未在正文出现：正文需含表题行「表 {handle[3:]}：{entry.caption}」与表格")
    return errors


def table_cells_mismatch(handle: str, spec: dict, node: Any) -> list[str]:
    """spec 与正文表格逐字对账（空白归一后比较）：防 spec 一套数据、正文另一套。

    register_table（注册时对账）与 table_gate_errors（finish_draft 复核）共用。
    """
    errors: list[str] = []
    header = [str(c) for c in spec.get("header") or []]
    if [c.strip() for c in node.header] != [c.strip() for c in header]:
        errors.append(f"表 {handle[3:]} 的表头与 spec 不一致（以 spec 为准，改正文或重新 register_table）")
    spec_rows = [[str(c) for c in row] for row in spec.get("rows") or []]
    if [[c.strip() for c in row] for row in node.rows] != [[c.strip() for c in r] for r in spec_rows]:
        errors.append(f"表 {handle[3:]} 的数据行与 spec 不一致（以 spec 为准，改正文或重新 register_table）")
    return errors


def node_text(node: Any) -> str:
    """段落/标题节点的纯文本（粗体保留、公式剔除）。"""
    if isinstance(node, HeadingNode):
        return node.text
    return "".join(r.text for r in node.runs if not r.math)


def _handle_from_src(src: str) -> str | None:
    """从嵌入行 src（figures/fig2-1.png）反解 handle；不合法返回 None。"""
    parts = src.split("/")
    if len(parts) != 2 or parts[0] != "figures" or not parts[1].endswith(".png"):
        return None
    handle = parts[1][: -len(".png")]
    return handle if is_safe_handle(handle) else None
