---
name: cecemate-enterprise-risk-report
catalog_category: business_scenario
reference_cases:
  - title: 徐汇区重点行业企业动态监测分析月报
    preview_image_path: /images/skills/enterprise-risk-report-case.png
    artifact_name: 徐汇区重点行业企业动态监测分析月报.docx
starter_prompt: 对[企业名单/筛选条件]中的企业生成风险监控报告，监控周期为[最近一个月]，重点关注：①风险与舆情事件；②股东与业务布局变化；③重点企业深度研判；输出 word 报告。
starter_references: []
display_description: 对单家或多家企业提交后台风险监测采集任务，交付 CeCeMate 品牌 Word 风险监控报告。
example_queries:
  - "帮我给整理上海市类脑智能产业的企业清单，并对这些企业做一份月度风险监控报告"
  - "帮我做一份本月江苏省生物制造产业新成立企业的风险监控报告"
  - "浙江省过去一周哪些企业有新的融资动向？帮我对这些企业生成一份风险监控周报"
icon_path: /images/skills/enterprise-risk-report.svg
display_name: 企业风险监测报告
description: 当用户要求对单家或多家企业生成风险监控报告、风险月报/周报等交付型 Word/PDF 文档时优先使用本技能。仅覆盖"生成报告"这一交付场景；单纯查企业、问情况或筛选罗列名单走常规问答。
---

# 企业风险监控报告

面向单家或多家企业的周期性风险监控报告。全部取数、去重、情感纠偏、重点企业打分与事实包生成由后台持久化任务自动完成，最终由内置渲染器直接输出固定封面与封底（`blue_wave` / `blue_silk` 两套视觉风格默认随机切换）的品牌 Word（`.docx`，用户明确要求时可同时附带 `.pdf` 及配套 `.xlsx`）。**禁止绕过 `risk_*` 工具直接调用底层企业/舆情 MCP。**

## 第一轮：确认口径并提交后台采集任务

能默认则默认，不打断用户：
- **企业集合来源**（4 选 1，仅当完全未提供名单和筛选条件时提示一次）：
  - `source_type="list"`：用户直接给企业名单或明确附带上传文件（`uploaded_file`，支持 `.xlsx`/`.csv`/`.txt`；未附带时严禁探测 `/mnt/user-data/uploads`）；
  - `source_type="filter"`：按区域 + 产业圈选；
  - `source_type="new_registered"`：按区域（+ 可选产业）+ 周期圈选新注册企业；
  - `source_type="recent_financing"`：按区域（+ 可选产业）+ 周期圈选近期融资企业。
- **监控周期**：用户未指定时省略 `start_date`/`end_date`（后台自动按当月 1 日至今，月初前 5 日则按上一完整自然月）；用户指定周报/月报/区间时传具体 ISO 日期。
- **规模口径**：`mode="auto"`（默认）：`≤200` 家逐家轻量扫描 + 重点深化；`>200` 家自动切换整体画像 + 头部 50 家扫描 + 引导收敛或点名深化。

执行步骤：
1. **先调 `risk_resolve_scope`**：将口语地名/产业名归一为标准名称后调用 `risk_resolve_scope`（传入 `companies` / `uploaded_file` / `region` / `regions` / `industry`）。
   - `status == "resolved"`：直接带返回的 `resolved_companies`、`resolved_regions`、`resolved_region_codes`、`resolved_industry` 提交；
   - `status == "needs_confirmation"`：用 `ask_clarification` 展示中文候选项供用户点选，**不要要求用户输入编码或信用代码**；
   - `status == "not_found"`：换更标准或上位词重试（最多 2 次）；仍无命中则温和说明并请用户调整。
