"""Markdown 子集解析测试：节点类型、行内格式、公式、表格与引用提取。"""

from __future__ import annotations

from drpaper.paper.markdown_parser import (
    MathNode,
    ParagraphNode,
    TableNode,
    TitleNode,
    extract_citations,
    parse,
)

DOC = """# 检索增强生成研究

## 1 引言

大语言模型存在幻觉问题[1]。**缓解手段**包括检索外部知识 $E=mc^2$。

$$\\frac{a}{b}$$

## 2 实验

表 1：各方法性能对比
| 方法 | 准确率 |
| --- | --- |
| 基线 | 80.0 |
| 本文 | 83.0 |
"""


def nodes_by_kind(doc=DOC):
    nodes = parse(doc)
    return nodes


def test_title_and_headings():
    nodes = nodes_by_kind()
    assert isinstance(nodes[0], TitleNode) and nodes[0].text == "检索增强生成研究"
    headings = [n for n in nodes if n.kind == "heading"]
    assert [h.text for h in headings] == ["1 引言", "2 实验"]
    assert all(h.level == 1 for h in headings)


def test_paragraph_runs_preserve_inline_format():
    nodes = nodes_by_kind()
    para = next(n for n in nodes if n.kind == "paragraph" and "幻觉" in "".join(r.text for r in n.runs))
    kinds = [(r.bold, r.math) for r in para.runs]
    assert (True, False) in kinds and (False, True) in kinds
    math_run = next(r for r in para.runs if r.math)
    assert math_run.text == "E=mc^2"


def test_display_math_node():
    nodes = nodes_by_kind()
    math = [n for n in nodes if isinstance(n, MathNode)]
    assert len(math) == 1 and "\\frac{a}{b}" in math[0].text


def test_table_with_caption_and_rows():
    nodes = nodes_by_kind()
    tables = [n for n in nodes if isinstance(n, TableNode)]
    assert len(tables) == 1
    table = tables[0]
    assert "性能对比" in table.caption
    assert table.header == ["方法", "准确率"]
    assert table.rows == [["基线", "80.0"], ["本文", "83.0"]]


def test_extract_citations():
    assert extract_citations("见[1]与[2, 3]以及[45]") == {1, 2, 3, 45}
    assert extract_citations("无引用文本[abc]") == set()
