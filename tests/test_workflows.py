"""WorkflowManager 测试：阶段链注入、只前进不回退与 reset 重置。"""

from __future__ import annotations

from pathlib import Path

from drpaper.workflows.manager import WorkflowManager


def make_manager(tmp_path: Path) -> WorkflowManager:
    base = tmp_path / "wf"
    demo = base / "demo"
    (demo / "stages").mkdir(parents=True)
    (demo / "WORKFLOW.md").write_text(
        "---\nname: demo-flow\ndescription: 测试流程\n---\n总则正文",
        encoding="utf-8",
    )
    (demo / "stages" / "01-clarify.md").write_text(
        "---\nstage: 澄清\nentry_tools: search_literature\n---\n澄清阶段文档",
        encoding="utf-8",
    )
    (demo / "stages" / "02-research.md").write_text(
        "---\nstage: 调研\nentry_tools: research_topic\n---\n调研阶段文档",
        encoding="utf-8",
    )
    empty = tmp_path / "empty-user"
    empty.mkdir()
    return WorkflowManager(base_dir=base, user_dir=empty)


def test_index_prompt_lists_workflow_and_stage_chain(tmp_path):
    wf = make_manager(tmp_path)
    index = wf.index_prompt()
    assert "demo-flow" in index and "测试流程" in index
    assert "澄清 → 调研" in index


def test_first_entry_injects_overview_and_stage_doc(tmp_path):
    wf = make_manager(tmp_path)
    doc = wf.enter_doc("search_literature")
    assert "总则正文" in doc and "澄清阶段文档" in doc


def test_reentry_same_stage_no_injection(tmp_path):
    wf = make_manager(tmp_path)
    wf.enter_doc("search_literature")
    assert wf.enter_doc("search_literature") == ""


def test_later_stage_skips_earlier_overview(tmp_path):
    wf = make_manager(tmp_path)
    doc = wf.enter_doc("research_topic")  # 直接进入第 2 阶段
    assert "调研阶段文档" in doc
    assert "澄清阶段文档" not in doc
    assert "总则正文" in doc  # 首次启用 workflow 附带总则


def test_back_to_earlier_stage_no_reinjection(tmp_path):
    wf = make_manager(tmp_path)
    wf.enter_doc("research_topic")
    assert wf.enter_doc("search_literature") == ""  # 只前进不回退


def test_reset_allows_reinjection(tmp_path):
    wf = make_manager(tmp_path)
    wf.enter_doc("research_topic")
    wf.reset()
    doc = wf.enter_doc("search_literature")
    assert "总则正文" in doc and "澄清阶段文档" in doc


def test_unknown_tool_no_doc(tmp_path):
    wf = make_manager(tmp_path)
    assert wf.enter_doc("set_target_chars") == ""
