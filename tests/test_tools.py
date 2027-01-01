"""ToolBox 核心工具行为测试：检索登记、提纲确认门禁、字数门禁、finish 校验与状态工具。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from drpaper.literature.base import SourceThrottled
from tests.fakes import make_toolbox, paper


def parse(result: str) -> dict:
    """解析工具返回的 JSON（阶段文档附在 JSON 之后，截断解析）。"""
    return json.loads(result.split("\n\n---\n\n", 1)[0])


def setup_draft(tb, sections=(("1 引言", 300), ("2 方法", 300))):
    """提交大纲并确认，返回提纲节名列表。"""
    result = parse(tb._begin_draft({
        "title": "检索增强生成缓解大模型幻觉研究",
        "sections": [{"name": n, "budget": b} for n, b in sections],
    }))
    assert result["status"] == "pending_confirmation"
    assert parse(tb._confirm_outline({"user_approved": True}))["status"] == "ok"


def verify_refs(tb):
    """走完文献验真流程（report → 用户确认），解锁 submit_section。"""
    parse(tb._verify_references({"action": "report"}))
    parse(tb._verify_references({"action": "confirm", "user_approved": True}))


# ---- 检索与登记 ----


def test_search_registers_papers_with_index(tmp_path):
    tb = make_toolbox(tmp_path, papers=[paper(), paper(uid="arxiv:2", title="Another")])
    result = parse(tb._search_literature({"query": "retrieval augmented generation"}))
    assert [r["index"] for r in result["results"]] == [1, 2]
    assert len(tb.draft.references) == 2


def test_search_without_register_keeps_library_empty(tmp_path):
    tb = make_toolbox(tmp_path, papers=[paper()])
    result = parse(tb._search_literature({"query": "llm hallucination", "register": False}))
    assert result["results"] and "index" not in result["results"][0]
    assert tb.draft.references == []


def test_search_empty_query_rejected(tmp_path):
    tb = make_toolbox(tmp_path)
    assert "error" in parse(tb._search_literature({"query": ""}))


class ThrottleOnceProvider:
    """首次检索抛软限流、重试即恢复的检索源（验证工具层退避重试路径）。"""

    name = "flaky"

    def __init__(self, papers) -> None:
        self.papers = papers
        self.calls = 0

    def search(self, query, max_results):
        self.calls += 1
        if self.calls == 1:
            self.last_throttled = [self.name]
            raise SourceThrottled(self.name)
        self.last_throttled = []
        return self.papers[:max_results]


class PartialThrottleProvider:
    """返回结果但带限流名单的检索源（验证部分源限流的 warning 路径）。"""

    name = "partial"

    def __init__(self, papers) -> None:
        self.papers = papers

    def search(self, query, max_results):
        self.last_throttled = ["fake"]
        return self.papers[:max_results]


def test_search_throttled_reports_marker_not_silent_empty(tmp_path, monkeypatch):
    # 空结果 + 限流名单：服务端退避重试一次，仍限流则回传限流标记与等待时长
    monkeypatch.setattr("drpaper.agent.tools.time.sleep", lambda s: None)
    tb = make_toolbox(tmp_path)
    tb.provider.throttled = True
    result = parse(tb._search_literature({"query": "rag"}))
    assert result["results"] == []
    assert result["throttled"] is True
    assert result["throttled_sources"] == ["fake"]
    assert result["retry_after_seconds"] == 180
    assert "hint" in result


def test_search_throttled_recovers_on_server_retry(tmp_path, monkeypatch):
    # 首次限流、重试恢复：模型看到的是正常结果，无需自己处理限流
    monkeypatch.setattr("drpaper.agent.tools.time.sleep", lambda s: None)
    tb = make_toolbox(tmp_path, provider=ThrottleOnceProvider([paper()]))
    result = parse(tb._search_literature({"query": "rag"}))
    assert result["results"] and "throttled" not in result
    assert tb.provider.calls == 2


def test_search_partial_throttle_keeps_results_with_warning(tmp_path):
    # 有结果但部分源被限流：结果照常返回，附 warning 让模型判断是否补检
    tb = make_toolbox(tmp_path, provider=PartialThrottleProvider([paper()]))
    result = parse(tb._search_literature({"query": "rag"}))
    assert result["results"]
    assert "限流" in result["warning"]
    assert result["throttled_sources"] == ["fake"]
    assert "throttled" not in result


# ---- 提纲确认门禁 ----


def test_confirm_requires_explicit_user_approval(tmp_path):
    tb = make_toolbox(tmp_path)
    tb._begin_draft({"title": "T", "sections": [{"name": "1 引言", "budget": 300}]})
    # user_approved 未置 true：拒绝自行确认
    assert "error" in parse(tb._confirm_outline({}))
    assert "error" in parse(tb._confirm_outline({"user_approved": False}))
    assert parse(tb._confirm_outline({"user_approved": True}))["status"] == "ok"


def verify_refs(tb):
    """走完文献验真流程（report → 用户确认），解锁 submit_section。"""
    parse(tb._verify_references({"action": "report"}))
    parse(tb._verify_references({"action": "confirm", "user_approved": True}))


def test_submit_before_confirmation_rejected(tmp_path):
    tb = make_toolbox(tmp_path)
    tb._begin_draft({"title": "T", "sections": [{"name": "1 引言", "budget": 300}]})
    result = parse(tb._submit_section({"name": "1 引言", "content": "字" * 300}))
    assert "error" in result


def test_begin_draft_resets_confirmation(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_draft(tb, (("1 引言", 0),))
    assert parse(tb._get_session_state({}))["outline_confirmed"] is True
    # 重新提交提纲 → 确认状态复位
    tb._begin_draft({"title": "T2", "sections": [{"name": "1 引言", "budget": 0}]})
    assert parse(tb._get_session_state({}))["outline_confirmed"] is False


# ---- 字数门禁 ----


def test_submit_section_budget_bounds(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_draft(tb, (("1 引言", 300),))
    # 低于预算 85%（255 字）→ too_short
    assert parse(tb._submit_section({"name": "1 引言", "content": "字" * 200}))["status"] == "too_short"
    # 超出预算 130%（390 字）→ too_long
    assert parse(tb._submit_section({"name": "1 引言", "content": "字" * 400}))["status"] == "too_long"
    # 区间内 → ok
    ok = parse(tb._submit_section({"name": "1 引言", "content": "字" * 300}))
    assert ok["status"] == "ok" and ok["chars"] == 300


def test_submit_reports_citation_out_of_range(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_draft(tb, (("1 引言", 0),))
    content = "。" + "字" * 100 + "[5]" + "字" * 100 + "。"
    result = parse(tb._submit_section({"name": "1 引言", "content": content}))
    assert result["status"] == "ok" and result["warning"]  # [5] 超出空文献库


def test_set_target_chars_bounds(tmp_path):
    tb = make_toolbox(tmp_path)
    assert "error" in parse(tb._set_target_chars({"target_chars": 100}))
    assert parse(tb._set_target_chars({"target_chars": 8000}))["status"] == "ok"
    assert tb.target_chars == 8000


# ---- finish_draft 门禁 ----


def test_finish_reports_missing_sections(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_draft(tb)
    result = parse(tb._finish_draft({}))
    assert result["status"] == "incomplete" and result["missing"] == ["1 引言", "2 方法"]


def test_finish_blocks_unquantified_intensifier(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_draft(tb, (("1 引言", 0),))
    tb._set_target_chars({"target_chars": 500})  # 绕过总字数门禁，聚焦断言门禁
    tb.draft.references.append(paper())
    verify_refs(tb)
    tb._submit_section({"name": "1 引言", "content": "本文方法的准确率显著提升，性能大幅改善。" + "相关研究综述见文献[1]。" + "字" * 450})
    result = parse(tb._finish_draft({}))
    assert result["status"] == "unquantified_claims"
    assert result["errors"][0]["backed_by"] == "none"


def test_finish_blocks_citation_error(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_draft(tb, (("1 引言", 0),))
    tb._set_target_chars({"target_chars": 500})
    # 未检索任何文献，正文引用 [1] → citation_error
    tb._submit_section({"name": "1 引言", "content": "现有方法存在不足[1]。" + "字" * 450})
    assert parse(tb._finish_draft({}))["status"] == "citation_error"


def test_finish_passes_with_quantified_content(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_draft(tb, (("1 引言", 0),))
    tb._set_target_chars({"target_chars": 500})
    tb.draft.references.append(paper())
    verify_refs(tb)
    content = "相比基线方法，本文方法的准确率提升了 3.2%[1]。" + "该方法在多个公开数据集上进行了系统验证。" * 30
    tb._submit_section({"name": "1 引言", "content": content})
    result = parse(tb._finish_draft({}))
    assert result["status"] == "ok" and result["total_chars"] > 0


# ---- 交付与状态工具 ----


def test_get_draft_returns_markdown_and_references(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_draft(tb, (("1 引言", 0),))
    tb.draft.references.append(paper())
    verify_refs(tb)
    tb._submit_section({"name": "1 引言", "content": "引言正文，引用文献[1]。"})
    result = parse(tb._get_draft({}))
    assert result["status"] == "ok"
    assert "引言正文" in result["markdown"]
    assert result["references"][0]["index"] == 1
    paper_dir = Path(result["handoff_dir"])
    assert paper_dir.parent == tmp_path / "papers"
    assert paper_dir.name.split("-")[0] == tb.draft.paper_id
    # 全文与文献库同时落盘，台账登记了本次产出
    assert (paper_dir / "draft.md").exists()
    assert (paper_dir / "references.json").exists()
    manifest = json.loads((paper_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["artifacts"]["draft.md"]["tool"] == "get_draft"
    assert manifest["artifacts"]["draft.md"]["sha256"]


def test_paper_dir_stable_across_snapshot_roundtrip(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_draft(tb, (("1 引言", 0),))
    tb._submit_section({"name": "1 引言", "content": "正文。"})
    tb._get_draft({})
    first = Path(parse(tb._get_draft({}))["handoff_dir"])
    # 快照恢复（新 ToolBox 载入旧会话）后产物目录不漂移；测试直调内部方法
    # 绕过了统一落盘包装，先手工落一次快照
    tb.store.save(tb.snapshot())
    tb2 = make_toolbox(tmp_path)
    tb2.restore(json.loads((tmp_path / "session.json").read_text(encoding="utf-8")))
    second = Path(parse(tb2._get_draft({}))["handoff_dir"])
    assert second == first


def test_get_draft_empty_library_writes_empty_file(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_draft(tb, (("1 引言", 0),))
    tb._submit_section({"name": "1 引言", "content": "无引用正文。"})
    result = parse(tb._get_draft({}))
    assert result["references"] == []


def test_reset_session_clears_state(tmp_path):
    tb = make_toolbox(tmp_path, papers=[paper()])
    setup_draft(tb, (("1 引言", 0),))
    tb._submit_section({"name": "1 引言", "content": "正文。"})
    tb._issued_cells.append("80~90†")
    assert parse(tb._reset_session({}))["status"] == "ok"
    assert tb.draft.title == "" and tb.draft.references == []
    assert tb.todo.steps == [] and tb._issued_cells == []
    assert tb._outline_confirmed is False and tb.target_chars == 5000


def test_verify_report_includes_reference_profile(tmp_path):
    tb = make_toolbox(tmp_path, papers=[paper()])
    setup_draft(tb, (("1 引言", 0),))
    tb.draft.references.append(paper())
    result = parse(tb._verify_references({"action": "report"}))
    profile = result["profile"]
    assert profile["total"] == 1
    assert profile["types"]["preprint"] == 1  # fakes.paper 默认 arxiv uid
    assert "预印本" in " ".join(profile["warnings"])


def test_review_draft_includes_reference_profile(tmp_path):
    tb = make_toolbox(tmp_path, papers=[paper()])
    setup_draft(tb, (("1 引言", 0),))
    tb.draft.references.append(paper())
    verify_refs(tb)
    tb._submit_section({"name": "1 引言", "content": "正文，引用[1]。"})
    result = parse(tb._review_draft({}))
    assert result["reference_profile"]["total"] == 1
    assert result["reference_profile"]["section_citations"]["1 引言"] == [1]


def test_get_session_state_reports_authoritative_state(tmp_path):
    tb = make_toolbox(tmp_path, papers=[paper()])
    setup_draft(tb, (("1 引言", 0),))
    result = parse(tb._get_session_state({}))
    assert "1 引言" in result["state"] and result["outline_confirmed"] is True


# ---- 指标估计（两阶段契约）----

ABSTRACT = "Our method achieves 84.2 accuracy on SST-2 benchmark."
QUOTE = "achieves 84.2 accuracy on SST-2"
RECORDS = [
    {"uid": "p1", "dataset": "SST-2", "metric": "Accuracy",
     "method": "Ours", "value": 84.2, "quote": QUOTE},
]


def test_estimate_metric_no_match_without_data(tmp_path):
    tb = make_toolbox(tmp_path)
    result = parse(tb._estimate_metric({"dataset": "SST-2", "metric": "Accuracy"}))
    assert result["status"] == "no_match" and "hint" in result


def test_estimate_metric_empty_dataset_rejected(tmp_path):
    tb = make_toolbox(tmp_path)
    assert "error" in parse(tb._estimate_metric({"dataset": "", "metric": "F1"}))


def test_estimate_metric_needs_extraction_then_ok(tmp_path):
    """两阶段：库中摘要未核验时先下发；宿主带 records 重调后确定性估计。"""
    tb = make_toolbox(tmp_path, papers=[paper(uid="p1", abstract=ABSTRACT)])
    tb._search_literature({"query": "rag"})  # 检索登记入文献库
    first = parse(tb._estimate_metric({"dataset": "SST-2", "metric": "Accuracy"}))
    assert first["status"] == "needs_extraction"
    assert first["papers"][0]["abstract"] == ABSTRACT
    second = parse(tb._estimate_metric(
        {"dataset": "SST-2", "metric": "Accuracy", "records": RECORDS}
    ))
    assert second["status"] == "insufficient"  # 仅 1 条：不足以出区间但已入库
    assert second["accepted"] == 1
    # 已核验过，不再下发摘要
    third = parse(tb._estimate_metric({"dataset": "SST-2", "metric": "Accuracy"}))
    assert third["status"] != "needs_extraction"


def test_estimate_metric_rejects_fabricated_records(tmp_path):
    """编造数字（quote 与摘要不符）被逐字校验丢弃，不影响台账。"""
    tb = make_toolbox(tmp_path, papers=[paper(uid="p1", abstract=ABSTRACT)])
    tb._search_literature({"query": "rag"})
    tb._estimate_metric({"dataset": "SST-2", "metric": "Accuracy"})
    fake = [{**RECORDS[0], "value": 99.9, "quote": "achieves 99.9 on SST-2"}]
    result = parse(tb._estimate_metric(
        {"dataset": "SST-2", "metric": "Accuracy", "records": fake}
    ))
    assert result["accepted"] == 0 and result["rejected"] == 1


def test_estimate_metric_issues_cell_tracking(tmp_path):
    """多条记录时产出预期区间 cell 并入台账；返回 baselines 带引用编号。"""
    tb = make_toolbox(tmp_path, papers=[
        paper(uid="p1", abstract=ABSTRACT),
        paper(uid="p2", title="B", abstract="Reaches 83.0 accuracy on SST-2."),
        paper(uid="p3", title="C", abstract="Reports 82.1 accuracy on SST-2."),
    ])
    tb._search_literature({"query": "rag"})  # 检索登记入文献库
    tb._estimate_metric({"dataset": "SST-2", "metric": "Accuracy"})  # 下发摘要
    records = [
        RECORDS[0],
        {"uid": "p2", "dataset": "SST-2", "metric": "Accuracy", "method": "A", "value": 83.0, "quote": "Reaches 83.0 accuracy on SST-2."},
        {"uid": "p3", "dataset": "SST-2", "metric": "Accuracy", "method": "B", "value": 82.1, "quote": "Reports 82.1 accuracy on SST-2."},
    ]
    result = parse(tb._estimate_metric(
        {"dataset": "SST-2", "metric": "Accuracy", "records": records}
    ))
    assert result["status"] == "ok" and result["cell"].endswith("†")
    assert result["baselines"] and result["baselines"][0]["ref"] == 1
    assert result["cell"] in tb._issued_cells


def test_estimate_metric_bad_records_type_rejected(tmp_path):
    tb = make_toolbox(tmp_path, papers=[paper(uid="p1", abstract=ABSTRACT)])
    tb._search_literature({"query": "rag"})
    result = parse(tb._estimate_metric(
        {"dataset": "SST-2", "metric": "Accuracy", "records": "not a list"}
    ))
    assert "error" in result


# ---- review_draft 审校工作包 ----


def test_review_draft_returns_pack(tmp_path):
    tb = make_toolbox(tmp_path, papers=[paper()])
    tb._search_literature({"query": "rag"})  # 登记文献库
    setup_draft(tb, (("1 引言", 0),))
    verify_refs(tb)
    tb._submit_section({"name": "1 引言", "content": "引言正文，引用文献[1]。"})
    result = parse(tb._review_draft({"focus": "论证"}))
    assert result["status"] == "ok"
    assert result["sections"][0]["content"].startswith("引言正文")
    assert result["references"][0]["index"] == 1
    assert result["focus"] == "论证"
    assert "review_checklist" in result


def test_review_draft_empty_rejected(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_draft(tb)
    assert "error" in parse(tb._review_draft({}))


# ---- search_literature 变体查询 ----


def test_search_queries_variants_merged(tmp_path):
    tb = make_toolbox(tmp_path, papers=[paper()])
    result = parse(tb._search_literature({
        "query": "rag",
        "queries": ["retrieval augmented generation", "rag"],
    }))
    assert result["queries"][0] == "rag"  # query 打头、变体去重合并
    assert len(tb.draft.references) == 1


# ---- remove_papers ----


def test_remove_papers_invalid_indices_rejected(tmp_path):
    tb = make_toolbox(tmp_path)
    assert "error" in parse(tb._remove_papers({"indices": ["a"]}))


def test_remove_papers_valid_indices(tmp_path):
    tb = make_toolbox(tmp_path, papers=[paper(), paper(uid="arxiv:2", title="B")])
    tb._search_literature({"query": "rag"})
    result = parse(tb._remove_papers({"indices": [1]}))
    assert len(tb.draft.references) == 1


# ---- clear_cache ----


def test_clear_cache_invalid_scope_rejected(tmp_path):
    tb = make_toolbox(tmp_path)
    result = parse(tb._clear_cache({"scope": "whatever"}))
    assert "error" in result


def test_clear_cache_runtime_removes_workspace_only(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "staging.txt").write_text("x", encoding="utf-8")
    output_file = tmp_path / "draft.md"
    output_file.write_text("全文", encoding="utf-8")
    tb = make_toolbox(tmp_path, workspace_dir=str(workspace))

    result = parse(tb._clear_cache({"scope": "runtime"}))

    assert result["status"] == "ok"
    assert result["removed"]["runtime"]["files"] == 1
    assert not workspace.exists()
    assert output_file.exists()  # 产物不受影响
    assert tb.draft.title == ""  # 运行缓存清理不动会话状态


def test_clear_cache_output_removes_artifacts_and_resets_session(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_draft(tb)  # 内存会话进入进行中状态
    output_file = tmp_path / "session.json"
    output_file.write_text("{}", encoding="utf-8")

    result = parse(tb._clear_cache({"scope": "output"}))

    assert result["status"] == "ok"
    assert result["removed"]["output"]["files"] == 1
    assert not output_file.exists()
    assert tb.draft.title == ""  # 产物目录里的会话快照已删，内存状态同步归零
    assert len(tb.draft.references) == 0


def test_clear_cache_via_handler_leaves_no_snapshot(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_draft(tb)
    handler = tb.handlers()["clear_cache"]

    parse(handler({"scope": "output"}))

    # 走包装层的完整链路：clear_cache 不触发统一落盘，产物目录保持为空
    assert not (tmp_path / "session.json").exists()


def test_clear_cache_all_clears_both(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "staging.txt").write_text("x", encoding="utf-8")
    (tmp_path / "references.json").write_text("[]", encoding="utf-8")
    tb = make_toolbox(tmp_path, workspace_dir=str(workspace))
    setup_draft(tb)

    result = parse(tb._clear_cache({"scope": "all"}))

    assert result["status"] == "ok"
    assert not workspace.exists()
    assert not (tmp_path / "references.json").exists()
    assert tb.draft.title == ""


# ---- 文献验真门禁 ----


def test_verify_report_lists_access_path_and_how(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_draft(tb, (("1 引言", 0),))
    tb.draft.references.append(paper(uid="10.1234/abc", venue="计算机学报"))
    result = parse(tb._verify_references({"action": "report"}))
    assert result["status"] == "pending_user_verification"
    entry = result["entries"][0]
    assert entry["access_path"] == "https://doi.org/10.1234/abc"
    assert "DOI 核验" in entry["verify_how"]
    assert entry["verified"] is False


def test_verify_confirm_requires_report_and_user_approval(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_draft(tb, (("1 引言", 0),))
    tb.draft.references.append(paper())
    # 未下发清单直接 confirm：拒绝
    r = parse(tb._verify_references({"action": "confirm", "user_approved": True}))
    assert "error" in r
    parse(tb._verify_references({"action": "report"}))
    # user_approved 未置 true：拒绝（模型不得代用户确认）
    assert "error" in parse(tb._verify_references({"action": "confirm"}))
    assert "error" in parse(tb._verify_references({"action": "confirm", "user_approved": False}))
    assert parse(tb._verify_references({"action": "confirm", "user_approved": True}))["status"] == "ok"


def test_submit_section_blocked_until_verified(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_draft(tb, (("1 引言", 300),))
    tb.draft.references.append(paper())
    r = parse(tb._submit_section({"name": "1 引言", "content": "字" * 300}))
    assert "error" in r and "文献验真未完成" in r["error"]
    verify_refs(tb)
    assert parse(tb._submit_section({"name": "1 引言", "content": "字" * 300}))["status"] == "ok"


def test_new_paper_after_verify_relocks_gate(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_draft(tb, (("1 引言", 300),))
    tb.draft.references.append(paper())
    verify_refs(tb)
    # 验真后新文献入库：未重新验真，门禁重新锁上
    tb.draft.add_papers([paper(uid="arxiv:2", title="Newer Paper")])
    r = parse(tb._submit_section({"name": "1 引言", "content": "字" * 300}))
    assert "error" in r
    # report 覆盖新库后 confirm 才放行
    assert "error" in parse(tb._verify_references({"action": "confirm", "user_approved": True}))
    verify_refs(tb)
    assert parse(tb._submit_section({"name": "1 引言", "content": "字" * 300}))["status"] == "ok"


def test_verify_state_survives_snapshot_roundtrip(tmp_path):
    tb = make_toolbox(tmp_path)
    setup_draft(tb, (("1 引言", 0),))
    tb.draft.references.append(paper())
    verify_refs(tb)
    tb2 = make_toolbox(tmp_path / "other")
    tb2.restore(tb.snapshot())
    assert tb2._verified_uids == {"arxiv:1"}
    assert tb2._verify_reported == {"arxiv:1"}
    assert parse(tb2._submit_section({"name": "1 引言", "content": "正文"}))["status"] == "ok"


def test_verify_empty_action_rejected(tmp_path):
    tb = make_toolbox(tmp_path)
    assert "error" in parse(tb._verify_references({}))
    assert "error" in parse(tb._verify_references({"action": "check"}))
