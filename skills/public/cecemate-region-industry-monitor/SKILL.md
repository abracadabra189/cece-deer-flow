---
name: cecemate-region-industry-monitor
display_name: 区域产业发展监测报告
display_description: 对指定区域、指定产业生成产业发展监测报告，覆盖产业政策、优质主体、重点环节与区域对标等分析内容，支持 HTML、Word 等多类交付物。
catalog_category: business_scenario
icon_path: /images/skills/region-industry-monitor.svg
example_queries:
  - 帮我生成一份广东省智能网联汽车产业发展监测报告，看看产业链关键环节的布局情况
  - 上海市集成电路产业，出一份产业发展监测报告，和全国主要城市对标，看在全国的位置
  - 请生成一份北京市大兴区生物医药产业的发展监测报告，重点关注产业政策与企业动向
reference_cases: []
starter_prompt: 生成一份[区域]的[产业]产业发展监测报告，重点关注产业政策、优质主体、重点环节与区域对标，输出 HTML 报告
starter_references: []
description: 撰写区域产业发展监测报告时使用。面向省、市、区县或园区，围绕单一产业，程序化采集平台数据并输出可直接报送的离线 HTML 报告。不适用于单家企业尽调与风险排查，不适用于纯政策查询或纯资讯检索。
version: 8.0.0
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

1. **并行一次 `read_file`（只读 2 个文件）**：同时读取 `<材料目录>/editorial_input.json` 与 `<材料目录>/editorial.template.json`（两者合计不到 16KB，已包含写全部判断句、政策与企业动向终审所需的全部数据与缺失模块清单）。仅在极少数需要核对某家企业个别原始字段时才用 `report_data.py view`。
2. **一次 `write_file`**：照 `editorial.template.json` 的键名，在**材料目录之外**的本线程工作区写出 `/mnt/user-data/workspace/editorial.json`，遵守以下硬纪律：
   - **五章结构、无附录、文上图下**：章节顺序为「一、区域产业概况 → 二、产业政策 → 三、产业活跃度监测 → 四、区域对标分析 → 五、重点企业动向」，不设摘要与结论章，各小节文字均由渲染器置于图表上方。
   - **正向/中性表述（G2）**：每段至少突出 1 处本地亮点或优势环节；形态用中性词，缺口只陈述数据。**严禁出现负面定性词与禁用词**：`偏弱`、`薄弱`、`最薄`、`偏薄`、`塔身薄`、`短板`、`存在显著不足`、`单极`、`独大`、`依赖型结构`、`错位`、`量质错位`、`建议`、`应当`、`应加快`、`举措`、`抓手`、`本期`、`本季度`、`本月`、`暂无数据`。
   - **术语与地区规范（G3 / 修改点 2、4、7）**：产业链分类体系首次必须写「行业洞察新华产业链」，后文可简写「新华产业链」（严禁出现「一级分段」「新华特色产业链」「SELECTED」「平台产业链库」）；评分/统计口径写「行业洞察平台」。**第一章（二）产业链结构**只讲企业数、占比、核心环节与分布形态，严禁出现评分、全国排名或分母。引用地区统一用省/市/区三级全称（直辖市不写「市辖区」）。
   - **政策与动向终审（修改点 21、22）**：政策脉络只写方向不写件数；`ch2_selected_policies` 保留国家层面 5 条 + 地方层面 5 条，每条 `core_summary` 60–100 字且句末不附「（来源：××网站）」。`ch5_selected_opinions` 保留 8–10 条与企业经营强相关的正面动态（扩产/订单/新品/融资/合作/业绩增长/技术获批，严禁股价异动/质询/回购/减持/诉讼/问询/澄清/会议通知），同一企业最多 2 条、每条 ≤2 句。
   - **第四章六维结论（修改点 18）**：`ch4_score_post_six_dims` 控制在 3 句以内，维度一律用全称（产业规模、优质企业、创新能力、融资能力、产业效益、成长能力）。
   - `deleted_sections` 中已标记删除的章节对应字段留空字符串 `""`，不编造外部定义、发展历程或官方产业规模。
3. **一次 `bash` 固定渲染**：
   ```bash
   python3 /mnt/skills/public/cecemate-region-industry-monitor/scripts/render_region.py <材料目录> /mnt/user-data/outputs/<区域><产业>产业发展监测报告.html --editorial /mnt/user-data/workspace/editorial.json --receipt-dir /mnt/user-data/workspace/render-<任务标识>
   ```
   - 若返回 `"status": "violations"`，直接按报错给出的字段定位修改 `editorial.json` 后重跑一次渲染，**不要写 `grep` 脚本排查**。
   - 拿到 `"status": "ready"` 后**立即进入第 4 步，禁止运行任何额外的 `bash` 文件检查命令**。
4. **一次 `present_files`**：严格使用参数名 `filepaths`，调用 `present_files(filepaths=["/mnt/user-data/outputs/<区域><产业>产业发展监测报告.html"])`，并用 2–3 句向用户交代数据截至日期与核心体量坐标。
