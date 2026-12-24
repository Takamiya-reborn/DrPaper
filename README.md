<div align="center">

# DrPaper

**中文学术写作 Agent** —— 多源检索真实文献，生成结构规范、可查证的中文论文初稿

[![Python](https://img.shields.io/badge/Python-3.13+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![uv](https://img.shields.io/badge/uv-依赖管理-DE5FE9?logo=uv&logoColor=white)](https://docs.astral.sh/uv/)
[![OpenAI](https://img.shields.io/badge/OpenAI-兼容接口-412991?logo=openai&logoColor=white)](https://pypi.org/project/openai/)
[![arXiv](https://img.shields.io/badge/arXiv-文献检索-B31B1B?logo=arxiv&logoColor=white)](https://arxiv.org/)
[![Word](https://img.shields.io/badge/Word-docx导出-2A5699?logo=microsoftword&logoColor=white)](https://pypi.org/project/python-docx/)
[![License](https://img.shields.io/github/license/Takamiya-reborn/DrPaper)](./LICENSE)

</div>

基于 LLM tool-calling，多源检索真实文献（arXiv / OpenAlex / Semantic Scholar，按权威性分层调度）并生成结构规范、格式合规的中文论文初稿（Word 格式），供初学者模仿修改；同时提供论文诊断、润色、查新、实验设计与研究指导能力。

## 技术栈

- Python ≥ 3.13，依赖管理与打包使用 [uv](https://docs.astral.sh/uv/)
- [openai](https://pypi.org/project/openai/) SDK：调用 OpenAI 兼容接口的 LLM，流式输出 + tool-calling 循环
- [arxiv](https://pypi.org/project/arxiv/)：arXiv 文献检索（OpenAlex / Semantic Scholar 走 REST API，标准库实现）
- [python-docx](https://pypi.org/project/python-docx/)：生成符合学术排版规范的 docx
- [pylatex](https://pypi.org/project/pylatex/) + [latex2mathml](https://pypi.org/project/latex2mathml/) + [mathml2omml](https://pypi.org/project/mathml2omml/)：数学公式支持——LaTeX 公式转 Word 原生公式，并同步导出可编译的 .tex 源码

## 功能

**论文起草**

- **多源真实检索**：每条参考文献均来自检索 API 返回的元数据（标题/作者/编号）。arXiv 与 OpenAlex 作为 Tier-1 源先行检索，Semantic Scholar 作为 Tier-2 源仅在结果不足时调用（省配额）；结果跨源去重、按权威度（引用数/载体/年份）排序后截断返回，控制 token 消耗。正文引用与文献库一一对应，导出前自动校验，杜绝编造文献
- **外接本地文献库**：用 `--library` 挂入自己的文献（BibTeX / RIS / JSONL 文件或整个目录），用户文献优先级最高——最先检索、结果固定前置、与在线源撞车时保留用户版元数据、起草时优先引用（见[外接本地文献库](#外接本地文献库)）
- **生成初稿**：按"摘要 → 关键词 → 引言 → 相关工作 → 方法 → 实验设计 → 结论与展望"的标准结构生成，按用户要求控制字数
- **数学公式**：正文支持 LaTeX 语法的行内公式（`$...$`）与独立公式（`$$...$$`）；导出 docx 时自动转为 Word 原生公式对象（双击可编辑、随样式缩放），转换失败的公式降级为斜体原文并保留可读性，同时导出可编译的 .tex 源码（公式原样保留，用 XeLaTeX 编译可得排版完美的 PDF）
- **规范排版 docx**：A4 页面、黑体标题、宋体正文（西文 Times New Roman）、小四字号、1.5 倍行距、首行缩进 2 字符、两端对齐、悬挂缩进参考文献；排版规范由样式档案（YAML）驱动，可自定义（见[自定义排版样式](#自定义排版样式)）
- **预期数据估计**：写实验对比表前，Agent 先从文献库摘要中抽取真实实测数字（逐字校验，编造的数字无法通过），再做确定性统计估计——基线行是文献实测值（可溯源、标 [n] 引用），"本文方法"行是带†标记的预期区间：锚定最优基线、宽度取自文献间散布、下界刻意压低以对冲文献报告偏乐观的发表偏倚；可比实测值不足 3 条时拒绝估计、回退"【待补充】"占位。导出 Word 中†单元格黄色高亮并附批注，提醒替换为实测值（见[数据必须替换与勘误](#️-数据必须替换与勘误学术诚信底线)）
- **基线校准评分**：对生成的论文做量化体检，杜绝"显著优于""好多了"这类无法定量的话——比较性断言（优于/显著提升/更好/远超…）必须带数字、†区间或 [n] 引用支撑，强度型断言未量化会被 finish_draft 直接拦截并逐条列出。全部节通过后调用 `evaluate_draft` 运行五个固定标准任务（断言量化度 / 引用一致性 / 结构均衡 / 数据纪律 / 语言质量），结果存为 `eval.json` 并报告相对基线的差值，让"这次比上次好多了"变成数字（见[质量评分与基线校准](#质量评分与基线校准)）
- **写作指导批注**：在各节标题处附带 Word 批注，讲解该节的写作要点；不需要时对 Agent 说一声"不要批注"，导出即不带任何批注（†单元格的黄色高亮保留）

**论文修改**

- **论文诊断**：审查论文的结构、论证与表达，按严重程度分级定位问题，逐条给出修改建议
- **润色 / 查新 / 实验设计 / 文献综述**：学术语言改写、基于 arXiv 的课题查新、实验方案设计、多角度检索生成主题式综述长文（docx），各有专精技能

**研究指导**

- **问方向**：问"某领域还有什么方向可做"，基于 arXiv 检索归纳 3~5 个可行方向，每个方向给出做什么、为什么现在可做（附真实文献证据）、最小可行课题与主要风险
- **推荐论文 + 接续工作**：推荐近 2~3 年可接续的论文，每篇说明核心贡献、作者自述的局限，以及你可以接着做的具体接续点（改什么、在什么数据上验证）
- **咨询不入库**：指导过程检索的文献只作参考，不进入论文引用文献库；决定动笔后再重新检索正式入库引用

**通用能力**

- **多轮修改与提问**：生成后可继续要求修改，或提问"摘要怎么写"之类的方法问题
- **按需加载 skills**：论文专精技能（起草、诊断、润色、实验设计、查新、文献综述、研究指导）平时只在系统提示词中占一行索引，任务匹配时才由模型调用 `load_skill` 加载完整内容，显著降低 token 消耗
- **Workflow 文档化**：起草流程的阶段划分、验收标准与注意事项全部是 Markdown（进入阶段时自动注入对应文档，渐进披露）；调整流程只改文档不改代码

## 快速开始

需要 Python ≥ 3.13 与 [uv](https://docs.astral.sh/uv/)。

```bash
# 1. 安装依赖
uv sync

# 2. 配置 LLM API（OpenAI 兼容接口或 Anthropic 原生接口）
uv run drpaper         # 首次启动会在运行目录自动生成 .env 模板并提示路径
                       # 填写 CURRENT_MODEL 与 OPENAI_API_KEY（或 ANTHROPIC_API_KEY）后再启动

# 3. 启动交互式会话
uv run drpaper

# （可选）挂入自己的文献库，用户文献优先检索与引用
uv run drpaper --library "D:\文献\RAG 课题" --library my-refs.bib
```

示例输入：

> 研究方向是大语言模型，课题是"检索增强生成缓解大模型幻觉"，正文 5000 字左右。

研究指导示例：

> 大语言模型在教育领域还有什么方向可做？推荐几篇能接着做的论文。

生成结果在 `.output/<论文题目>/` 目录：`<论文题目>.docx`（交付文档）、`<论文题目>.tex`（可编译的 LaTeX 源码）、`ppt_outline.json`（交给 PPT Agent 的结构化大纲）、`ppt_outline.md`（可人工查看和修改的 PPT 大纲与概括）、`references.json`（文献库）、`eval.json`（质量评分卡，起草流程自动生成）。最终导出不再保存正文原稿 `draft.md`。

## ⚠️ 数据必须替换与勘误（学术诚信底线）

**表格中黄色高亮的†数值是写作参照，不是实验结果，论文里不允许留下任何一个。**

- †区间是基于文献统计的**预期参考值**，不是你的实验数据。直接把它当作实验结果留在论文中，属于编造数据，是学术造假。完成实验后必须逐个替换为自己的实测值，并同步改写对应分析段——"预期 / 有望"的口径要改成实际结论
- 预期区间的唯一用途是帮助你在动手实验前判断结果量级是否合理：如果实测远低于区间，先怀疑实验设置有误；如果确实达不到，如实报告并分析原因，这同样是正常且诚实的结果
- 基线行的文献实测值虽可溯源至原文献，也须核对你复现时的版本、数据划分与评测协议是否一致，不一致时勘误并说明
- "【待补充】"占位与预期区间一样，都必须在实验后补齐为真实数据
- 生成的文本仅供学习论文结构与写法，作为正式成果提交前请务必核实所有引用内容

## 质量评分与基线校准

论文中的比较性表述很难自证"好多少"，本功能用一组**固定标准任务集**把论文质量变成分数：任务 ID 固定不变，评分卡带版本号，任何两次生成的结果都可以横向对比。

**五个标准任务**

| 任务                   | 评什么                                        | 方式                                |
| ---------------------- | --------------------------------------------- | ----------------------------------- |
| `claim_audit`          | 比较性断言是否有数字 / †区间 / [n] 引用支撑   | 确定性正则（可选 LLM 复核过滤误报） |
| `citation_consistency` | 正文引用与文献库一致性                        | 确定性，复用导出前的校验            |
| `structure_balance`    | 缺节、单节字数比越界、单节占全文比例超限      | 确定性                              |
| `numeric_discipline`   | 表格†单元格是否原样来自 estimate_metric       | 确定性，复用†单元格台账             |
| `language_judge`       | 实质密度 / 逻辑连贯 / 学术语气，各 1~5 锚定分 | LLM 判分，失败自动跳过              |

**两道防线**：强度型断言（"显著提升""最优""首次"）未量化会在 `finish_draft` 时**直接拦截**并逐条列出原句；普通比较（"优于""更好"）只警告。全部通过后模型会调用 `evaluate_draft` 生成 `eval.json`：

```json
{
  "eval_version": 1,
  "total": 94.0,
  "baseline_total": 93.0,
  "delta": 1.0,
  "tasks": [
    {
      "task": "claim_audit",
      "score": 100.0,
      "baseline": 90.0,
      "delta": 10.0,
      "detail": { "...": "..." }
    }
  ]
}
```

**基线回填**：`baseline.yaml` 存放参考跑的分数快照。首次使用建议：先完整生成一篇论文，把 `eval.json` 里各任务的 score 回填到用户 `baseline.yaml`，之后的每次 delta 就是相对你自己基线的量化变化——"这次比上次好多了"从此有数字可查。

## 进阶使用

以下内容按需阅读：分发exe、更换排版规范或添加技能都不需要改动源码。

### 外接本地文献库

把已有文献（Zotero/Mendeley/EndNote 导出、自己整理的条目）挂进检索链路：用户文献优先级最高，起草时应优先引用自己的文献。

两种挂载方式，可同时用（CLI 路径追加在配置路径之后）：

```bash
# 方式一：启动参数，文件或目录均可，可重复传入
uv run drpaper --library "D:\文献\RAG 课题" --library my-refs.bib
```

```yaml
# 方式二：sources.yaml 的 local_library 段（内置 + 用户两级覆盖，同检索源配置模式）
sources:
  local_library:
    enabled: true
    tier: 0                  # 用户文献最先检索，先于所有在线源
    paths:                   # 外接文献文件或目录
      - "D:\文献\RAG 课题"
      - my-refs.bib
```

支持的文件格式（目录会递归收集）：

| 格式     | 来源   | 说明                                                                                                       |
| -------- | ------ | ---------------------------------------------------------------------------------------------------------- |
| `.bib`   | BibTeX | Zotero / Mendeley / JabRef 导出；有 DOI 时与在线检索结果自动合并为同一条                                   |
| `.ris`   | RIS    | EndNote / CNKI 等通用导出                                                                                  |
| `.jsonl` | 自定义 | 一行一条 JSON 记录，"知识库接口"的最小形态：可自己写脚本从任意系统（Zotero API、内部数据库）生成后直接挂载 |

`.jsonl` 记录格式（`title` 必填，其余可选）：

```json
{
  "title": "Self-RAG: Learning to Retrieve, Generate, and Critique",
  "authors": ["Helen Wu"],
  "year": 2024,
  "venue": "ICLR",
  "citations": 320,
  "abstract": "...",
  "doi": "10.xxx/xxx",
  "url": "...",
  "tags": ["RAG"]
}
```

优先级语义（"用户给定的优先级最高"落成的四条规则）：

1. **最先检索**：本地库排 tier 0，先于所有在线源；本地结果不够时自动落到在线源补足
2. **不被淘汰**：本地结果固定前置，不参与权威分降级、不被 `max_total` 截断挤掉
3. **撞车保留用户版**：与在线源同 DOI / 同标题时，保留用户版元数据（用户可能修正过标题、补过摘要），并从在线版补齐缺失字段
4. **优先引用**：检索结果中 `user_library` 为 true 的条目即用户文献，系统提示词要求起草时优先引用

注意：挂载的文献同样只在检索命中并登记后才进入论文文献库（咨询调研的 `register=false` 检索不入库）；解析失败或路径不存在的文件会在启动时以警告列出，不中断会话。

### 发行版用户指南

如果你拿到的是打包好的 Windows 发行版，不需要安装 Python 或 uv。请阅读单独的[发行版用户手册](USER_GUIDE.md)，其中包含放置程序、`.env` 配置、启动、输出文件、本地文献库、自定义资源和常见问题。

### 自定义排版样式

排版规范（字体、字号、页边距、行距等）由样式档案（YAML）驱动，内置 + 用户两级目录，同名档案用户目录覆盖内置版：

| 运行方式 | 用户样式目录           |
| -------- | ---------------------- |
| 打包 exe | exe 同级的 `profiles/` |
| 源码运行 | `~/.drpaper/profiles/` |

放入名为 `default.yaml` 的档案即作为默认排版规范；也可以放多个档案（如 `hnu-thesis.yaml`、`ieee.yaml`）按名称选用。

档案格式（与内置 `profiles/thesis-generic.yaml` 一致，建议复制一份改值）：

```yaml
name: 某大学学位论文 # 档案显示名，缺省取文件名

fonts:
  cn_body: 宋体 # 中文正文字体
  cn_heading: 黑体 # 中文标题字体
  en: Times New Roman # 西文字体

sizes: # 字号：pt 为程序唯一真值，zh 仅作阅读对照
  title: { zh: 三号, pt: 16 }
  heading1: { zh: 四号, pt: 14 }
  body: { zh: 小四, pt: 12 }
  reference: { zh: 五号, pt: 10.5 }

page:
  margin_cm: 2.54 # 页边距

paragraph:
  line_spacing: 1.5 # 行距倍数
  first_line_indent_chars: 2 # 首行缩进（按正文字号计的字符数）
```

档案在启动时加载并校验，文件缺失或字段不合法会直接提示，不会等到导出才报错。

### 自定义 skills

在用户技能目录下新建文件夹并放置 `SKILL.md` 即可，无需改动源码、重新打包也不会丢失（与内置技能合并加载，同名时用户版覆盖内置版）：

| 运行方式 | 用户技能目录         |
| -------- | -------------------- |
| 打包 exe | exe 同级的 `skills/` |
| 源码运行 | `~/.drpaper/skills/` |

```
<用户技能目录>/
  my-skill/
    SKILL.md            # 必须，frontmatter 需含 name 与 description
    references/         # 可选，参考文件，agent 用 load_skill 的 file 参数按需读取
```

`SKILL.md` 格式（与内置技能一致）：

```markdown
---
name: my-skill
description: 一句话说明何时触发（agent 据此决定是否加载）
---

具体的方法论与操作步骤正文……
```

启动后 agent 的系统提示词索引会自动出现该技能，命中时模型通过 `load_skill` 加载完整内容。

### 自定义 workflow

起草流程（选题→初稿→导出）不住在代码里：阶段划分、每阶段的验收标准、可用工具与注意事项全部是 Markdown 文档，agent 进入新阶段时该阶段文档自动随工具结果注入（渐进披露，不整篇常驻）。调整流程只改文档，不改源码、无需重新打包（与内置 workflow 合并加载，同名时用户版覆盖内置版）：

| 运行方式 | 用户 workflow 目录         |
| -------- | -------------------------- |
| 打包 exe | exe 同级的 `workflows/`    |
| 源码运行 | `~/.drpaper/workflows/`    |

```
<用户 workflow 目录>/
  my-flow/
    WORKFLOW.md         # 必须，frontmatter 需含 name 与 description，正文为总则
    stages/
      01-clarify.md     # 阶段文档，文件名序号决定阶段顺序
      02-research.md
      ...
```

阶段文档格式（与内置 `paper-drafting` 一致）：

```markdown
---
stage: 阶段名
entry_tools: tool_a, tool_b   # 进入该阶段的入口工具（模型调用即视为进入），可省略
---

## 阶段目标
## 验收标准   # 未全部满足不得进入下一阶段
## 可用工具
## 注意事项
## 进入下一阶段
```

例如把提纲阶段的验收标准改严（追加一行"提纲须经用户逐节点评后才可动笔"），下次会话即生效——agent 会在提纲确认节点等到满足新标准为止。

自定义排版样式、检索源配置、评估配置与 skills 同款模式：打包运行放 **exe 同级目录**（`profiles/`、`sources.yaml`、`eval.yaml`、`baseline.yaml`），源码运行为 `~/.drpaper/` 下对应路径，均无需重新打包。

## 开发者指南

### 项目结构

按类别分层，依赖方向自上而下：

```
src/drpaper/
  __init__.py            # main() 入口
  __main__.py            # python -m drpaper
  runtime.py             # 用户资源目录定位（内置 + 用户两级资源的公共基建）
  app/                   # 【应用层】入口与配置
    cli.py               #   REPL 交互循环
    config.py            #   .env 配置加载
  agent/                 # 【Agent 层】编排核心
    core.py              #   会话状态 + tool-calling 主循环
    prompts.py           #   系统提示词
    tools.py             #   LLM 工具注册（检索/估计/导出）
  llm/                   # 【模型层】LLM 客户端封装
    client.py            #   流式对话 + 工具执行循环
  literature/            # 【文献层】可替换的检索数据源与聚合策略
    base.py              #   Paper 模型 + SearchProvider 协议（扩展点）+ 字段清洗原语
    sources/             #   各检索源实现
      arxiv.py           #     arXiv 实现
      openalex.py        #     OpenAlex 实现
      semantic_scholar.py#     Semantic Scholar 实现
      local.py           #     本地文献库实现（用户外接，tier 0，关键词打分检索）
      formats.py         #     BibTeX / RIS / JSONL → Paper 解析
      http.py            #     检索源共用 HTTP 客户端（限流退避重试）
    authority.py         #   权威度评分（引用数/载体/年份）
    aggregator.py        #   聚合器：分层检索 + 会话预算 + 跨源去重 + 排序
    sources.yaml         #   内置检索源配置
    sources_config.py    #   sources.yaml 两级加载（内置 + 用户覆盖）
    present.py           #   检索结果紧凑呈现（裁剪进对话历史）
  paper/                 # 【论文层】领域数据与规则
    draft.py             #   草稿 + 文献库 + 引用校验
    markdown_parser.py   #   Markdown 子集解析
    wordcount.py         #   中文字数统计
    metrics.py           #   指标库：摘要实测数字抽取 + 预期区间估计 + †单元格校验
  eval/                  # 【评测层】固定标准任务集，对草稿做量化评分（与 agent 循环解耦）
    claims.py            #   主张量化审计：比较性断言扫描 + 量化支撑判定（claim_audit 核心）
    tasks.py             #   五个固定任务 + 编排入口 run_evaluation
    judge.py             #   LLM 锚定评分（实质密度/逻辑连贯/学术语气）
    scorecard.py         #   评分卡：加权总分 + 基线差值 + eval.json 落盘
    config.py            #   eval.yaml / baseline.yaml 两级加载（内置 + 用户覆盖）
  skills/                # 【技能层】论文专精 skills，按需加载
    manager.py           #   SkillManager：索引 + 渐进式加载
    builtin/             #   内置技能包（SKILL.md + references/）
  workflows/             # 【流程层】工作流文档：阶段划分与验收标准全在 Markdown，改流程不改代码
    manager.py           #   WorkflowManager：阶段链索引 + 进入阶段时注入阶段文档
    builtin/             #   内置 workflow（WORKFLOW.md 总则 + stages/ 阶段文档）
  export/                # 【导出层】交付格式渲染
    style_profile.py     #   样式档案：内置+用户两级目录的排版规范加载
    profiles/            #   内置排版样式档案（YAML）
    guides.py            #   写作指导批注（按节标题关键词匹配）
    math.py              #   公式转换：LaTeX → MathML → OMML（Word 原生公式）
    docx_writer.py       #   docx 导出（字体/缩进/公式/批注）
    tex_writer.py        #   .tex 源码导出（pylatex，公式原样保留）
```

### 扩展文献源

`literature/base.py` 定义了 `SearchProvider` 协议。新增数据源只需两步：

1. 在 `literature/sources/` 下新建实现类，返回 `Paper` 列表，并在 `literature/aggregator.py` 的
   `_PROVIDER_FACTORIES` 中登记源名与构造方式
2. 在 `sources.yaml` 的 `sources:` 下加一个条目（或复制到用户配置覆盖：打包运行放
   exe 同级 `sources.yaml`，源码运行为 `~/.drpaper/sources.yaml`，无需重新打包）

检索源配置项：`enabled`（开关）、`tier`（数字小者优先检索，高层结果足够则不调低层源；
`tier: 0` 保留给用户外接的本地文献库，其结果固定前置不被淘汰）、
`weight`（权威分权重，影响合并排序）、`max_results`（单次向该源请求的条数上限）、
`per_session_calls`（每会话对该源的最大调用次数，即预算分配）。
`SEMANTIC_SCHOLAR_API_KEY` / `OPENALEX_MAILTO` 建议放 `.env`，优先于 YAML。

### 评估参数调整

评分权重与阈值在 `eval.yaml`（内置 + 用户覆盖，同 sources.yaml 模式）：各任务权重 `weights`、断言扣分 `claim_penalty_intensified` / `claim_penalty_plain`、单节占比上限 `max_section_share`、LLM 复核开关 `claim_llm_verify` 与判分开关 `judge_enabled`。基线快照存放在 `baseline.yaml`（内置默认 + `~/.drpaper/baseline.yaml` 或 exe 同级覆盖）。
