"""图表注册与门禁测试：handle 铸造、register_figure/table 流程、交付门禁。

编排形态：figbot（独立 MCP 服务器）已由宿主调完渲染/校验，master 测试只覆盖
登记侧（铸号、staging 产物转存、对账、门禁）——figbot 侧行为以替身文件模拟。
"""

from __future__ import annotations

import json

from tests.fakes import make_toolbox, staged_files

parse = json.loads


def setup_outline(tb, sections=(("第2章 实验与分析", 0),)):
    """提纲确认完成、可提交图表/正文的 ToolBox。"""
    tb._begin_draft({"title": "T", "sections": [{"name": n, "budget": b} for n, b in sections]})
    tb._confirm_outline({"user_approved": True})


def fig_args(tmp_path, section="第2章 实验与分析", caption="各方法准确率对比", **over):
    """一次合法的图登记参数（staging 产物由替身工厂造出，模拟 figbot 已渲染成功）。"""
    spec = {
        "schema": "figbot/figure@0.1",
        "kind": "bar",
        "chapter": 2,
        "series": [{"name": "本文方法", "values": [82.1, 84.5]}],
        "x": {"label": "方法", "categories": ["基线A", "基线B"]},
        "y": {"label": "准确率（%）"},
    }
    args = {
        "spec": spec,
        "files": staged_files(tmp_path),
        "data_sha256": "ab12cd34",
        "section": section,
        "caption": caption,
    }
    return {**args, **over}


def tab_args(section="第2章 实验与分析", caption="各方法性能对比", **over):
    """一次合法的表登记参数（spec 为 figbot.validate_table 的 normalized 返回，†单元格取自台账）。"""
    spec = {
        "schema": "figbot/table@0.1",
        "chapter": 2,
        "header": ["方法", "准确率（%）"],
        "rows": [["基线A", "81.3"], ["本文方法", "83.5~85.2†"]],
        "align": ["l", "r"],
    }
    args = {"spec": spec, "data_sha256": "ef56ab78", "section": section, "caption": caption}
    return {**args, **over}


# ---- 注册表：handle 铸造与快照 ----

def test_registry_mints_sequential_per_chapter():
    from drpaper.paper.figures import FigRegistry

    reg = FigRegistry()
    assert reg.mint("figure", 2) == "fig2-1"
    assert reg.mint("figure", 2) == "fig2-2"
    assert reg.mint("table", 2) == "tab2-1"
    assert reg.mint("figure", 3) == "fig3-1"


def test_registry_snapshot_roundtrip():
    from drpaper.paper.figures import FigRegistry

    reg = FigRegistry()
    reg.mint("figure", 2)
    state = reg.dump_state()
    restored = FigRegistry()
    restored.load_state(state)
    assert restored.mint("figure", 2) == "fig2-2"


def test_register_figure_requires_confirmation(tmp_path):
    tb = make_toolbox(tmp_path)
    tb._begin_draft({"title": "T", "sections": [{"name": "S", "budget": 0}]})
    assert "error" in parse(tb._register_figure(fig_args(tmp_path, section="S")))


