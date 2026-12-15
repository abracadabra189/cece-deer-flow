---
name: cecemate-format
catalog_category: general_tool
reference_cases: []
starter_prompt: 请将我提供的内容整理为 CeCeMate 风格的正式报告，保留原始事实与数据口径。
starter_references: []
display_description: 通过标准化视觉体系、组件与交互规则，实现跨载体（报告、文档、网页、看板、H5）的一致性管控，减少沟通成本与重复设计，保障交付品质稳定，支撑规模化、可持续的内容与产品输出
example_queries:
  - cecemate-format_query1
  - cecemate-format_query2
  - cecemate-format_query3
display_name: CeCeMate产物视觉规范
description: 当用户需要交付 CeCeMate 风格的 Markdown、HTML、DOCX 或 PDF 报告、简报、方案、会议纪要、产品手册或财务附表时使用；适用于需要统一品牌格式与交付校验的正式制品。
icon_path: /images/skills/cecemate-format.svg
---

# CeCeMate 格式交付

本技能把正式文档内容与版式分开：`content.json` 是唯一事实源，Markdown、HTML、DOCX、
PDF 全部由 `scripts/render.py` 从同一份 JSON 确定性渲染。不要手写 DOCX，也不要手写 HTML。

## 工作流程

1. 先读 [content.json 结构](references/content-schema.md)，把内容写成结构化 JSON。已有报告只要求转版时，沿用原稿的章节、表格、数字、统计口径及结论。发现源稿数字冲突时，交付说明中标出具体位置，请用户核对。
2. 在 `/mnt/user-data/workspace/` 下创建工作目录：

   ```text
   <名称>/
   ├── content.json
   └── figures/
       ├── chart-01.svg
       └── chart-02.svg
   ```

   图形路径相对 `content.json`，只接受 SVG / PNG / JPG / WEBP。

3. **默认只生成 DOCX，绝不默认四件套。** 用户明确要哪种格式才加哪种：

   ```bash
   # 默认只出 DOCX
   python /mnt/skills/public/cecemate-format/scripts/render.py \
     /mnt/user-data/workspace/<名称>/content.json \
     --out /mnt/user-data/outputs/<名称>

   # 明确要 Markdown + HTML + DOCX + PDF
   python /mnt/skills/public/cecemate-format/scripts/render.py \
     /mnt/user-data/workspace/<名称>/content.json \
     --out /mnt/user-data/outputs/<名称> \
     --formats md,html,docx,pdf
   ```

   输出文件名固定为 `<meta.title 或 meta.filename>.<ext>`，渲染器不会改写内容。
   DOCX 和 PDF 默认从 Figma 通用版的八对封面封底中选一对。同一 `meta.report_id`
   固定选中同一套，便于补导出和重试。没有报告编号时以结构化稿件为准。
   可通过 `--cover-pair pair-01` 至 `--cover-pair pair-08` 指定款式，
   或使用 `--cover-pair classic` 输出旧版封面。

4. `render.py` 一次完成渲染和交付校验，通过后直接用 `present_files` 交付用户要求的文件。
   以命令退出码为准，保留标准错误供定位。默认校验报告为 `artifact_check.json`，
   可以通过 `--check-report` 写到工作目录。普通交付到此结束。
   用户明确要求视觉验收或已发现明确版式缺陷时，只看封面、目录和最多一页相关正文。
   正常续表和页尾留白直接接受，确有内容裁切、重叠或错误页码时定向修正，复渲染一次。

5. HTML 由 `scripts/content_blocks.py` + `templates/web.html` 确定性生成，标题编号与
   DOCX / PDF 一致，SVG 经既有消毒逻辑内联，响应式与单文件约束由模板保证。
   [网页规范](references/web-spec.md) 是这套确定性输出的视觉契约；[报告组件示例](references/html-report-patterns.md)
   说明各内容块对应的视觉表达。HTML 不再由模型直接生成。

6. PDF 使用 WeasyPrint 从同一份 `content.json` 生成独立打印版，不要求 DOCX→PDF 同源。
   Markdown 使用与 DOCX / PDF 相同的标题编号规则，图形以相对链接交付。

## 四种格式

| 格式 | 渲染器 | 说明 |
| --- | --- | --- |
| `md` | `scripts/render_md.py` | 确定性 Markdown；标题、表格、图形链接、分页标记 |
| `html` | `scripts/content_blocks.py` | 单文件网页；内联 CSS / Logo / SVG，响应式 |
| `docx` | `scripts/render_docx.py` | Word 文档；可编辑封面标题、高清年月图片、页眉、页码域、自动目录、独立封底 |
| `pdf` | `scripts/render_pdf.py` | WeasyPrint 打印版；标题和日期可选中，带独立封底，同时产出 `<名称>.print.html` |

`render.py` 统一运行一次交付校验，各格式的 checker 各执行一次。独立 checker
和 `check_artifact.py` 用于定位已有文件的问题，`--skip-check` 用于调试。

## 代码校验（品牌与交付完整性）

`check_artifact.py` 汇总以下机械可判定的检查，并写 `artifact_check.json`：

- `content.json` 的结构必需项（`meta.title`、`meta.date`、block 类型、表格与图形的必填字段）；
- 请求的格式文件存在且非空；
- 产物中没有未替换的 `{{...}}` 占位符；
- 产物不引用远程资源；HTML 自包含（无外链脚本/样式/iframe，本地引用可解析）；
- DOCX / PDF / HTML 各自的既有 checker 通过；
- 跨格式一致性：标题、表格、图形数量与关键标题。

各 checker 的品牌与交付完整性要求：

