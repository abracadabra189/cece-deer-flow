# 制品渲染规则（content.json → cecemate-format 四件套）

版式、封面、页眉页脚、目录、编号、免责声明与品牌 Logo **全部由 `cecemate-format` 负责**，
本技能不再自建 HTML/PDF 流水线（旧 `build_html.py` / `check_html.py` / `make_pdf.py` 已下线）。

## 1. 唯一渲染入口

```bash
python ../cecemate-format/scripts/render.py <run-dir>/artifact/content.json \
  --out <run-dir> --formats md,html,docx,pdf
```

`scripts/render_artifacts.py` 负责编排与门禁：逐格式确认 `<标题>.md/.html/.docx/.pdf` 落盘可用
（HTML 闭合、DOCX 是有效 zip、PDF 有 `%PDF` 头），再读取 cecemate 写出的 `artifact_check.json`
（`ok` 与 `issues`）判定通过；缺 WeasyPrint 等可选引擎时降级交付其余格式，其余缺失一律失败。

## 2. 输入侧硬约束（保证四件套一致）

- 标题**不写**手写编号（“一、”“1.1”），由渲染器按 `meta.numbering` 统一编号；
  不参与编号的标题（执行摘要、附录）标 `numbered: false`。
- 表格必须给 `caption`、`source`、`columns[].label/align/width_cm`，每行单元格数等于列数；
- 图必须是 `figures/` 下相对 `content.json` 的静态 SVG/PNG/JPG/WEBP，
  不得含 `<script>`、`foreignObject`、事件属性或外链（`charts_svg.py` 产出的 SVG 已满足）；
- 只用 `**加粗**` 一种行内语法；表格单元格保持纯文本；
- 不写目录 `toc` 块（避免 DOCX 目录页码更新依赖 LibreOffice/UNO，离线环境不可用）。

## 3. 图表与表格样式

- 图表为内联 SVG（`render_charts.py` 生成，`charts/charts.json` 存档 spec 便于复渲染）；
  色板与字体 tokens 见 `assets/theme.json`，打印友好、色盲可辨；图例置底、标签防重叠（>8 类合并"其他"）。
- 图题与表题由渲染器按 Caption 样式落版；每图每表带“截至：YYYY-MM-DD　数据来源：<source>”。
- 数值列右对齐、千分位英文逗号；单位入表头；表注（来源/口径）置于表下。

## 4. 自包含与校验

- HTML 由 cecemate 内联 CSS/SVG/Logo，不引用外链资源；`check_web_required.py` 校验 Logo 与免责声明；
- DOCX/PDF 由各自 checker 校验品牌与交付完整性；`check_artifact.py` 做跨格式一致性
  （标题、表格、图形数量与关键标题）并写出 `artifact_check.json`；
- 本技能不再产出 `check_report.json` / `pdf_check.json`；交付校验只看 `artifact_gate.json`
  与 `artifact_check.json`。
