<div align="center">

# DrPaper

**中文学术写作工具组** —— 多源检索真实文献、逐节起草带量化门禁，在任意 MCP 宿主中产出规范、可查证的中文论文

[![Python](https://img.shields.io/badge/Python-3.13+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![uv](https://img.shields.io/badge/uv-依赖管理-DE5FE9?logo=uv&logoColor=white)](https://docs.astral.sh/uv/)
[![MCP](https://img.shields.io/badge/MCP-stdio服务器-8A2BE2)](https://modelcontextprotocol.io/)
[![arXiv](https://img.shields.io/badge/arXiv-文献检索-B31B1B?logo=arxiv&logoColor=white)](https://arxiv.org/)
[![License](https://img.shields.io/github/license/Takamiya-reborn/DrPaper)](./LICENSE)

</div>

DrPaper 是一组以 MCP（Model Context Protocol）接入的学术写作工具：宿主（CherryStudio、Claude Desktop 等）里的对话模型负责编排与写作，`@drpaper/master` 提供真实文献检索、确定性校验门禁与质量评估，`@drpaper/offibot`（附属项目 [Offibot](https://github.com/Takamiya-reborn/Offibot)）负责 Word / Excel / PPT 文件操作。本服务器不做任何模型调用、不持有模型 API 密钥。两者组合，即可在同一个对话里完成「检索 → 起草 → 评估 → 排版成交档」的完整流程。

## 工具组架构

```
MCP 宿主（CherryStudio / Claude Desktop / ...）
 │  宿主 LLM 编排
 ├── @drpaper/master   本项目：文献检索 · 逐节起草 · 质量门禁与评估
 └── @drpaper/offibot  附属项目：docx / xlsx / pptx 文件操作
```

宿主客户端配置示例（JSON 中路径写 `/` 或转义的 `\\`）：

```json
{
  "mcpServers": {
    "@drpaper/master": {
      "command": "<drpaper.exe 的路径>"
    }
  }
}
```

`@drpaper/offibot` 的接入配置见 [Offibot 仓库](https://github.com/Takamiya-reborn/Offibot)，接入后即可在同一对话中把论文全文排版成 docx、把 PPT 大纲做成幻灯片。

之后陆续加入的 `@drpaper/*` 工具沿用同一注册约定，`@drpaper/master` 是工具组的主服务。

## @drpaper/master 提供的能力

**文献检索**

- **多源真实检索**：每条参考文献均来自检索 API 返回的元数据（标题/作者/编号）。arXiv、OpenAlex 与 NCPSSD 作为 Tier-1 源并行检索——NCPSSD（国家哲学社会科学文献中心）提供中文期刊/学位论文，写「国内研究现状」时可传 `source: "ncpssd"` 定向检索；结果跨源去重、按权威度（引用数/载体/年份）排序后截断返回（`search_literature`，支持一次传多条英文变体检索词）
- **外接本地文献库**：用 `sources.yaml` 或 `--library` 挂入自己的文献（BibTeX / RIS / JSONL 文件或整个目录），用户文献优先级最高——最先检索、结果固定前置、与在线源撞车时保留用户版元数据、起草时优先引用（见[外接本地文献库](#外接本地文献库)）
- **系统性调研**：围绕课题的不同角度分别检索（核心术语、别名、上下位概念），文献入库带编号供写作引用；咨询类检索（问方向、荐论文、查新）传 `register=false`，结果不入文献库

**论文起草**（正文由宿主对话模型撰写，服务器只做确定性校验）

- **生成初稿**：`begin_draft` 提交题目与分节预算 → 用户确认提纲（`confirm_outline` 门禁）→ 宿主模型逐节撰写并 `submit_section` 提交（字数预算门禁强制执行）→ `review_draft` 返回审校工作包（章节全文 + 文献列表 + 审校清单），由宿主模型据此自审改稿
- **预期数据估计**：`estimate_metric` 由宿主模型从文献库摘要中抽取实测数字，服务端逐字校验（quote 非摘要原文、value 不在 quote 中的一律丢弃——编造的数字无法通过）后做确定性统计估计——基线行是文献实测值（可溯源、标 [n] 引用），"本文方法"行是带†标记的预期区间；可比实测值不足 3 条时拒绝估计、回退"【待补充】"占位
- **量化门禁**：`finish_draft` 拦截"显著优于""好多了"这类无法定量的话——比较性断言（优于/显著提升/更好/远超…）必须带数字、†区间或 [n] 引用支撑，强度型断言未量化会被直接拦截并逐条列出；同时校验各节齐全、字数预算与引用一致性
- **按需加载 skills**：论文专精技能（起草、诊断、润色、实验设计、查新、文献综述、研究指导）平时只占一行索引，命中任务时由模型 `load_skill` 加载完整内容，显著降低 token 消耗
- **Workflow 文档化**：起草流程的阶段划分、验收标准与注意事项全部是 Markdown，进入阶段时自动随工具结果注入（渐进披露）；调整流程只改文档不改代码

**质量评估**

- **基线校准评分**：`evaluate_draft` 运行四个**确定性**固定任务（断言量化度 / 引用一致性 / 结构均衡 / 数据纪律，任何人重跑分数一致），结果存为 `eval.json` 并报告相对基线的差值；语言质量随结果附评审锚点，由宿主模型按同一口径自评（见[质量评分与基线校准](#质量评分与基线校准)）

**交付交接**（文档文件的实际写出由 `@drpaper/offibot` 完成）

- `get_draft`：取全文 Markdown 与文献编号列表，并把 `draft.md` + `references.json` 落盘到论文产物目录 `.output/papers/<id>-<题名>/`——宿主把返回的 `handoff_dir` 路径交给 Offibot 的 docx 工具排版成 Word
- `make_ppt_outline`：把宿主模型归纳的结构化答辩/汇报 PPT 大纲（每页要点/证据/演讲备注）落盘为交接物，`handoff_dir` 交给 Offibot 的 pptx 工具制作幻灯片
- **产物台账**：论文目录内的 `manifest.json` 记录每个文件的生成工具、时间与内容指纹（sha256），交接与溯源只对一个目录，版本对得上
- **会话状态**：`get_session_state` 提供权威状态查询（清单、提纲确认、文献编号对照），长会话上下文走样时以此对齐；`reset_session` 重开新论文
- **缓存清理**：`clear_cache` 清理由本工具产生的磁盘垃圾——`runtime` 运行工作区（.drpaper/）、`output` 产物目录（.output/）、`all` 全清（卸载工具前使用）；用户配置不受影响

## 快速开始

需要 Python ≥ 3.13 与 [uv](https://docs.astral.sh/uv/)。

```bash
# 1. 安装依赖
uv sync

# 2. 接入 MCP 客户端（源码运行）
{
  "mcpServers": {
    "@drpaper/master": { "command": "uv", "args": ["run", "--directory", "<项目路径>", "drpaper"] }
  }
}

# 3. 调试
uv run drpaper tools    # 查看已注册工具
uv run drpaper skills   # 查看可用技能与 workflow
npx @modelcontextprotocol/inspector uv run drpaper
```

本服务器不持有任何模型 API 密钥——对话、写作、审校都由宿主的模型完成；检索源密钥（可选）经环境变量或 `sources.yaml` 提供，见[扩展文献源](#扩展文献源)。工作区默认在运行目录下（`.drpaper/` 暂存、`.output/` 产出）；MCP 宿主启动子进程的工作目录不可控时，用环境变量 `DRPAPER_WORKSPACE` 显式指定工作区根目录。打包版把 exe 放到固定目录后，工作区自动取 exe 同级。

示例输入（对宿主对话模型说）：

> 研究方向是大语言模型，课题是"检索增强生成缓解大模型幻觉"，正文 5000 字左右，成稿后用 Offibot 排成 Word，再给我一份答辩 PPT。

## ⚠️ 数据必须替换与引用核实（学术诚信底线）

**表格中带†的数值是写作参照，不是实验结果，论文里不允许留下任何一个。**

- †区间是基于文献统计的**预期参考值**，不是你的实验数据。直接把它当作实验结果留在论文中，属于编造数据，是学术造假。完成实验后必须逐个替换为自己的实测值，并同步改写对应分析段——"预期 / 有望"的口径要改成实际结论
- 预期区间的唯一用途是帮助你在动手实验前判断结果量级是否合理：如果实测远低于区间，先怀疑实验设置有误；如果确实达不到，如实报告并分析原因，这同样是正常且诚实的结果
- 基线行的文献实测值虽可溯源至原文献，也须核对你复现时的版本、数据划分与评测协议是否一致，不一致时勘误并说明
- "【待补充】"占位与预期区间一样，都必须在实验后补齐为真实数据
- 生成的文本仅供学习论文结构与写法，作为正式成果提交前请务必核实所有引用内容

## 质量评分与基线校准

论文中的比较性表述很难自证"好多少"，本功能用一组**固定标准任务集**把论文质量变成分数：任务 ID 固定不变，评分卡带版本号，任何两次生成的结果都可以横向对比。

| 任务                   | 评什么                                      | 方式                     |
| ---------------------- | ------------------------------------------- | ------------------------ |
| `claim_audit`          | 比较性断言是否有数字 / †区间 / [n] 引用支撑 | 确定性正则               |
| `citation_consistency` | 正文引用与文献库一致性                      | 确定性，复用导出前的校验 |
| `structure_balance`    | 缺节、单节字数比越界、单节占全文比例超限    | 确定性                   |
| `numeric_discipline`   | 表格†单元格是否原样来自 estimate_metric     | 确定性，复用†单元格台账  |

`evaluate_draft` 的结果落盘为 `eval.json`（含 `total`、`baseline_total`、`delta` 与逐任务明细），并附 `language_rubric`（实质密度 / 逻辑连贯 / 学术语气的 1~5 评审锚点）供宿主模型对语言质量自评——语言是主观维度，留在模型侧；可以量化的都由服务器确定性计算。**基线回填**：首次使用先完整生成一篇论文，把 `eval.json` 里各任务的 score 回填到 `baseline.yaml`（内置默认 + `~/.drpaper/baseline.yaml` 或 exe 同级覆盖），之后的每次 delta 就是相对你自己基线的量化变化。

## 进阶使用

以下内容按需阅读：分发 exe、更换检索源或添加技能都不需要改动源码。

### 外接本地文献库

把已有文献（Zotero/Mendeley/EndNote 导出、自己整理的条目）挂进检索链路：用户文献优先级最高，起草时应优先引用自己的文献。

```yaml
# sources.yaml 的 local_library 段（内置 + 用户两级覆盖，同检索源配置模式）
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
4. **优先引用**：检索结果中 `user_library` 为 true 的条目即用户文献，系统要求起草时优先引用

注意：挂载的文献同样只在检索命中并登记后才进入论文文献库（咨询调研的 `register=false` 检索不入库）；解析失败或路径不存在的文件会在启动时以警告列出，不中断会话。

### 发行版用户指南

如果你拿到的是打包好的 Windows 发行版，不需要安装 Python 或 uv。请阅读单独的[发行版用户手册](USER_GUIDE.md)，其中包含放置程序、接入 MCP 客户端、工作区与产出文件、自定义资源和常见问题。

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

启动后工具索引会自动出现该技能，命中时经 `load_skill` 加载完整内容。

### 自定义 workflow

起草流程（选题→初稿→交付）不住在代码里：阶段划分、每阶段的验收标准、可用工具与注意事项全部是 Markdown 文档，agent 进入新阶段时该阶段文档自动随工具结果注入（渐进披露，不整篇常驻）。调整流程只改文档，不改源码、无需重新打包（与内置 workflow 合并加载，同名时用户版覆盖内置版）：

| 运行方式 | 用户 workflow 目录      |
| -------- | ----------------------- |
| 打包 exe | exe 同级的 `workflows/` |
| 源码运行 | `~/.drpaper/workflows/` |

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
entry_tools: tool_a, tool_b # 进入该阶段的入口工具（模型调用即视为进入），可省略
---

## 阶段目标

## 验收标准 # 未全部满足不得进入下一阶段

## 可用工具

## 注意事项

## 进入下一阶段
```

例如把提纲阶段的验收标准改严（追加一行"提纲须经用户逐节点评后才可动笔"），下次会话即生效——agent 会在提纲确认节点等到满足新标准为止。

自定义检索源、评估参数与 skills 同款模式：打包运行放 **exe 同级目录**（`sources.yaml`、`eval.yaml`、`baseline.yaml`、`skills/`、`workflows/`），源码运行为 `~/.drpaper/` 下对应路径，均无需重新打包。

## 开发者指南

### 项目结构

按类别分层，依赖方向自上而下：

```
src/drpaper/
  __init__.py            # main() 入口（mcp / tools / skills 子命令）
  __main__.py            # python -m drpaper
  runtime.py             # 用户资源与工作区目录定位（内置 + 用户两级资源的公共基建）
  mcp_server.py          # 【服务器层】MCP 入口：TOOL_SCHEMAS → MCP 工具，stdio 传输
  app/                   # 【应用层】命令行入口
    cli.py               #   命令行入口（默认启动 MCP 服务器）
  agent/                 # 【工具层】确定性工具集（不做模型调用，生成全在宿主）
    service.py           #   会话装配工厂：资源构建 + 会话快照恢复
    tools.py             #   ToolBox：工具实现（检索/起草门禁/评估/交接）
    schemas.py           #   工具契约：参数 schema 与结果提示文案
    prompts.py           #   server instructions 与断点恢复提示
    session.py           #   会话快照落盘（断点续跑）
    todo.py              #   任务清单模型
  literature/            # 【文献层】可替换的检索数据源与聚合策略
    base.py              #   Paper 模型 + SearchProvider 协议（扩展点）+ 字段清洗原语
    sources/             #   各检索源实现（arxiv / openalex / ncpssd / local）
    formats.py           #     BibTeX / RIS / JSONL → Paper 解析
    http.py              #     检索源共用 HTTP 客户端（限流退避重试）
    authority.py         #   权威度评分（引用数/载体/年份）
    aggregator.py        #   聚合器：分层检索 + 会话预算 + 跨源去重 + 排序
    sources.yaml         #   内置检索源配置
    sources_config.py    #   sources.yaml 两级加载（内置 + 用户覆盖）
    present.py           #   检索结果紧凑呈现（裁剪进对话历史）
  paper/                 # 【论文层】领域数据与规则
    draft.py             #   草稿 + 文献库 + 引用校验
    markdown_parser.py   #   Markdown 子集解析
    wordcount.py         #   中文字数统计
    metrics.py           #   指标库：宿主抽取记录的逐字校验 + 预期区间估计 + †单元格台账
  eval/                  # 【评测层】固定标准任务集，对草稿做量化评分
    claims.py            #   主张量化审计：比较性断言扫描 + 量化支撑判定
    tasks.py             #   四个固定任务 + 编排入口 run_evaluation + 语言评审锚点
    scorecard.py         #   评分卡：加权总分 + 基线差值 + eval.json 落盘
    config.py            #   eval.yaml / baseline.yaml 两级加载
  skills/                # 【技能层】论文专精 skills，按需加载
    manager.py           #   SkillManager：索引 + 渐进式加载
    builtin/             #   内置技能包（SKILL.md + references/）
  workflows/             # 【流程层】工作流文档：阶段划分与验收标准全在 Markdown
    manager.py           #   WorkflowManager：阶段链索引 + 进入阶段时注入阶段文档
    builtin/             #   内置 workflow（WORKFLOW.md 总则 + stages/ 阶段文档）
  export/                # 【交接层】交付交接物（文档文件的实际写出归宿主侧 Offibot）
    naming.py            #   文件名清洗
    ppt_outline_writer.py#   PPT 大纲交接物（宿主生成，服务端校验落盘）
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
`OPENALEX_MAILTO` 支持环境变量覆盖（优先于 YAML）——推荐在 MCP 客户端的 `mcpServers.env` 里注入，避免把密钥写进磁盘文件。

### 测试与打包

```bash
uv run pytest          # 全量测试（离线驱动，不调真实模型）
.\build.ps1            # PyInstaller 单文件打包 → dist/drpaper.exe
```
