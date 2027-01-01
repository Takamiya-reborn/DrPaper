---
stage: 交付交接
entry_tools: get_draft, make_ppt_outline
---

## 阶段目标

把完成的论文全文与结构化交接物交付给宿主侧文档工具（如 Offibot 的 docx/pptx 工具）排版，并告知用户文件位置。

## 验收标准

- finish_draft 已通过后才调用 get_draft（引用校验不过会被阻止，先修正再取稿）
- 需要生成 Word 时：get_draft 取全文与文献列表，交给 Offibot 的 docx 工具按用户的排版要求成文（正文、参考文献列表一并排入）
- 需要答辩/汇报 PPT 时：调用 make_ppt_outline 生成 ppt_outline.json，交给 Offibot 的 pptx 工具制作幻灯片
- 向用户报告：全文已交付；references.json、eval.json、ppt_outline.json 等落盘文件位置（工作区 .output/<题名>/ 下，会话状态 session.json 在 .output/ 根目录）

## 可用工具

- get_draft：读取全文 Markdown 与文献编号列表，并落盘 references.json
- make_ppt_outline：生成结构化 PPT 大纲（每页要点/证据/演讲备注）
- （文档文件的实际写出由宿主侧 Offibot 等文件工具完成，不属于本服务器）
