"""MCP 工具集：把文献检索、分节起草与质量评估包装成宿主模型可调用的工具。

本层是纯确定性服务器，不做任何模型调用：检索走 literature 聚合器，
字数与大纲校验 paper.draft、PPT 大纲落盘 export.ppt_outline_writer、
skill 去重 skills.manager、任务清单 agent.todo 随会话快照（agent.session）
持久化，支撑断点续跑。写作、审校、抽取等认知工作全部由宿主模型完成——
本层只保留宿主做不了的部分：真实数据源、不可伪造的台账（†单元格、
quote 逐字溯源）与机械校验门禁（字数预算、引用编号、断言量化）。
workflow 阶段文档按需注入 workflows.manager；文档文件（docx/pptx）的写出
归宿主侧的 Offibot 等文件工具，本层只交付 Markdown 全文与结构化数据。
"""

from __future__ import annotations

import json
import re
import shutil
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from drpaper.agent.schemas import (
    HINT_CITATION,
    HINT_EXPECTED_VALUE,
    HINT_FIGURE_GATE,
    HINT_FIGURE_INVALID,
    HINT_FIGURE_OK,
    HINT_INCOMPLETE,
    HINT_NOT_CONFIRMED,
    HINT_OUTLINE_PENDING,
    HINT_TABLE_GATE,
    HINT_TABLE_INVALID,
    HINT_TABLE_OK,
    HINT_THROTTLED,
    HINT_TOO_LONG,
    HINT_TOO_SHORT,
    HINT_TOTAL_SHORT,
    HINT_UNQUANTIFIED,
    HINT_UNVERIFIED,
    HINT_NEEDS_EXTRACTION,
    HINT_VERIFY_REPORT,
)
from drpaper.agent.session import SessionStore
from drpaper.agent.todo import TodoList
from drpaper.eval import run_evaluation
from drpaper.eval.claims import scan_claims
from drpaper.eval.config import EvalConfig, load_baseline, load_eval_config
from drpaper.eval.tasks import HARD_KINDS, LANGUAGE_RUBRIC
from drpaper.export.manifest import paper_dir_name, record as record_manifest
from drpaper.export.ppt_outline_writer import export_ppt_outline
from drpaper.literature.base import SearchProvider, SourceThrottled
from drpaper.literature.present import paper_card
from drpaper.paper.draft import Draft, parse_outline
from drpaper.paper.figures import (
    FigRegistry,
    FigureEntry,
    TableEntry,
    figure_gate_errors,
    table_cells_mismatch,
    table_gate_errors,
)
from drpaper.paper.markdown_parser import TableNode, extract_citations, parse
from drpaper.paper.profile import reference_profile
from drpaper.paper.metrics import (
    MetricStore,
    estimate_graded,
    expected_cell_errors,
    verified_record,
)
from drpaper_contracts import (
    FIGURE_KINDS,
    SCHEMA_FIGURE,
    SCHEMA_TABLE,
    data_sha256,
    figure_data,
    figure_embed_line,
    spec_sha256,
    table_caption_line,
    table_data,
)
from drpaper.paper.wordcount import count_chars
from drpaper.skills.manager import SkillManager
from drpaper.workflows import WorkflowManager

# 软限流的空结果处理：服务端短退避后重试一次；仍限流则把限流标记连同
# retry_after 回传给模型（NCPSSD 等站方限流窗口以分钟计，连发会续期）
_THROTTLED_RETRY_WAIT_SECONDS = 10
_THROTTLED_RETRY_AFTER_SECONDS = 180


def _result(**fields: Any) -> str:
    """装配给模型看的 JSON 结果。"""
    return json.dumps(fields, ensure_ascii=False)


def _error(message: str, **fields: Any) -> str:
    return _result(error=message, **fields)


def _dir_stats(path: Path) -> dict[str, int]:
    """统计目录内文件数与总字节数（clear_cache 清理前的报告数据）。"""
    files = bytes_total = 0
    for item in path.rglob("*"):
        if item.is_file():
            files += 1
            bytes_total += item.stat().st_size
    return {"files": files, "bytes": bytes_total}


def _find_body_table(content: str, caption: str) -> TableNode | None:
    """在节正文里找表题含 caption 的表格（submit_table 提交时对账用）。"""
    for node in parse(content):
        if isinstance(node, TableNode) and caption in node.caption:
            return node
    return None


