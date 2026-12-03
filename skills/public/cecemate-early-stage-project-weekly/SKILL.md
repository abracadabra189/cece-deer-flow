---
name: cecemate-early-stage-project-weekly
catalog_category: business_scenario
reference_cases: []
starter_prompt: 跟踪[全国][科技赛道]的早期项目融资，重点关注：①本周融资事件；②简述重点融资项目；③热点赛道信号；HTML一页纸形态输出
starter_references: []
display_description: 监测全国科技领域早期项目,追踪早期融资与热点信号,汇总国内融资动态
example_queries:
  - "帮我生成一份一级市场早期项目融资看板"
  - "本周科技赛道天使轮融资监测"
  - "帮我做个近一个月早期项目融资盘点"
icon_path: /images/skills/early-stage-project-weekly.svg
display_name: 早期科技项目投资周报
description: 当用户需要生成天使轮、Pre-A、A 或 A+ 轮融资的早期科技项目投资周报、早期融资盘点或一级市场早期项目监测报告时使用。
---

# 早期融资简报

用CeCe MCP整理本期早期融资事件，生成一份简洁HTML：融资概况、事件表、最多3个项目简述、少量赛道观察。只做融资监测，不做尽调。此轻量规则取代同目录业务原稿中的深度研究要求。

## 默认范围

全国，天使/Pre-A/A/A+；未指定时间取上一完整自然周，“本周”取本周一至截至日，“近一个月”取向前一个日历月至截至日。用户指定优先，种子轮只按明确要求纳入。有默认值直接执行，不先追问。

## 最短执行路径

1. 按references/data-pipeline.md运行fetch_financing.py，传实际日期与轮次，脚本翻页、保存原始响应并统计。指定产业或区域且缺标识时才用entity_resolve解析。脚本返回pending就原命令续跑；只有未配置直连（退出码2）才用references/mcp-playbook.md的工具路径。
2. 取数完成后用report_data.py view读一次最终摘要，里面已有排名、地区分布和最多3个项目候选。生成页面明细时直接读statistics/events.json，不打印整表或回读原始页。使用现有结果，不重复计算。
3. 从已有结果选最多3个项目，每个写融资事实和1–2句原始简介或标签说明。没有简介就少写，缺字段标未披露；不补查企业工商、股权、人物、历史融资、同行或基金/LP，不强制项目数量、六板块或关系表。
4. 按references/report-spec.md组织短报，再读visual-style.md。用户指定时用指定主题，否则在三种样式中随机抽一种；直接写一个内联样式、Logo内嵌的HTML到/mnt/user-data/outputs/。布局完成后不因装饰或措辞反复重写。
5. 最后只确认：分页已完整、页面数字引用同一统计、HTML可交付。品牌校验正常只运行一次；有明确错误时局部修正并复查。用present_files交付，回复文件和一句数据口径。

## 底线

只用CeCe MCP，不用HYDC或公网补数。原始产业标签不按简介改写，未知金额不填0或估计，低于5万元待核由现有脚本排除，去重和金额计算交给脚本。观点只来自本期数据，不谈控制权、团队、老股东加注、首次投资、估值或历史趋势等需要额外调查的结论。

零事件直接交付零样本简报，不扩大日期/轮次，不深查原因；主分页失败不冒充零事件或完整报告。恢复只使用已有原始文件和统计，不重新取成功数据。预算告警时停止额外加工，保存现状并如实说明完成范围。Skill不改变Gateway、steps或token预算。

三种样式仅属于本Skill，品牌资源和必要免责声明沿用cecemate-format。内部资料保存在/mnt/user-data/workspace/<报告名>/，不再手工维护项目维度核验、freeze或多套检查清单。详细数据规则仅在脚本报告具体异常时查阅data-contract.md。
