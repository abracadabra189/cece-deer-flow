# 区域产业洞察报告（cecemate-industry-insight）

对“区域 × 产业”生成产业发展监测/洞察报告，并统一交付标题命名的 MD、DOCX、HTML、PDF。
技能位于 `skills/public/cecemate-industry-insight/`。

该技能是三个既有能力的组合：

- `cecemate-region-industry-monitor`：口径解析、九阶段全量采集、分章材料、五章内容逻辑与合规自检；
- `industry-insight-report`：本地 MCP 客户端、数据归一化、派生统计、SVG 图表与数字回溯纪律；
- `cecemate-format`：唯一制品引擎，从规范 `content.json` 确定性生成四类制品。

新技能不维护第二套 HTML、DOCX 或 PDF 渲染器。

## 输入与输出

```bash
python skills/public/cecemate-industry-insight/scripts/run_insight.py \
  --region 上海市 --industry 集成电路 \
  --as-of 2026-12-09 \
  --out runs/shanghai-ic
```

可选参数：

- `--benchmark-regions 深圳市,苏州市`：指定对标地区；
- `--mode full|quick`：全量或快速采集；
- `--region-code` / `--industry-code` / `--industry-type`：已核验编码时直接传入；
- `--fixture <文件>`：离线演练，不访问 MCP；
- `--skip-render`：只完成采集、内容构建与校验；
- `--mcp-host`：覆盖本地 MCP 主机。

输出：

```text
<区域><产业>产业洞察报告.md
<区域><产业>产业洞察报告.docx
<区域><产业>产业洞察报告.html
<区域><产业>产业洞察报告.pdf
validation_report.json
artifact_check.json
```

## 流程

| 阶段 | 动作 | 关键产物 |
| --- | --- | --- |
| S1 口径解析 | 地区与产业四层漏斗解析，唯一命中才继续 | `submit_args` 或澄清候选 |
| S2 全量采集 | 本地/本省/全国画像、链树、节点对标、区域对标、融资、政策、企业、舆情 | `取数记录.json`、`evidence/`、`分章材料/`、`缺项.json` |
| S3 编辑稿 | 按监测技能五章规范确定性生成判断句 | `editorial.json` |
| S4 内容构建 | 材料与编辑稿转为 CeCeMate 内容与 SVG | `content.json`、`figures/*.svg` |
| S5 校验 | 监测自检、结构/来源/合规检查、数字回溯 | `validation_report.json` |
| S6 制品渲染 | `cecemate-format` 生成四件套并做跨格式一致性检查 | 四类制品、`artifact_check.json` |

## 五章内容

1. 区域产业概况：定义分类、一级结构、区域分布、园区承载；
2. 产业政策：国家与地方政策脉络、重点政策及核心内容；
3. 产业活跃度监测：核心环节、优质主体、重点企业、资本/年限结构、创新、上市财务、融资；
4. 区域对标分析：同层级综合评分、六维差距、绝对指标与重点环节；
5. 重点企业动向：近一年扩产、订单、新品、融资、合作与技术获批等经营事件。

缺数据的小节整节删除并顺延编号，不生成占位内容。

## 取数与口径

- 数据源仅为本地 CECE MCP：NER `18906`、enterprise `18907`、industry `18908`，
  policy `18913`、research `18914`、news `18915` 为可选增强服务；
- 主机自动探测 `127.0.0.1` / `host.docker.internal`，可用 `MCP_HOST` 覆盖；
- 可选服务不可用时登记问题并删除对应模块，不阻断其他章节；
- 直辖市按城市级全国榜对标，省按省级全国榜，地级市按城市级全国榜，区县按区县级全国榜；
- 政策核心内容取政策详情摘要，企业动向取舆情事件摘要，不引入外部事实；
- 所有数字必须能回溯到采集材料或校验器派生值。

## 校验与降级

阻断项包括：

- 口径未唯一命中；
- 根节点及 L2 下钻仍无数据；
- 内容结构、章节来源或数字回溯失败；
- 正文命中监测技能禁用词；
- 制品缺失、品牌校验失败或跨格式标题/表格/图形数量不一致。

可选服务或 PDF/DOCX 目录引擎缺失时按 `degraded` 交付，并在 `artifact_check.json` 登记不可用格式；
不得伪造空文件或占位页。Gateway 镜像已提供 WeasyPrint、Pango/HarfBuzz、Noto CJK 与
LibreOffice Writer/UNO，用于 PDF 和带目录 DOCX 的真实页码。

## 测试

```bash
cd backend
python -m pytest ../tests/skills/cecemate-industry-insight -q
```

测试使用夹具和模拟调度器，不依赖在线 MCP；覆盖路由回退、采集降级、编辑稿、内容构建、
校验门禁、四格式编排、澄清退出和断点重跑。
