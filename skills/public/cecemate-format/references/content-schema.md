# CeCeMate content.json

Markdown、DOCX、PDF 和兼容版 HTML 共用这份结构化输入。不要手写 DOCX。
新 HTML 报告默认使用 [自由布局草稿](html-design.md)，无需转换成本文结构。

## 顶层结构

```json
{
  "schema": "cecemate-content/v1",
  "meta": {
    "numbering": "chapter",
    "title": "行业洞察人工智能企业风险研究报告",
    "subtitle": "2026 年第三季度",
    "report_id": "CEM-2026-Q3-001",
    "period": "2026-10-20 至 2026-11-12",
    "scope": "企业风险数据",
    "author": "CeCeMate 自动生成",
    "date": "2026-11-18",
    "version": "v1.0",
    "header_title": "可选：页眉短标题，缺省用 title 截断 40 字"
  },
  "blocks": []
}
```

`meta.title` 和 `meta.date` 必填。`numbering` 取 `chapter`（默认）、`article`
或 `none`；`article` 用于合同类“第一条”编号。

DOCX 和 PDF 通用封面的日期统一为「YYYY年M月」。优先用 `meta.cover_month`（`YYYY-MM`），
否则取 `meta.period` 中最后一个标有年份的月份。周期缺失或无法识别时，取 `meta.date` 的月份。
跨月周期建议写全起止日期及年份，例如 `2026-12-28 至 2027-01-03`，封面显示「2027年1月」。
正文保留原有统计区间。
同一份报告应保留 `meta.report_id`，使补导出和重试选到同一套封面封底。

`meta.chapter_page_break` 默认 `false`，正文各章连续排版。显式设为 `true` 可恢复每章分页。
摘要标题使用 `{"type":"heading","level":1,"text":"摘要","region":"summary"}`，
正文首标题使用 `region: "body"`。摘要子标题用二级或三级标题。
旧输入兼容一级“摘要”“执行摘要”“内容摘要”“报告摘要”，下一个一级标题开始正文。
封面独立一页，目录与摘要各自新起一页且可自然延续多页，均不显示页码。
正文从新页开始，页码重置为 1。摘要标题不进入目录，也不占正文编号。

目录是**可选**的：内容里给 `toc` 才生成。没有 `toc` 时，DOCX 模板里的目录页
会被整页删除，不会留下空白页。

输出文件名为 `<meta.filename 或 meta.title>.<ext>`；标题里的 Windows 非法字符会被替换
为 `-`，没有标题时回退为 `文档`，最长 80 字符。

## blocks

### heading

```json
{ "type": "heading", "level": 1, "text": "整体表现" }
```

`level` 只能是 1 / 2 / 3。四种格式都由渲染器根据 `meta.numbering` 自动生成编号，
输入里不要手写“一、”“1.1”。摘要标题不编号，正文标题连续编号，`numbered: false`
的标题不消耗章节号。Markdown 把文档标题写成一级 `#`，正文标题相应下移一级
（level 1 → `##`、level 2 → `###`、level 3 → `####`）。

摘要、目录、附录、结论等不应参与章节编号的标题，加 `"numbered": false`：

```json
{ "type": "heading", "level": 1, "text": "摘要", "numbered": false }
```

### paragraph

```json
{ "type": "paragraph", "text": "正文第一段。\n\n正文第二段。" }
```

空行分段。只支持 `**加粗**` 这一种行内语法；不要塞 HTML 或 Markdown 表格。

### list

```json
{ "type": "list", "ordered": true, "items": ["第一项", "第二项"] }
```

### table

```json
{
  "type": "table",
  "caption": "表 1　经济核心指标情况",
  "source": "数据来源：行业洞察中台，统计截至 2026-11-12",
  "columns": [
    { "label": "指标", "align": "left", "width_cm": 5.18 },
    { "label": "本期", "align": "right", "width_cm": 4.0 }
  ],
  "rows": [["融资额（万元）", "18,426.6"]]
}
```

- `caption`、`source`、`columns`、`rows` 均必填；
- `columns[].align` 取 `left` 或 `right`；
- DOCX 必须为每列提供 `width_cm`；HTML / PDF / Markdown 可省略并按列均分；
  总和会自动缩放到 17.18cm；
- 每行长度必须等于 `columns` 长度；
- Markdown 输出 GFM 表格，`align: right` 的列右对齐，单元格里的 `|` 与换行会被转义。

### figure

```json
{
  "type": "figure",
  "src": "figures/chart-01.svg",
  "caption": "图 1　2026 年第三季度成交额趋势",
  "source": "数据来源：行业洞察中台",
  "width_cm": 17.18
}
```

- `src` 相对 `content.json` 所在目录；
- 只接受 SVG / PNG / JPG / WEBP；
- `caption`、`source` 必填；
- SVG 会被 HTML 内联、PDF 直接渲染、DOCX 用 PyMuPDF 以 300dpi 栅格化；
- Markdown 把图形复制到输出目录的 `figures/figure-NN.<ext>` 并写成相对图片链接；
- SVG 不得包含 `<script>`、`foreignObject`、事件属性或外部引用。

### toc

```json
{ "type": "toc", "title": "目录" }
```

DOCX 根据正文一至三级标题生成自动目录并在交付前更新真实页码，摘要不入目录。
需要 LibreOffice 和 UNO Python，缺少依赖时明确失败，不能交付占位页码。
content 里的 `toc` 只作为开关；HTML / PDF 的打印版生成锚点链接，Markdown 生成
缩进列表（只收录参与编号的标题）。建议把 `toc` 放在摘要和正文之前。DOCX 正文从第 1 页开始，
目录采用无边框表格，保留章节链接和动态页码。增删或改名章节后需重新生成目录。

### page_break

```json
{ "type": "page_break" }
```

用于明确要求的强制分页。目录、摘要、正文边界由渲染器处理，无需额外插入。
Markdown 输出 `<!-- pagebreak -->` 标记。

### callout

```json
{ "type": "callout", "tone": "warning", "text": "口径说明：..." }
```

`tone` 取 `info` / `success` / `warning` / `danger` / `neutral`，只影响描边和图标色。
DOCX 中按普通正文段落输出，Markdown 输出带语气标签的引用块。

### 扩展组件

仅在使用高级内容块时查阅[扩展组件](content-web.md)。

## 固定项

- Logo：由模板固定在页头/页脚（HTML）或封面/页眉（DOCX / PDF），输入不得覆盖；
- 免责声明：由模板固定在篇尾，输入不得重复；
- 表格、图、章节编号：由渲染器落版，输入只提供内容。

## 输出约定

明确要求 Word 时必须传 `--formats docx`，同时生成并交付 DOCX 和 PDF。只要求 PDF 时传 `--formats pdf`，只交付 PDF。未指定格式时省略该参数，默认只生成 DOCX。封面可用 `--cover-pair pair-01` 至 `pair-08` 或 `classic`。下方是全格式输出示意。

```
outputs/<title>/
├── <title>.md
├── <title>.html
├── <title>.docx
├── <title>.pdf
├── <title>.print.html   # PDF 的中间打印版
├── artifact_check.json  # check_artifact.py 的校验报告
├── assets/logo.png
└── figures/
```

`meta.filename`（缺省用 `meta.title`）决定文件名；标题里的非法字符会被替换为 `-`，
没有标题时回退为 `文档`。

PDF 使用 WeasyPrint 从同一份 JSON 生成独立打印版；不要把 DOCX 转成 PDF。
