---
stage: 审校评估
entry_tools: review_draft, finish_draft, evaluate_draft
---

## 阶段目标

依据审校工作包整体自审并逐条修改，通过 finish_draft 结构化校验与 evaluate_draft 质量评估。

## 验收标准

- review_draft 返回工作包后逐维度自审（结构、论证、表达、引用规范），审出的问题逐条落实：整节改动重新 submit_section 覆盖对应节
- finish_draft 通过：各节齐全、总字数达标、引用与文献库一致、†单元格与估计结果一致、比较性断言已量化
- finish_draft 返回 citation_error / expected_value_error / unquantified_claims 时按 hint 修正后重新校验，通过前禁止取稿交付
- evaluate_draft 完成：按返回的 language_rubric 给全文自评语言分并按需改稿；向用户报告总分与相对基线的差值；返回 hint 时按提示逐条改写并重新提交受影响节

## 可用工具

- review_draft：获取审校工作包（章节全文 + 文献列表 + 审校清单）
- finish_draft：结构化校验，修改后可反复调用
- evaluate_draft：定量评估（确定性任务），结果保存为 eval.json
- remove_papers：移除未引用文献（编号会重排，需更新各节引用并重新提交受影响节）

## 进入下一阶段

校验与评估通过后，调用 get_draft 取全文交付，需要答辩 PPT 时归纳大纲并调用 make_ppt_outline 落盘。