def test_register_figure_ok(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_outline(tb)
    result = parse(tb._register_figure(fig_args(tmp_path)))
    assert result["status"] == "ok"
    assert result["handle"] == "fig2-1"
    assert result["embed_line"] == "![图 2-1 各方法准确率对比](figures/fig2-1.png)"
    assert result["data_sha256"] == "ab12cd34"  # 不透明值原样透传
    from pathlib import Path

    figures_dir = Path(tb._paper_dir()) / "figures"
    assert (figures_dir / "fig2-1.png").exists()
    assert (figures_dir / "fig2-1.svg").exists()
    assert (figures_dir / "fig2-1.spec.json").exists()
    manifest = json.loads((Path(tb._paper_dir()) / "manifest.json").read_text(encoding="utf-8"))
    entry = manifest["artifacts"]["fig2-1.png"]
    assert entry["tool"] == "register_figure"
    assert entry["kind"] == "figure" and entry["handle"] == "fig2-1"
    assert entry["data_sha256"] == "ab12cd34"  # figbot 报告的不透明值原样登记
    assert tb.registry.figures["fig2-1"].caption == "各方法准确率对比"


def test_register_figure_missing_files_rejected(tmp_path):
    """figbot 未渲染 / staging 产物缺失时登记被拒，编号未消耗。"""
    tb = make_toolbox(tmp_path)
    setup_outline(tb)
    args = fig_args(tmp_path)
    args["files"] = {"png": str(tmp_path / "无.png"), "svg": str(tmp_path / "无.svg")}
    result = parse(tb._register_figure(args))
    assert "error" in result and "渲染产物不存在" in result["error"]
    assert "fig2-1" not in tb.registry.figures


def test_register_figure_missing_data_sha_rejected(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_outline(tb)
    result = parse(tb._register_figure(fig_args(tmp_path, data_sha256="")))
    assert "error" in result and "data_sha256" in result["error"]


def test_register_figure_caption_with_number_rejected(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_outline(tb)
    result = parse(tb._register_figure(fig_args(tmp_path, caption="图 2-1 各方法对比")))
    assert "error" in result and "不得自带编号" in result["error"]


def test_register_figure_replace_keeps_handle(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_outline(tb)
    parse(tb._register_figure(fig_args(tmp_path)))
    result = parse(tb._register_figure(fig_args(tmp_path, caption="修正版图题", replace="fig2-1")))
    assert result["status"] == "ok" and result["handle"] == "fig2-1"
    assert tb.registry.figures["fig2-1"].caption == "修正版图题"
    next_result = parse(tb._register_figure(fig_args(tmp_path)))
    assert next_result["handle"] == "fig2-2"  # replace 不消耗新序号


EMBED = "![图 2-1 各方法准确率对比](figures/fig2-1.png)"


def finish(tb, content):
    parse(tb._submit_section({"name": "第2章 实验与分析", "content": content}))
    return parse(tb._finish_draft({}))


def test_finish_draft_figure_flow_ok(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_outline(tb)
    parse(tb._register_figure(fig_args(tmp_path)))
    tb.target_chars = 10
    result = finish(tb, f"如图 2-1 所示，各方法对比如下。\n\n{EMBED}")
    assert result["status"] == "ok"


def test_finish_draft_figure_gate_errors(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_outline(tb)
    parse(tb._register_figure(fig_args(tmp_path)))
    tb.target_chars = 10
    # 已注册未嵌入
    result = finish(tb, "如图 2-1 所示，各方法对比如下。")
    assert result["status"] == "figure_error"
    # 嵌入但缺先引述
    result = finish(tb, f"各方法对比如下。\n\n{EMBED}")
    assert result["status"] == "figure_error" and any("先写" in e for e in result["errors"])
    # 引述了未注册的图
    result = finish(tb, "如图 3-1 所示。\n\n![图 3-1 伪造](figures/fig3-1.png)")
    assert result["status"] == "figure_error"


# ---- register_table 工作流 ----

BODY_TABLE = (
    "各方法对比如表 2-1 所示。\n\n"
    "表 2-1：各方法性能对比\n"
    "| 方法 | 准确率（%） |\n"
    "| --- | --- |\n"
    "| 基线A | 81.3 |\n"
    "| 本文方法 | 83.5~85.2† |"
)


def table_toolbox(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_outline(tb)
    tb._issued_cells.append("83.5~85.2†")
    tb.target_chars = 10
    return tb


def test_register_table_ok_with_reconciliation(tmp_path):
    tb = table_toolbox(tmp_path)
    parse(tb._submit_section({"name": "第2章 实验与分析", "content": BODY_TABLE}))
    result = parse(tb._register_table(tab_args()))
    assert result["status"] == "ok" and result["handle"] == "tab2-1"
    assert result["caption_line"] == "表 2-1：各方法性能对比"
    assert result["data_sha256"] == "ef56ab78"
    assert parse(tb._finish_draft({}))["status"] == "ok"


def test_register_table_rejects_body_mismatch(tmp_path):
    tb = table_toolbox(tmp_path)
    parse(tb._submit_section({"name": "第2章 实验与分析", "content": BODY_TABLE}))
    args = tab_args()
    args["spec"]["rows"] = [["基线A", "90.0"], ["本文方法", "83.5~85.2†"]]
    result = parse(tb._register_table(args))
    assert result["status"] == "invalid" and any("不一致" in e for e in result["errors"])


def test_register_table_rejects_ledger_out_cell(tmp_path):
    tb = table_toolbox(tmp_path)
    args = tab_args()
    args["spec"]["rows"] = [["基线A", "81.3"], ["本文方法", "99.9~100.0†"]]
    result = parse(tb._register_table(args))
    assert result["status"] == "invalid" and any("estimate_metric" in e for e in result["errors"])


def test_finish_draft_table_gate_unregistered(tmp_path):
    tb = table_toolbox(tmp_path)
    result = finish(tb, BODY_TABLE)
    assert result["status"] == "table_error"
    assert any("未注册" in e for e in result["errors"])


def test_finish_draft_table_gate_caption_drift(tmp_path):
    tb = table_toolbox(tmp_path)
    parse(tb._submit_section({"name": "第2章 实验与分析", "content": BODY_TABLE}))
    parse(tb._register_table(tab_args(caption="正确题名")))
    drifted = BODY_TABLE.replace("各方法性能对比", "漂移后的题名")
    result = finish(tb, drifted)
    assert result["status"] == "table_error" and any("表题" in e for e in result["errors"])