@dataclass
class ToolBox:
    """持有会话状态（草稿、检索源、输出目录）的工具集合。"""

    provider: SearchProvider
    draft: Draft
    output_dir: str
    skills: SkillManager
    workflows: WorkflowManager  # 流程文档管理：进入新阶段时随工具结果注入阶段文档
    store: SessionStore | None = None  # 会话状态落盘：每次工具调用后写快照；None 不持久化
    todo: TodoList = field(default_factory=TodoList)  # 任务清单：随会话持久化，断点续跑依据
    resume_notice: str = ""  # 断点恢复提示块，随首个工具结果一次性注入后清空
    target_chars: int = 5000
    metrics: MetricStore = field(default_factory=MetricStore)
    eval_config: EvalConfig = field(default_factory=load_eval_config)
    baseline: dict[str, float] = field(default_factory=load_baseline)
    figbot: Any | None = None  # figbot 库适配器（可选依赖 figures extra）：图表渲染与表格校验
    registry: FigRegistry = field(default_factory=FigRegistry)  # 图表注册表：handle 铸造与注册状态
    _issued_cells: list[str] = field(default_factory=list)
    _outline_confirmed: bool = False  # 提纲确认硬门禁：确认前禁止 submit_section
    _verified_uids: set[str] = field(default_factory=set)  # 用户已验真的文献：原文已核对
    _verify_reported: set[str] = field(default_factory=set)  # 最近一次验真清单覆盖的文献
    workspace_dir: str = ""  # 运行工作区（.drpaper/）：clear_cache 的 runtime 清理对象

    def handlers(self) -> dict[str, Any]:
        """工具名 → 处理函数，供 MCP 层执行；统一包裹阶段文档注入与落盘。"""
        raw: dict[str, Any] = {
            "search_literature": self._search_literature,
            "verify_references": self._verify_references,
            "set_target_chars": self._set_target_chars,
            "estimate_metric": self._estimate_metric,
            "submit_figure": self._submit_figure,
            "submit_table": self._submit_table,
            "begin_draft": self._begin_draft,
            "confirm_outline": self._confirm_outline,
            "submit_section": self._submit_section,
            "review_draft": self._review_draft,
            "finish_draft": self._finish_draft,
            "evaluate_draft": self._evaluate_draft,
            "get_draft": self._get_draft,
            "make_ppt_outline": self._make_ppt_outline,
            "get_session_state": self._get_session_state,
            "reset_session": self._reset_session,
            "clear_cache": self._clear_cache,
            "remove_papers": self._remove_papers,
            "load_skill": self._load_skill,
            "read_todo": self._read_todo,
            "update_todo": self._update_todo,
        }
        return {
            name: self._with_notices(name, self._with_persist(name, fn))
            for name, fn in raw.items()
        }

    def _with_persist(self, name: str, fn: Any) -> Any:
        """调用成功后把会话快照落盘一次（断点续跑：状态变更即时持久化）。"""

        def wrapped(args: dict[str, Any]) -> str:
            return fn(args)

        def persisting(args: dict[str, Any]) -> str:
            result = fn(args)
            if self.store is not None:
                self.store.save(self.snapshot())
            return result

        # get_session_state / read_todo 是纯读；clear_cache 自管磁盘（删的产物目录
        # 含会话快照本身，落盘会把空快照当场写回），均不触发统一落盘
        return persisting if name not in ("get_session_state", "read_todo", "clear_cache") else wrapped

    def _with_notices(self, name: str, fn: Any) -> Any:
        """调用后把当前阶段的流程文档附在结果尾部（WorkflowManager 去重）；
        断点恢复提示块在首个工具结果一次性注入后清空。"""

        def wrapped(args: dict[str, Any]) -> str:
            result = fn(args)
            parts = [result]
            doc = self.workflows.enter_doc(name)
            if doc:
                parts.append(doc)
            if self.resume_notice:
                parts.append(self.resume_notice)
                self.resume_notice = ""
            return "\n\n---\n\n".join(parts) if len(parts) > 1 else result

        return wrapped

    # ---- 文献检索 ----

    def _search_literature(self, args: dict[str, Any]) -> str:
        query = str(args.get("query", "")).strip()
        variants = [str(q).strip() for q in (args.get("queries") or []) if str(q).strip()][:3]
        if not query and not variants:
            return _error("query 不能为空")
        # queries 变体以 query 打头合并去重，整体作为一次多计划检索
        plans = [query] + [q for q in variants if q != query] if query else variants
        max_results = min(int(args.get("max_results", 5)), 10)
        register = args.get("register", True) is not False
        source = str(args.get("source", "all")).strip() or "all"
        # 定向源不存在时明确报错，避免未知源静默返回空被误读为"没有文献"
        names = getattr(self.provider, "source_names", None)
        if source != "all" and names is not None and source not in names():
            return _error(f"未知检索源 {source}，可用：{names()}")
        # 已入库的文献只回编号，避免重复检索把完整记录再灌一遍历史
        known = {p.uid for p in self.draft.references} if register else set()
        multi = getattr(self.provider, "search_multi", None)
        search_source = getattr(self.provider, "search_source", None)

        def run() -> list:
            try:
                if source != "all" and search_source is not None:
                    return search_source(plans[0], source, max_results)
                if multi and len(plans) > 1:
                    return multi(plans, max_results)
                return self.provider.search(plans[0], max_results)
            except SourceThrottled:
                # 聚合器内部已把限流源记入 last_throttled；裸源直接抛限时
                # 也收敛为空列表，限流判定交给下面的名单检查
                return []

        def throttled_sources() -> list[str]:
            # 聚合器在软限流时记录源名（FakeProvider 等简单源没有该属性）
            return list(getattr(self.provider, "last_throttled", None) or [])

        papers = run()
        throttled = throttled_sources()
        if not papers and throttled:
            # 空结果 + 限流名单非空 = 被限流而非无命中：服务端短退避后重试一次，
            # 仍限流则把限流标记回传给模型（配合 retry_after 等待，不再盲目连发）
            time.sleep(_THROTTLED_RETRY_WAIT_SECONDS)
            papers = run()
            throttled = throttled_sources()
        numbers = self.draft.add_papers(papers) if register else None
        results = []
        for paper in papers:
            if paper.uid in known:
                results.append(
                    {
                        "index": numbers[paper.uid],
                        "title": paper.title,
                        "in_library": True,
                    }
                )
                continue
            record = paper_card(paper, include_url=not register)
            if register:
                record["index"] = numbers[paper.uid]
            results.append(record)
        # 多变体生效时回传实际执行的检索词，让模型知道变体已覆盖，避免重复检索
        extra: dict[str, Any] = {"queries": plans} if len(plans) > 1 else {}
        if source != "all":
            extra["source"] = source
        if not papers and throttled:
            return _result(
                query=plans[0],
                results=[],
                throttled=True,
                throttled_sources=throttled,
                retry_after_seconds=_THROTTLED_RETRY_AFTER_SECONDS,
                hint=HINT_THROTTLED,
                **extra,
            )
        if throttled:
            # 有结果但部分源被限流：如实告知，模型可判断结果是否需要补检
            extra["warning"] = f"检索源限流（{'、'.join(throttled)}），结果可能不全"
            extra["throttled_sources"] = throttled
        return _result(query=plans[0], results=results, **extra)

    def _verify_references(self, args: dict[str, Any]) -> str:
        """文献验真：report 逐条下发获取路径与验真方式；confirm 记录用户已逐条查看核对。

        submit_section 的硬门禁：文献库全部经用户验真才能动笔；验真后新入库
        的文献会重新卡住门禁，防止检索结果未经用户核实就混进正文。
        """
        action = str(args.get("action", "")).strip()
        if action == "report":
            if not self.draft.references:
                return _error("文献库为空，先 search_literature 检索并登记文献")
            profile = reference_profile(self.draft.references, self.draft.sections)
            entries = [
                {
                    "index": i,
                    "title": p.title,
                    "authors": p.authors[:3]
                    + (["et al."] if len(p.authors) > 3 else []),
                    "year": p.year,
                    **({"venue": p.venue} if p.venue else {}),
                    "access_path": p.access_path(),
                    "verify_how": p.verify_hint(),
                    "verified": p.uid in self._verified_uids,
                }
                for i, p in enumerate(self.draft.references, start=1)
            ]
            self._verify_reported = {p.uid for p in self.draft.references}
            return _result(
                status="pending_user_verification",
                entries=entries,
                profile=profile,
                hint=HINT_VERIFY_REPORT,
            )
        if action == "confirm":
            if not self.draft.references:
                return _error("文献库为空，无需验真")
            unreported = [p.uid for p in self.draft.references if p.uid not in self._verify_reported]
            if unreported:
                return _error(
                    f"验真清单未覆盖全部文献（{len(unreported)} 条不在上次下发的清单里，"
                    "可能是验真后有新文献入库）：先重新 report 再请用户核对"
                )
            if args.get("user_approved") is not True:
                return _error(
                    "user_approved 未置为 true：用户尚未确认已下载并核对原文，禁止自行确认；"
                    "请把验真清单逐条展示给用户并等待回复"
                )
            self._verified_uids = {p.uid for p in self.draft.references}
            return _result(
                status="ok",
                verified=len(self._verified_uids),
                note="文献验真完成，可以 submit_section",
            )
        return _error(f"action 须为 report / confirm，收到：{action or '(空)'}")

    # ---- 目标字数 ----

    def _set_target_chars(self, args: dict[str, Any]) -> str:
        raw = args.get("target_chars")
        try:
            target = int(raw)
        except (TypeError, ValueError):
            return _error("target_chars 必须是整数")
        if target < 500:
            return _error(
                "目标字数过小（最低 500）。若用户描述的是局部篇幅，"
                "应改用 begin_draft 的各节预算表达，不要调用本工具"
            )
        if target == self.target_chars:
            return _result(
                status="ok", target_chars=target, note="与当前目标一致，未变更"
            )
        self.target_chars = target
        return _result(status="ok", target_chars=target)

    # ---- 指标估计 ----

    def _estimate_metric(self, args: dict[str, Any]) -> str:
        """两阶段契约：摘要未核验时下发摘要给宿主抽取，带 records 重调后确定性估计。

        宿主抽取的记录经 verified_record 逐字校验（quote 是摘要原文、value
        逐字出现在 quote 中）才入库；校验、匹配与统计估计全部在本进程完成，
        数字可复现、不可伪造。
        """
        dataset = str(args.get("dataset", "")).strip()
        metric = str(args.get("metric", "")).strip()
        higher = args.get("higher_is_better", True) is not False
        if not dataset:
            return _error("dataset 不能为空")
        pending = self.metrics.unextracted(self.draft.references)
        records_arg = args.get("records")
        if pending and records_arg is None:
            return _result(
                status="needs_extraction",
                papers=[
                    {"uid": p.uid, "title": p.title, "abstract": p.abstract}
                    for p in pending
                ],
                record_format=(
                    '[{"uid": "...", "dataset": "数据集名", "metric": "指标名", '
                    '"method": "方法名", "value": 0.0, "quote": "包含该数字的摘要原句"}]'
                ),
                hint=HINT_NEEDS_EXTRACTION,
            )
        extraction: dict[str, Any] = {}
        if records_arg is not None:
            if not isinstance(records_arg, list):
                return _error("records 必须是记录对象数组（见 needs_extraction 返回的 record_format）")
            abstracts = {p.uid: p.abstract for p in self.draft.references}
            accepted = rejected = duplicated = 0
            for item in records_arg:
                record = verified_record(item, abstracts)
                if record is None:
                    rejected += 1
                elif self.metrics.add_record(record):
                    accepted += 1
                else:
                    duplicated += 1
            # 本轮下发过的论文视为已核验（宿主已看过摘要），不再重复下发
            self.metrics.mark_extracted(p.uid for p in pending)
            extraction = {
                "accepted": accepted,
                "rejected": rejected,
                **({"duplicated": duplicated} if duplicated else {}),
            }
        matched, available = self.metrics.match(dataset, metric)
        # 降级用：同指标跨数据集的记录（metric 为空时跨库匹配无意义，传空跳过该级）
        cross = self.metrics.match("", metric)[0] if metric else []
        if not matched and not cross:
            return _result(
                status="no_match",
                **extraction,
                available=available,
                hint="文献库中没有该指标/数据集的任何可比实测值；该单元格用【待补充：……】占位，或先检索相关文献再重试",
            )
        result = estimate_graded(
            matched, cross, dataset, metric, higher_is_better=higher
        )
        if result["status"] != "ok":
            return _result(
                **result,
                **extraction,
                hint=f"可比实测值不足（本数据集 {result['n']} 条，同指标跨数据集 {result['cross_n']} 条），"
                "降级估计仍无法给出可靠区间；该单元格用【待补充：……】占位，可先检索相关文献再重试",
            )
        index = {p.uid: i for i, p in enumerate(self.draft.references, start=1)}
        result["baselines"] = [
            {
                "ref": index[r.uid],
                "dataset": r.dataset,
                "method": r.method,
                "value": r.value,
            }
            for r in result.pop("sources")
        ]
        self._issued_cells.append(result["cell"])
        return _result(**result, **extraction)

    # ---- 图表注册（figbot 库适配：编号在此铸造，渲染/校验归宿主侧 figbot） ----

    def _figbot_required(self) -> str | None:
        """figbot 可用性检查：未安装时返回错误文案（工具独立可用，不崩溃）。"""
        if self.figbot is None:
            return (
                "figbot 未安装：图表功能需要 figures 扩展（uv sync --extra figures 或"
                " pip install 'drpaper[figures]'），安装后重启本服务器"
            )
        return None

    def _submit_figure(self, args: dict[str, Any]) -> str:
        """注册一张图：铸 handle → figbot 渲染 → spec/产物落盘 → 台账登记 → 返回嵌入行。

        编号权在本侧：handle 按章内顺序铸造，图题编号由 master 拼接；
        spec 数据完整性、档位规格与字体可用性由 figbot 校验。
        """
        if missing := self._figbot_required():
            return _error(missing)
        if not self._outline_confirmed:
            return _error("提纲未经用户确认，禁止提交图表", hint=HINT_NOT_CONFIRMED)
        spec = args.get("spec")
        if not isinstance(spec, dict):
            return _error("spec 必须是图 spec 对象（schema: figbot/figure@0.1）")
        if spec.get("schema") != SCHEMA_FIGURE:
            return _error(f"schema 版本不符：须为 {SCHEMA_FIGURE}，收到：{spec.get('schema')}")
        kind = spec.get("kind")
        if kind not in FIGURE_KINDS:
            return _error(f"未知图型 {kind}，可用：{'、'.join(FIGURE_KINDS)}（无逃生舱，缺图型提 feature request）")
        chapter = spec.get("chapter")
        if not isinstance(chapter, int) or not 1 <= chapter <= 99:
            return _error("spec.chapter 须为 1~99 的整数（图所在章号）")
        section_name = str(args.get("section", "")).strip()
        try:
            self.draft.get_section(section_name)
        except KeyError as exc:
            return _error(str(exc))
        caption = str(args.get("caption", "")).strip()
        if not caption:
            return _error("caption 不能为空（图题正文，编号由 master 铸造拼接）")
        if re.search(r"图\s*\d+-\d+", caption):
            return _error("图题不得自带编号（如「图 2-1 …」）：编号由 master 铸造，caption 只写题名")

        replace = str(args.get("replace", "")).strip()
        if replace:
            if replace not in self.registry.figures:
                return _error(f"replace handle {replace} 未注册，不能覆盖不存在的图")
            handle = replace
        else:
            handle = self.registry.mint("figure", chapter)
        full_spec = {**spec, "handle": handle, "caption": caption, "section": section_name}

        outcome = self.figbot.render_figure(full_spec, Path(self._paper_dir()) / "figures")
        if getattr(outcome, "status", "") != "ok":
            return _result(
                status="invalid",
                errors=list(getattr(outcome, "errors", [])),
                hint=HINT_FIGURE_INVALID,
            )
        data_sha = data_sha256(figure_data(full_spec))
        figures_dir = Path(self._paper_dir()) / "figures"
        spec_path = figures_dir / f"{handle}.spec.json"
        spec_path.write_text(
            json.dumps(full_spec, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        self.registry.figures[handle] = FigureEntry(
            handle=handle,
            chapter=chapter,
            section=section_name,
            caption=caption,
            spec=full_spec,
            data_sha=data_sha,
        )
        record_manifest(
            self._paper_dir(),
            "submit_figure",
            {
                f"{handle}.png": figures_dir / f"{handle}.png",
                f"{handle}.svg": figures_dir / f"{handle}.svg",
                f"{handle}.spec.json": spec_path,
            },
            paper_id=self.draft.paper_id,
            title=self.draft.title,
            extra={"kind": "figure", "handle": handle, "data_sha256": data_sha},
        )
        return _result(
            status="ok",
            handle=handle,
            embed_line=figure_embed_line(caption, handle),
            spec_sha256=spec_sha256(full_spec),
            data_sha256=data_sha,
            files=[str(figures_dir / f"{handle}.{ext}") for ext in ("png", "svg")],
            hint=HINT_FIGURE_OK,
        )

    def _submit_table(self, args: dict[str, Any]) -> str:
        """注册一张表：铸 handle → figbot 校验规范化 → spec 落盘 → 台账登记。

        表格不渲染成图：规范化 spec 落盘，docx 三线表由 Offibot 按 spec 构建；
        正文管道表数据须与本 spec 逐字一致（提交时对账、finish_draft 复核）。
        """
        if missing := self._figbot_required():
            return _error(missing)
        if not self._outline_confirmed:
            return _error("提纲未经用户确认，禁止提交图表", hint=HINT_NOT_CONFIRMED)
        spec = args.get("spec")
        if not isinstance(spec, dict):
            return _error("spec 必须是表 spec 对象（schema: figbot/table@0.1）")
        if spec.get("schema") != SCHEMA_TABLE:
            return _error(f"schema 版本不符：须为 {SCHEMA_TABLE}，收到：{spec.get('schema')}")
        chapter = spec.get("chapter")
        if not isinstance(chapter, int) or not 1 <= chapter <= 99:
            return _error("spec.chapter 须为 1~99 的整数（表所在章号）")
        section_name = str(args.get("section", "")).strip()
        try:
            section = self.draft.get_section(section_name)
        except KeyError as exc:
            return _error(str(exc))
        caption = str(args.get("caption", "")).strip()
        if not caption:
            return _error("caption 不能为空（表题正文，编号由 master 铸造拼接）")
        if re.search(r"表\s*\d+-\d+", caption):
            return _error("表题不得自带编号（如「表 2-1 …」）：编号由 master 铸造，caption 只写题名")

        outcome = self.figbot.validate_table(spec)
        if getattr(outcome, "status", "") != "ok":
            return _result(
                status="invalid",
                errors=list(getattr(outcome, "errors", [])),
                hint=HINT_TABLE_INVALID,
            )
        # †单元格逐字对台账：spec 数据里不许出现台账外的预期区间（防编造数字画表）
        cells = [str(c) for row in spec.get("rows") or [] for c in row]
        if cell_errors := expected_cell_errors(cells, self._issued_cells):
            return _result(
                status="invalid",
                errors=cell_errors,
                hint=HINT_TABLE_INVALID,
            )
        handle = self.registry.mint("table", chapter)
        full_spec = {**getattr(outcome, "normalized", spec), "handle": handle, "caption": caption}

        warnings: list[str] = []
        if section.content:
            body_table = _find_body_table(section.content, caption)
            if body_table is None:
                warnings.append(f"节「{section_name}」正文中尚未找到表题含「{caption}」的表格，提交正文后须含表题行与表格")
            else:
                mismatches = table_cells_mismatch(handle, full_spec, body_table)
                if mismatches:
                    return _result(status="invalid", errors=mismatches, hint=HINT_TABLE_INVALID)

        data_sha = data_sha256(table_data(full_spec))
        tables_dir = Path(self._paper_dir()) / "tables"
        tables_dir.mkdir(parents=True, exist_ok=True)
        spec_path = tables_dir / f"{handle}.spec.json"
        spec_path.write_text(
            json.dumps(full_spec, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        self.registry.tables[handle] = TableEntry(
            handle=handle,
            chapter=chapter,
            section=section_name,
            caption=caption,
            spec=full_spec,
            data_sha=data_sha,
        )
        record_manifest(
            self._paper_dir(),
            "submit_table",
            {f"{handle}.spec.json": spec_path},
            paper_id=self.draft.paper_id,
            title=self.draft.title,
            extra={"kind": "table", "handle": handle, "data_sha256": data_sha},
        )
        return _result(
            status="ok",
            handle=handle,
            caption_line=table_caption_line(caption, handle),
            spec_sha256=spec_sha256(full_spec),
            data_sha256=data_sha,
            spec_file=str(spec_path),
            **({"warning": warnings[0]} if warnings else {}),
            hint=HINT_TABLE_OK,
        )

    # ---- 审校数据包 ----

    def _review_draft(self, args: dict[str, Any]) -> str:
        """返回审校工作包（章节全文 + 文献列表 + 审校清单），审校由宿主模型完成。"""
        written = [s for s in self.draft.sections if s.content]
        if not written:
            return _error("尚无已提交的章节内容，先 submit_section 再审校")
        focus = str(args.get("focus", "")).strip()
        try:
            checklist = self.skills.load("paper-review")
        except KeyError:  # 未安装审校 skill 时跳过参考清单
            checklist = ""
        return _result(
            status="ok",
            title=self.draft.title,
            sections=[
                {"name": s.name, "chars": count_chars(s.content), "content": s.content}
                for s in written
            ],
            references=[
                {"index": i, "line": line}
                for i, line in enumerate(self.draft.reference_lines(), start=1)
            ],
            **(
                {
                    "reference_profile": reference_profile(
                        self.draft.references, self.draft.sections
                    )
                }
                if self.draft.references
                else {}
            ),
            review_checklist=checklist or "（未安装 paper-review skill，按结构与论证常识审校）",
            **({"focus": focus} if focus else {}),
            note="逐维度自审后按意见修改：整节改动重新 submit_section 覆盖对应节；"
            "改完全部意见后 finish_draft 会复核字数、引用与量化门禁",
        )

    def _begin_draft(self, args: dict[str, Any]) -> str:
        title = str(args.get("title", "")).strip()
        if not title:
            return _error("title 不能为空")
        try:
            sections = parse_outline(args.get("sections"))
        except ValueError as exc:
            return _error(str(exc))
        self.draft.begin(title, sections)
        # 重新提交提纲即重置确认状态：每次动笔前都要过一遍用户确认
        self._outline_confirmed = False
        fields: dict[str, Any] = {
            "status": "pending_confirmation",
            "sections": [{"name": s.name, "budget": s.budget} for s in sections],
            "target_chars": self.target_chars,
            "hint": HINT_OUTLINE_PENDING,
        }
        total_budget = sum(s.budget for s in sections)
        deviation = abs(total_budget - self.target_chars) / max(self.target_chars, 1)
        if deviation > 0.2:
            fields["warning"] = (
                f"各节预算之和 {total_budget} 与目标字数 {self.target_chars} 偏差较大，请调整大纲"
            )
        return _result(**fields)

    def _confirm_outline(self, args: dict[str, Any]) -> str:
        """标记提纲已经用户确认；结构性校验：user_approved 必须来自真实用户表态。"""
        if not self.draft.sections:
            return _error("尚未提交提纲，应先调用 begin_draft")
        if self._outline_confirmed:
            return _result(status="ok", note="提纲此前已确认，可直接 submit_section")
        if args.get("user_approved") is not True:
            return _error(
                "user_approved 未置为 true：用户尚未对提纲作出回应，禁止自行确认；"
                "请结束本轮，向用户展示提纲并等待回复"
            )
        self._outline_confirmed = True
        return _result(status="ok", note="提纲已确认，开始逐节 submit_section")

    def state_block(self) -> str:
        """权威状态块：清单、提纲确认与文献编号对照。

        这些状态有 ToolBox 里的权威副本，不依赖宿主转述：对话历史被压缩或
        上下文走样时，get_session_state 以此为准。
        """
        parts: list[str] = []
        if self.todo.steps:
            parts.append(f"任务清单（{self.todo.progress()}）：\n{self.todo.render()}")
        if self.draft.title:
            confirmed = "提纲已确认" if self._outline_confirmed else "提纲待用户确认"
            done = len(self.draft.sections) - len(self.draft.missing_sections())
            outline = "\n".join(
                f"- {s.name}（预算 {s.budget or '不限'} 字{'，已完成' if s.content else ''}）"
                for s in self.draft.sections
            )
            parts.append(
                f"当前草稿「{self.draft.title}」：目标 {self.target_chars} 字，"
                f"{confirmed}，已完成 {done}/{len(self.draft.sections)} 节。大纲：\n{outline}\n"
                f"产物目录（交接给 Offibot 时传此路径）：{self._paper_dir()}"
            )
        if self.draft.references:
            verified = sum(1 for p in self.draft.references if p.uid in self._verified_uids)
            total = len(self.draft.references)
            lines = "\n".join(
                f"[{i}] {p.title}"
                for i, p in enumerate(self.draft.references, start=1)
            )
            parts.append(
                f"文献库编号对照（引用编号以此为准，"
                f"验真 {'已完成' if verified == total else f'{verified}/{total}'}）：\n{lines}"
            )
        if self.registry.figures or self.registry.tables:
            fig_lines = [f"- 图 {e.handle[3:]}：{e.caption}" for e in self.registry.figures.values()]
            tab_lines = [f"- 表 {e.handle[3:]}：{e.caption}" for e in self.registry.tables.values()]
            parts.append(
                "图表注册表（编号以 handle 为准，正文引述与嵌入以此对账）：\n"
                + "\n".join(fig_lines + tab_lines)
            )
        return "\n\n".join(parts)

    def _submit_section(self, args: dict[str, Any]) -> str:
        if not self._outline_confirmed:
            return _error("提纲未经用户确认，禁止提交正文", hint=HINT_NOT_CONFIRMED)
        unverified = [
            i for i, p in enumerate(self.draft.references, start=1)
            if p.uid not in self._verified_uids
        ]
        if unverified:
            return _error(
                f"文献验真未完成：编号 {'、'.join(map(str, unverified))} 的文献，"
                "用户尚未确认已下载并核对原文，禁止提交正文",
                hint=HINT_UNVERIFIED,
            )
        name = str(args.get("name", "")).strip()
        content = str(args.get("content", "")).strip()
        if not content:
            return _error("content 不能为空")
        try:
            section = self.draft.get_section(name)
        except KeyError as exc:
            return _error(str(exc), missing=self.draft.missing_sections())
        if section.too_short(content):
            return _result(
                status="too_short",
                section=name,
                actual=count_chars(content),
                budget=section.budget,
                hint=HINT_TOO_SHORT,
            )
        if section.too_long(content):
            return _result(
                status="too_long",
                section=name,
                actual=count_chars(content),
                budget=section.budget,
                hint=HINT_TOO_LONG,
            )
        section.content = content
        fields: dict[str, Any] = {
            "status": "ok",
            "section": name,
            "chars": count_chars(content),
            "budget": section.budget,
            "progress": self._progress(),
        }
        total_refs = len(self.draft.references)
        over = sorted(n for n in extract_citations(content) if n < 1 or n > total_refs)
        if over:
            fields["warning"] = (
                f"引用编号超出文献库范围: {over}（当前共 {total_refs} 条）"
            )
        return _result(**fields)

    def _finish_draft(self, _args: dict[str, Any]) -> str:
        missing = self.draft.missing_sections()
        if missing:
            return _result(status="incomplete", missing=missing, hint=HINT_INCOMPLETE)
        # 防御性复核各节字数
        shorts = self.draft.short_sections()
        if shorts:
            section = shorts[0]
            return _result(
                status="too_short",
                section=section.name,
                actual=count_chars(section.content),
                budget=section.budget,
                hint=HINT_TOO_SHORT,
            )
        longs = self.draft.long_sections()
        if longs:
            section = longs[0]
            return _result(
                status="too_long",
                section=section.name,
                actual=count_chars(section.content),
                budget=section.budget,
                hint=HINT_TOO_LONG,
            )
        total = self.draft.total_chars()
        if self.draft.total_too_short(self.target_chars):
            return _result(
                status="too_short",
                total=total,
                target=self.target_chars,
                sections=self._sections_detail(),
                hint=HINT_TOTAL_SHORT,
            )
        self.draft.build_markdown()
        errors = self.draft.citation_errors()
        if errors:
            return _result(status="citation_error", errors=errors, hint=HINT_CITATION)
        errors = self._expected_value_errors()
        if errors:
            return _result(
                status="expected_value_error", errors=errors, hint=HINT_EXPECTED_VALUE
            )
        errors = figure_gate_errors(self.draft.markdown, self.registry)
        if errors:
            return _result(status="figure_error", errors=errors, hint=HINT_FIGURE_GATE)
        errors = table_gate_errors(self.draft.markdown, self.registry)
        if errors:
            return _result(status="table_error", errors=errors, hint=HINT_TABLE_GATE)
        # 比较性断言量化门禁：强度/最高级断言未量化则阻塞，普通比较只警告
        unquantified = [
            f
            for f in scan_claims([(s.name, s.content) for s in self.draft.sections])
            if f.backed_by == "none"
        ]
        hard = [f for f in unquantified if f.kind in HARD_KINDS]
        if hard:
            return _result(
                status="unquantified_claims",
                errors=[asdict(f) for f in unquantified],
                hint=HINT_UNQUANTIFIED,
            )
        fields: dict[str, Any] = {
            "status": "ok",
            "total_chars": total,
            "sections": self._sections_detail(),
        }
        if unquantified:
            fields["warning"] = (
                "存在未量化的比较性表述（不阻塞交付，建议改写后重新提交对应节）"
            )
        return _result(**fields)

    def _paper_dir(self) -> Path:
        """论文产物子目录：.output/papers/<id8>-<题名slug>/（产物与台账统一落这里）。

        目录键是 begin_draft 时铸造的 id8，此后恒定——题目改名不影响已产出的
        文件路径；目录不在此处创建，由真正落盘的工具负责。
        """
        self.draft.ensure_paper_id()
        return (
            Path(self.output_dir)
            / "papers"
            / paper_dir_name(self.draft.paper_id, self.draft.title or "未命名论文")
        )

    def _evaluate_draft(self, _args: dict[str, Any]) -> str:
        """运行确定性标准任务集，落盘 eval.json 并返回总分与逐任务 delta。

        语言质量不设服务器任务：随结果附评审锚点（LANGUAGE_RUBRIC），
        由宿主模型按同一锚点自评并按需改稿。
        """
        self.draft.build_markdown()
        scorecard = run_evaluation(
            self.draft, self._issued_cells, self.eval_config, self.baseline
        )
        path = scorecard.save(self._paper_dir() / "eval.json")
        record_manifest(
            self._paper_dir(),
            "evaluate_draft",
            {"eval.json": path},
            paper_id=self.draft.paper_id,
            title=self.draft.title,
        )
        data = scorecard.to_dict()
        data["path"] = str(path)
        data["language_rubric"] = LANGUAGE_RUBRIC
        claims = next(t for t in scorecard.tasks if t.task == "claim_audit")
        if claims.detail["unquantified"]:
            data["hint"] = HINT_UNQUANTIFIED
        return _result(**data)

    def _get_draft(self, _args: dict[str, Any]) -> str:
        """返回全文 Markdown 与文献编号列表，并把 draft.md + references.json 落盘。

        全文与文献库同时落盘（排版事实源在磁盘上，不依赖宿主对话历史）；
        宿主交接时向文档工具（Offibot）传 handoff_dir 一个路径即可。
        """
        self.draft.build_markdown()
        out_dir = self._paper_dir()
        md_path, refs_path = self.draft.save(str(out_dir))
        record_manifest(
            out_dir,
            "get_draft",
            {"draft.md": md_path, "references.json": refs_path},
            paper_id=self.draft.paper_id,
            title=self.draft.title,
        )
        references = [
            {"index": i, "line": line}
            for i, line in enumerate(self.draft.reference_lines(), start=1)
        ]
        return _result(
            status="ok",
            title=self.draft.title,
            total_chars=self.draft.total_chars(),
            markdown=self.draft.markdown,
            references=references,
            draft_file=str(md_path),
            references_file=str(refs_path),
            handoff_dir=str(out_dir),
        )

    def _make_ppt_outline(self, args: dict[str, Any]) -> str:
        """校验宿主生成的 PPT 大纲并落盘交接物（ppt_outline.json/md）。"""
        written = [s for s in self.draft.sections if s.content]
        if not written:
            return _error("尚无已提交的章节内容，先完成正文再生成 PPT 大纲")
        outline = args.get("outline")
        if not isinstance(outline, dict):
            return _error(
                "outline 必须是大纲对象（含 slides 数组，每页 title/key_points/"
                "evidence/speaker_notes），内容基于论文自身信息，禁止补造数字"
            )
        out_dir = self._paper_dir()
        try:
            ppt_json, ppt_markdown = export_ppt_outline(outline, out_dir)
        except ValueError as exc:
            return _error(f"PPT 大纲结构不合法: {exc}")
        record_manifest(
            out_dir,
            "make_ppt_outline",
            {p.name: p for p in (ppt_json, ppt_markdown)},
            paper_id=self.draft.paper_id,
            title=self.draft.title,
        )
        return _result(
            status="ok",
            ppt_outline=str(ppt_json),
            ppt_summary=str(ppt_markdown),
            handoff_dir=str(out_dir),
            note="交接物统一在 handoff_dir 里：把该目录路径交给 Offibot 的 pptx 工具制作幻灯片",
        )

    def _get_session_state(self, _args: dict[str, Any]) -> str:
        """返回权威会话状态：上下文走样时宿主以此对齐。"""
        return _result(
            status="ok",
            target_chars=self.target_chars,
            outline_confirmed=self._outline_confirmed,
            state=self.state_block() or "（空会话：尚未提交提纲，无任务清单）",
        )

    def _reset_session(self, _args: dict[str, Any]) -> str:
        """清空会话状态重新开始：草稿、文献库、清单、指标库与台账全部重置。"""
        self._reset_in_memory_state()
        if self.store is not None:
            self.store.save(self.snapshot())
        return _result(status="ok", note="会话已重置，可开始新论文")

    def _reset_in_memory_state(self) -> None:
        """内存会话状态全部归零（落盘由调用方决定）。"""
        self.draft = Draft()
        self.todo = TodoList()
        self.metrics = MetricStore()
        self._issued_cells = []
        self.registry = FigRegistry()
        self._outline_confirmed = False
        self._verified_uids = set()
        self._verify_reported = set()
        self.target_chars = 5000
        self.workflows.reset()
        self.skills.reset()

    def _clear_cache(self, args: dict[str, Any]) -> str:
        """清理本工具产生的磁盘缓存：runtime 工作区 / output 产物 / all 全清。

        output 与 all 会连内存会话一并重置（产物目录里的会话快照已删除，
        保留内存状态会与磁盘不一致）；用户配置（sources.yaml 等资源目录）不触碰。
        """
        scope = str(args.get("scope", "")).strip()
        targets: dict[str, Path | None] = {
            "runtime": Path(self.workspace_dir) if self.workspace_dir else None,
            "output": Path(self.output_dir),
        }
        if scope == "all":
            scopes = ["runtime", "output"]
        elif scope in targets:
            scopes = [scope]
        else:
            return _error(f"scope 须为 runtime / output / all，收到：{scope or '(空)'}")

        removed: dict[str, dict[str, int]] = {}
        for name in scopes:
            path = targets[name]
            if path is None or not path.is_dir():
                removed[name] = {"files": 0, "bytes": 0}
                continue
            removed[name] = _dir_stats(path)
            shutil.rmtree(path, ignore_errors=True)
        if scope != "runtime":
            # 会话快照（session.json）在产物目录里，随目录删除后内存状态一并归零
            self._reset_in_memory_state()
        return _result(status="ok", scope=scope, removed=removed)



    def _expected_value_errors(self) -> list[str]:
        """校验全文表格中的†单元格都原样来自 estimate_metric 的返回。"""
        cells = [
            cell
            for node in parse(self.draft.markdown)
            if isinstance(node, TableNode)
            for row in node.rows
            for cell in row
        ]
        return expected_cell_errors(cells, self._issued_cells)

    def _remove_papers(self, args: dict[str, Any]) -> str:
        raw = args.get("indices", [])
        try:
            indices = [int(n) for n in raw]
        except (TypeError, ValueError):
            return _error("indices 必须是整数列表")
        return _result(result=self.draft.remove_papers(indices))

    # ---- skill 加载 ----

    def _load_skill(self, args: dict[str, Any]) -> str:
        name = str(args.get("name", "")).strip()
        file = args.get("file")
        try:
            return self.skills.load_once(name, str(file) if file else None)
        except (KeyError, ValueError, FileNotFoundError) as exc:
            return _error(str(exc))

    # ---- 任务清单 ----

    def _read_todo(self, _args: dict[str, Any]) -> str:
        if not self.todo.steps:
            return _result(steps=[], note="当前没有任务清单")
        return _result(steps=self.todo.to_json(), progress=self.todo.progress())

    def _update_todo(self, args: dict[str, Any]) -> str:
        try:
            self.todo.replace(args.get("steps"))
        except ValueError as exc:
            return _error(str(exc))
        return _result(
            status="ok",
            steps=self.todo.to_json(),
            progress=self.todo.progress(),
            note="清单已持久化到磁盘，进程中断后重启可据此续跑",
        )

    # ---- 内部装配 ----

    def snapshot(self) -> dict[str, Any]:
        """当前可恢复状态快照（不含宿主对话），供 SessionStore 落盘。"""
        return {
            "todo": self.todo.to_json(),
            "target_chars": self.target_chars,
            "outline_confirmed": self._outline_confirmed,
            "draft": self.draft.dump_state(),
            "issued_cells": self._issued_cells,
            "registry": self.registry.dump_state(),
            "verified_uids": sorted(self._verified_uids),
            "verify_reported": sorted(self._verify_reported),
        }

    def restore(self, state: dict[str, Any]) -> None:
        """从上次会话快照恢复状态；坏块跳过，尽可能多恢复。"""
        self.todo.load_json(state.get("todo"))
        try:
            self.target_chars = int(state.get("target_chars", self.target_chars))
        except (TypeError, ValueError):
            pass
        self._outline_confirmed = state.get("outline_confirmed") is True
        draft_state = state.get("draft")
        if isinstance(draft_state, dict):
            self.draft.load_state(draft_state)
        if isinstance(state.get("issued_cells"), list):
            self._issued_cells = state["issued_cells"]
        self.registry.load_state(state.get("registry"))
        if isinstance(state.get("verified_uids"), list):
            self._verified_uids = {u for u in state["verified_uids"] if isinstance(u, str)}
        if isinstance(state.get("verify_reported"), list):
            self._verify_reported = {u for u in state["verify_reported"] if isinstance(u, str)}

    def _progress(self) -> str:
        missing = self.draft.missing_sections()
        done = len(self.draft.sections) - len(missing)
        progress = f"已完成 {done}/{len(self.draft.sections)} 节"
        if not missing:
            return progress
        # 写下一节前把预算送到眼前，比在工具描述里重复字数更省也更醒目
        upcoming = self.draft.get_section(missing[0])
        budget = f"预算 {upcoming.budget} 字" if upcoming.budget else "不限字数"
        return f"{progress}；下一节「{upcoming.name}」{budget}"

    def _sections_detail(self) -> list[dict[str, Any]]:
        return [
            {"name": s.name, "chars": count_chars(s.content), "budget": s.budget}
            for s in self.draft.sections
        ]
