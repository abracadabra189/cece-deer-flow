# cecemate-format 示例

在当前技能目录下运行。所有格式都从同一份 `content.json` 确定性渲染，按需选择格式，
不要默认四件套：

```bash
# 默认只出 DOCX（不传 --formats 也可以）
python scripts/render.py examples/sample-content.json --out /tmp/cecemate-sample

# 明确要 Markdown + HTML + DOCX
python scripts/render.py examples/sample-content.json --out /tmp/cecemate-sample --formats md,html,docx

# 交付前整体校验（--formats 要与渲染时一致）
python scripts/check_artifact.py examples/sample-content.json --out /tmp/cecemate-sample --formats md,html,docx
```

`render.py` 已经自动运行所选格式的 checker；`check_artifact.py` 在此之上做跨格式一致性
校验并写出 `artifact_check.json`。

多格式输出示例：

```text
/tmp/cecemate-sample/
├── 行业洞察人工智能企业风险研究报告.md
├── 行业洞察人工智能企业风险研究报告.html
├── 行业洞察人工智能企业风险研究报告.docx
├── 行业洞察人工智能企业风险研究报告.pdf
├── 行业洞察人工智能企业风险研究报告.print.html
├── artifact_check.json
├── assets/logo.png
└── figures/
```

注意：

- `figures/chart.svg` 是示例图，实际使用时替换为你的 SVG/PNG；
- HTML 由 `scripts/content_blocks.py` + `templates/web.html` 生成，不要手写页面；
- DOCX 目录是 Word TOC 域，交付前由 LibreOffice 更新页码；缺少 LibreOffice / UNO Python
  时渲染会明确报错；
- HTML checker 只校验 Logo 与免责声明；DOCX/PDF checker 保持各自的交付完整性校验；
  版式、配色与图表数据正确性仍需人工复核；
- 表格 `width_cm` 在 DOCX 中必填。