2. **调一次 `risk_submit_collection`**：传入已确认参数（若用户点名深度分析某几家，传 `focus_companies`；默认重点深化 5 家，上限 10 家；用户明确要 PDF 时传 `output_format="docx_pdf"`）。
3. **立即结束本轮**：向用户简短告知任务已受理、监测范围与周期，等待后台完成后自动唤醒同一会话（不轮询进度、不重复提交）。**若 `risk_resolve_scope` / `risk_submit_collection` 工具不可用，直接告知“企业风险监测采集服务当前不可用”并立即结束，严禁循环重试或回退调用底层企业/舆情 MCP。**

## 第二轮：唤醒后固定 4 步成稿交付

收到 `enterprise-risk-collection` 完成回执后，从 `workspace_directory` 定位材料目录（记为 `<材料目录>`）：

1. **并行只读 2 个文件**：用并行 `read_file` 读取 `<材料目录>/statistics/editorial-input.json`（≤16KB 紧凑事实包）和 `<材料目录>/statistics/editorial.template.json`。**严禁**读取 `SKILL.md`、`scripts/`、`references/` 或 `report-data.json`，也**严禁**用 `bash` 探测目录或自写统计脚本。
2. **编写增量 `editorial.json`**：在材料目录之外写出 `/mnt/user-data/workspace/editorial.json`（严格保持模板键名）。所有统计数字、动态事实表、股东结构表与附录名录均由程序确定性渲染，你只需撰写高价值研判：
   - 注册资本统计以事实包的 `new_registered.capital_stats` 为准，样本均值和中位数仅含已披露值。实缴缺失保留「未披露」或「登记未显示实缴」，只有明确记录为 0 才写「实缴为零」。
   - `overview_summary` / `overall_judgment`：总体判断式结论（附关键数据，说明核心风险特征与后续分优先级监测建议）；
   - `industries[i]`：`industry_trend`（【行业动态】，融合事实包中的 `policies`、`reports` 与 `web_news`，写清驱动因素及**至少 1 个当期具体数据或具名大事件**，机构/媒体名自然入句）、`local_dynamics`（【区内动态】，落到本集合实际企业动态，各行业结论互不雷同）、`table_judgments`（分类计数 + 经营含义，专利不计入涉诉）；
   - `focus_enterprises[i]`：`business_layout`（对外投资/实控/主营点评）与 `risk_analysis`（**强制四步齐全且各企业互不雷同**：`event_restore` 事件还原禁用“上述事件”指代 / `impact` 影响判断 / `transmission` 传导路径 / `action` 处置建议）；工商/司法计数一律以内网事实为准，`web_highlights` 仅作公开背景佐证；
   - `signal_judgments`：为重点关注与积极信号企业补写影响方向与具体建议动作；
   - 全文禁止内部工具/接口/字段名、产业编码、裸 URL 链接、`（N条合并）`/`（来源：xxx）`/`待补`/`详见工商登记`、`0元`、空括号与 Markdown 标题标记。
3. **执行固定渲染与门禁命令**（将 `<材料目录>` 与 `<任务标识>` 替换为本次回执值；默认随机选择封面风格，如需指定追加 `--theme blue_wave` 或 `--theme blue_silk`；若需同时出 PDF 追加 `--formats docx,pdf`）：

```bash
python3 /mnt/skills/public/cecemate-enterprise-risk-report/scripts/render_risk.py <材料目录>/statistics --out-dir /mnt/user-data/outputs --editorial /mnt/user-data/workspace/editorial.json --receipt-dir /mnt/user-data/workspace/render-<任务标识>
```

   若返回 `"status": "violations"`，直接按报错中的 `field` 路径定向修改 `editorial.json` 后重跑，禁止运行 `grep` 或自写检查脚本。
4. **立即交付**：收到 `"status": "ready"` 后，立即调用 `present_files(filepaths=receipt["files"])` 交付生成的 `.docx`（及配套 `.pdf`/`.xlsx`，如有），随后用 3–5 行中文汇报本期监测企业数、重点关注企业数、司法/经营风险与舆情条数、数据缺口，以及（若为 `overview` 模式）引导用户按行业/区域收敛或点名深度分析。
