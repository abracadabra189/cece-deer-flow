---
name: cecemate-region-industry-monitor
display_name: 区域产业发展监测报告
display_description: 对指定区域、产业生成产业发展监测报告，覆盖产业政策、重点环节与区域对标等分析内容。
catalog_category: business_scenario
icon_path: /images/skills/region-industry-monitor.svg
example_queries:
  - 帮我生成一份广东省智能网联汽车产业发展监测报告，看看产业链关键环节的布局情况
  - 上海市集成电路产业，出一份产业发展监测报告，对标全国主要城市看下差异
  - 请生成一份北京市大兴区生物医药产业的发展监测报告，重点关注产业政策与企业动向
reference_cases:
  - title: 上海市集成电路产业发展监测报告
    preview_image_path: /images/skills/region-industry-monitor-case.png
    artifact_name: 上海市集成电路产业发展监测报告.html
starter_prompt: 生成一份[区域]的[产业]产业发展监测报告，重点关注产业政策、优质主体、重点环节与区域对标，输出 HTML 报告
starter_references: []
description: 当用户要求生成区域产业发展监测报告、产业监测报告、产业发展报告、产业研究报告，或要求对某省、市、区县、园区的单一产业开展产业研究、出具发展现状分析、产业链布局或区域对标报告时，优先使用本技能。无需明确写出“监测”或“HTML”。覆盖产业政策、重点企业动向、产业链关键环节和区域对标，交付离线 HTML。明确要求产业洞察报告、企业风险报告，或只查数据、政策、新闻时不使用。
version: 9.0.0
---

# 区域产业发展监测报告

## 第一轮：口径识别与提交取数

区域与产业均为必填；缺失任意一项时先用 `ask_clarification` 问一句，不自行假设。

1. **必须先调 `region_resolve_scope`**：自行将用户口语转为标准行政区名与标准产业词（例如「北京」→「北京市」、「浙江机器人产业」→ 地区「浙江省」+ 产业「机器人」），调用 `region_resolve_scope(region, industry)`。**严禁跳过 `region_resolve_scope` 直接调用 `region_submit_collection`，也严禁未查平台库就自行编造 `ask_clarification` 选项**。
   - 若返回 `status == "unique"`：直接使用返回的 `submit_args` 调用 `region_submit_collection`（连同用户指定的 `as_of`、`benchmark_regions` 或 `mode`）。
   - 若返回 `status == "not_found"`：自行换标准词或上位词重试 `region_resolve_scope`（最多 2 次）；仍无命中则坦诚告知平台产业链库暂未收录，请用户确认是否改用相近标准产业。
   - 若返回 `status == "ambiguous"`：用 `ask_clarification` 向用户展示返回候选中的**可读中文业务选项**（如「北京市朝阳区」「元宇宙 > 基础硬件 > 芯片」），**严禁要求用户手填产业编码或区域代码**；用户点选后直接带对应 `region_code` / `industry_code` / `industry_type` 调用 `region_submit_collection`。
2. **提交并等待**：调用 `region_submit_collection` 一次后，将任务已受理和范围告知用户并结束当前轮次，等待后台完成后自动唤醒同一会话。等待期间不轮询进度、不重复提交。提交工具不可用时告知“区域产业监测采集服务不可用”并结束。

## 第二轮：唤醒后离线成稿（严格 4 步，只读 2 个文件）

收到完成通知后，从回执的 `workspace_directory` 定位材料目录（记为 `<材料目录>`）。**严禁读取 `SKILL.md`、`scripts/` 源码、`assets/` 模板及多余参考文档，也不要用 `ls`/`wc`/`sed` 或临时 Python 探测文件结构**——HTML 布局、CSS、SVG 图表与编号均由固定渲染器 `render_region.py` 自动完成，你只需产出 `editorial.json`。

