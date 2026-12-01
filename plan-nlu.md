# DrPaper 自然语言理解层规划

> （skill 触发器、结构化澄清、上下文注入、显式意图兜底），而不是重造路由轮子。

## 一、现状与差距

| 环节           | 现状                                                         | 位置                       |
| -------------- | ------------------------------------------------------------ | -------------------------- |
| 意图路由       | 系统提示词三段角色描述 + skill 索引，模型自由发挥            | `agent/prompts.py`         |
| 必填信息抽取   | 只有一句"澄清优先"，无结构化抽取，追问格式不可控             | `agent/prompts.py`         |
| 文献检索 query | `search(query: str)` 单条直传，中文→英文检索词靠模型临场翻译 | `literature/aggregator.py` |
| 多轮指代       | 全靠对话历史，无槽位状态                                     | `agent/core.py`            |

## 二、设计原则

1. **软路由，不做硬分发**。理解层产出以注块形式附加在用户原文周围（类似
   `<system-reminder>`），主 agent 保留最终决定权；路由器只是给主模型"一双好眼睛"，
   猜错不酿成灾难。唯一允许强制接管的是缺必填槽位时的澄清轮。
2. **用户原文逐字不动**。理解结果只做注块，不改写、不替换用户输入。
3. **不引入新依赖**。理解层用主模型一次受限 tool-call（JSON schema）实现，
   不引入嵌入模型 / semantic-router 之类的库——DrPaper 打包分发、用户自带任意
   OpenAI 兼容模型，嵌入方案会额外要求 embedding 接口。
4. **成本可控**。每轮新增一次小 max_tokens 调用；短而明确的接续输入可跳过
   （如「继续」「好」「不要批注」直接放行）。

## 三、模块规划

新建 `src/drpaper/nlu/`，与 `agent/`、`app/` 平级，按类别分层：

```
src/drpaper/nlu/
  __init__.py
  schemas.py     # 意图/槽位 JSON schema 与 dataclass（P1）
  router.py      # 意图+槽位抽取：受限 tool-call（P1）
  clarify.py     # 结构化澄清：带选项的封闭式追问（P1）
  prompts.py     # 理解层专用提示词（P1）
  rewrite.py     # 检索 query 改写：中文课题→英文多查询（P2）
  state.py       # 对话状态跟踪：槽位记忆 + 指代消解（P3）
tests/nlu/
  test_router.py
  test_clarify.py
  test_rewrite.py
  test_state.py
```

---

## P1 结构化意图理解 + 澄清工具

### 1.1 抽取 schema

```jsonc
{
  "intent": "draft | review | polish | novelty | lit_review | guidance | qa | chit_chat",
  "slots": {
    "topic": "研究主题/课题（原文摘录，不翻译不改写）",
    "doc_type": "论文 | 综述 | PPT大纲 | 未指定",
    "word_count": 5000, // 数字；未给出为 null
    "constraints": ["不要批注", "重点放在方法节"], // 原文中的其他要求
    "paper_text_present": false, // 是否附带了论文/段落文本
  },
  "confidence": "high | medium | low",
  "missing_required": ["topic"], // 该 intent 下缺的必填槽位
  "clarification": {
    // 仅 missing_required 非空时填写
    "question": "论文要写多少字左右？",
    "options": ["3000 字", "5000 字", "8000 字"], // 0~4 个选项；开放问题可空
  },
}
```

要点：

- `topic` 一律原文摘录，禁止翻译改写——翻译改写是 P2 检索层的职责，理解层
  只做抽取，避免两层各改一道互相污染。
- `intent` 枚举覆盖现有三个角色 + 六个 skill；`chit_chat` / `qa` 归主对话。
- `confidence=low` 且 `missing_required` 为空时不澄清，只注块提醒主模型。

### 1.2 注入格式

用户原文不动，注块放在其上方：

```text
<user_intent>
intent: draft (confidence: high)
slots: topic=检索增强生成缓解大模型幻觉; word_count=5000; doc_type=论文
constraints: 不要批注
</user_intent>
研究方向是大语言模型，课题是"检索增强生成缓解大模型幻觉"，正文 5000 字左右。
```

注入点在 `PaperAgent.chat()`（`agent/core.py`）append user 消息之前；
组装函数放 `nlu/router.py`，agent 只调用一个入口：

```python
entry = understand(llm, user_input, state)   # 返回 None（跳过）或注块字符串
self.messages.append({"role": "user", "content": (entry + "\n" if entry else "") + user_input})
```

