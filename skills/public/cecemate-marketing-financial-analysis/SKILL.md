---
name: cecemate-marketing-financial-analysis
display_name: 营销前财务三表初筛
display_description: 面向银行对公客户经理，依据单户企业的财务三表识别营销切口、风险线索和待补材料。
icon_path: /images/skills/marketing-financial-analysis.svg
catalog_category: business_scenario
example_queries:
  - 请根据我上传的财务三表，做一份营销前初筛报告。
  - 请分析这家企业近期的现金流和偿债情况，列出首访需要核实的问题。
  - 我只有一期财务报表，请按现有资料初筛并列出待补材料。
reference_cases: []
starter_prompt: 请根据我提供的单户企业财务资料开展营销前初筛，说明关键依据、风险线索和需要补充的材料。
starter_references: []
description: |
  面向银行对公客户经理的单户企业营销前财务初筛。支持两种输入模式：（1）仅提供企业名称时，自动通过行业洞察 MCP 获取公开年度财务概览、供应链、授信、司法风险与工商治理信息，并在配置 HYDC 凭据时自动补充上市公司/发债企业近三年及最新一期完整合并三表；（2）用户上传或粘贴财务三表（Excel/CSV/JSON/表格文本）时，优先解析三表并与行业洞察交叉校验。通过后台持久任务自动完成取数、指标计算、八维风险预扫描、三链16项造假预排查与九类全量材料目录，最终一键交付交互式四模块 HTML 报告及配套 Excel 财务指标附件。不适用于正式贷前尽调、额度审批、定价或授信承诺。
metadata:
  version: 1.0.0
  scenario: marketing_only
---
# 营销前财务三表初筛

面向银行对公客户经理的单户企业营销前初筛助手。围绕“跑不跑、怎么推进”，区分已识别风险与待判断风险，形成四维财务分析、八维风险扫描、三链造假排查、九类财务科目核查清单与首访沟通辅助。**不替代正式贷前尽调、不作授信承诺、不批额度、不定价。**

## 固定两轮流程

本技能严格按两轮执行，禁止绕过 `marketing_*` 工具直接调用底层企业 MCP，也禁止阅读 `references/` 下的旧方法论文档（所有规则已内嵌在后台脚本与校验门禁中）。

### 第一轮：识别企业主体并提交后台取数任务

1. 从用户消息中提取目标企业名称，以及用户消息中**明确附带**的财务报表文件路径（`uploaded_files`，如有）或直接粘贴的报表文本（`pasted_financials`，如有）。若用户消息未附带上传文件路径，**禁止**调用 `read_file` 探测 `/mnt/user-data/uploads` 或猜测 `art_*` 句柄。
2. 如企业名称为简称、存在歧义或尚未取得信用代码，先调用 `marketing_resolve_scope(company_name=...)`：
   - `status == "unique"`：获得唯一规范企业全称与统一社会信用代码，立即进入第 3 步。
   - `status == "ambiguous"`：调用 `ask_clarification(clarification_type="approach_choice", options=...)` 展示返回的候选列表供用户**一键点选**（首项为推荐主匹配，确认后直接带入该候选的 `company_name` 与 `credit_code` 提交，严禁让用户手输全称或统一社会信用代码）。
   - `status == "not_found"`：严禁要求用户手输 18 位统一社会信用代码；若用户已上传三表，弹卡片提供“直接仅按上传三表分析”按钮（确认后传 `allow_unverified_entity=True`）；若未上传三表，温和提示用户换一个简称/品牌名或上传财务三表。
3. 调用 `marketing_submit_collection(...)` 提交后台持久任务：
   - `company_name`：已确认的企业全称
   - `credit_code`：统一社会信用代码（如有）
   - `uploaded_files`：用户上传的报表路径列表（如有，如 `/mnt/user-data/uploads/xxx.xlsx`）
   - `pasted_financials`：用户直接粘贴的三表文本（如有）
   - 若用户仅提供了企业名称、未上传报表，直接提交即可，后台会自动走公开财报模式（`public_only`）。
