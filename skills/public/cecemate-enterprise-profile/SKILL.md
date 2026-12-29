---
name: cecemate-enterprise-profile
display_name: 企业画像速览
display_description: 面向投研初筛、LP 推介与对公客户背调，基于行业洞察中台生成单户企业全景画像报告，整合工商治理、股权人物、风险舆情、知产科创、财务供销与竞品融资对标，默认交付 Word 与 PDF。
catalog_category: business_scenario
icon_path: /images/skills/enterprise-profile.svg
example_queries:
  - 帮我做一份宇树科技的企业画像报告，看看工商、风险、知产和融资对标情况
  - 查一下宁德时代的企业全景画像，重点看股权实控、供应链集中度和核心风险
  - 给我出一份乐视网的极速企业画像速览，输出 Markdown 和 PDF
reference_cases: []
starter_prompt: 请对[企业名称]生成一份企业画像报告，整合基础工商、综合评分、控制权与核心人物版图、核心风险舆情、知识产权、财务供销与竞品融资对标，输出 Word 和 PDF 报告。
starter_references: []
description: 当用户要求对单家企业生成企业画像、企业画像速览、公司全貌背调、立项初筛画像或企业档案报告时使用本技能。支持标准全景版（默认）与极速速览版，通过后台持久任务统一采集行业洞察中台工商、综合评分、股权控制权、风险舆情、知产科创、财务主营、供应链、招投标与竞品融资数据，并经 CeCeMate 格式引擎交付 Word、PDF、Markdown 或 HTML 报告。不适用于多家企业周期性风险监测（使用企业风险监测报告）、用户上传财务三表深度造假排查（使用对公营销财务分析报告），或仅查询单项零散事实的常规问答。
version: 1.0.0
---

# 企业画像速览

面向投研项目初筛、LP 推介前准备、内部立项汇报与对公客户背调的单户企业结构化画像工具。全部取数严格限定在已部署的行业洞察中台 MCP 白名单内（禁用外部联网补数与模型记忆编造），由后台持久化任务自动完成主体消歧、并发采集、股东故障降级、异常股比屏蔽、风险先扫后钻与舆情情感纠偏，最终由固定渲染器对接 `cecemate-format` 统一输出 **Word（`.docx`）+ PDF（`.pdf`）**（按需支持 `md` / `html`）。**严禁绕过 `profile_*` 工具直接调用底层企业/舆情 MCP。**

## 第一轮：主体锚定并提交后台采集任务

1. **提取参数（能默认则默认，不打断用户）**：
   - `company_name`：目标企业名称或简称（必填；缺失时先追问一句）。
   - `depth`：默认 `"standard"`（标准全景版，含财务/主营构成、供应链集中度、招投标、竞品融资对标、信用评级、对外投资、招聘与资质荣誉）；仅当用户明确要求“极速版 / 一页纸速览 / quick”时传 `"quick"`。
   - `output_formats`：默认 `"docx,pdf"`；用户明确指定 Markdown 传 `"md"`，同时要 Markdown 与 Word/PDF 传 `"md,docx,pdf"`，要网页版传 `"html"`。
2. **先调 `profile_resolve_scope(company_name)` 锚定唯一主体**（除非已持有已核验的全称 + 统一社会信用代码）：
   - `status == "unique"`：直接使用返回的 `submit_args`（`company_name`、`credit_code`）进入第 3 步。
   - `status == "ambiguous"`：调用 `ask_clarification` 展示返回的可读中文候选列表供用户点选，**严禁要求用户手填统一社会信用代码**。
   - `status == "not_found"`：换更标准的简称重试一次；仍未命中则温和告知并请用户核对企业名称。
3. **调一次 `profile_submit_collection(...)`**：传入 `company_name`、`credit_code`、`depth`、`output_formats`。
4. **立即结束本轮**：简短告知用户采集任务已受理（主体名称、深度模式与交付格式），等待后台完成后自动唤醒同一会话（不轮询进度、不重复提交）。若 `profile_*` 工具不可用，直接告知“企业画像采集服务当前不可用”并结束，严禁回退直接散调底层 MCP。

## 第二轮：唤醒后固定 4 步成稿交付

收到 `enterprise-profile-collection` 完成回执后，从 `workspace_directory` 定位只读材料目录（记为 `<材料目录>`），从 `task_slug` 与 `output_formats` 读取本次渲染参数：

1. **并行只读 2 个文件**：用并行 `read_file` 读取 `<材料目录>/editorial_input.json`（≤16KB 紧凑事实包）与 `<材料目录>/editorial.template.json`。**严禁**读取 `profile_data.json`、`取数记录.json`、`scripts/` 源码或用 `bash` 探测目录。
2. **一次 `write_file` 撰写 `/mnt/user-data/workspace/editorial.json`**（严格保持模板 9 个键名）：
   - 所有数字、信用代码、比例、风险红线计数、知产明细、财务/供应链/竞品对比表均由程序确定性渲染，你只负责高密度客观研判：
     - `overall_positioning` / `closing_conclusion`：清晰概括赛道、阶段与核心特征，**必须明确写明「仅供初步筛查，不可直接作为投资或授信决策依据」**。
     - `risk_and_scope_alert` / `risk_commentary`：先陈述已查明的重大风险或重要负面线索，再简述数据边界；命中任意红线时严禁给「无风险 / 风险极低」结论；未下钻全量明细的维度不得凭计数定性。
     - `one_sentence_profile` / `basic_commentary` / `ownership_commentary` / `ip_commentary` / `business_commentary`：严格复用 `editorial_input.json` 中的原值数字（禁止四舍五入、禁止自算间接持股、禁止引用已屏蔽的实控人 100% 异常占位股比）。
   - **纯业务语言纪律**：严禁出现任何 MCP 工具名、服务名、IP/端口、JSON 字段名、`SKILL.md`、版本代号、裸 URL 链接、Markdown 标题/代码块符号、未替换占位符及越权审批承诺词（如“批准授信 / 可直接投资 / 保证收益”）。
3. **一次 `bash` 运行门禁校验与 `cecemate-format` 渲染**：
   ```bash
   python3 /mnt/skills/public/cecemate-enterprise-profile/scripts/render_profile.py <材料目录> --out-dir /mnt/user-data/outputs --editorial /mnt/user-data/workspace/editorial.json --formats <output_formats> --receipt-dir /mnt/user-data/workspace/render-<task_slug>
   ```
   - 若返回 `"status": "violations"`，按报错中的 `field` 精准修改 `/mnt/user-data/workspace/editorial.json` 后重跑一次，禁止运行额外探测命令。
4. **立即交付**：收到 `"status": "ready"` 后，立即调用 `present_files(filepaths=receipt["files"])` 交付全部成品文件，随后用 3–5 行中文向用户汇报：主体基本信息与综合评分、核心风险与舆情核查结果、最关键的经营/资本亮点及数据边界说明。
