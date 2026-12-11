---
name: cecemate-industry-insight
display_name: 产业洞察报告
display_description: 对指定区域与产业生成产业洞察报告，覆盖产业政策、优质主体、重点环节与区域对标，统一输出 CeCeMate 规范的 MD、DOCX、HTML、PDF 四类制品。
catalog_category: business_scenario
icon_path: /images/skills/region-industry-monitor.svg
example_queries:
  - 帮我生成一份广东省智能网联汽车产业洞察报告
  - 上海市集成电路产业，出一份产业洞察报告，和全国主要城市对标
  - 请生成一份北京市大兴区生物医药产业洞察报告，重点关注产业政策与企业动向
reference_cases:
  - title: 上海市绿色能源产业洞察报告
    preview_image_path: /images/skills/industry-insight-case.png
    artifact_name: 上海市绿色能源产业洞察报告.docx
starter_prompt: 生成一份[区域]的[产业]产业洞察报告，重点关注产业政策、优质主体、重点环节与区域对标，输出 MD、DOCX、HTML、PDF
starter_references: []
description: 撰写区域产业洞察报告时使用。面向省、市、区县或园区，围绕单一产业，程序化采集本地行业洞察平台数据，确定性生成执行摘要、五章正文、结论与建议及方法论附录，并统一交付 CeCeMate 规范的 MD、DOCX、HTML、PDF。不适用于单家企业尽调与风险排查，不适用于纯政策查询或纯资讯检索。
version: 1.4.0
---

# 区域产业洞察报告

本技能把制品生成与图表、口径、词典、校验常量**完整移植到技能内部**（`vendor/`），
。内部渲染器
仍是 content.json → MD/HTML/DOCX/PDF 的唯一实现，**不维护第二套渲染路径**。
分析内容口径以
[补充分析契约](references/补充分析契约.md)。

## 输入与输出

- 输入：`region`（地区）、`industry`（产业）必填；`as_of`、`benchmark_regions`、
  `mode`（`full` / `quick`）可选；已明确编码时可直接给 `region_code` / `industry_code`。
- 输出：`<区域><产业>产业洞察报告.md / .html / .docx / .pdf`（标题命名，
  见 [输出命名](references/输出命名.md)），以及 `validation_report.json`、
  `artifact_check.json` 两份校验回执。

## 依赖与移植

| 依赖 | 位置 | 说明 |
| --- | --- | --- |
| 制品生成与品牌校验 | `vendor/cecemate-format/` | 渲染（MD/HTML/DOCX/PDF）、编号、命名、模板、Logo、brand-config 与 `check_*` 校验器，逐字节移植 |
| 图表、MCP 客户端、口径与词典、校验常量、主题、产业框架 | `vendor/industry-insight-report/` | `charts_svg.py`、`mcp_client.py`、`normalize_mcp.py`、`validate_data.py`、`assets/theme.json`、`references/frameworks/industry_focus.json` |
| 采集、分章材料、自检、禁用词 | 外部 `cecemate-region-industry-monitor/scripts` | 唯一保留的外部依赖，按需求不迁移其内部内容 |

- 移植副本保持原目录结构与原文件内容，`scripts/insight_paths.py` 统一解析这些路径；
- 任务规划与制品生成工具都在本技能内闭环：S6 直接调用
  `vendor/cecemate-format/scripts/render.py`，再由 `vendor/cecemate-format/scripts/check_artifact.py`
  与 `check_doc_required.py` / `check_web_required.py` / `check_pdf_required.py` 出具校验；
- 移植来源与差异见 [vendor/README.md](vendor/README.md)。

## 六个阶段

| 阶段 | 动作 | 产物 | 门禁 |
| --- | --- | --- | --- |
| S1 口径解析 | `region_collection.inspect_scope` 四层漏斗解析地区与产业 | `submit_args` 或候选清单 | 地区与产业均唯一命中；歧义/未命中必须向用户澄清，不自行假设 |
| S2 全量采集 | `region_collection.run_collection(..., dispatcher=LocalDispatcher)` 九阶段采集 + 补充取数任务清单批量执行（政策明细、专利样本、研报、龙头明细、区县—节点矩阵、同体量对标） | `取数记录.json`、`evidence/`、`fetch_tasks.json`、`分章材料/`、`chart_data/`、`缺项.json`、`policy_details.json`、`optional_data.json` | 根节点及 L2 下钻仍无数据时任务失败；可选服务缺失只登记问题 |
| S3 编辑稿 | 依据 `editorial.template.json` 与分章材料确定性生成判断句 | `editorial.json`、`editorial_meta.json` | 无外部事实；正文不含禁用词；删除小节对应字段留空 |
| S4 内容构建 | 材料 + 编辑稿 + 派生结构 → CeCeMate `content.json` 与 SVG 图形 | `content/content.json`、`content/figures/*.svg`、`content_plan.json` | 缺模块整节删除并顺延图表编号，绝不输出占位 |
| S5 校验 | 监测自检复核 + 内容结构 + 合规词 + 内部标识 + 数字回溯 | `validation_report.json` | 任一阻断项命中即失败，不出制品 |
| S6 制品渲染 | 内部 `vendor/cecemate-format/scripts/render.py --formats md,html,docx,pdf` + 品牌校验 | 四类制品、`artifact_check.json` | 全部格式生成且品牌校验通过为 `ok`；部分格式不可用为 `degraded`；无制品或校验失败为 `failed` |

