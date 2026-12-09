---
name: industry-insight-report
display_name: 产业洞察报告
description: 生成产业洞察报告/产业发展状况报告/区域产业报告（@ 触发词：产业洞察、产业报告、区域产业、行业发展状况、批量报告）。当需要为"某地区 + 某产业"生成产业发展状况的产业洞察报告（MD/HTML/DOCX/PDF）时使用。单报告模式：输入产业 code 与地区 code，按标准六阶段流水线生成数据与分析，再交 cecemate-format 渲染并校验交付物。批量编排暂缓，未启用。
---

# 产业洞察报告（单报告流水线）

对 `(region_code, industry_code)` 生成一份产业洞察报告：数据与分析由本技能产出，
**最终制品统一交给 `cecemate-format` 渲染**，交付 `<地区><产业>产业洞察报告` 的
`.md` / `.html` / `.docx` / `.pdf` 四件套。
数据**唯一来源为本地 CECE MCP**（NER/enterprise/industry，以及 policy/research/talent 明细，见 `references/mcp-command-map.md`）；
公网补充默认**关闭**（`--public-web true` 才允许，且只用于框架调研，不用于数字）。

## 一键执行（确定性流水线）

```bash
python scripts/run_report.py --industry-code XHICC011005 --region-code 310000 \
  [--industry-name 类脑智能] [--region-name 上海市] [--as-of YYYY-MM-DD] \
  [--out runs/<task_id>] [--fixture scripts/fixtures/sample_shanghai_brain.json] \
  [--public-web false] [--cecemate-render <cecemate-format/scripts/render.py>]
```

- 取数固定走本地 MCP（自动探测 `127.0.0.1` / `host.docker.internal`，端口 18906/18907/18908，明细服务 18912/18913/18914；可用 `MCP_HOST` 覆盖）；
- 离线开发/测试用 `--fixture` 载入样例数据包（不访问任何外部数据源）；
- 渲染器默认取同级技能 `../cecemate-format/scripts/render.py`，可用 `--cecemate-render` 或环境变量 `CECEMATE_FORMAT_RENDER` 覆盖。

### 本地 2026 栈内运行（agent bash）

本地 Gateway 以 LocalSandboxProvider 运行，bash 即容器内 shell；系统 `python` 没有 httpx，必须用网关 venv：

```bash
cd /app/skills/public/industry-insight-report
PYBIN=/app/backend/.venv/bin/python; [ -x "$PYBIN" ] || PYBIN=python3
$PYBIN scripts/run_report.py --industry-code 类脑智能 --region-code 310000 \
  --industry-name 类脑智能 --region-name 上海市 \
  --out /mnt/user-data/outputs/industry-insight-report
```

- 产物写入 `/mnt/user-data/outputs`（本地 sandbox 自动映射到线程目录）；
- PDF 由 cecemate-format 用 WeasyPrint 生成；镜像缺 WeasyPrint 时该格式降级，
  其余三件套照常交付并在 `artifact_gate.json.limitations` 中声明；
- `sandbox.allow_host_bash` 必须为 `true`，否则 agent 无法执行任何脚本。

## 阶段与门禁

| 阶段 | 动作 | 产物 | 门禁 |
| --- | --- | --- | --- |
| S0 需求拆解 | 实例化标准章节骨架（`references/report-structure.md`） | `spec.json` | 章节/数据需求/图表计划齐全 |
| S1 框架与重点方向 | 分类匹配 + `references/frameworks/industry_focus.json`（20 类 / 244 节点 / 节点专属关注）→ 每类 4–6 个重点分析方向 | `framework.json`（focus）、方法论 6.1 | 每章有框架；重点方向非空 |
| S2 取数 | `scripts/fetch_data_mcp.py`：本地 CECE MCP（NER 多体系解析 + industry 评分/画像/分类树/创新/融资/简介/区域对标/专利样本/政策正文/上市财务 + enterprise 企业榜与知产资质 + research/talent 明细）落 `raw_mcp/`，`normalize_mcp.py` 归一化并生成 CAGR、中位数、CR3/HHI 等派生统计。映射见 `references/mcp-command-map.md` | `raw_mcp/`、`data/*.json`、`data_manifest.json` | P0 数据集齐全或登记为数据限制 |
| S3 文稿与图表 | 模板事实段 + 分析段；**先生成 SVG 图表**；随后**文档与表格确认**。未获取到数据的章节直接跳过，不生成空标题或“数据暂缺”占位段 | `blocks.json`、`charts/*.svg`、`review.json` | review 通过（SVG 齐全/表头行宽/表格完整） |
| S4 内容归一 | `scripts/build_content.py`：blocks/spec/charts/manifest → 规范 `artifact/content.json` + `artifact/figures/*.svg` + `artifact/exemptions.json`（校验豁免片段，不进制品） | `artifact/` | 映射无未知 block；图表 SVG 齐全 |
| S3.5 数据校验 | 先用 cecemate 渲染规范 MD，再跑 `scripts/validate_data.py` 三层校验 + 文稿数字回溯（qual / 重点方向段按豁免片段剔除） | `<标题>.md`、`validation_report.json` | L1/L2 的 P0 与全部 L3 必须 pass |
| S5 制品与门禁 | `scripts/render_artifacts.py` 调 `cecemate-format/scripts/render.py content.json --out DIR --formats md,html,docx,pdf` | `<标题>.md/.html/.docx/.pdf`、`artifact_check.json`、`artifact_gate.json` | 四件套齐备且 `artifact_check.json` 无失败条目；仅缺可选引擎时降级 |

> 生成前先自检取数：`python scripts/check_mcp.py --industry <产业> --region <code>`（三服务连通 + 产业解析 + 评分/画像试取）。P0 数据集缺失不阻断（warnings）；制品转换全部走确定性脚本（content.json → cecemate），不让大模型重写制品。

## 制品分工

- 本技能**只**负责数据、统计、文稿、图表 SVG 与规范 `content.json`；不自己拼 HTML/PDF/DOCX。
- 标题编号、封面/页眉页脚、目录、图表落版、免责声明与品牌 Logo 全部由 cecemate-format 负责，
  因此 `content.json` 的标题**不写**“一、”“1.1”这类手写编号。
- 图表 SVG 必须是无脚本、无 `foreignObject`、无外链的静态 SVG（`charts_svg.py` 已满足）。

## 交互模式（agent 逐步执行）

按上表逐阶段执行：S1 读 `references/frameworks/registry.json` 选框架（2–4 个互补、数据可得优先）；
S3 写作遵循 `references/prompts.md` 的 P3/P4 卡片与 `references/report-structure.md` 的分析推理规范；
交付前过 `references/self-check-list.md`。数字只允许来自 `data/` 或校验器派生值（零幻觉硬门）。

## 边界

- 不做批量编排（未启用）；不做企业筛选；不直连外部 API、不接触密钥（凭据由 operator env 配置）。
- 产业解析跨 SELECTED/CSF/NSEI/GB/DE 五套体系；"SELECTED 无节点"不等于产业不存在（如"摩托车"在 CSF）。
- 取数**仅**走本地 MCP；MCP 不可用时先跑 `python scripts/check_mcp.py` 定位（服务/解析/试取）；离线用 `--fixture`。
- 空结果/报错视为数据限制，不等于"不存在"；缺口径明说，不推测填充。
