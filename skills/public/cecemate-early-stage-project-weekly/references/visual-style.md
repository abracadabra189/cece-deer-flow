# 周报唯一视觉样式

使用《早期科技项目融资周报_2026年第47周.html》样式。封面使用原稿蓝色背景、点阵、居中标题和四张指标卡，概述紧随封面。正文沿用原稿的轮次卡、排行榜、分组表格、项目卡、洞察块和波纹页脚。

## 渲染与文案输入

快速速览由分页入口自动调用渲染器。标准看板与完整周报使用 --editorial 渲染六块项目卡。render_weekly.py 统一装配模板和素材，发布前校验左上 Logo、封面蓝色渐变和点阵。多标签有歧义时，对入选企业复用本轮证据集中选定一个原始标签。通过 editorial.json 的 node_choices 写入，键为该事件的 input_index（字符串），值含 company_name、node 和 evidence（来源和具体依据）。同一选择用于明细、前三、排名和项目卡。证据不足保留待核。完整周报通过 UTF-8 JSON 提供本期核实后的项目与观察，缺项说明待核范围。每条洞察写清现象、解读与线索，checks 依次对应其依据。

```json
{"projects":[{"company_name":"本期工商全称","financing":"本轮金额、日期、投资方与出让比例","tags":["所属产业","源节点"],"team":"已核实团队及角色","relations":{"股东线":"前三名及持股比例","实控人穿透":"控制比例、直接持股、持股路径","员工持股平台":"核查结果","投资方线":"本轮与历史","任职线":"现任角色","关联企业":"对外投资"},"facts":"已知事实","observation":"观察及边界","peers":[{"name":"可比企业","comparison":"同口径对比"}]}],"signals":["产业、事件与金额依据"],"insights":["现象、解读、线索"],"checks":["已核查事项与待核字段"]}
```

## 正文结构

| 内容 | 使用结构 |
|---|---|
| 轮次数量 | `section.sec.rounds-sec`、`.rounds` 内的 `.round`，按实际轮次输出 |
| 金额前三和产业排行 | `section.sec.top3-sec` 和 `section.sec.top10-sec`，表格使用 `.tbl.top3` 和 `.tbl.top10` |
| 融资明细 | `section.sec.weekly-sec`，每组用 `.group` 包住 `.g-head` 和 `.tbl-wrap`，内表用 `.tbl.wk`，含实控人的固定八列，序号跨组连续 |
| 重点项目 | `section.sec.project-sec`，每家用 `.company`，卡内沿用 `.co-head`、`.co-amount`、`.block-h`、`.kv2`、`.reason` 和 `.cmp` 排列六块 |
| 赛道信号 | 独立 `section.sec.insight-sec`，`.insight-h` 下用 `.tag` 标示信号产业 |
| 核心洞察 | 另一独立 `section.sec.insight-sec`，用 `.insight` 与 `.kv` 排列现象、解读与线索 |
| 数据说明 | `.note`，只填写本期口径、缺失和排除情况 |

每个正文区块使用 `h2.sec-title`。概述、表格、项目卡与信号和洞察区块随内容自然增高，成稿时不要给这些容器设置固定高度。宽表外包 `.tbl-wrap`，使用 `thead`、`tbody` 和表头 `th`。无样本按 report-spec.md 输出。参考稿中的企业、金额、日期和尽调段落均为示例数据。
