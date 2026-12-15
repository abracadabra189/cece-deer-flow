# vendor：内部移植副本

本目录把制品生成与图表、口径、词典、校验常量移植进 `cecemate-industry-insight`，
使技能在运行时不再依赖 `cecemate-format` 与 `industry-insight-report`。
文件按原技能目录结构**逐字节复制**，未做改写；`scripts/insight_paths.py` 负责解析这些路径。

## cecemate-format（制品生成与品牌校验）

来源：`skills/public/cecemate-format/`

| 路径 | 用途 |
| --- | --- |
| `brand-config.json` | 品牌与版式配置（Logo 哈希、配色、字体、免责声明） |
| `assets/logo.png` | 封面、页眉与页脚 Logo |
| `templates/web.html` / `print.html` / `doc.docx` | 网页版、PDF 打印版与 DOCX 模板 |
| `scripts/render.py` | 统一入口：按 `--formats` 调度四类渲染器 |
| `scripts/render_md.py` / `render_docx.py` / `render_pdf.py` | MD / DOCX / PDF 渲染 |
| `scripts/content_blocks.py` | HTML 与打印版共用的内容块转换 |
| `scripts/numbering.py` / `naming.py` / `utf8_env.py` | 编号、标题命名与子进程编码环境 |
| `scripts/update_docx_fields.py` | DOCX 目录域刷新（依赖 LibreOffice UNO） |
| `scripts/build_doc_template.py` | 重新生成 `templates/doc.docx` 的工具 |
| `scripts/check_artifact.py` | 跨格式一致性与品牌校验，产出 `artifact_check.json` |
| `scripts/check_doc_required.py` / `check_web_required.py` / `check_pdf_required.py` | 各格式品牌校验器 |
| `references/*.md` | 内容规范与版式规范说明 |

说明：`check_web_required.py` 的 `--weekly-header` 模式仍指向周报技能的页头资产，
本技能的流程不调用该模式，运行时不受影响。

与原技能的差异（仅此一处）：`scripts/render.py` 改为**并行渲染 + 暂存合并**——
每种格式先渲染到 `OUT/.render/<格式>/`，全部成功后再合并回 `OUT`（制品直接落位，
`assets/` 与 `figures/` 只补缺失），避免各格式并发写同名派生文件互相读到半截内容。
实测四格式串行约 40 秒，并行约 25 秒。

## industry-insight-report（图表、MCP 客户端、口径与词典）

来源：`skills/public/industry-insight-report/`

| 路径 | 用途 |
| --- | --- |
| `scripts/charts_svg.py` | 内置 SVG 图表渲染 |
| `scripts/mcp_client.py` | Streamable HTTP MCP 客户端 |
| `scripts/normalize_mcp.py` | 确定性口径：专利名称关键词词典、政策主题词表、CAGR / 分位区间 / 集中度 |
| `scripts/validate_data.py` | 数字回溯的豁免常量与校验纪律 |
| `assets/theme.json` | 图表主题 |
| `references/frameworks/industry_focus.json` | 产业定位与重点分析方向框架 |

## 未移植

`cecemate-region-industry-monitor`（九阶段采集、分章材料、自检、禁用词）按需求**不迁移**，
仍是本技能的唯一外部依赖，路径为 `skills/public/cecemate-region-industry-monitor/scripts`。