## 一键执行

```bash
python scripts/run_insight.py \
  --region 上海市 --industry 集成电路 \
  [--as-of 2026-12-07] [--benchmark-regions 深圳市,苏州市] [--mode full|quick] \
  --out /mnt/user-data/outputs/cecemate-industry-insight
```

- 取数固定走 CECE MCP（可用 `MCP_HOST` 或 `--mcp-host`
  覆盖），六服务拓扑与别名映射见 [数据源与别名映射](references/数据源与别名映射.md)；
- 离线演练与测试用 `--fixture <夹具.json>`，不访问任何服务；
- `--skip-render` 只构建与校验；`--skip-brand-checks` 跳过内部品牌校验器（仅调试用）；
- `--renderer` 默认指向内部 `vendor/cecemate-format/scripts/render.py`；
- Gateway 镜像提供 WeasyPrint、Pango/HarfBuzz、Noto CJK 与 LibreOffice Writer/UNO，
  因此 PDF 和带目录 DOCX 可在容器内完整生成；宿主机缺少引擎时按降级规则交付。
- 退出码：`0` 成功（含降级交付）、`1` 失败、`2` 需要澄清口径。诊断信息在 stderr，
  结果路径在 stdout。

## 取数工具（Gateway 运行时）

与监测、周报技能同一模式，提供 stdio MCP 取数工具（`scripts/insight_gateway.py` +
`scripts/insight_tasks.py`）：一次提交、后台批量取数、完成后把材料发布到本线程工作区。

| 工具 | 作用 |
| --- | --- |
| `insight_resolve_scope(region, industry)` | 口径解析与候选澄清；未给已核实编码时必须先调用 |
| `insight_submit_collection(...)` | 提交后台批量取数任务，立即返回 `task_id` |
| `insight_status_collection(task_id)` | 查询状态（`running` / `completed` / `input_required` / `failed` / `cancelled`）并恢复中断的 worker |
| `insight_cancel_collection(task_id)` | 取消任务或返回终态结果 |

- 完成后材料发布到 `insight-<task_id>/`，回执的 `workspace_directory` 指向该目录；
- 口径需澄清时任务进入 `input_required`，按候选向用户澄清后重新提交；
- 任务清单、注册示例与降级口径见 [取数任务与工具](references/取数任务与工具.md)。

## 批量取数

补充取数先规划任务清单，再批量执行（`scripts/insight_fetch.py`）：

- 任务组：政策明细、专利名称样本（按年）、专利类型趋势、专利全窗口、产业详情、研报观点、
  龙头企业明细（企业 × 六类接口）、区县—节点矩阵（按区县）、同体量对标（候选企业数 +
  入选地区画像/创新/节点评分，分两批）；
- 并发：默认 4 路，`INSIGHT_FETCH_WORKERS` 可调（上限 16）；每个任务仍走线程安全、幂等的
  `QueryRunner`，按查询落盘到 `取数记录.json` 与 `evidence/`，重跑直接回放快照（断点续跑）；
- 清单：任务与逐任务状态写入 `fetch_tasks.json`；单任务失败只登记问题，不影响其余任务与主报告。

## 执行约束（控制上下文消耗）

采集、编辑稿、内容构建与校验都是确定性程序，不消耗模型 token；token 只花在
「工具回执 + 文件读取」上，因此必须守住下面几条：

- **不轮询**：`insight_submit_collection` 提交后立即结束当前轮次，等运行时唤醒；
  确需确认时最多调用一次 `insight_status_collection`；
- **只读回执摘要**：完成回执只含口径、规模摘要、材料清单、取数统计与问题计数，
  不要再去读 `collection_receipt.json`、`policy_details.json`、`optional_data.json`；
- **禁止探测材料与制品正文**：不得用 `read_file` / `bash` 读取 `work/`、`evidence/`、
  `content.json` 与四类制品正文（`报告数据.json` 单文件即 2.2 MB）；
