"""评估任务集测试：确定性任务的计分与语言判分失败自动跳过。"""

from __future__ import annotations

from drpaper.eval.config import load_baseline, load_eval_config
from drpaper.eval.tasks import run_evaluation
from drpaper.paper.draft import Draft, Section
from tests.fake_llm import FakeLLM, paper


def make_draft(citation: str = "[1]", refs: int = 1) -> Draft:
    draft = Draft()
    draft.begin("检索增强生成研究", [Section("1 引言", 0), Section("2 方法", 0)])
    for i in range(refs):
        draft.references.append(paper(uid=f"arxiv:{i}", title=f"Ref {i}"))
    body = (
        "大语言模型的幻觉问题受到广泛关注。"
        "本文系统梳理了检索增强生成的最新进展，"
        "相比基线方法，准确率提升了 3.2%" + citation + "。"
        "该方法在多个公开数据集上进行了系统验证，覆盖了不同规模的模型设置。"
    )
    draft.get_section("1 引言").content = body
    draft.get_section("2 方法").content = "方法细节描述，" * 30
    draft.build_markdown()
    return draft


def run(draft: Draft, issued_cells=None):
    return run_evaluation(
        draft, FakeLLM(), issued_cells or [], load_eval_config(), load_baseline()
    )


def test_task_ids_fixed():
    scorecard = run(make_draft())
    assert [t.task for t in scorecard.tasks] == [
        "claim_audit", "citation_consistency", "structure_balance",
        "numeric_discipline", "language_judge",
    ]


def test_consistent_citations_score_full():
    scorecard = run(make_draft())
    task = next(t for t in scorecard.tasks if t.task == "citation_consistency")
    assert task.score == 100.0


def test_broken_citation_penalized():
    scorecard = run(make_draft(citation="[9]"))
    task = next(t for t in scorecard.tasks if t.task == "citation_consistency")
    assert task.score < 100.0


def test_quantified_claims_score_full():
    scorecard = run(make_draft())
    task = next(t for t in scorecard.tasks if t.task == "claim_audit")
    assert task.score == 100.0


def test_unquantified_claims_penalized():
    draft = Draft()
    draft.begin("T", [Section("1 引言", 0)])
    draft.references.append(paper())
    draft.get_section("1 引言").content = "本文方法显著优于基线。" * 10 + "文献综述见[1]。"
    draft.build_markdown()
    scorecard = run(draft)
    task = next(t for t in scorecard.tasks if t.task == "claim_audit")
    assert task.score < 100.0
    assert task.detail["unquantified"]


def test_numeric_discipline_rejects_edited_cells():
    """表格†单元格被改动数字时扣分；原样使用台账中的 cell 不扣分。"""
    table = (
        "表 1：性能对比\n| 方法 | 准确率 |\n| --- | --- |\n"
        "| 基线[1] | 80.0 |\n| 本文方法 | 82.0~85.0† |\n"
    )
    draft = make_draft()
    draft.get_section("2 方法").content = table + "表内方法对比分析。" * 20
    draft.build_markdown()
    ok = run(draft, issued_cells=["82.0~85.0†"])
    bad = run(draft, issued_cells=["80.0~85.0†"])  # 台账里是别的区间 → 被改过
    ok_task = next(t for t in ok.tasks if t.task == "numeric_discipline")
    bad_task = next(t for t in bad.tasks if t.task == "numeric_discipline")
    assert ok_task.score == 100.0 > bad_task.score


def test_language_judge_failure_skipped():
    """LLM 判分失败返回 None：任务跳过（score None），不阻塞评分卡。"""
    scorecard = run(make_draft())
    task = next(t for t in scorecard.tasks if t.task == "language_judge")
    assert task.score is None
