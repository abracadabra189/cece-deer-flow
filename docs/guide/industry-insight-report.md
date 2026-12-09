# 产业洞察报告生成（industry-insight-report）

对“地区 × 产业”生成产业洞察报告。最终从同一份规范 `content.json` 确定性生成标题命名的
`<地区><产业>产业洞察报告.md/.docx/.html/.pdf`。
实现载体为技能 `skills/public/industry-insight-report/`；当前启用**单报告模式**，批量编排未启用。

## 数据源（默认本地 CECE MCP）

- 默认数据源为本地 FastMCP 服务（源码 `D:\project\毅达投资MCP\参考实现\entity_MCP`），
  NER `:18906`、enterprise `:18907`、industry `:18908`（PEVC `:18910`、person `:18911`、talent `:18912`、
  policy `:18913`、research `:18914`、news `:18915`、park `:18916` 均已接入网关）；
  启动方式 `start_servers.bat` 或逐个 `python servers/<x>_server.py`；
  Gateway 侧在根 `extensions_config.json` 的 `mcpServers` 配置，URL 用 `host.docker.internal`（Docker 2026 栈可达宿主）；
  宿主机 CLI 流水线走 `fetch_data_mcp.py` 的自动探测（`127.0.0.1` 优先），与 Gateway 配置互不影响。
- **本地 2026 服务已停用 HYDC**：`extensions_config.json` 中 `cece-hydc-data` 为 `enabled=false`，
  `config.yaml` 的 lead_prompt_overlay 明确禁止 HYDC 查询；报告流水线默认 `--source mcp`，不回退 HYDC。
- **agent 执行条件**：本地 LocalSandbox 需 `sandbox.allow_host_bash: true`（当前已开启），否则 bash 工具不可用、
  技能只能被阅读不能执行；容器内须用 `/app/backend/.venv/bin/python`（系统 python 无 httpx）；产物写
  `/mnt/user-data/outputs`。Gateway 运行依赖包含 WeasyPrint，镜像安装 Pango/HarfBuzz/Noto CJK 与
  LibreOffice Writer/UNO，因此容器内可生成 PDF，并可更新带目录 DOCX 的真实页码；宿主机缺少对应引擎时按
  `status=degraded` 交付可用格式并登记限制。
- `--fixture` 为离线样例包；流水线不再提供 HYDC 或公网数据回退。
- 每报告约 40 次 MCP 调用（NER 解析 + industry 主数据/区域对标/3 年专利样本/政策与正文 + enterprise 企业榜/知产/资质 + research/talent）；
  工具入参/出参见 `skills/public/industry-insight-report/references/mcp-command-map.md`。
- MCP 出参以中文键名为主（`产业编码`/`产业体系`/`评分维度明细` 等），归一化层同时兼容旧英文键名；
  分类树在 `链段序号` 为空时按“产业分类树”展示，不强行标注上/中/下游。

## 流程（统一制品架构）

整体结构 → **重点分析方向** → 取数 → 文稿 blocks + SVG → 规范 `content.json` → 数据校验 →
CeCeMate 制品（MD/DOCX/HTML/PDF）。

- 重点分析方向：`references/frameworks/industry_focus.json`（20 个产业类型 × 4–6 个方向 + 244 个一级产业节点映射 + 重点节点专属关注），
  由公开产业研究归纳，运行时静态读取；S1 写入 `framework.json.focus`，方法论章 6.1 呈现。
- 图表：S3 由数据生成 `charts/*.svg`；`build_content.py` 将同一 SVG 复制到 `artifact/figures/`，
  四种制品只消费这批 SVG，不重新生成。
- 描述性统计：归一化阶段派生 CAGR、分位数/中位数、CR3/CR5、HHI、类型占比等 `stats` 指标，文稿按数据引用。
- 对标分析：调用 `get_industry_score_region_contrast`，按同一评分体系选取综合得分最接近的 3 个城市做六维横向对比（1.3 节）。
- 文本分析：产业概念/范畴/战略定位；专利名称年度高频词（4.2 节）；政策层级/类型/主题/正文摘要与工具关键词（5.x 节）。
- 文档/表格确认：`review.json`（SVG 齐全、表头/行宽、表格完整），通过后才做内容归一与数据校验。
- 空章节：未获取到数据的章节/小节直接跳过，不生成空标题或“数据暂缺”占位段；附录仅保留指标定义与口径。
- 内容归一：`blocks.json` 映射为 `cecemate-content/v1`，去掉手写章节编号，统一由 CeCeMate 编号器处理；
  表格补齐列宽、图表补齐图题与来源，校验豁免片段单独写入 `artifact/exemptions.json`。
- 制品转换：`render_artifacts.py` 调用 `cecemate-format/scripts/render.py` 生成四件套，并读取
  `artifact_check.json` 做跨格式标题/表格/图形一致性门禁；不使用大模型重写任何制品。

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

S0 `spec.json` → S1 `framework.json` → S2 `raw_mcp/` + `data/` → S3 `blocks.json` + `charts/` + `review.json`
→ S4 `artifact/content.json` + `artifact/figures/` + `artifact/exemptions.json`
→ S3.5 规范 MD + `validation_report.json`（数字回溯硬门）
→ S5 `<标题>.md/.docx/.html/.pdf` + `artifact_check.json` + `artifact_gate.json`。
`progress.json` 支持断点续跑；退出码 0=ok、1=门禁失败、2=数据全缺、3=可选渲染引擎缺失而降级。

## 版式与质量规则

- 内容与制品映射：`skills/public/industry-insight-report/references/report-structure.md`；统一制品规范：`skills/public/cecemate-format/`。
- 图表映射：`references/chart-map.md`。
- 分析框架库（产业分类 ≤20 + 组合规则）：`references/frameworks/registry.json`。
- 数据校验规则（含文稿数字回溯防幻觉硬门）：`references/validation-rules.md`。
- MCP 工具映射与产业多体系解析：`references/mcp-command-map.md`。

## 测试

```bash
cd backend && python -m pytest ../tests/skills/industry-insight-report -q
```

离线运行（fixture + mock 传输）；覆盖内容归一、规范 MD 数字回溯、四类制品编排、门禁与断点重跑。
统一制品层另由 `tests/skills/test_cecemate_format.py` 与 `test_cecemate_output_specs.py` 覆盖。

## PDF 引擎

统一制品层使用 WeasyPrint 将确定性打印 HTML 转为 PDF。Gateway 运行依赖和镜像系统库由
`backend/pyproject.toml`、`backend/Dockerfile` 提供；宿主机 CLI 需自行安装 WeasyPrint 及 Pango/HarfBuzz。
缺少引擎时 `render_artifacts.py` 交付 MD/HTML/DOCX，并在 `artifact_gate.json` 登记 PDF 限制。