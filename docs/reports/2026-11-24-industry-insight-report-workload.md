# 产业洞察报告功能 — 工作量说明（工时填报用）

- 日期：2026-11-26（2026-11-24 版重建）
- 范围：`skills/public/industry-insight-report/` 全量交付（方案、代码、测试、部署集成、文档）
- 说明：工时按"独立完成该交付物"的等效投入估算，并附日历填报口径。

## 一、功能说明

对 `(地区, 产业)` 自动生成产业发展状况报告，输出 `report.md → 分页 report.html → report.pdf`，面向批量交付设计，当前启用单报告模式。

| 项 | 内容 |
| --- | --- |
| 输入 | 产业 code（或中文名，自动跨体系解析）、地区行政区划 code；可选 as-of、数据源、输出目录 |
| 输出 | report.md / report.html（A4 分页、封面页眉页脚、内联 SVG）/ report.pdf；validation_report.json、check_report.json、progress.json、data/、charts/ |
| 数据源 | 默认本地 CECE MCP（NER/enterprise/industry，每报告约 10 次调用）；HYDC 为历史通道（本地停用）；支持 --fixture |
| 版式 | A4 210×297mm；正文五章 + 摘要/方法论/结论/附录；每图每表"截至 + 数据来源" |

### 流水线 S0–S5
S0 需求拆解 → S1 框架匹配 → S2 MCP 取数与归一化 → S3 文稿（事实段+分析段）→ S3.5 三层数据校验（硬门）
→ S4 11 类 SVG 图表 + 分页 HTML → S4.5 HTML 检查（静态+无头）→ S5 PDF（Playwright/WeasyPrint）。

### 质量特性
零幻觉硬门（文稿数字回溯）、断点续跑/幂等、优雅降级（图表→表格、无引擎→HTML、平台不直出→limitation）、
多体系产业解析（SELECTED→CSF→NSEI→GB→DE，兄弟节点并入融资/企业榜）。

## 二、方案设计

- 承载：public skill（工作流 + 确定性脚本），不进 core；
- 框架库：20 个产业分类 / 15 个分析框架 / 3 条组合规则（含来源引用与数据可得性降级）；
- 报告规范：封面/页眉页脚/封底（mm 级）、五章 + 三增强章、表格跨页重复表头、"观察→归因→含义"三段；
- 校验：L1 schema / L2 一致性 / L3 文稿数字回溯；HTML 无头溢出度量；PDF 页数一致性；
- 数据源抽象：统一 data/*.json schema，HYDC 与 MCP 各自归一化，下游渲染不变。

## 三、实现代码

- 技能 32+ 文件：Python 13 个（约 2,600 行）、Node 1 个 118 行、Markdown 10 篇、JSON/资产 6 个；
- 测试 4 个文件（9 用例，约 200 行）；
- 模块：run_report（编排）、mcp_client、fetch_data_mcp、normalize_mcp、validate_data、charts_svg、render_charts、
  build_html、check_html、make_pdf、llm_client、fetch_data.mjs、normalize_data。

## 四、评估与测试

| 场景 | 结果 |
| --- | --- |
| 离线单测 | 9/9 passed（含无头溢出） |
| fixture 全链路 | 19 页 / 15 图 / 双门禁通过 |
| 真实 HYDC | 13 页 / 11 图 / PDF 13 页 |
| 真实 MCP（上海类脑） | 15 数据集 / 16 页 / 9 图 / validation 0 失败 / PDF 16 页 |
| 真实 MCP（重庆摩托车） | 15 数据集 / 15 页 / 9 图 / PDF 15 页 |
| 2026 容器内 | S0–S5 全 passed，WeasyPrint PDF 15 页 |

修复缺陷（节选）：树图 px→mm、装箱常量、表行高、WeasyPrint 页数、NER/评分/专利字段、容器 venv/MCP host、
双 Gateway SQLite 冲突、HYDC schema 校准、多体系产业解析缺失（摩托车 CSF）。

## 五、工作量明细（等效投入）

| 阶段 | 任务 | 工时(h) |
| --- | --- | --- |
| 一、需求与方案设计 | 需求拆解/框架调研/样例规范/流水线/HTML 规则 | 34 |
| 二、取数与文稿实现 | 骨架/MCP/HYDC/校验/文稿 | 41 |
| 三、渲染实现 | 图表/分页 HTML/检查/PDF/资产 | 30 |
| 四、测试与评估 | 单测/fixture/live×2/无头回归 | 22 |
| 五、部署与集成 | dev172/凭据/MCP 部署/2026 重建/调用链排障/前端 | 20 |
| 六、文档与交付 | 指南/MCP 映射/工作说明 | 5 |
| **合计** | | **152 h ≈ 19 人日** |

### 按日填报（若必须填日期）
11-20 至 11-24，每天 8 h，合计 40 h（AI 辅助压缩的日历口径）。152 h 为等效工作量，两者不重复填报；
若组织允许按任务量申报，建议采用明细表。

## 六、交付物清单

| 类别 | 路径 |
| --- | --- |
| 技能 | `skills/public/industry-insight-report/`（SKILL.md、references、scripts、assets、fixtures） |
| 测试 | `tests/skills/industry-insight-report/` |
| 方案 | `docs/plans/2026-11-20-industry-insight-report-pipeline.md` |
| 指南 | `docs/guide/industry-insight-report.md` |
| 部署配置 | `deploy/cece-harness-dev172/`；根 config.yaml / extensions_config.json / docker-compose.yaml / backend/Dockerfile |

## 七、后续可选（未计入）
批量编排、MCP 展示点补齐（ent_structure/fin_index/专利细分/融资轮次）、前端 @ picker 复验、Next.js 安全升级。