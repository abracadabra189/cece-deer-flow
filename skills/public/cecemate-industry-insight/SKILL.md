---
name: cecemate-industry-insight
display_name: 区域产业洞察报告（CeCeMate 交付）
display_description: 对指定区域与产业生成产业发展监测报告，覆盖产业政策、优质主体、重点环节与区域对标，统一输出 CeCeMate 规范的 MD、DOCX、HTML、PDF 四类制品。
catalog_category: business_scenario
icon_path: /images/skills/region-industry-monitor.svg
example_queries:
  - 帮我生成一份广东省智能网联汽车产业发展监测报告，输出 Word 和 PDF
  - 上海市集成电路产业，出一份产业发展监测报告，和全国主要城市对标，要 Markdown 和网页版
  - 请生成一份北京市大兴区生物医药产业的发展监测报告，重点关注产业政策与企业动向
reference_cases: []
starter_prompt: 生成一份[区域]的[产业]产业发展监测报告，重点关注产业政策、优质主体、重点环节与区域对标，输出 MD、DOCX、HTML、PDF
starter_references: []
description: 撰写区域产业洞察/产业发展监测报告时使用。面向省、市、区县或园区，围绕单一产业，程序化采集本地行业洞察平台数据，确定性生成五章正文，并统一交付 CeCeMate 规范的 MD、DOCX、HTML、PDF。不适用于单家企业尽调与风险排查，不适用于纯政策查询或纯资讯检索。
version: 1.0.0
---

# 区域产业洞察报告（CeCeMate 交付）

本技能是 `cecemate-region-industry-monitor`（内容生成逻辑）与 `industry-insight-report`
（数据处理与校验纪律）的推荐组合：采集、分章材料与自检复用监测技能，数字回溯与
图表复用产业洞察技能，制品统一交给 `cecemate-format` 渲染，**不再维护第二套
HTML/DOCX/PDF 渲染器**。

## 输入与输出

- 输入：`region`（地区）、`industry`（产业）必填；`as_of`、`benchmark_regions`、
  `mode`（`full` / `quick`）可选；已明确编码时可直接给 `region_code` / `industry_code`。
- 输出：`<区域><产业>产业发展监测报告.md / .html / .docx / .pdf`（标题命名，
  见 [输出命名](references/输出命名.md)），以及 `validation_report.json`、
  `artifact_check.json` 两份校验回执。

## 六个阶段

| 阶段 | 动作 | 产物 | 门禁 |
| --- | --- | --- | --- |
| S1 口径解析 | `region_collection.inspect_scope` 四层漏斗解析地区与产业 | `submit_args` 或候选清单 | 地区与产业均唯一命中；歧义/未命中必须向用户澄清，不自行假设 |
| S2 全量采集 | `region_collection.run_collection(..., dispatcher=LocalDispatcher)` 九阶段采集 + 政策明细补充 | `取数记录.json`、`evidence/`、`分章材料/`、`chart_data/`、`缺项.json`、`policy_details.json` | 根节点及 L2 下钻仍无数据时任务失败；可选服务缺失只登记问题 |
| S3 编辑稿 | 依据 `editorial.template.json` 与分章材料确定性生成判断句 | `editorial.json`、`editorial_meta.json` | 无外部事实；正文不含禁用词；删除小节对应字段留空 |
| S4 内容构建 | 材料 + 编辑稿 → CeCeMate `content.json` 与 SVG 图形 | `content/content.json`、`content/figures/*.svg`、`content_plan.json` | 缺模块整节删除并顺延图表编号，绝不输出占位 |
| S5 校验 | 监测自检复核 + 内容结构 + 合规词 + 数字回溯 | `validation_report.json` | 任一阻断项命中即失败，不出制品 |
| S6 制品渲染 | 兄弟技能 `render.py --formats md,html,docx,pdf` + 品牌校验 | 四类制品、`artifact_check.json` | 全部格式生成且品牌校验通过为 `ok`；部分格式不可用为 `degraded`；无制品或校验失败为 `failed` |

## 一键执行

```bash
python scripts/run_insight.py \
  --region 上海市 --industry 集成电路 \
  [--as-of 2026-12-07] [--benchmark-regions 深圳市,苏州市] [--mode full|quick] \
  --out /mnt/user-data/outputs/cecemate-industry-insight
```

- 取数固定走本地 CECE MCP（自动探测 `127.0.0.1` / `host.docker.internal`，可用 `MCP_HOST`
  或 `--mcp-host` 覆盖），别名与端口映射见 [数据源与别名映射](references/数据源与别名映射.md)；
- 离线演练与测试用 `--fixture <夹具.json>`，不访问任何服务；
- `--skip-render` 只构建与校验；`--skip-brand-checks` 跳过兄弟技能品牌校验器（仅调试用）；
- Gateway 镜像提供 WeasyPrint、Pango/HarfBuzz、Noto CJK 与 LibreOffice Writer/UNO，
  因此 PDF 和带目录 DOCX 可在容器内完整生成；宿主机缺少引擎时按降级规则交付。
- 退出码：`0` 成功（含降级交付）、`1` 失败、`2` 需要澄清口径。诊断信息在 stderr，
  结果路径在 stdout。

### 本地 2026 栈内运行（agent bash）

```bash
cd /app/skills/public/cecemate-industry-insight
PYBIN=/app/backend/.venv/bin/python; [ -x "$PYBIN" ] || PYBIN=python3
$PYBIN scripts/run_insight.py --region 上海市 --industry 集成电路 \
  --out /mnt/user-data/outputs/cecemate-industry-insight
```

## 内容纪律

- **五章结构、无附录、文上图下**：区域产业概况 → 产业政策 → 产业活跃度监测 →
  区域对标分析 → 重点企业动向；删除缺数据的小节后由渲染器自动顺延章节与图表编号。
- **正向/中性表述**：每段至少突出 1 处本地亮点；缺口只陈述数据，不使用
  `偏弱 / 薄弱 / 短板 / 单极 / 错位 / 建议 / 应当 / 举措` 等禁用词（词表以监测技能为准）。
- **术语与地区规范**：产业链分类体系首次写「行业洞察新华产业链」，后文可简写
  「新华产业链」；评分口径写「行业洞察平台」；地区统一用省/市/区三级全称。
- **不编造**：政策核心内容取政策详情摘要，舆情核心内容取事件摘要；无摘要时用
  采集字段拼结构化事实句，不引入外部来源。
- **数据说明如实披露**：`data_note` 里写明缺项模块与取数问题，这部分不参与禁用词扫描。

## 降级

- 可选服务（news / policy / research）不可用：对应模块按缺项删除，其余章节照常生成；
- 兄弟渲染器不支持某格式或缺少引擎（如 WeasyPrint）：该格式记为不可用并降级交付，
  不重跑、不伪造；
- 详见 [降级规则](references/降级规则.md)。

## 边界

- 不做单家企业尽调、不做批量编排、不直连外部 API、不接触密钥；
- 数字只允许来自采集材料或校验器派生值（零幻觉硬门）；
- 空结果/报错视为数据限制，不等于「不存在」；缺口径明说，不推测填充。

## 参考

- [数据源与别名映射](references/数据源与别名映射.md)
- [口径与区域对标规则](references/口径与区域对标.md)
- [五章内容逻辑](references/五章内容逻辑.md)
- [校验与门禁](references/校验与门禁.md)
- [降级规则](references/降级规则.md)
- [输出命名](references/输出命名.md)
