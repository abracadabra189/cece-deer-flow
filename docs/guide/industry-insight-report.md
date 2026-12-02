# 产业洞察报告生成（industry-insight-report）

对"地区 × 产业"生成产业洞察报告：`<地区><产业>产业洞察报告.md` → 同名 `.html` → 同名 `.pdf`。
实现载体为技能 `skills/public/industry-insight-report/`；当前启用**单报告模式**，批量编排未启用。

## 数据源（默认本地 CECE MCP）

- 默认 `--source mcp`：本地 FastMCP 服务（源码 `D:\project\毅达投资MCP\参考实现\entity_MCP`），
  NER `:18906`、enterprise `:18907`、industry `:18908`（PEVC `:18910`、person `:18911`、talent `:18912`、
  policy `:18913`、research `:18914`、news `:18915`、park `:18916` 均已接入网关）；
  启动方式 `start_servers.bat` 或逐个 `python servers/<x>_server.py`；
  Gateway 侧在根 `extensions_config.json` 的 `mcpServers` 配置，URL 用 `host.docker.internal`（Docker 2026 栈可达宿主）；
  宿主机 CLI 流水线走 `fetch_data_mcp.py` 的自动探测（`127.0.0.1` 优先），与 Gateway 配置互不影响。
- **本地 2026 服务已停用 HYDC**：`extensions_config.json` 中 `cece-hydc-data` 为 `enabled=false`，
  `config.yaml` 的 lead_prompt_overlay 明确禁止 HYDC 查询；报告流水线默认 `--source mcp`，不回退 HYDC。
- **agent 执行条件**：本地 LocalSandbox 需 `sandbox.allow_host_bash: true`（当前已开启），否则 bash 工具不可用、
  技能只能被阅读不能执行；容器内须用 `/app/backend/.venv/bin/python`（系统 python 无 httpx）；产物写
  `/mnt/user-data/outputs`。2026 网关镜像已内置 WeasyPrint（含 Pango/HarfBuzz/Noto CJK），容器内可直接产出 PDF；
  宿主 CLI 使用 Playwright/Chromium，两套引擎均校验页数与页眉。
- `--fixture` 为离线样例包；流水线不再提供 HYDC 或公网数据回退。
- 每报告约 40 次 MCP 调用（NER 解析 + industry 主数据/区域对标/3 年专利样本/政策与正文 + enterprise 企业榜/知产/资质 + research/talent）；
  工具入参/出参见 `skills/public/industry-insight-report/references/mcp-command-map.md`。
- MCP 出参以中文键名为主（`产业编码`/`产业体系`/`评分维度明细` 等），归一化层同时兼容旧英文键名；
  分类树在 `链段序号` 为空时按“产业分类树”展示，不强行标注上/中/下游。

## 流程（2026-11-26 优化）

整体结构 → **重点分析方向** → 取数 → 文稿 + 图表 SVG + **文档/表格确认** → 数据校验 → 制品（HTML→PDF）。

- 重点分析方向：`references/frameworks/industry_focus.json`（20 个产业类型 × 4–6 个方向 + 244 个一级产业节点映射 + 重点节点专属关注），
  由公开产业研究（毕马威/中国软科学/医药工业协会/国家能源局/摩托车商会/工程院/国家数据局/信通院）归纳，运行时静态读取；
  S1 写入 `framework.json.focus`，方法论章 6.1 呈现。
- 图表：先生成 `charts/*.svg` 并写入 `<标题>.md` 图片引用；HTML 直接内联同一批 SVG，PDF 由引擎渲染（不重新生成图表）。
- 描述性统计：归一化阶段派生 CAGR、分位数/中位数、CR3/CR5、HHI、类型占比等 `stats` 指标，文稿按数据引用。
- 对标分析：调用 `get_industry_score_region_contrast`，按同一评分体系选取综合得分最接近的 3 个城市做六维横向对比（1.3 节）。
- 文本分析：产业概念/范畴/战略定位；专利名称年度高频词（4.2 节）；政策层级/类型/主题/正文摘要与工具关键词（5.x 节）。
- 文档/表格确认：`review.json`（SVG 齐全、表头/行宽、表格完整），通过后才做数据校验与制品。
- 空章节：未获取到数据的章节/小节直接跳过，不生成空标题或“数据暂缺”占位段；附录仅保留“附录 A 指标定义”，不再生成图表索引。
- 制品转换：全部确定性脚本（`build_html.py` → `make_pdf.py`），不使用大模型重写 HTML/PDF。

## 运行

```bash
# 真实数据（本地 MCP；产业支持中文名，自动跨体系解析）
python skills/public/industry-insight-report/scripts/run_report.py \
  --industry-code 摩托车 --region-code 500000 \
  --industry-name 摩托车 --region-name 重庆市

# 离线/演示（样例数据包）
python skills/public/industry-insight-report/scripts/run_report.py \
  --industry-code BRAINLIKE --region-code 310000 \
  --fixture skills/public/industry-insight-report/scripts/fixtures/sample_shanghai_brain.json \
  --out runs/demo
```

可选参数：`--as-of`（数据截至日）、`--public-web true`（仅框架调研联网，默认关）、`--out`、`--fixture`（离线样例包）。
可选 env：`MCP_HOST`（MCP 主机）、`REPORT_LLM_BASE_URL/REPORT_LLM_API_KEY/REPORT_LLM_MODEL`（配置后分析段/摘要走 LLM prompt 卡片）。

生成前自检：`python scripts/check_mcp.py --industry <产业> --region <code>`（三服务连通 + 产业解析 + 评分/画像试取）。

## 阶段与产物（runs/<task_id>/）

S0 spec.json → S1 framework.json → S2 data/ → S3 `<标题>.md` + charts/ → S3.5 validation_report.json（硬门）
→ S4 `<标题>.html` → S4.5 check_report.json（硬门）→ S5 `<标题>.pdf` + pdf_check.json。
`progress.json` 支持断点续跑；退出码 0=ok、1=门禁失败、2=数据全缺；PDF 无引擎时降级交付 HTML（status=degraded）。

## 版式与质量规则

- 封面/页眉/页脚/封底版式：`skills/public/industry-insight-report/references/html-rules.md`。
- 章节骨架与展示点：`references/report-structure.md`；图表映射：`references/chart-map.md`。
- 分析框架库（产业分类 ≤20 + 组合规则）：`references/frameworks/registry.json`。
- 数据校验规则（含文稿数字回溯防幻觉硬门）：`references/validation-rules.md`。
- MCP 工具映射与产业多体系解析：`references/mcp-command-map.md`。

## 测试

```bash
cd backend && python -m pytest ../tests/skills/industry-insight-report -q
```

离线运行（fixture + mock 传输）；E2E 覆盖全链路门禁与断点重跑。

## PDF 引擎（S5）

宿主启用：`pip install playwright pypdf && python -m playwright install chromium`。
2026 网关镜像：已内置 WeasyPrint + Noto CJK（`backend/Dockerfile`），无需额外安装。