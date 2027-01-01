"""固定标准任务集：四个确定性 mini 评测任务与编排入口 run_evaluation。

任务 ID 固定不变（跨跑可比的前提）；每个任务一个纯函数，
签名统一为 -> tuple[float | None, dict]，None 表示跳过该任务。
语言质量不走服务器判分：评分卡外附评审锚点（LANGUAGE_RUBRIC），
由宿主模型按同一锚点自评，保证口径一致。
"""

from __future__ import annotations

from dataclasses import asdict

from drpaper.eval.claims import scan_claims
from drpaper.eval.config import EvalConfig
from drpaper.eval.scorecard import Scorecard, TaskScore
from drpaper.paper.draft import Draft
from drpaper.paper.markdown_parser import TableNode, parse
from drpaper.paper.metrics import expected_cell_errors
from drpaper.paper.wordcount import count_chars

# 确定性任务的每条扣分
_PENALTY_CITATION = 20
_PENALTY_NUMERIC = 25
_PENALTY_MISSING_SECTION = 30
_PENALTY_RATIO = 10
_PENALTY_SHARE = 10

# 硬门禁断言类型：强度/最高级断言未量化必须阻塞 finish_draft
HARD_KINDS = ("intensifier", "superlative")

# 语言评审锚点（原 language_judge 的判分标准，随评分卡返回供宿主自评）
LANGUAGE_RUBRIC = (
    "语言质量自评锚点（每维度 1~5 分，只锚 1/3/5，中间分介于两者之间）：\n"
    "density 实质密度：5=几乎无套话，每句承载具体机制、数据或论据；"
    "3=有少量「综上所述/具有重要意义」式填充但主体扎实；1=大量空洞套话与重复铺垫。\n"
    "coherence 逻辑连贯：5=段落承接明确，「不足→方法→结果→结论」闭环；"
    "3=个别段落间跳跃但整体可跟随；1=论断间缺乏因果关联，读来割裂。\n"
    "tone 学术语气：5=客观严谨，无营销化措辞；3=偶有口语化或夸大表述；"
    "1=明显口语化或推销式（如「完美解决」「效果拔群」）。"
)


def run_evaluation(
    draft: Draft,
    issued_cells: list[str],
    config: EvalConfig,
    baseline: dict[str, float],
) -> Scorecard:
    """对当前草稿执行全部固定任务，返回评分卡。"""
    if not draft.markdown:
        draft.build_markdown()
    runners = [
        ("claim_audit", lambda: _claim_audit(draft, config)),
        ("citation_consistency", lambda: _citation_consistency(draft)),
        ("structure_balance", lambda: _structure_balance(draft, config)),
        ("numeric_discipline", lambda: _numeric_discipline(draft, issued_cells)),
    ]
    tasks = [
        TaskScore(
            task=name,
            score=score,
            weight=config.weights.get(name, 0.0),
            detail=detail,
        )
        for name, runner in runners
        for score, detail in (runner(),)
    ]
    return Scorecard(tasks=tasks, baseline=baseline)


# ---- 各任务 ----


def _claim_audit(draft: Draft, config: EvalConfig) -> tuple[float, dict]:
    findings = scan_claims([(s.name, s.content) for s in draft.sections])
    unquantified = [f for f in findings if f.backed_by == "none"]
    penalty = sum(
        config.claim_penalty_intensified
        if f.kind in HARD_KINDS
        else config.claim_penalty_plain
        for f in unquantified
    )
    return max(0.0, 100 - penalty), {
        "unquantified": [asdict(f) for f in unquantified],
        "n_findings": len(findings),
    }


def _citation_consistency(draft: Draft) -> tuple[float, dict]:
    """包装 Draft.citation_errors：每条错误扣分。"""
    errors = draft.citation_errors()
    return max(0.0, 100 - _PENALTY_CITATION * len(errors)), {"errors": errors}


def _structure_balance(draft: Draft, config: EvalConfig) -> tuple[float, dict]:
    """结构均衡：缺节、单节字数比越界、单节占全文比例超限。"""
    missing = draft.missing_sections()
    penalty = _PENALTY_MISSING_SECTION * len(missing)
    ratio_issues: list[str] = []
    share_issues: list[str] = []
    completed = [s for s in draft.sections if s.content]
    total = sum(count_chars(s.content) for s in completed)
    for section in completed:
        chars = count_chars(section.content)
        if section.budget > 0:
            ratio = chars / section.budget
            if not config.min_ratio <= ratio <= config.max_ratio:
                ratio_issues.append(f"{section.name}：{chars}/{section.budget} 字")
                penalty += _PENALTY_RATIO
        if total > 0 and chars / total > config.max_section_share:
            share_issues.append(f"{section.name}：占全文 {chars / total:.0%}")
            penalty += _PENALTY_SHARE
    return max(0.0, 100 - penalty), {
        "missing": missing,
        "ratio_issues": ratio_issues,
        "share_issues": share_issues,
    }


def _numeric_discipline(draft: Draft, issued_cells: list[str]) -> tuple[float, dict]:
    """包装 expected_cell_errors：表格†单元格必须原样来自 estimate_metric。"""
    cells = [
        cell
        for node in parse(draft.markdown)
        if isinstance(node, TableNode)
        for row in node.rows
        for cell in row
    ]
    errors = expected_cell_errors(cells, issued_cells)
    return max(0.0, 100 - _PENALTY_NUMERIC * len(errors)), {"errors": errors}
