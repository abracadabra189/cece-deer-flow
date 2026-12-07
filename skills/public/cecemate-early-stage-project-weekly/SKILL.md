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

## 确认口径再提交

提交前确定日期、地区、产业、轮次和报告模式。用户明确指定的条件优先。「本周科技赛道天使轮融资监测」按北京时间本周一至今天，只查天使轮。未指定周期的常规周报默认上一完整自然周、全国、天使/Pre-A/A/A+。融资看板、盘点和周报默认标准模式，明确要求纯统计或快速速览时选 quick。

“科技赛道”或“科技领域”泛指原版周报的全产业监测口径。省略 industry、industry_code 和 industry_type。程序按原始产业节点归入半导体、人工智能、生物医药、医疗器械、数字经济、商业航天、前沿科技、企业软件、新能源、新材料、机器人、智能装备、智能硬件、先进制造，未归类项保留为“其他”，计入事件总数。用户明确要求严格筛除非科技项目时，先确认纳入范围。

指定具体赛道但没有给编码时，提交前调用 `weekly_resolve_scope`。唯一匹配时采用回执中的 code 和 industry_type。同名多候选时列出路径、层级和编码供选择。遇到“这几周”等有歧义的日期，一次同时确认日期和产业选项。交互环境使用 ask_clarification。等待确认期间暂停提交，收到答案后用已确认条件继续。

调用 `weekly_submit_collection` 一次，传 start_date、end_date 和已确定的筛选项。指定赛道传 industry_code 和 industry_type。标准模式默认最多核验 5 家，用户明确指定数量时传 project_limit，上限 10。提交后告知用户任务已受理和报告范围，结束当前轮次。任务结束后运行时会唤醒同一会话。继续已有报告时复用当前任务或完成结果，明确要求刷新才使用刷新参数。提交工具不可用时说明周报取数服务不可用。

## 根据完成结果成稿

从成功回执的 workspace_directory 定位本次材料，读取 materials 指向的统计摘要、brief、入选企业证据摘要和覆盖缺口。仅在某个结论需要核对原字段时读取对应证据。quick 模式直接用已发布的 statistics 目录渲染。

标准看板和完整周报沿用 brief 的入选名单与理由。仅复核 node_review 列出的歧义事件，有证据时选一个原始产业节点，其余标待核。控制比例、直接持股和控制路径分别核对。需要注明的数据缺口以实际查询记录为准。

每家写全六块：融资信息（日期、轮次、金额、投资方和有依据的出让比例）、产业标签（所属产业和一个节点）、实控人与核心团队、固定六行关系网络、150–250 字投资理由（事实与观察分开）、2–4 家同业对比。缺少可靠可比企业时说明核验范围。

以 editorial.template.json 为底稿，在**报告材料目录之外**的本线程工作区写 editorial.json，填写六块及 3–5 条洞察。用 `{{metric:disclosed}}` 引用披露合计、均值和中位数，剔除头部用 `{{metric:after_top1}}` 或 `{{metric:after_top3}}`，日期、覆盖数与节点用 period、coverage、nodes。缺口写入 peer_gap 或 project_gap。详情见[核验口径](references/mcp-playbook.md)和[成稿口径](references/report-spec.md)。

## 渲染交付

使用以下固定渲染命令，替换本次回执中的路径和任务标识。标准报告追加 `--editorial <文案路径>`。

```bash
python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/render_weekly.py <统计目录> /mnt/user-data/outputs/早期科技项目融资周报.html --receipt-dir /mnt/user-data/workspace/render-本次任务标识
```

只交付固定渲染器返回 ready 的 HTML。校验覆盖文案、左上 Logo、蓝色渐变和波点。收到 ready 后调用 present_files。渲染失败时说明原因并交付已核实的统计。