### 1.3 澄清轮（理解层唯一强制接管的场景）

- 触发：`missing_required` 非空（如 draft 缺 topic）。
- 行为：本轮不进主 agent，直接返回澄清问题；`options` 非空时 CLI 渲染选择菜单
  （复用 `app/selector.py`），开放问题则自由输入。
- 澄清回答合并进槽位后进入正常流程；澄清轮本身记入对话历史
  （assistant=问题、user=回答），保证上下文连贯。
- 提示词铁律中的"澄清优先"改由这一机制落地，原句保留作为兜底
  （理解层被跳过或失败时主模型仍会追问）。

### 1.4 理解层提示词（`nlu/prompts.py`）

独立于主系统提示词，只做抽取，包含：

- 每个 intent 的判定要点与 2~3 条中文示例（含歧义反例：
  "帮我看看这篇论文" → review 而非 draft）；
- 槽位抽取规则（原文摘录、不猜参数、字数「左右」记数字）；
- 澄清问题生成规则（一次问全、给选项、不重复用户已答信息）。

### 1.5 SKILL.md description 优化

各 skill 的 description 从"是什么"改写为"何时触发/何时不应触发"的语料式描述，
例：novelty-check 增加「用户问"这个课题有没有人做过/是不是有人做过了"时触发；
用户问"还有什么方向可做"时不触发（走 research-guidance）」。

### 1.6 失败降级

理解层调用失败（接口错误 / JSON 解析失败）时静默跳过、不注块，
行为退回现状（主模型自行判断），单轮绝不因理解层报错中断。

---

## P2 检索 query 改写层

### 2.1 职责

在 agent 与 `literature/aggregator.py` 之间加一层 `nlu/rewrite.py`：

- 中文课题 → 英文检索词（学术表述，非直译）；
- 拆 2~3 个同义变体查询（术语别名、上下位概念）；
- 按源适配：arXiv 用布尔语法（`"retrieval augmentation" AND hallucination`），
  OpenAlex 走 concept 过滤，Semantic Scholar 用自然语句。

### 2.2 接口

```python
def rewrite_queries(topic_zh: str, llm: LLMClient) -> list[QueryPlan]
# QueryPlan: {query: str, source: "arxiv"|"openalex"|"s2"|"all", rationale: str}
```

聚合器新增 `search_multi(plans)`：逐 plan 检索、跨 plan 去重后按权威度合并，
单 plan 零结果不影响其他 plan。所有功能（起草/综述/查新/指导）共用此底座。

### 2.3 验收

用 3~5 个中文课题做前后对比：改写层开启后每个课题的首屏检索相关率应有可见提升；
对英文原文课题，改写层应原样透传不破坏。

---

## P3 对话状态跟踪

- `nlu/state.py` 维护跨轮槽位：已确认 topic / doc_type / word_count / constraints。
- 新输入先做增量消解：完整新指令覆盖对应槽位；「换个方向」「字数再多点」等
  指代只改单一槽位，其余保留；消解结果随 `<user_intent>` 注块一并提供
  （如 `topic: 换为「多模态幻觉」(原: RAG缓解幻觉)`）。
- 状态随会话快照持久化（复用 `agent/session.py`），断点恢复后槽位不丢。

---

## P4 意图评测集

- `eval/` 新增意图回归集：40~60 条中文口语输入（含明确 / 歧义 / 混合 / 指代 /
  无关闲聊），标注期望 intent 与必填槽位。
- 评分：intent 命中率、必填槽位抽取准确率、误澄清率（信息已全却追问）。
- 目标基线：intent ≥ 90%，必填槽位 ≥ 85%，误澄清 ≤ 10%；进 CI 手动触发，
  防止后续提示词改动把理解能力改退化。

---

## 四、实施顺序与工作量

| 阶段 | 内容                                                           | 规模                               |
| ---- | -------------------------------------------------------------- | ---------------------------------- |
| P1   | schemas + router + clarify + 注入点 + skill description + 降级 | ~5 个新文件 + 2 处小改（core/cli） |
| P2   | rewrite + search_multi + 前后对比验证                          | 2 个文件改动                       |
| P3   | state + 会话持久化                                             | 1 个新文件 + session 接入          |
| P4   | 意图评测集 + scorecard 接入                                    | 1 个数据文件 + eval 扩展           |

每阶段独立可交付，P1 完成即可感知：用户少打字、追问变选择题、意图路由更稳。