1. **并行一次 `read_file`（只读 2 个文件）**：同时读取 `<材料目录>/editorial_input.json` 与 `<材料目录>/editorial.template.json`（已包含写全部六章文字、外部权威证据 `external_evidence`（`E1..E25`）、政策与企业动向终审所需的全部数据与缺失模块清单）。仅在极少数需要核对某家企业个别原始字段时才用 `report_data.py view`。
2. **一次 `write_file`**：照 `editorial.template.json` 的键名，在**材料目录之外**的本线程工作区写出 `/mnt/user-data/workspace/editorial.json`，遵守以下硬纪律：
   - **六章结构、无附录、文上图下**：章节顺序为「一、产业总览 → 二、产业政策指引 → 三、区域产业概况 → 四、区域产业活跃度监测 → 五、区域产业对标分析 → 六、产业热点资讯及重点企业动向」，不设摘要与结论章，各小节文字均由渲染器置于图表上方。若 `deleted_sections` 包含 `ch1_overview`（联网检索无可用外部证据），对应 `ch1_intro_*` / `ch1_history_*` / `ch1_scale_*` 留空，渲染器自动顺排章节号。
   - **第一章（产业总览）纯外部权威证据纪律**：只使用 `editorial_input.json` 中 `external_evidence`（`E1..E25`）及公认学科定义撰写，**严禁混入本地企业数/评分/排名等本地数据**；每条规模卡片、阶段节点、图表数据必须挂对应的 `evidence_id`（如 `"E2"`），**无权威来源的数字宁缺毋滥（存疑即删，对应数组/对象留空即可）**。
   - **评分术语统一与位次基准唯一（1209 修改点 2、7）**：全文统一使用「产业评分」，**严禁出现「综合评分」「行业洞察平台」「产业产业评分」「同业中」「行业最高分实例」**。第五章 `ch4_score_lead` 直接沿用 `ch4.rank_facts.reference_sentence`（一句只保留 1 个位次基准与 2 位小数分差，绝不写「列第 1 位 + 仅次于」）。
   - **区县级分布与 9 项对标顺序（1209 修改点 3、6）**：当 `ch1.is_district_report == true` 时，`ch1_region_lead` 必须写明「〔所属市〕N 个区县中」及本区位次，**不写占比**；第五章 `ch4_metric_lead` 按固定 9 项（产业企业数、私募创投企业、高新技术企业、科技型中小企业、专精特新中小企业、专精特新小巨人企业、A股上市企业、企业技术中心、标准制定企业）**仅对前 3 项下对比结论**，不写国家级专利。
   - **正向/中性表述（G2）**：每段至少突出 1 处本地亮点或优势环节；形态用中性词，缺口只陈述数据。**严禁出现负面定性词与禁用词**：`偏弱`、`薄弱`、`最薄`、`偏薄`、`塔身薄`、`短板`、`存在显著不足`、`单极`、`独大`、`依赖型结构`、`错位`、`量质错位`、`建议`、`应当`、`应加快`、`举措`、`抓手`、`本期`、`本季度`、`本月`、`暂无数据`。
   - **术语与地区规范（G3）**：产业链分类体系首次必须写「行业洞察新华产业链」，后文可简写「新华产业链」（严禁出现「一级分段」「新华特色产业链」「SELECTED」「平台产业链库」）。第三章（一）产业链结构 `ch1_structure_narrative` 只讲企业数、占比、核心环节与分布形态，严禁出现评分、全国排名或分母。引用地区统一用省/市/区三级全称（直辖市不写「市辖区」）。
   - **政策与第六章三小节终审**：
     - 政策脉络只写方向不写件数；`ch2_selected_policies` 保留国家层面 5 条 + 地方层面 5 条，每条 `core_summary` 60–100 字且句末不附「（来源：××网站）」。
     - 第六章（一）`ch6_industry_news`（≤12 条，须来自 `external_evidence` 并填 `evidence_id`）：聚焦行业级大事件，**排除单家企业动态**；叙事 100–180 字。
     - 第六章（二）`ch6_region_news`（≤10 条，须来自 `external_evidence` 并填 `evidence_id`）：优先本地（≥4 条，不足如实展示不编造）、对标地区（≥3 条）及全国标杆，非本地 ≤6 条；`core_summary` 须含「省市区三级全称+什么动作+什么时间+动作性质」。
     - 第六章（三）`ch5_selected_opinions`（≤12 条，来自 `ch5_opinions`）：仅选企业经营强相关正面动态（扩产/订单/新品/融资/合作/业绩增长/技术获批，严禁股价异动/质询/回购/减持/诉讼/问询/澄清/会议通知），同一企业最多 2 条、每条 ≤2 句。
   - **第五章六维结论**：`ch4_score_post_six_dims` 控制在 3 句以内，维度一律用全称（产业规模、优质企业、创新能力、融资能力、产业效益、成长能力）。
   - `deleted_sections` 中已标记删除的章节对应字段留空字符串 `""` 或空数组 `[]`。
3. **一次 `bash` 固定渲染**：
   ```bash
   python3 /mnt/skills/public/cecemate-region-industry-monitor/scripts/render_region.py <材料目录> /mnt/user-data/outputs/<区域><产业>产业发展监测报告.html --editorial /mnt/user-data/workspace/editorial.json --receipt-dir /mnt/user-data/workspace/render-<任务标识>
   ```
   - 若返回 `"status": "violations"`，直接按报错给出的字段定位修改 `editorial.json` 后重跑一次渲染，**不要写 `grep` 脚本排查**。
   - 拿到 `"status": "ready"` 后**立即进入第 4 步，禁止运行任何额外的 `bash` 文件检查命令**。
4. **一次 `present_files`**：严格使用参数名 `filepaths`，调用 `present_files(filepaths=["/mnt/user-data/outputs/<区域><产业>产业发展监测报告.html"])`，并用 2–3 句向用户交代数据截至日期与核心体量坐标。
