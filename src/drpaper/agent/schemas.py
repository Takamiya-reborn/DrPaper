"""工具契约：LLM 可见的 schema 定义与结果提示文案。

这里集中所有"对模型说的话"：工具的参数描述（TOOL_SCHEMAS）
与校验未通过时随结果返回的 hint。调整文案只改这里，工具实现不掺文案。
"""

from __future__ import annotations

from typing import Any

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_literature",
            "description": "在多个学术数据源（arXiv、OpenAlex、NCPSSD 中文文献，"
            "以及用户外接的本地文献库，若有）检索真实文献，"
            "已跨源去重并按权威度排序合并。默认登记入文献库并返回引用编号（起草引用以此为准）；"
            "咨询类任务（问方向、荐论文、查新）传 register=false，结果不入库。"
            "检索中文文献（国内研究现状、中文期刊与学位论文）时用中文关键词并传 source='ncpssd'；"
            "英文文献可不传 source。返回含 throttled=true 时表示检索源被限流"
            "（空结果≠无命中），按 hint 等待后再试。"
            "系统性调研：围绕课题的不同角度各调一次本工具（或单次传 queries 变体），"
            "覆盖核心术语、别名与上下位概念后再开始起草。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "英文检索关键词，如 'large language model hallucination'",
                    },
                    "queries": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选，1~3 条英文变体检索词（与 query 合并去重），"
                        "一次调用覆盖术语别名与上下位概念，替代多次重复检索",
                    },
                    "max_results": {
                        "type": "integer",
                        "description": "返回条数，默认 5，最大 10",
                    },
                    "register": {
                        "type": "boolean",
                        "description": "是否登记入文献库；仅咨询调研时传 false，默认 true",
                    },
                    "source": {
                        "type": "string",
                        "enum": ["all", "arxiv", "openalex", "ncpssd", "local_library"],
                        "description": "可选，定向检索源。中文文献传 'ncpssd'（国家哲学社会科学文献中心，"
                        "写国内研究现状必用）；'local_library' 仅在配置了外接文献库时可用；"
                        "默认 'all' 跨源检索",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "verify_references",
            "description": "文献验真（防文献误报与学术不端的硬性安全线）：report 逐条返回文献的获取路径与验真方式，"
            "并附文献库质量画像（预印本/综述占比、年份分布、相似组、引用分布——统计信号，"
            "去留由用户决定），必须完整展示给用户，由用户逐条点开链接查看核对；"
            "confirm 在用户明确表态已逐条查看核对无误后记录验真完成，解锁 submit_section。"
            "所有入库文献未验真前禁止提交正文；验真后新入库的文献须重新验真。",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["report", "confirm"],
                        "description": "report=生成验真清单（每条含获取路径与核验方法）；"
                        "confirm=用户已逐条查看核对原文，记录验真完成",
                    },
                    "user_approved": {
                        "type": "boolean",
                        "description": "confirm 时必填：仅当用户明确回复已逐条查看核对无误时置 true",
                    },
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_target_chars",
            "description": "设置全文目标字数，影响大纲预算校验与 finish_draft 的总字数门禁。"
            "用户对全文篇幅提出要求时调用，如「正文 8000 字左右」「写篇 1.5 万字的」"
            "「帮我把字数改成 6000」「来篇五千词的论文」；「1.5 万」须换算为 15000。"
            "起草请求自带字数要求（如「写篇 8000 字的论文」）时，必须先调用本工具设定目标，"
            "再进入检索与起草，保证大纲预算与总字数门禁按该目标校验。"
            "用户只描述局部篇幅（如「摘要 300 字」「每节 800 字」「第 3 节扩到 1200 字」）"
            "或未提字数时不调用；各节篇幅分配用 begin_draft 的 sections 预算表达，不要用本工具。",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_chars": {
                        "type": "integer",
                        "description": "目标字数（整数），「N 万字」换算为 N*10000，最低 500",
                    },
                },
                "required": ["target_chars"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "estimate_metric",
            "description": "为实验对比表估计指标区间：从文献库摘要抽取真实实测数字做统计估计。"
            "写含性能数字的对比表前必须先调用。两阶段：首次调用若返回 needs_extraction，"
            "逐篇阅读 papers 里的完整摘要，从中抽取实测数字（value 逐字取自摘要，"
            "quote 为包含该数字的原句），按 record_format 组成 records 数组重新调用本工具；"
            "服务端逐字校验（quote 非摘要原文或 value 不在 quote 中的记录会被丢弃）后"
            "做确定性统计估计。返回的 baselines 用于基线行（标 [n] 引用），"
            "cell 字符串原样用作「本文方法」行（含†，禁止改动数字）。"
            "证据不足时自动降级——同指标跨数据集参考或低置信区间，返回的 tier 字段标明证据强度"
            "（exact/cross_dataset/sparse）；仅 insufficient 或 no_match 时该单元格改用【待补充：……】。",
            "parameters": {
                "type": "object",
                "properties": {
                    "dataset": {
                        "type": "string",
                        "description": "数据集名，与文献中的叫法一致，如 'SST-2'",
                    },
                    "metric": {
                        "type": "string",
                        "description": "指标名，如 'Accuracy'、'F1'；留空匹配任意指标",
                    },
                    "higher_is_better": {
                        "type": "boolean",
                        "description": "指标是否越大越好，默认 true（误差类指标传 false）",
                    },
                    "records": {
                        "type": "array",
                        "description": "仅重调时传：从摘要抽取的实测数字记录数组"
                        "（uid/dataset/metric/method/value/quote），格式见 needs_extraction 返回",
                        "items": {"type": "object"},
                    },
                },
                "required": ["dataset", "metric"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "begin_draft",
            "description": "开始起草论文：提交题目、大纲与各节字数预算。各节预算之和应等于目标字数。"
            "用户未给出明确研究主题时不得调用本工具，先向用户追问。"
            "提交成功后提纲进入待确认状态：须向用户展示提纲并请求确认，"
            "用户确认后调用 confirm_outline 解锁写作；未确认前 submit_section 会被拒绝。",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "论文题目（一行，简洁具体，含方法或结论关键词）",
                    },
                    "sections": {
                        "type": "array",
                        "description": "大纲节列表，按顺序；'摘要'、'关键词' 为固定节",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {
                                    "type": "string",
                                    "description": "节名，如 '1 引言'",
                                },
                                "budget": {
                                    "type": "integer",
                                    "description": "该节字数预算；不限字数的节（关键词）填 0",
                                },
                            },
                            "required": ["name", "budget"],
                        },
                    },
                },
                "required": ["title", "sections"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "confirm_outline",
            "description": "提纲经用户确认后调用，解锁逐节写作（submit_section）。"
            "仅在用户对提纲明确表态后调用：「可以」「没问题，开始写」视为确认；"
            "用户要求修改时按意见调整并重新 begin_draft，再次请求确认；"
            "用户明确要求跳过确认直接写时也可调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "user_approved": {
                        "type": "boolean",
                        "description": "用户是否已在最近的消息中明确认可该提纲；"
                        "仅真实用户表态（而非你自己的判断）才可传 true，"
                        "用户尚未回应提纲时传 true 会被拒绝",
                    },
                },
                "required": ["user_approved"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "submit_section",
            "description": "提交一节正文（Markdown 段落，不含节标题行）。逐节起草与整节改写"
            "（含按审校意见修改）都用本工具；一次只写一节，按该节字数预算撰写。"
            "name 必须与 begin_draft 中的节名完全一致；同名重复提交为覆盖修改。"
            "提纲未经用户确认（confirm_outline）前调用会被拒绝。"
            "每节字数低于预算 85% 或超出预算 130% 会被拒绝，须按预算自行调整后重交，禁止反问用户。",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "节名，与大纲中完全一致"},
                    "content": {
                        "type": "string",
                        "description": "该节正文（Markdown），可含 [n] 引用标记、Markdown 表格"
                        "（表题行'表 N：标题'紧贴表格上方）与 LaTeX 公式"
                        "（行内 $...$，独立公式整行 $$...$$，公式只能写在段落里），不含节标题行",
                    },
                },
                "required": ["name", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "review_draft",
            "description": "获取审校工作包：已提交章节全文、文献编号列表与审校参考清单，"
            "由你据此对论文做整体审校（结构、论证、表达与引用规范）。"
            "全部节写完后、finish_draft 前调用；审出的问题逐条处理："
            "整节改动重新 submit_section 覆盖对应节。",
            "parameters": {
                "type": "object",
                "properties": {
                    "focus": {
                        "type": "string",
                        "description": "可选，本次审校的关注点，如 '论证是否充分'",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finish_draft",
            "description": "全部节提交后调用：校验各节齐全、总字数、引用一致性与比较性断言量化，拼接全文。通过后才可 evaluate_draft 或 get_draft。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remove_papers",
            "description": "从文献库移除未使用的文献（按编号），编号会重排。finish_draft 提示有未引用编号时调用，"
            "之后更新各节引用并重新 submit_section 提交受影响的节，再 finish_draft。",
            "parameters": {
                "type": "object",
                "properties": {
                    "indices": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "description": "要移除的文献编号列表，如 [3, 7]",
                    },
                },
                "required": ["indices"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "evaluate_draft",
            "description": "定量评估当前草稿质量并生成基线对比分数：claim_audit（比较性断言量化度）、"
            "citation_consistency（引用一致性）、structure_balance（结构均衡）、"
            "numeric_discipline（数据纪律）。四个任务全部确定性计算，可复现。"
            "finish_draft 通过后调用，结果保存为 eval.json 并报告相对基线的 delta；"
            "返回 unquantified 非空时必须逐条改写为含量化支撑的表述；"
            "language_rubric 字段是语言质量自评锚点，按它给全文打分并按需改稿。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "load_skill",
            "description": "按需加载论文专精 skill 的完整内容。执行系统提示词索引中匹配的任务前必须先加载。",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "skill 名称，须为索引中列出的名称",
                    },
                    "file": {
                        "type": "string",
                        "description": "可选，skill 内 references 参考文件名，如 'sections.md'",
                    },
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_todo",
            "description": "读取当前任务清单（步骤 + 状态）与完成进度。"
            "接手系统提示词中标注的未完成任务（断点恢复）时先调用本工具确认进度；"
            "清单内容已在上下文中或刚更新过时无需重复调用。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_todo",
            "description": "写入/更新任务清单（整体替换）。多步骤任务（如论文起草）开始时建立清单："
            "按执行顺序列出各步，当前步 in_progress、其余 pending；"
            "每完成一步立即更新该步为 completed 并把下一步置为 in_progress，禁止攒到最后一次性更新。"
            "状态只有三种：pending / in_progress / completed。"
            "清单会持久化到磁盘：进程中断后重启，据此从第一个未完成步骤继续，不重做已完成步骤。",
            "parameters": {
                "type": "object",
                "properties": {
                    "steps": {
                        "type": "array",
                        "description": "完整步骤列表（整体替换现有清单），按执行顺序",
                        "items": {
                            "type": "object",
                            "properties": {
                                "content": {
                                    "type": "string",
                                    "description": "步骤内容，动宾短语，如 '调研检索增强生成相关文献'",
                                },
                                "status": {
                                    "type": "string",
                                    "description": "该步状态：pending / in_progress / completed",
                                },
                            },
                            "required": ["content", "status"],
                        },
                    },
                },
                "required": ["steps"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_draft",
            "description": "读取当前论文全文（Markdown，含 [n] 引用标记）与文献编号列表，"
            "并把 draft.md 与 references.json 落盘到 .output/papers/<id>-<题名>/ 目录（返回 handoff_dir）。"
            "finish_draft 通过后调用：把 handoff_dir 路径交给文档工具（如 Offibot 的 docx 工具）排版成 Word，"
            "或直接展示给用户全文。各节尚未写完时返回当前进度。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "make_ppt_outline",
            "description": "把答辩/汇报 PPT 大纲落盘为交接物（ppt_outline.json + ppt_outline.md，"
            "返回 handoff_dir），把该目录路径交给文档工具（如 Offibot 的 pptx 工具）制作幻灯片。"
            "大纲内容由你从已完成的论文归纳生成（结构见 outline 参数），服务端校验结构后写文件；"
            "只用论文中已有的信息，不补造内容。finish_draft 通过后调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "outline": {
                        "type": "object",
                        "description": "大纲对象：{title, audience, estimated_minutes, "
                        "slides: [{number, title, summary, key_points(3~5条), evidence, "
                        "visual_suggestion, speaker_notes}], references}；"
                        "references 沿用 get_draft 返回的文献编号列表",
                    },
                },
                "required": ["outline"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_session_state",
            "description": "读取服务器持有的权威会话状态：任务清单与进度、草稿题目/大纲/确认状态、"
            "目标字数、文献编号对照。对话历史被压缩或上下文与工具结果对不上时调用本工具对齐，以此为准。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "register_figure",
            "description": "登记一张已渲染的图：铸编号、转存渲染产物、登记台账，返回图嵌入行原文。"
            "两段式流程：先调 figbot（独立 MCP 服务器）的 render_figure 拿到 files 与 "
            "data_sha256（status=invalid 时按其 errors 修 spec 重渲染），再调用本工具；"
            "本工具拒绝（如缺产物）时编号未消耗，修正后可重试。拿到嵌入行后把 embed_line "
            "原样粘贴进对应节正文再 submit_section（禁止手写图路径或自造编号），"
            "并先写好「如图 2-1 所示」引述。spec 按 figbot/figure@0.1 契约：kind 在白名单内"
            "（bar/line/scatter/box/violin/heatmap，无饼图），数据放在 series/matrix，"
            "chapter 为图所在章号，caption 只写图题正文（编号由 master 铸造，禁止自带"
            "「图 N-M」前缀）。数据必须真实：基线值来自文献实测（标 [n] 引用），本文方法"
            "数据未经实验一律用【待补充】占位而非编造。修已注册图（如数据更新）传 "
            "replace=原 handle，编号不变。",
            "parameters": {
                "type": "object",
                "properties": {
                    "spec": {
                        "type": "object",
                        "description": "图 spec（figbot/figure@0.1）：必填 schema/kind/chapter 与数据字段"
                        "（series/matrix 等），可选 profile（gb7713/ieee/nature，默认 gb7713）、"
                        "width（single/double）、x/y 轴标签、error 误差棒、thresholds 基准线",
                    },
                    "files": {
                        "type": "object",
                        "description": "figbot.render_figure 返回的产物路径表（原样传入）："
                        "含 png 与 svg 两键，指向 staging 目录下的渲染文件",
                    },
                    "data_sha256": {
                        "type": "string",
                        "description": "figbot.render_figure 返回的数据指纹（原样传入，不要改写）",
                    },
                    "section": {
                        "type": "string",
                        "description": "图所属节的节名（须在已确认提纲中）",
                    },
                    "caption": {
                        "type": "string",
                        "description": "图题正文（不含编号，如「各方法在 SST2 上的准确率对比」）",
                    },
                    "replace": {
                        "type": "string",
                        "description": "可选，要重渲染的已注册 handle（如 fig2-1）：编号不变，产物与台账覆盖更新",
                    },
                },
                "required": ["spec", "files", "data_sha256", "section", "caption"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "register_table",
            "description": "登记一张表：铸编号、spec 落盘并登记台账（表格不渲染成图，docx 三线表"
            "由 Offibot 按本 spec 构建）。两段式流程：先调 figbot（独立 MCP 服务器）的 "
            "validate_table 拿到规范化 spec 与 data_sha256（status=invalid 时按其 errors "
            "修 spec 重试），再调用本工具。spec 按 figbot/table@0.1 契约：header/rows "
            "为表格数据本体，与正文中将提交的 Markdown 管道表逐字一致（不一致会被拒绝）；"
            "caption 只写表题正文（编号由 master 铸造，禁止自带「表 N-M」前缀）；"
            "chapter 为表所在章号。含†的预期区间单元格必须原样使用 estimate_metric 返回的 "
            "cell 字符串，禁止改动数字。正文表题行用返回的 caption_line 格式（表 N-M：题名，"
            "置于表格上方）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "spec": {
                        "type": "object",
                        "description": "表 spec（figbot/table@0.1）：必填 schema/chapter/header/rows，"
                        "可选 align（每列 l|c|r）、spanner（跨列栏目线）、footnotes（表注）；"
                        "传 figbot.validate_table 返回的 normalized（原样传入）",
                    },
                    "data_sha256": {
                        "type": "string",
                        "description": "figbot.validate_table 返回的数据指纹（原样传入，不要改写）",
                    },
                    "section": {
                        "type": "string",
                        "description": "表所属节的节名（须在已确认提纲中）",
                    },
                    "caption": {
                        "type": "string",
                        "description": "表题正文（不含编号，如「各方法性能对比」）",
                    },
                },
                "required": ["spec", "data_sha256", "section", "caption"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "clear_cache",
            "description": "清理本工具产生的磁盘缓存垃圾。scope 三档："
            "'runtime' 清运行工作区（.drpaper/ 暂存文件）；"
            "'output' 清产物目录（.output/：会话状态、references/eval、全文、PPT 大纲）——"
            "当前论文进度随之丢失，等同重开会话；"
            "'all' 两者全清，供用户准备卸载/删除本工具时使用。"
            "破坏性操作：仅在用户明确要求清理缓存或卸载工具时调用，调用前先向用户确认；"
            "用户配置（sources.yaml 等资源目录）不受影响。",
            "parameters": {
                "type": "object",
                "properties": {
                    "scope": {
                        "type": "string",
                        "enum": ["runtime", "output", "all"],
                        "description": "清理范围：runtime 运行缓存 / output 产物缓存 / all 全部",
                    },
                },
                "required": ["scope"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "reset_session",
            "description": "清空当前会话状态（草稿、文献库、任务清单等）重新开始。"
            "用户明确要求放弃当前论文重开新任务时调用；调用前先向用户确认一次。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

# ---- 结果提示文案（与 schema 描述同属对模型的指令）----

# 提纲已提交，等待用户确认（硬性流程节点）
HINT_OUTLINE_PENDING = (
    "提纲已提交、尚未生效：向用户简短报告题目与各节安排并请求确认"
    "（一两句话即可，禁止整篇复述提纲或输出正文），本轮到此为止。"
    "用户确认后调用 confirm_outline 解锁写作；用户要求修改时调整后重新 begin_draft。"
    "用户未回应前禁止 submit_section，也不得自行调用 confirm_outline。"
)

# 提纲未经用户确认就提交正文
HINT_NOT_CONFIRMED = (
    "提纲尚未经用户确认。若用户已表示同意，先调用 confirm_outline 解锁写作；"
    "否则先向用户展示提纲并等待确认，禁止继续写作。"
)

# 验真清单已生成，等待用户逐条查看核对（防文献误报与学术不端的硬性安全线）
HINT_VERIFY_REPORT = (
    "验真清单已生成：把每条文献的获取路径与验真方式完整展示给用户，"
    "由用户逐条点开链接核对题名/作者/年份（觉得有价值可顺手收藏原文，不要求下载），"
    "禁止代用户核对或跳过任何一条。"
    "把 profile 质量画像与清单一并展示：预印本占比、综述占比、相似组等统计如实告知，"
    "是否替换/移除由用户决定，禁止代用户判断。"
    "用户回复已逐条查看核对后调用 verify_references(action='confirm', user_approved=true)；"
    "清单未展示给用户前禁止 confirm。"
)

# 文献未经用户验真就提交正文
HINT_UNVERIFIED = (
    "文献验真未完成：先调用 verify_references(action='report') 生成清单并完整展示给用户，"
    "用户逐条点开链接查看核对后 confirm 解锁写作。这是防文献误报与学术不端的硬性安全线，"
    "禁止绕过或代用户确认。"
)

# 检索源被限流（空结果是限流信号，不是无命中）
HINT_THROTTLED = (
    "检索源被限流：results 为空是被限流而非无命中，不得据此判定'没有文献'。"
    "等待至少 3 分钟（retry_after_seconds）后再试，等待期间不要发出任何检索请求——"
    "连续重试会刷新限流窗口、越试越久。重试时用单条轻量查询，不带 queries 变体；"
    "仍被限流就停下向用户报告，不要继续重试。"
)

# 各节未提交齐全
HINT_INCOMPLETE = "全部节提交后再调用 finish_draft"

# 单节字数低于预算下限
HINT_TOO_SHORT = (
    "字数不足。请自行扩写本节（补充机制细节、实例与文献综述深度）"
    "后重新 submit_section，禁止向用户询问是否补充。"
)

# 单节字数超出预算上限
HINT_TOO_LONG = (
    "字数超出预算。请压缩本节（合并重复论述、删去冗余衔接与铺垫）"
    "后重新 submit_section，禁止向用户询问是否删减。"
)

# 全文字数低于目标字数下限
HINT_TOTAL_SHORT = (
    "总字数未达标。请按 sections 明细扩写薄弱节后重新 submit_section，"
    "禁止向用户询问是否补充。"
)

# 正文引用与文献库不一致
HINT_CITATION = "请修正正文引用；未引用的文献可用 remove_papers 移除"

# 表格中标†的预期值与估计结果不一致
HINT_EXPECTED_VALUE = (
    "表格中标†的数值必须原样使用 estimate_metric 返回的 cell 字符串（含区间与†），"
    "禁止改动数字；尚未估计的先调用 estimate_metric，"
    "返回 insufficient 或 no_match（降级估计也无法给出）时改用【待补充：……】。"
)

# 比较性断言缺少量化/引用支撑
HINT_UNQUANTIFIED = (
    "以下比较性断言没有数字、区间或引用支撑，须逐条改写：补上 estimate_metric 的具体数值与 [n] 引用，"
    "或如实弱化措辞（改为趋势描述）；改写后重新 submit_section 受影响节，再 finish_draft。"
)

# 指标抽取阶段：摘要已下发，待宿主抽取后带 records 重调
HINT_NEEDS_EXTRACTION = (
    "逐篇阅读上方 papers 的完整摘要，抽取其中的实测性能数字：value 必须逐字取自摘要"
    "（禁止换算、四舍五入或补零），quote 为包含该数字的摘要原句，dataset/metric/method "
    "用摘要原词，摘要没有性能数字的论文不要编造记录。抽取完成后按 record_format 组成 "
    "records 数组，携带 dataset/metric 原参数重新调用本工具。"
)

# ---- 图表（register_figure / register_table）----

HINT_FIGURE_OK = (
    "把 embed_line 原样粘贴进对应节正文（图所在位置），并在其前写好「如图 N-M 所示」的引述，"
    "然后 submit_section 提交该节；正文引述、嵌入行与注册编号必须一致，finish_draft 会复核"
)

HINT_FIGURE_INVALID = (
    "按 errors 逐条修正后重新调用本工具（编号未消耗，成功后才铸造）；"
    "spec 数据完整性问题要先回 figbot.render_figure 修正重渲染（数组长度对齐、数值可解析、"
    "图型在白名单内），再拿新的 files 与 data_sha256 来登记"
)

HINT_FIGURE_GATE = (
    "图门禁未通过：按 errors 逐条处理——未注册的先 register_figure，已注册未嵌入的把嵌入行"
    "放进对应节，引述缺失的补「如图 N-M 所示」（先引述后出现）；修完重新 submit_section 后再 finish_draft"
)

HINT_TABLE_OK = (
    "正文按 caption_line 写表题行（置于表格上方），表格数据与 spec 逐字一致地写成 Markdown "
    "管道表，然后 submit_section；finish_draft 会复核编号、表题与数据对账"
)

HINT_TABLE_INVALID = (
    "按 errors 逐条修正后重新调用本工具：表头/数据行与正文不一致时，以 spec 为准改正文"
    "（或重写 spec 与正文两处）；†单元格必须原样使用 estimate_metric 返回的 cell 字符串"
)

HINT_TABLE_GATE = (
    "表门禁未通过：按 errors 逐条处理——未注册的先 register_table，表题不带编号或与注册记录"
    "不一致的改正文表题行，数据不一致的以 spec 为准改正文；修完重新 submit_section 后再 finish_draft"
)
