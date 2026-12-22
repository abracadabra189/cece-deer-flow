---
name: cecemate-early-stage-project-weekly
catalog_category: business_scenario
display_name: 早期科技项目投资周报
display_description: 监测国内科技领域早期项目，追踪早期融资、重点项目、热点信号与核心洞察，交付 HTML。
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

提交前确定日期、地区、产业、轮次和报告模式。用户明确指定的条件优先。「本周科技赛道天使轮融资监测」按北京时间本周一至今天，只查天使轮。未指定周期的常规周报默认上一完整自然周、全国、天使/Pre-A/A/A+。融资看板、盘点和周报默认标准模式，明确要求纯统计或快速速览时选 `quick`。

三种产业口径严格区分：
- **硬科技 / 科技赛道 / 科技领域 / 纯科技**：省略 `industry`、`industry_code`、`industry_type`，提交 `weekly_submit_collection` 时传 `tech_only=True`。后台一次全量取数后，本地按 14 类科技产业链（半导体、人工智能、生物医药、医疗器械、数字经济、商业航天、前沿科技、企业软件、新能源、新材料、机器人、智能装备、智能硬件、先进制造）过滤并剔除非科技项目，剔除条数自动写入统计口径。
- **全市场早期融资盘点**（未限定只看科技）：省略 `industry*` 且 `tech_only=False`，保留「其他」组并计入事件总数。
- **具体单一赛道**（如集成电路、生物医药、商业航天）或**单/多地区**（非全国，如「上海、北京两地」）：先由你自行将口语地名/产业名归一为标准名称（例如「上海、北京两地」→ `regions=["上海市", "北京市"]`），提交前必须先调用 `weekly_resolve_scope`（传 `industry` 和/或 `region` / `regions`）。
  - `resolved`：产业同时传中文 `industry` 名称与 `code`、`industry_type`，多地区传 `regions=resolved_regions` 提交；
  - `needs_confirmation`：用 `ask_clarification` 向用户展示中文 `options` 供选择，**不要要求用户输入编码**；
  - `not_found`：换更标准或上位的产业/地区名称重试（最多 2 次）；仍无匹配时用 `ask_clarification` 询问是否改为 14 类科技赛道或全产业取数。
- **关于「近期成立的早期融资项目」**：平台融资库按**融资日期**检索早期融资事件，不支持按成立日期检索未融资新注册企业；取数后会在项目卡片中展示成立日期，且成立 ≤ 1 年、注册资本 ≥ 5000 万元的项目自动优先入选重点关注项目。

调用 `weekly_submit_collection` 一次，传 `start_date`、`end_date` 和已确定的筛选项。标准模式默认最多核验 5 家，用户明确指定数量时传 `project_limit`（上限 10）。提交后告知用户任务已受理和报告范围，立即结束当前轮次；任务结束后运行时会唤醒同一会话。继续已有报告时复用当前任务或完成结果，明确要求刷新才使用 `refresh` 与新的 `request_id`。

## 根据完成结果成稿（固定 4 步）

1. **并行读取 2 个主文件**：从成功回执的 `workspace_directory` 定位材料，使用并行 `read_file` 读取 `statistics/editorial-input.json`（≤16KB 紧凑事实包，已由程序确定性算好全部指标、六行关系网络表与同业基准列）和 `statistics/editorial.template.json`。**严禁**重新读取 `SKILL.md`、`scripts/`、`assets/`、`references/`，也**严禁**用 `bash` 探测目录、查看 `report-data.json` 或自写脚本重算统计。`quick` 模式直接跳至第 3 步渲染。
2. **编写增量 `editorial.json`**：在**报告材料目录之外**的本线程工作区写 `editorial.json`（例如 `/mnt/user-data/workspace/editorial.json`）。程序已确定性渲染所有客观数字、融资信息、双胶囊产业标签、图谱实控穿透及六行关系网络表，你只需填写增量判断：
   - `node_choices`：仅复核 `node_review` 歧义事件（无歧义留 `{}`）；
   - `projects[i]`：填 `facts`（投资理由·已知事实）、`observation`（投资理由·边界观察，不做投资建议或评级）、`peer_comparisons`（为程序锁定的同业补写差异点，缺口填 `peer_gap`），以及可选的 `team_note`；
   - `signals`：赛道信号综述与补充信号（推荐 `{"title", "industries", "summary"}` 以渲染产业胶囊）；
   - `insights`：3–5 条，每条格式为「`10-18字短判断标题（最多22字、不含句号）` 现象：… 解读：… 线索：…」（用 `{{metric:disclosed}}`、`{{metric:after_top1}}`、`{{metric:after_top3}}`、`{{metric:period}}`、`{{metric:coverage}}`、`{{metric:nodes}}` 引用统计值）；
   - `checks`：按洞察编号对应的「已核查说明」。
   - 正文禁止出现「建议关注/回避」、工具/接口/文件名、版块序号、版式说明、「0 元」及「行业」误用。
3. **执行固定渲染命令**（替换本次回执中的路径与任务标识，标准报告追加 `--editorial <文案路径>`；程序会按报告范围与周期自动生成不重名的 `.html` 文件）：

```bash
python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/render_weekly.py <统计目录> --out-dir /mnt/user-data/outputs --editorial /mnt/user-data/workspace/editorial.json --receipt-dir /mnt/user-data/workspace/render-本次任务标识
```

若渲染器返回合规报错，直接按报错中的字段路径定向修改 `editorial.json` 后重跑，禁止运行 `grep` 或自写检查脚本。
4. **立即交付**：收到 `"status": "ready"` 后，**立即**调用 `present_files(filepaths=receipt["files"])`（即回执中 `files` 返回的最终 `.html` 路径），**禁止**再运行任何额外的 `bash` 检查命令。一次给出本期关键数字（事件数、披露金额合计、覆盖产业数、重点项目数、剔除非早期轮次条数、剔除占位投资方处数及非科技剔除条数）与缺口说明。
