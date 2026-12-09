# 交付前自检清单

- [ ] `validation_report.json.passed == true`，L3 未匹配数字 = 0（校验对象是 cecemate 渲染出的规范 MD）
- [ ] 每图每表带"截至/数据来源"块；方法论章列出全部 limitations
- [ ] 章节顺序 = 封面→摘要→五章→方法论→结论→附录→封底；未获取数据的章节已跳过
- [ ] `content.json` 标题无手写编号；执行摘要 `region: summary`、正文首章 `region: body`、附录 `numbered: false`
- [ ] `artifact_gate.json.status ∈ {passed, degraded}`，`artifact_check.json.ok == true` 且 `issues` 为空
- [ ] 四件套 `<标题>.md/.html/.docx/.pdf` 齐备（缺 PDF 等可选引擎时已在 `limitations` 声明）
- [ ] 表格 caption/source/columns(width_cm) 齐全、每行单元格数一致；数值列右对齐千分位
- [ ] 事实强调蓝、风险红使用正确；分析段三段式且推断有标注
- [ ] 制品中不含 `[[b:…]]` 标记或 `exempt-start` / `focus-start` 注释（豁免只走 `artifact/exemptions.json`）
- [ ] 降级项（缺 PDF 引擎等）已在 `artifact_gate.json.limitations` 与交付说明中声明