- **固定后续步骤**：材料就绪后只跑下面一条命令完成构建、校验与渲染，不写自建脚本、
  不重算统计、不做额外检查；
- **交付只给结论**：给出制品路径 + 关键数字（企业数、评分、位次、表/图数、PDF 页数）
  与缺口说明，不复述正文。

材料就绪后的固定命令（`<材料目录>` 取回执里的 `workspace_directory`）：

```bash
python3 /mnt/skills/public/cecemate-industry-insight/scripts/run_insight.py \
  --region <地区> --industry <产业> --title "<报告标题>" \
  --work-dir <材料目录> --out /mnt/user-data/outputs/cecemate-industry-insight \
  --reuse-materials
```

## 内容纪律

- **结构固定**：执行摘要（摘要区，不占章节编号）→ 区域产业概况 → 产业政策 →
  产业活跃度监测 → 区域对标分析 → 重点企业动向 → 结论与建议 → 附录：方法论与数据口径；
  删除缺数据的小节后由渲染器自动顺延章节与图表编号。
- **增强分析块**：工作簿要求的分析（评分解读与同体量对标、产业范畴与定位、规模与结构、
  企业画像深化、创新、投融资、政策工具、结论建议、方法论）带私有标记
  `_enhanced_analysis`，**只豁免监测禁用词扫描**，数字回溯与来源校验照常生效。
- **正向/中性表述**：监测口径的正文每段至少突出 1 处本地亮点，缺口只陈述数据，不使用
  `偏弱 / 薄弱 / 短板 / 单极 / 错位 / 建议 / 应当 / 举措` 等禁用词（词表以监测技能为准）。
- **术语与地区规范**：产业链分类体系首次写「行业洞察新华产业链」，后文可简写
  「新华产业链」；评分口径写「行业洞察平台」；地区统一用省/市/区三级全称；正文不出现
  平台内部枚举值。
- **不出现内部标识**：制品里的正文、表格、图注与数据说明都不得出现技能名、工具英文名与
  运行环境名（如 `industry-insight-report`、`get_industry_*`、`MCP`、`weasyprint`），
  生成侧统一改写为中文业务口径，校验阶段按 `internal_name_leak` 兜底阻断；表格后也不得
  出现「左右滑动查看完整表格」一类版式提示。
- **对标口径**：对标地区必须同时满足同能级（同一 `contrast_type` / `contrast_range`）
  与同体量（按企业数对数比接近度选取 2—3 个），三张对标表使用同一组地区；
  不足 2 个同体量地区时回退到平台对标地区并如实披露体量差异。
- **不编造**：政策核心内容取政策详情摘要，舆情核心内容取事件摘要；无摘要时用
  采集字段拼结构化事实句，不引入外部来源；产业定位引用报告分析框架时明确标注
  「非官方产业分类」。
- **数据说明如实披露**：`data_note` 里写明缺项模块、取数问题与可选补充缺口，
  这部分不参与禁用词扫描。

## 降级

- 可选服务（knowledge / entity / finance）不可用：对应模块按缺项删除，其余章节照常生成；
- 可选补充数据（专利样本、研报、龙头明细、区县—节点矩阵、同体量对标）缺失：
  对应分析整段省略或按平台既有字段降级，缺口写入 `data_note`，绝不推测填充；
- 内部渲染器不支持某格式或缺少引擎（如 WeasyPrint）：该格式记为不可用并降级交付，
  不重跑、不伪造；
- 详见 [降级规则](references/降级规则.md)。

## 边界

- 不做单家企业尽调、不做批量编排、不直连外部 API、不接触密钥；
- 数字只允许来自采集材料或校验器派生值（零幻觉硬门）；
- 空结果/报错视为数据限制，不等于「不存在」；缺口径明说，不推测填充。

## 参考

按需读取，不要一次性全读；首轮只读本文件即可开工。

| 文档 | 何时读 |
| --- | --- |
| [取数任务与工具](references/取数任务与工具.md) | 需要走 MCP 取数工具、查任务组或注册配置时 |
| [数据源与别名映射](references/数据源与别名映射.md) | 取数报错、需要确认服务拓扑或工具别名时 |
| [口径与区域对标规则](references/口径与区域对标.md) | 调整对标地区或口径算法时 |
| [报告内容逻辑](references/五章内容逻辑.md) | 调整章节结构、小节或图表时 |
| [补充分析契约](references/补充分析契约.md) | 增删工作簿要求的分析条目时 |
| [校验与门禁](references/校验与门禁.md) | 校验失败、需要定位阻断规则时 |
| [降级规则](references/降级规则.md) | 服务不可用或格式缺失需要降级交付时 |
| [输出命名](references/输出命名.md) | 改标题、输出目录或文件名时 |
