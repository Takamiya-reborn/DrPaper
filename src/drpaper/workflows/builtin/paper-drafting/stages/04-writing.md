---
stage: 逐节写作
entry_tools: submit_section
---

## 阶段目标

按大纲顺序与各节预算撰写全部章节正文并逐节提交。

## 验收标准

- 一次只写一节，按该节字数预算撰写并 submit_section 提交，禁止一次传全文
- 每节字数在预算 85%~130% 内：返回 too_short/too_long 时按预算自行扩写或压缩该节并重新提交，禁止反问用户
- 返回 warning 时跟进处理（如引用编号超出文献库范围，先补检索或改引）
- 全部节写完且总字数达到目标前，禁止 finish_draft
- 修改已有草稿：整节改动重新 submit_section 覆盖对应节；大改动重新 begin_draft 并重新走提纲确认
- 写作中新检索入库的文献未验真会重新锁门：重新 verify_references(report→confirm) 后才能继续 submit_section

## 可用工具

- submit_section：提交一节正文（Markdown），逐节起草与整节改写都用它
- estimate_metric：写含性能数字的对比表前必须先调用（两阶段：先按 needs_extraction 抽取 records 重调）
- search_literature：写作中需要补充某方面文献时
- get_draft / get_session_state：接手或对齐进度时

## 注意事项

- 表格、数据、量化、公式纪律见系统提示词铁律
- 数字纪律：正文中的实验数字只能来自 estimate_metric 的 baselines 与 cell 字符串

## 进入下一阶段

全部节写完后调用 review_draft 取审校工作包自审。
