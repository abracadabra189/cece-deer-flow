# 产业洞察报告批量生成流水线 — 实施方案

- 状态：**已实现（单报告模式）**；批量编排按评审结论暂缓
- 日期：2026-11-20（方案）/ 2026-11-26（实现状态更新）
- 实现：`skills/public/industry-insight-report/`；用户文档：`docs/guide/industry-insight-report.md`

## 1. 需求拆解

原子任务 = (地区, 产业, 数据截至日)；每个任务产出同一套章节骨架（对齐样张）：
任务层（manifest）→ 规格层（spec.json）→ 框架层（framework.json）→ 数据层（data/）→ 文稿层（report.md）
→ 校验层（validation_report.json）→ 渲染层（report.html）→ 检查层（check_report.json）→ 交付层（report.pdf）。

## 2. 集成点

新建 public skill（工作流 + 确定性脚本），复用 `cece-hydc-data`（历史通道）、`consulting-analysis`（框架/写作规范）、
`chart-visualization`（AntV 补充，不进 PDF 链路）、`cece-enterprise-risk-report`（references/断点续跑工程先例）。

## 3. 流程控制

```
S0 需求拆解 → S1 框架选择 → S2 取数 → S3 文稿 → S3.5 校验(硬门)
→ S4 HTML 渲染 → S4.5 HTML 检查(硬门) → S5 PDF → 汇总
```
- `progress.json` 断点续跑；每阶段重试 ≤2；失败降级（图表→表格、PDF→HTML、P0 缺失→limitation）；
- 门禁：L1/L2 数据错误与 L3 文稿数字未命中阻断；P0 数据集缺失按数据限制降级（warnings）；
- run 目录契约：`spec.json / framework.json / data/ / data_manifest.json / validation_report.json / narrative/ /
  report.md / blocks.json / charts/ / report.html / check_report.json / report.pdf / pdf_check.json / logs/`。

## 4. 阶段设计

- **S0 需求拆解**：标准章节骨架实例化（五章 + 摘要/方法论/结论/附录），数据需求与图表计划；
- **S1 框架选择**：按产业分类匹配框架库（20 类 / 15 框架 / 3 组合规则），2–4 个互补框架，章→框架映射；
- **S2 取数**：本地 CECE MCP（NER 多体系解析 + industry 8 工具 + enterprise 企业榜），归一化为 15 类数据集；
  HYDC 为 `--source hydc` 历史通道；`--fixture` 离线；
- **S3 文稿**：模板事实段（槽位插值）+ 分析段（What-Why-SoWhat；无 LLM 时规则化回退）；
- **S3.5 校验**：L1 schema / L2 一致性（分项和、占比、单调、子集、单位、日期）/ L3 数字回溯（派生值白名单）；
- **S4 渲染**：11 类 SVG 图表 + A4 分页 HTML（封面/页眉页脚/封底、表格跨页重复表头、单文件自包含）；
- **S4.5 检查**：静态 lint + Playwright 无头溢出度量；
- **S5 PDF**：Playwright 优先、WeasyPrint 回退，页数/页眉校验（2026 镜像内置 WeasyPrint + Noto CJK）。

## 5. 报告样例规范

封面（logo/报告名/主题/章节导航/免责句）、页眉（左 logo+平台名，右"产业洞察报告"）、页脚页码；
正文五章（产业评分/图谱/企业画像/产业创新/产业发展）+ 执行摘要、方法论与数据口径、结论与建议、附录（指标定义/图表索引）；
每图每表"截至 + 数据来源"；表格跨页重复表头、数值右对齐千分位；分析"观察→归因→含义"三段，事实与推断分离。

## 6. 图表与校验规则

图表：评分条、雷达、产业链树、分组柱、金字塔、环图、条形、堆叠柱、双轴、折线、气泡矩阵（内置 SVG，离线打印稳定）。
校验：三层 + 派生值白名单；附录图号序列豁免；精选子集占比门控；P0 缺失降级。

## 7. Prompt 卡片

P0 需求实例化 / P1 需求拆解 / P2 框架选择 / P2b 框架联网调研（默认关）/ P3 章节分析段 / P4 摘要结论 / P5 失败修复；
无 LLM 时规则化回退，保证离线可跑且 L3 必过。

## 8. 测试与验收

离线 9 用例（校验正反例、分页/表头、11 渲染器、fixture E2E + 幂等）；真实数据环境验证（HYDC 13 页、
MCP 上海 16 页、MCP 重庆摩托车 15 页，validation 0 失败、PDF 页数=HTML 页数）。

## 9. 部署

- 2026 本地栈：`extensions_config.json` 10 个 CECE MCP（host.docker.internal），`sandbox.allow_host_bash: true`，
  容器内用 `/app/backend/.venv/bin/python`，镜像内置 WeasyPrint + Noto CJK；
- dev172 基线：overlay 策略段 + README 流水线章节；公网补充默认关闭。

## 10. 开放项

批量编排（manifest/并发/汇总，契约已预留）、MCP 展示点补齐（ent_structure/fin_index/专利细分/融资轮次）、
前端 @ picker 复验、Next.js 安全升级。