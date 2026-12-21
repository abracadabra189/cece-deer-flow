---
name: cecemate-format
catalog_category: general_tool
reference_cases: []
starter_prompt: 请将我提供的内容整理为 CeCeMate 风格的正式报告，保留原始事实与数据口径。
starter_references: []
display_description: 通过标准化视觉体系、组件与交互规则，实现跨载体（报告、文档、网页、看板、H5）的一致性管控，减少沟通成本与重复设计，保障交付品质稳定，支撑规模化、可持续的内容与产品输出。
example_queries:
  - cecemate-format_query1
  - cecemate-format_query2
  - cecemate-format_query3
display_name: CeCeMate产物视觉规范
description: 当用户需要交付 CeCeMate 风格的 Markdown、HTML、DOCX 或 PDF 报告、简报、方案、会议纪要、产品手册或财务附表时使用；适用于需要统一品牌格式与交付校验的正式制品。
icon_path: /images/skills/cecemate-format.svg
---

# CeCeMate 格式交付

使用已核验的内容和落盘数据。转版保留原稿结构、数字、口径和结论，冲突处注明位置请用户核对。用户要求先出稿时注明缺口，不因排版继续取数，不在回复里复述全文。

## HTML 报告、看板

默认先读 [HTML 设计与交付](references/html-design.md)，按业务自主设计 `report.html`，不必先写 JSON。只在工作目录写草稿，禁止将草稿直接交付。运行下方命令后按文末规则交付。

```bash
python /mnt/skills/public/cecemate-format/scripts/render.py "/mnt/user-data/workspace/<名称>/report.html" --formats html --out "/mnt/user-data/outputs/<名称>"
```

同时要求其他格式时复用事实和数据，分别执行 HTML 与下方文档命令，使用不同输出子目录。已有 content.json 且只要求沿用原版式转出时，可用旧版 `--formats html`。

## Word、PDF、Markdown

直接写入 `/mnt/user-data/workspace/<名称>/content.json`。已有 JSON 就复用或局部修改，不先写完整 Markdown 再重写 JSON。

### 常用输入

按需增删内容块，替换示例值。普通报告只需本页。

```json
{
  "meta":{"title":"企业监测月报","date":"2026-12-01","period":"2026-11-01 至 2026-11-30"},
  "blocks":[
    {"type":"toc","title":"目录"},
    {"type":"heading","level":1,"region":"summary","text":"摘要"},
    {"type":"paragraph","text":"本期新增企业 12 家。"},
    {"type":"heading","level":1,"region":"body","text":"新增企业"},
    {"type":"table","caption":"表 1 新增企业","source":"来源：示例数据","columns":[{"label":"区域","align":"left","width_cm":10},{"label":"数量（家）","align":"right","width_cm":7.18}],"rows":[["甲区","12"]]},
    {"type":"list","ordered":false,"items":["统计范围为甲区。"]}
  ]
}
```

- 标题和制稿日期必填。统计期写全起止日期，封面取截止月，必要时用 `meta.cover_month`（YYYY-MM）指定。补导出保留原 `meta.report_id`。
- 目录、摘要可选。标题 1–3 级自动编号，不手写编号，免编号用 `"numbered":false`。段落只支持 `**加粗**`。不重复添加 Logo、免责声明或分页符。
- 表格每行与列数一致，DOCX 每列必填正数 `width_cm`。图用 `{"type":"figure","src":"figures/a.svg","caption":"图 1 趋势","source":"来源：…" }`，路径相对 JSON，支持静态无外链 SVG、PNG、JPG、WEBP。
- 特殊编号、分页或其他字段才查 [结构说明](references/content-schema.md)。需要指标卡、并排图、矩阵、时间线等才查 [扩展组件](references/content-web.md)。

### 文档渲染

明确要求 Word 时必须传 `--formats docx`，同时生成并交付 DOCX 和 PDF。只要求 PDF 时传 `--formats pdf`，只交付 PDF。未指定格式时省略该参数，默认只生成 DOCX。Markdown 用 `md`，可用逗号合并。

```bash
python /mnt/skills/public/cecemate-format/scripts/render.py "/mnt/user-data/workspace/<名称>/content.json" --out "/mnt/user-data/outputs/<名称>"
```

## 所有格式的交付

- 退出码 0 即已校验。立即调用 `present_files` 交付所有返回的成品路径。不要回读全文、检查报告、解包、重复校验或逐页预览。
- 仅用户要求视觉验收或已有明确版式缺陷时定点查看，最多封面、目录及一页相关正文。正常续表、留白无需重做。
- 失败只看对应错误与相关片段，修正后仅重试失败格式一次。不跳过校验、不手写成品。仍失败说明原因，只交付已验证的文件，必要时提供已核验正文。
