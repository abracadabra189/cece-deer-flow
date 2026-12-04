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
starter_prompt: 生成上一完整自然周的全国早期科技项目融资周报，含融资速览、重点项目、赛道信号和核心洞察，交付单个 HTML。
starter_references: []
example_queries:
  - "生成上周早期科技项目融资周报"
  - "本周半导体天使轮融资监测"
  - "帮我做个近一个月早期项目融资盘点"
description: 当用户要求早期科技项目投资周报、天使轮周报、早期融资盘点或一级市场早期项目监测时使用。
---

# 早期科技项目融资周报

以 CeCe MCP 为唯一取数来源，用统一统计生成融资看板，再核查重点项目的工商、股权、团队、融资历史和可比企业。交付一个可离线打开和 A4 打印的 HTML。报告用于事实与线索跟踪，观点须有证据支持。

1. 集中确认尚未明确的周期、地区、产业、轮次、大小天使分界、重点项目数。默认北京时间上一个完整自然周、全国、全部产业、天使/Pre-A/A/A+、10000 万元、5 家（允许 5–10 家）。用户要求按默认直接生成时直接执行。种子轮仅按明确要求单列。“本周”取本周一至用户指定截至日或今天，“近一个月”取向前一个日历月至截至日。自然周期次用 `date.isocalendar()`，非单一自然周显示实际监测区间。
2. 按 [取数与统计](references/data-pipeline.md) 取完融资分页。成功空页终止，业务错误、缺页或字段漂移阻断成稿。主数据完整后，按 [字段与口径](references/data-contract.md) 从同一统计结果取总数、披露金额、分组和排名。
3. 按 [MCP 核验路径](references/mcp-playbook.md) 选择并核查重点项目。保留原始响应和字段出处。核实不全时优先考虑证据更完整的候选，并在实际保留的卡片标注缺项。只展示能核实且可用于本报告的字段。禁止以人名猜编号、以法人代实控人、以持股比例代控制比例。
4. 按 [成稿规则](references/report-spec.md) 输出内容提要、融资速览、重点关注项目、本周赛道信号、本周核心洞察和页尾口径。主库确认零事件时保留相同结构与品牌，正文用本期无样本状态。信号和洞察条数服从证据。
5. 按 [第 47 周视觉模板](references/visual-style.md) 套用资源。**左上角必须完整显示参考稿的蓝色图标和白色字标。** 按 [交付检查](references/quality-checklist.md) 运行品牌校验并检查实际渲染。把 HTML 写到 `/mnt/user-data/outputs/`，用 `present_files` 交付。回复汇报纳入事件数、披露金额合计、覆盖产业数、重点项目数、剔除的非早期轮次和占位投资方计数及本期证据缺口。原始查询和核验资料留在工作目录。
