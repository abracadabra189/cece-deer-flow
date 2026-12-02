---
name: industry-insight-report
display_name: 产业洞察报告
description: 生成产业洞察报告/产业发展状况报告/区域产业报告（@ 触发词：产业洞察、产业报告、区域产业、行业发展状况、批量报告）。当需要为"某地区 + 某产业"生成产业发展状况的产业洞察报告（MD/分页HTML/PDF）时使用。单报告模式：输入产业 code 与地区 code，按标准六阶段流水线生成并校验交付物。批量编排暂缓，未启用。
---

# 产业洞察报告（单报告流水线）

对 `(region_code, industry_code)` 生成一份产业洞察报告：`<地区><产业>产业洞察报告.md` → 同名分页 `.html` → 同名 `.pdf`。
数据**唯一来源为本地 CECE MCP**（NER/enterprise/industry，以及 policy/research/talent 明细，见 `references/mcp-command-map.md`）；
公网补充默认**关闭**（`--public-web true` 才允许，且只用于框架调研，不用于数字）。

## 一键执行（确定性流水线）

```bash
python scripts/run_report.py --industry-code XHICC011005 --region-code 310000 \
  [--industry-name 类脑智能] [--region-name 上海市] [--as-of YYYY-MM-DD] \
  [--out runs/<task_id>] [--fixture scripts/fixtures/sample_shanghai_brain.json] \
  [--public-web false]
```

- 取数固定走本地 MCP（自动探测 `127.0.0.1` / `host.docker.internal`，端口 18906/18907/18908，明细服务 18912/18913/18914；可用 `MCP_HOST` 覆盖）；
- 离线开发/测试用 `--fixture` 载入样例数据包（不访问任何外部数据源）。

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
- 2026 网关镜像已内置 **WeasyPrint 70 + Pango/HarfBuzz + Noto CJK 字体**，S5 在容器内直接产出 PDF（无 Chromium，不需要）；
  宿主 CLI 环境用 Playwright/Chromium，两套引擎页数校验一致；
- `sandbox.allow_host_bash` 必须为 `true`，否则 agent 无法执行任何脚本。

## 阶段与门禁

| 阶段 | 动作 | 产物 | 门禁 |
| --- | --- | --- | --- |
| S0 需求拆解 | 实例化标准章节骨架（`references/report-structure.md`） | `spec.json` | 章节/数据需求/图表计划齐全 |
| S1 框架与重点方向 | 分类匹配 + `references/frameworks/industry_focus.json`（20 类 / 244 节点 / 节点专属关注）→ 每类 4–6 个重点分析方向 | `framework.json`（focus）、方法论 6.1 | 每章有框架；重点方向非空 |
| S2 取数 | `scripts/fetch_data_mcp.py`：本地 CECE MCP（NER 多体系解析 + industry 评分/画像/分类树/创新/融资/简介/区域对标/专利样本/政策正文/上市财务 + enterprise 企业榜与知产资质 + research/talent 明细）落 `raw_mcp/`，`normalize_mcp.py` 归一化并生成 CAGR、中位数、CR3/HHI 等派生统计。映射见 `references/mcp-command-map.md` | `raw_mcp/`、`data/*.json`、`data_manifest.json` | P0 数据集齐全或登记为数据限制 |
| S3 文稿与图表 | 模板事实段 + 分析段；**先生成 SVG 图表**并写入 MD 图片引用；随后**文档与表格确认**。未获取到数据的章节直接跳过，不生成空标题或“数据暂缺”占位段 | `<标题>.md`、`blocks.json`、`charts/`、`review.json` | review 通过（SVG 齐全/表头行宽/表格完整） |
| S3.5 数据校验 | `scripts/validate_data.py` 三层校验 + 文稿数字回溯（重点方向段按框架性文字豁免） | `validation_report.json` | L1/L2 的 P0 与全部 L3 必须 pass |
| S4 HTML | `scripts/build_html.py` 组装分页 HTML，直接内联 S3 的同一批 SVG（不重渲染） | `<标题>.html` | 遵循 `references/html-rules.md` |
| S4.5 HTML 检查 | `scripts/check_html.py` 静态 lint + 可选无头度量 | `check_report.json` | 溢出/外链/缺块 = 0 |
| S5 PDF | `scripts/make_pdf.py`（Playwright，回退 WeasyPrint） | `<标题>.pdf`、`pdf_check.json` | 页数与页眉校验通过；无引擎则降级交付 HTML |

> 生成前先自检取数：`python scripts/check_mcp.py --industry <产业> --region <code>`（三服务连通 + 产业解析 + 评分/画像试取）。P0 数据集缺失不阻断（warnings）；制品转换全部走确定性脚本（MD→HTML→PDF），不让大模型重写制品。

## 交互模式（agent 逐步执行）

按上表逐阶段执行：S1 读 `references/frameworks/registry.json` 选框架（2–4 个互补、数据可得优先）；
S3 写作遵循 `references/prompts.md` 的 P3/P4 卡片与 `references/report-structure.md` 的分析推理规范；
交付前过 `references/self-check-list.md`。数字只允许来自 `data/` 或校验器派生值（零幻觉硬门）。

## 边界

- 不做批量编排（未启用）；不做企业筛选；不直连外部 API、不接触密钥（凭据由 operator env 配置）。
- 产业解析跨 SELECTED/CSF/NSEI/GB/DE 五套体系；"SELECTED 无节点"不等于产业不存在（如"摩托车"在 CSF）。
- 取数**仅**走本地 MCP；MCP 不可用时先跑 `python scripts/check_mcp.py` 定位（服务/解析/试取）；离线用 `--fixture`。
- 空结果/报错视为数据限制，不等于"不存在"；缺口径明说，不推测填充。