- 行业洞察 Logo：Web 页头/页脚各一次，支持内联 base64（单文件交付例外），
  alt 非空、hash 一致、未隐藏/拉伸；DOCX / PDF 通用封面使用设计稿内嵌标志，
  正文页眉继续使用 0.55cm Logo，DOCX 校验原始 Logo 字节。旧版封面校验 1.10cm Logo；
- 免责声明：Web 在 `<main>` 最后一节；DOCX 在正文最后一个非空段落；PDF 在最后
  一页正文（通用版的封底之前）；全文仅一次，页脚不得重复，不得隐藏；
- DOCX 不得外链图片/对象；HTML 的视觉与工程约束见网页规范；
- DOCX 是有效 zip，PDF 非空且可打开；
- DOCX 连续分页符之间没有内容（空白页的常见来源）。

**脚本不检查** A4、页边距、字体、字号、页码域、表格网格、分页、留白、颜色、无障碍、
图表数据正确性等。这些由模板、渲染器和下面的文本要求负责。

## 文本要求（模型遵守，不由脚本强制）

- 通用版封面使用 `meta.title`，日期统一显示为「YYYY年M月」。优先使用 `meta.cover_month`，
  其次用 `meta.period` 的统计截止月，周期无法识别时用 `meta.date` 的月份。
  正文统计起止日保留原稿口径。
  封面固定署名「中国经济信息社上海总部」保留在底图中，封底保留
  Figma 原稿的年份图形和二维码，封底无页码。正文页眉文档名右侧；
- DOCX 封面独立成节，A4，上下 2.40cm、左右 1.91cm，页脚只有 PAGE 域；
- 正文 10.5pt / 17.3pt 固定行距 / 首行缩进 2 字符；
- 表格 `tblLayout=fixed`、`tblGrid` 列宽、表头跨页重复、行不跨页，数值右对齐；
- DOCX/PDF 图形宽度不超过 17.18cm、等比缩放；HTML 图形按容器响应式适配。
  静态 SVG 不含脚本、foreignObject、外链；
- 目录页、分页、空白页、图表跨页及 HTML 响应式属于模板回归和专项视觉验收，
  细则见 `references/doc-spec.md` 和 `references/web-spec.md`。

## 边界

- `templates/doc.docx` 是骨架（封面 + 可选目录 + 正文占位），不是固定页数交付物；
  Word 会按内容自动续页。摘要用 `heading` + `paragraph` 表达。
- 目录是可选的：内容里给 `toc` 才生成；没有 `toc` 时，DOCX 模板的目录页
  会整页删除。
- PDF 打印版可使用标题区、指标卡、静态 SVG、结论、矩阵、时间线、数据说明、
  标签、提示块与动作按钮等结构化内容块；DOCX 与 Markdown 把这些块降级为
  纯文本段落或列表，不新增标题层级。
- `meta.chapter_page_break` 默认 `false`，正文连续排版；设为 `true` 可恢复每章分页。
  摘要标题标记 `region: summary`，正文首标题标记 `region: body`，具体见内容结构规范。
  封面、目录、摘要不显示页码，正文从 1 开始，目录只收录正文标题。
  目录交付前由 LibreOffice 更新，生成脚本将目录排成无边框表格，保留标题链接与 PAGEREF 动态页码。
  增删或改名章节后需重新生成目录。沙箱需有 LibreOffice 和 UNO Python（Linux 为 python3-uno）。
  可用 `CECE_UNO_PYTHON` 指定 UNO Python，依赖缺失时渲染明确报错，不会交付占位页码。
- `check_web_required.py` 只检查 Logo 与免责声明；`check_doc_required.py`、
  `check_pdf_required.py` 保持各自现有的品牌与交付完整性检查。视觉验收按上述抽查范围；
  图表数据口径使用经业务流程核验的输入。
- DOCX 模板在 `templates/doc.docx`，由 `scripts/build_doc_template.py` 生成；
  不要直接手改模板。
- 模板与 `assets/logo.png` 在技能目录中是只读的；渲染输出必须写到
  `/mnt/user-data/outputs/`。
- 通用封面封底素材位于 `assets/covers/`，来自
  [Figma 通用版本](https://www.figma.com/design/PmX9Uvz9l6lwoFsAkyVSbs/cecemate?node-id=48-11708)。
  配置记录每套原画框 ID、标题和日期的字体及定位。标题使用阿里妈妈数黑体，
  日期数字使用随技能交付的 Roboto Medium，Word 使用透明年月图片，PDF 嵌入字体。
  年月汉字优先使用 Noto Sans CJK SC。精确验收标题字形时，生成环境与打开 Word 的设备需安装阿里妈妈数黑体。
  底图保留原画布像素，只延展左右边缘以铺满 A4。

## 输出命名

文件名为 `<meta.filename 或 meta.title>.<ext>`；标题里的 Windows 非法字符会替换为 `-`，
没有标题时回退为 `文档.<ext>`，最长 80 字符。例如：

```text
行业洞察人工智能企业风险研究报告.md
行业洞察人工智能企业风险研究报告.html
行业洞察人工智能企业风险研究报告.docx
行业洞察人工智能企业风险研究报告.pdf
行业洞察人工智能企业风险研究报告.print.html
```

## 示例与评测

- `examples/sample-content.json`：最小可跑输入；
- `evals/evals.json`：4 条评测提示词。

## 校验命令

```bash
python scripts/build_doc_template.py
python scripts/check_doc_required.py templates/doc.docx --allow-placeholders
python scripts/check_web_required.py /path/to/<title>.html
python scripts/check_artifact.py content.json --out OUT --formats md,html,docx,pdf
```
