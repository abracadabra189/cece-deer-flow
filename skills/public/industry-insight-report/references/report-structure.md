# 报告样例规范（章节骨架 / 展示点 / 表格 / 分析推理）

基线样张：《上海市类脑智能 产业洞察报告》。标准骨架如下，`spec.json` 由其实例化。

## 0. 封面 / 执行摘要 / 封底

1. 封面：由 cecemate-format 按 `meta`（title/subtitle/report_id/period/scope/author/date/version）落版，本技能不排版。
2. 执行摘要（1 页）：评分结论一句话 + 3–5 条关键发现（每条=事实数字+含义）+ 数据范围一句话（as_of、来源、口径）。
3. 封底与免责声明：cecemate-format 模板固定，输入不得重复。

## 1. 正文五章与展示点

| 章 | 节 | 展示点 | 数据集 | 图表 |
| --- | --- | --- | --- | --- |
| 一 产业评分 | 1.1 综合评分 | 综合分、全国/区域排名、等级 | score | score_bar + 排名卡 |
|  | 1.2 分项维度 | 六维分值、最高/最低维度文字解释 | score.dims | radar |
|  | 1.3 区域对标 | 同产业城市六维对比、对标差距 | benchmark | table + bar_grouped |
| 二 产业图谱 | 2.1 产业概念与范畴 | 产业简介、统计编码/路径、战略定位 | industry_intro, framework.focus.positioning | 文字 |
|  | 2.2 产业规模与结构 | 存量/在营、CAGR、链段/细分方向 | ent_trend, chain, stats | tree + 文字 |
| 三 企业画像 | 3.1 企业趋势 | 存量/新注册序列、同比、CAGR | ent_trend, stats | bar_grouped |
|  | 3.2 企业结构 | 上市/专精特新/高新技术占比（可得时） | ent_structure | pyramid |
|  | 3.3 注册资本 | 区间分布、中位数/P25/P75、500/1000 万以下占比 | ent_capital, stats | donut |
|  | 3.4 经营年限 | 区间分布、中位数/P25/P75 | ent_age, stats | donut |
|  | 3.5 区域分布 | 分区 Top10、CR3/CR5/HHI、规模与质量对照 | ent_region, stats | hbar + table |
|  | 3.6 龙头企业 | 企业评分 Top10、区域分布 | ent_top | table |
|  | 3.7 龙头企业深化 | 知产/资质台账 + 逐家企业简析 | ent_detail, ent_top | table + 文字 |
| 四 产业创新 | 4.1 专利公开趋势 | 四类型序列、结构占比、CAGR | patent_trend, patent_summary, stats | bar_stacked |
|  | 4.2 技术关键词 | 年度专利名称高频词与变化 | patent_keywords | table |
|  | 4.3 研报观点 | 研报标题/机构/日期/评级 | research_reports | table |
| 五 产业发展 | 5.1 上市企业财务 | 营收、毛利率、净利率、ROE、资产负债率 | listed_fin | table |
|  | 5.2 投融资 | 趋势/类型/区域/事件/机构、CAGR/CR3 | fin_trend, fin_type, fin_region, fin_events, fin_inst, stats | dual_bar_line, hbar, table |
|  | 5.3 产业载体 | 园区入驻 Top10 + 占比 | parks | table |
|  | 5.4 政策文本分析 | 政策层级/类型/主题、政策主旨摘要、政策工具 | policies, policy_analysis | table + 文字 |

## 2. 增强章（样张之外，强制）

- 六 方法论与数据口径：评分模型（六维、满分 100）、企业价值模型（六维 0-100）、专利价值模型（三维 0-10）说明；数据截至日、来源、口径与限制声明（缺失数据集逐条列明）。
- 七 结论与建议：3–5 条核心结论（评分、结构、区域、创新、资本）；按政府/企业/投资机构提出建议；附风险提示与下一步监测指标。仅由校验过数据支撑，事实与推断分句。
- 附录 A 指标定义。数据未获取到的章节不生成，不保留空标题或“暂缺”占位段。

## 3. blocks → content.json 映射（S4）

`scripts/build_content.py` 把 `blocks.json` 归一成 cecemate 的 `content.json`：

| block | content.json | 说明 |
| --- | --- | --- |
| `h1/h2/h3` | `heading`（level 1/2/3） | 去掉手写编号；`执行摘要` 标 `region: summary` 且 `numbered: false`，正文首个一级标题标 `region: body`，`附录` 开头标题 `numbered: false`；章内没有 h2 时 h3 按 level 2 落版（避免渲染出 "6.0.1"） |
| `para` | `paragraph` | `[[b:…]]` / `[[r:…]]` → `**…**`（content.json 只支持加粗） |
| `scope` | `data_note` | 保留 `来源` 与 `截至` 时间范围 |
| `chart` | `figure` | `src=figures/<chart_id>.svg`（复制到 `artifact/figures/`），带 caption 与“截至/数据来源” source |
| `table` | `table` | caption=表题，source=表注，columns 带 `label/align/width_cm`（合计 17.18cm），单元格去掉强调标记保持纯文本 |
| `note` | `callout`（tone=info） | 口径提示 |

`qual` 与“重点分析方向”段落的豁免**不写进制品**：build_content 把这些文本片段写进
`artifact/exemptions.json`，`validate_data.py --exempt` 按片段剔除后再做 L3 回溯。

## 4. 数据范围块（强制）

每图每表必带：`截至：YYYY-MM-DD　数据来源：<source>`（source 取自 `data_manifest.json`）。

## 5. 表格规范

数值列 `align: right`（千分位英文逗号）、文本列 `left`；单位入表头；长文本列按内容宽度分配 `width_cm`；
跨页重复表头、行不跨页由 cecemate-format 落版。

## 6. 分析推理规范（每节三段）

1. 观察（What）：只引用数据包数字的模板事实段（槽位插值，话术对齐样张）。
2. 归因（Why）：分析段，须标注依据或列为假设；禁止无源因果。
3. 含义（So What）：条件式含义/建议；风险与异动用红色强调，事实强调用蓝色。
事实句与推断句不得混在同一句；未获取到数据的章节直接跳过，不用“数据暂缺”占位，不推测填充。

## 7. 数字与文本规范

千分位英文逗号；百分比两位小数；金额统一展示单位（万元/亿元）并存元值；日期 `YYYY-MM-DD`；
章节编号由渲染器生成（章"一、二、…"、节"3.1"、子节"(1)"），输入不写编号；禁用"章节/部分"前缀与夸张词（解码、DNA、秘诀等）。
