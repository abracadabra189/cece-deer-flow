---
name: cecemate-early-stage-project-weekly
catalog_category: business_scenario
reference_cases: []
starter_prompt: 跟踪[全国][科技赛道]的早期项目融资，重点关注：①本周融资事件；②深度探索重点项目；③热点赛道信号；HTML一页纸形态输出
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

# 早期项目投资周报

生成基于 CeCe MCP 数据的单期早期科技项目融资 HTML 周报，供投资团队内部研究与跟踪使用。

## 数据与事实边界

- 融资事件主数据优先使用当前会话可用的 CeCe MCP，主体识别、企业和人物核验也优先 MCP。通用行业资讯与快讯、MCP 缺少的补充字段可按 cece-hydc-data 技能使用 HYDC，并记录来源、时间及口径；不重复查询 MCP 已满足的事实。
- HYDC 补充材料不能混入主融资事件集合参与笔数或金额统计。MCP 空结果先核对条件，不自动切换来源；主检索与分页失败仍遵循下方中止规则。
- 每次首次使用某个 MCP 服务时，先阅读模型可见的工具描述，确认工具名、必填参数、分页规则和返回字段；`references/mcp-playbook.md` 是调用意图与历史映射，不替代实时契约。
- 不把未披露金额显示为零，不猜测投资方、创始人、实控人或持股比例。
- 正文不出现 MCP、工具名、接口参数、内部字段名或取数过程。

## 默认口径

- 周期：用户未指定时，使用上一完整自然周（周一至周日）；周次使用日期库的 ISO 周编号计算，不手工估算。用户指定日期区间时按其要求。
- 轮次：天使轮、Pre-A 轮、A 轮、A+ 轮；种子轮仅在用户明确要求时纳入。
- 范围：默认全国；用户可指定区域或产业。
- 交付：在 `/mnt/user-data/workspace/<报告名>/` 保存原始数据、标准化事件、汇总结果与必要图形；按本技能 `references/visual-style.md` 直接生成 `/mnt/user-data/outputs/<报告名>.html`，品牌与免责声明沿用 `cecemate-format` 并运行其 HTML 校验。默认波浪版，可按用户要求切换竖纹版或科技版。用户未指定时，报告名使用 `早期科技项目融资周报_YYYY年第WW周`。

## 执行编排

取数前读取 `references/execution-plan.md`。使用 `scripts/report_data.py` 直接导入已有 MCP 原始响应、记录查询进度并按项目读取证据；统计由导入脚本衔接 `scripts/prepare_data.py`。调用方法见 `references/data-pipeline.md`。所有原业务维度、重点项目与同业数量、完整分页及报告结构继续按原规范。

完整响应留在文件中，模型填写简短来源清单；固定程序负责字段转换和计算。用 `view` 读取所需模块及项目，报告主表和图表程序直接读取保存的数据文件。长文件用 write_file 保存，Bash 只执行短命令。

## 工作流

1. 确认报告周期、区域、产业及是否纳入种子轮；没有歧义时直接采用默认值。
2. 阅读 `references/mcp-playbook.md`，用 PEVC 检索周期内融资事件，逐页原样保存至工作目录的 `raw/`，并按实时工具契约翻页至空列表。
3. 按 `references/data-pipeline.md` 导入原始响应，由固定脚本完成字段映射、完整分页检查，衔接 `prepare_data.py` 完成 `references/data-contract.md` 的校验、去重和统计。先检查导入问题，再读取汇总和重点候选。
4. 从事件中选出 5–10 个重点项目。按 MCP playbook 复用已有结果，再补齐企业、图谱、股权、团队、历史融资与人物关系维度；同一主体、条件和口径不重复查询。证据不足时宁可少选，不凑数量。
5. 阅读 `references/report-spec.md`，根据同一份汇总结果与已核验事实组织报告。事实、观察、待核事项分开写。
6. 成稿阶段读取 `references/visual-style.md`，复用共用布局、样式和所选封面资源。视觉以本技能三种主题为准，品牌资源与校验沿用 `cecemate-format`；基于同一份已核验的汇总结果直接写完整 HTML，页头与页脚保留 Logo，`main` 末尾保留免责声明。运行 `python /mnt/skills/public/cecemate-format/scripts/check_web_required.py /mnt/user-data/outputs/<报告名>.html`。HTML 不调用 `render.py`，不改变取数或统计逻辑。
7. 按 `references/quality-checklist.md` 自检，通过后才交付文件路径、关键数字与数据缺口说明。

用户已指定的日期与轮次直接执行。本周查询成功且完整分页为零时，交付零事件报告，明确实际日期、轮次与查询截至日；重点项目和赛道结论按无样本处理，不编造项目，也不擅自改查上周、整月或其他轮次。只有关键范围确实缺失且无法采用默认值时才澄清。一次请求完成取数与报告，预算收尾不冒充完整交付。

## 失败与降级

主融资检索与分页失败、企业详情重试、图谱及人物缺失、字段漂移的统一处理见 references/mcp-playbook.md 的“失败处理”。主数据完整性要求优先于通用 HYDC 补缺规则。实际工具契约与历史映射不一致时以实时契约为准，记录缺口，不臆造参数或主体标识。

## 参考资料

- 首次取数或字段异常时阅读 `references/mcp-playbook.md`。
- 清洗、去重、金额或分类时阅读 `references/data-contract.md`。
- 编写正文与 HTML 信息架构时阅读 `references/report-spec.md`。
- 生成 HTML 时阅读 `references/visual-style.md`，只加载所选主题资源。
- 交付前阅读 `references/quality-checklist.md`。