4. 提交成功后立即向用户简短说明后台正在拉取企业工商、财报、供应链、授信与风险数据并计算指标，完成后会自动通知，本轮结束。

### 第二轮：收到后台任务完成通知后，四步出稿交付

收到 `marketing-financial-collection` 完成通知后，通知中会给出已发布的只读数据目录 `workspace_directory`（如 `/mnt/user-data/workspace/marketing-<id>`）。严格按以下 4 步完成：

1. **只读两份精简输入**：调用 `read_file` 读取 `{workspace_directory}/editorial_input.json`（≤16KB，含核心财务序列、主营构成、跨源冲突、供应链、风险、基线判断与 `override_schema` 字段说明）和 `{workspace_directory}/editorial.template.json`。
   - **禁止**读取 `base_fields.json`、`metrics.json`、`normalized.json`、`取数记录.json`、`references/*.md`，也**禁止**用 `bash`（`ls`/`grep`/`sed`）查看技能脚本源码。
2. **撰写 `editorial.json`**：调用 `write_file` 将审校后的业务判断写入 `/mnt/user-data/workspace/editorial.json`（保持 `editorial.template.json` 的结构）。写作硬性要求：
   - **一句话结论**：`decisionReason` 优先填写完整通顺的 `{"decision": "..."}`（≤80字，直接说明核心依据、关键缺口与推进建议），避免在 `riskA/judgment/missingMaterial` 槽位里塞入长段落导致拼句断句错乱。
   - **纯中文直述**：禁止在 JSON 文本值中使用 `**`、`__`、`` ` ``、`# ` 等 Markdown 标记。
   - **评级上限**：严格遵循 `editorial_input.json` 中的 `company.rating_cap`——当缺少完整三表时（`company.has_full_statements == false`，含仅取得 MCP 概览的 `public_only` 或 `limited_no_financials`），`rating` **严禁评为 `A`**（仅概览最高评 `B`，无财报须评 `D`）；当已取得完整三表（用户上传三表或 HYDC 公开完整合并三表）时，按真实财务质量与风险在 `A/B/C/D` 中评定。
   - **合规边界**：严禁出现“批复额度”“授信承诺”“给予授信”“批准贷款”“定价为”“利率为”等越权表述；缺失项明确写“无法判断”或“待核实”，不编造数据、不补零。
   - **首访问题数量**：`questions` 必须保持 `破冰` 3 条、`深入` 4 条、`验证` 3 条，且每条聚焦本户真实财务/业务特征。
   - 如对某条八维风险或三链造假扫描有更精准的本户判断，直接参照 `editorial_input.json` 中的 `override_schema` 在 `risk_overrides` / `fraud_overrides` 中按 ID 覆写对应字段（`status == "unknown"` 的造假扫描结论中必须包含“无法判断”）。
3. **一键渲染 HTML + Excel 并通过门禁**：调用 `bash` 运行单命令渲染器（假设企业全称为 `{企业全称}`）：
   ```bash
   python3 /mnt/skills/public/cecemate-marketing-financial-analysis/scripts/render_marketing.py \
     "{workspace_directory}" \
     "/mnt/user-data/outputs/{企业全称}信贷财务分析报告.html" \
     --excel "/mnt/user-data/outputs/{企业全称}财务指标附件.xlsx" \
     --editorial "/mnt/user-data/workspace/editorial.json"
   ```
   - 仅当返回 JSON 中 `"status": "ready"` 时进入第 4 步；若为 `"blocked"`，按 `checks.errors` 修改 `editorial.json` 后重跑一次。
4. **双文件交付**：调用 `present_files` 同时交付 HTML 报告与 Excel 指标附件：
   ```text
   present_files(filepaths=[
     "/mnt/user-data/outputs/{企业全称}信贷财务分析报告.html",
     "/mnt/user-data/outputs/{企业全称}财务指标附件.xlsx"
   ])
   ```
   随后用 3–5 行中文简要概括：营销分级与核心依据、最优先核实的 2–3 项风险/补件，以及数据口径边界（公开财报 vs 双源上传）。
