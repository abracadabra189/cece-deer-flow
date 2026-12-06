---
name: cecemate-early-stage-project-weekly
catalog_category: business_scenario
display_name: 早期科技项目投资周报
display_description: 监测国内早期科技融资，核查重点公司及股权关系，输出品牌 HTML 周报
icon_path: /images/skills/early-stage-project-weekly.svg
reference_cases:
  - title: 早期科技项目融资周报
    preview_image_path: /images/skills/early-stage-project-weekly-case.png
    artifact_name: 早期科技项目融资周报.html
starter_prompt: 跟踪[全国][科技赛道]的早期项目融资，重点关注：①本周融资事件；②深度探索重点项目；③热点赛道信号；HTML一页纸形态输出
starter_references: []
example_queries:
  - "帮我生成一份最近一周国内创投市场早期科技项目融资看板"
  - "本周科技赛道天使轮融资监测"
  - "帮我做个近一个月早期项目融资盘点"
description: 当用户要求早期科技项目投资周报、天使轮周报、早期融资盘点或一级市场早期项目监测时使用。
---

# 早期科技项目融资周报

## 标准融资看板

融资监测、融资盘点、一级市场看板默认交付标准看板。「本周科技赛道天使轮融资监测」按北京时间本周一至今天，只查天使轮。「帮我生成一份一级市场早期项目融资看板」默认上一完整自然周、全国、天使/Pre-A/A/A+。按用户指定的日期与条件覆盖默认值。标准看板和完整周报都按下方流程为入选企业核验六块内容。仅当用户明确要求只看统计或快速速览时，采用以下快速入口。

直接运行以下入口，替换日期和范围标识。目录和文件名包含日期及筛选条件；需要刷新数据的新请求使用新目录。模型只读命令回执，分页、统计、模板装配和品牌校验均由程序完成。

```bash
python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/fetch_financing.py /mnt/user-data/workspace/weekly-范围标识 --start-date YYYY-MM-DD --end-date YYYY-MM-DD --output /mnt/user-data/outputs/早期科技项目融资看板-范围标识.html
```

天使轮监测加 `--round 天使轮`，多轮次重复传 `--round`。指定地区用 `--region`，细分产业用主体识别返回的 `--industry-code` 和 `--industry-type`。

- `ready` 表示成品已通过校验。下一步对 `path` 调用 `present_files`，用回执概述范围、事件数和披露金额，结束任务。
- `pending` 时以相同目录和参数续跑。仅在端点未配置或连接失败时按 [Gateway 取数路径](references/data-pipeline.md) 补齐缺页并生成统计，再执行原命令。缺页时报告实际缺口。
- 用户说「继续」或上下文压缩后，已有本次 ready 回执就直接交付。回执丢失时重放同一命令，程序复用同一范围的已校验文件。程序报出具体校验缺陷时最多修复一次，复验失败则报告缺陷并结束。

## 标准看板及完整周报的入选企业

同一分页命令省略 `--output` 获取统计。按 [核验路径](references/mcp-playbook.md) 和 [成稿口径](references/report-spec.md)，用 report_data.py view 的有界摘要选择候选，默认最多选 5 家，优先选择符合入选条件且有证据的企业，样本不足按实际数量。只核查入选企业。详情保存到工作目录，同一主体和字段复用已存证据。分别核实控制比例、直接持股和持股路径，资料缺口标明待核。

每家写全六块：融资信息（含日期、投资方和出让比例）、产业标签（所属产业和一个有证据支持的原始节点，无法判定写“待核”）、实控人与核心团队、固定六行关系网络、150–250 字投资理由（事实与观察分开）、2–4 家同业对比。缺少可靠可比企业时说明已核验范围，不凑数。

金额异常、单一节点集中度由程序计算。根据已核实的股权出让或连续融资证据补充信号。核心洞察以 3–5 条为目标，分别说明事实、判断及局限，小样本按实际证据撰写。按 [文案输入格式](references/visual-style.md) 写一份 editorial.json，运行 `python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/render_weekly.py <工作目录>/statistics <输出HTML路径> --editorial <文案路径>`。程序执行 [交付检查](references/quality-checklist.md) 中的品牌校验，返回 ready 即交付。续作时仅补未完成的核查，已有文案和统计可直接用相同渲染命令恢复。大/小天使默认分界 10000 万元，其他口径见 [字段与口径](references/data-contract.md)。
