# 本地 CECE MCP 取数映射（默认且唯一数据源）

本地 CECE MCP 服务（FastMCP / Streamable HTTP，源码 `D:\project\毅达投资MCP\参考实现\entity_MCP`）：

| 服务 | 地址 | 工具数 | 用途 |
| --- | --- | --- | --- |
| NER | `http://127.0.0.1:18906/cece-mcp-servers/NER/stream` | 9 | 产业/地区/企业/人物解析 |
| enterprise | `http://127.0.0.1:18907/cece-mcp-servers/enterprise/stream` | 18 | 企业评分榜、企业知产/资质明细 |
| industry | `http://127.0.0.1:18908/cece-mcp-servers/industry/stream` | 28 | 评分/画像/分类树/创新/融资/产业简介/区域对标/专利/政策/上市财务 |
| PEVC | `http://127.0.0.1:18910/cece-mcp-servers/PEVC/stream` | 9 | 创投补充（本流水线未用） |
| person | `http://127.0.0.1:18911/cece-mcp-servers/person/stream` | 3 | 人物（本流水线未用） |
| talent | `http://127.0.0.1:18912/cece-mcp-servers/talent/stream` | 6 | 科技人才（计数接口未就绪） |
| policy | `http://127.0.0.1:18913/cece-mcp-servers/policy/stream` | 2 | 政策检索 |
| research | `http://127.0.0.1:18914/cece-mcp-servers/research/stream` | 3 | 研报检索 |
| news | `http://127.0.0.1:18915/cece-mcp-servers/news/stream` | 2 | 舆情（本流水线未用） |
| park | `http://127.0.0.1:18916/cece-mcp-servers/park/stream` | 6 | 园区（画像已含园区分布） |

启动：`start_servers.bat` 或逐个 `python servers/<x>_server.py`。
Gateway 配置：根 `extensions_config.json` 的 `mcpServers`（10 个 CECE 服务，URL 用 `host.docker.internal`，容器内可达宿主）。
宿主机 CLI 流水线由 `fetch_data_mcp.py` 自动探测 `127.0.0.1`，可用 `MCP_HOST` 覆盖。

## 产业解析（多体系）

`search_industry_by_name` 按 **SELECTED → CSF → NSEI → GB → DE** 顺序尝试，入参 `keyword`、`industry_type`。
出参 `匹配列表[]` 使用中文键：`产业编码`、`产业名称`、`产业体系`、`级别`、`根类目`、`所属路径`
（旧版本的 `产业代码` / `产业类型` 已不再返回，归一化层保留兼容）。

取同层最匹配节点为主节点，同层同关键词兄弟节点并入企业/融资查询
（如“摩托车”仅存在于 CSF：`3709` 整车 + `3710` 零部件，根类目 `37`）。
解析结果写入 `raw_mcp/manifest.json`（`industry_code` / `industry_type` / `industry_codes`）。
`SELECTED` 无节点不等于产业不存在，禁止据此断言“无数据”。

## 工具 → 数据集映射（fetch_data_mcp.py → normalize_mcp.py）

所有 `tools/call` 入参仍为英文（`industry_code` / `industry_codes` / `region_code` 等），
**出参键名以中文为主**；`normalize_mcp.py` 用 `pick()` 同时兼容中英文键名。

| 数据集 | 工具与关键入参 | 实际出参（中文键） |
| --- | --- | --- |
| score | `get_industry_evaluation`：`industry_code` / `industry_type` / `region_code` | `评分维度明细[]`：`维度`、`等级`、`评分`、`全国排名`、`全国同业数`、`区域排名`、`区域同业数`；另有 `优势指标`、`短板指标`、`节点对比`、`地区对比` |
| chain | `get_industry_chain_tree`：`root_code` / `industry_type` / `region_code` | `产业树`：`产业名称`、`企业数量`、`链段序号`、`层级`、`下级节点[]`。区域口径暂未生效；`链段序号` 为空时按“产业分类树”展示，不强行映射上/中/下游 |
| ent_trend | `get_industry_company_portrait --scale_months 24` | `规模趋势存量[]` / `规模趋势增量[]`：`月份`、`规模明细[]`（`规模`、`企业数量`） |
| ent_capital / ent_age | 同上 | `注册资本分布[]` / `经营年限分布[]`：`名称`、`数量`、`占比`（如 `"53.2%"`） |
| ent_region | 同上 | `企业区域分布[]`：`区域名称`、`企业数量`、`企业数量占比`、`综合评分` |
| parks | 同上 | `园区分布[]`：`园区名称`、`园区级别`、`企业数量`、`园区企业总数`、`占比` |
| patent_summary / patent_trend | `get_industry_innovation` | `专利类型分布[]`（`名称`、`数量`、`占比`）、`专利趋势[]`（`年份`、`类型分布[]`）、`专利总量`、`专利新增`。类型分布为累计口径，`专利总量` 为当年口径，二者不可直接相加比较 |
| fin_summary / fin_type / fin_region | `get_industry_financing_overview`：`industry_codes[]` | `事件数`、`融资类型分布[]`（`融资类型`、`事件数`、`占比` 为小数）、`地区分布[]`（`地区全称`、`层级`、`事件数`、`金额`、`单位`）。区域名取 `地区全称` 最后一段，避免同名“重庆市”重复 |
| fin_trend | `get_industry_financing_trend` | `历年趋势[]`：`年份`、`事件数`、`金额`（万元）。接口把 1900–2100 全部年份补零返回，归一化只保留 2010 年以后且事件数/金额非零的年份 |
| fin_events | `get_industry_financing_events`：`financing_type=创投融资`，`page_size=50` | `融资事件列表[]`：`融资方[]`（`企业`）、`投资方[]`（`企业`）、`金额`、`金额单位`、`子类型`、`融资日期`。接口默认按日期排序，报告按金额重排后取前 10 |
| fin_inst | `get_industry_investors`：`page_size=50` | `投资方[]`：`投资方名称`、`投资金额`、`投资金额单位`（万元/元）、`事件数`、`投资阶段[]`、`首次投资日期`。该工具不按融资类型过滤，榜单是“资金方”而非仅创投机构 |
| ent_top | `find_companies`：`industry_codes[]`、`region_codes[]`、`sort_by=综合评分`、`sort_order=降序` | `数据.列表[]`：`企业名称`、`工商信息.注册资本`、`地址信息.市/区县`、`评分信息.综合评分.得分` |
| industry_intro | `get_industry_detail`：`industry_code` / `industry_type` / `region_code` | `产业简介`、`企业数量`、`产业链路径` |
| ent_detail | `get_enterprise_intellectual_property` + `get_enterprise_qualification_honor` | 知产：`分类计数`（`专利`、`发明专利`、`实用新型`、`外观设计`、`商标`、`软件著作权`）、`明细[]`、`趋势[]`；资质：`科技资质`、`绿色资质`、`管理体系认证`、`荣誉奖项`、`榜单排名`、`标准制定`、`计数` |
| research_reports | `search_reports`：`keyword`、`page_size=5` | `报告列表[]`：`标题`、`发布机构`、`发布时间`、`评级`、`页数` |
| benchmark | `get_industry_score_region_contrast`：`contrast_type=CITY_CONTRAST`、`contrast_range=IN_NATION`、`top_n=10` | `对比结果[]`：`区域名称`、`产业综合得分`、`产业等级`、`全国排名`、`全国排名分母`、六维 `*得分`；归一化取当前区域 + 3 个得分最接近区域 |
| patent_keywords | `get_industry_patent_list`：按 `application_year` 取 2026/2023/2021 各前 100 件 | `专利列表[]`：`专利名称`、`申请日期`、`专利类型`、`专利价值评分`；只取名称做确定性词典匹配，不抓全文 |
| policies | `get_industry_policy_list`：`industry_code`、`region_code`、`page_size=10`；再对前 5 条调 `get_industry_policy_detail` | 列表：`政策编号`、`政策标题`、`政策级别`、`政策类型`、`发布机构`、`发布时间`、`政策标签`；详情：`摘要`、`正文`、`涉及产业` |
| policy_analysis | 由政策列表/摘要/正文派生 | `dimension`（total/level/type/theme/keyword）、`name`、`count`；关键词组覆盖技术创新、资金支持、人才引育、场景应用、标准认证、产业空间、数字绿色、开放合作 |
| listed_fin | `get_industry_listed_financial`：`industry_code`、`region_code` | `上市企业财务趋势`：`加总营业总收入-年份YYYY第N季度`、`平均销售毛利率`、`平均销售净利率`、`净资产收益率_摊薄`、`平均资产负债率`；取最近 8 季度 |
| stats | 派生统计 | `metric`、`value`、`start_year`、`end_year`、`start_value`、`end_value`、`unit`；覆盖企业 CAGR、资本/年限中位数与分位数、区域 CR3/CR5/HHI、融资 CAGR/CR3、专利 CAGR/结构占比 |
| talent | `get_talent_industry_links` | `总数`、`高层次人才数`、`区域排名`、`研究方向构成[]`、`企业区域分布[]`；当前均返回 `null`，`口径说明` 注明后端 count/rank 未就绪 |

## 关键口径与易错点

- **键名语言**：MCP 已整体切换为中文键名，`产业编码`（不是 `产业代码`）、`产业体系`（不是 `产业类型`）、`评分维度明细`（不是 `score_dimensions`）。归一化层保留英文别名只为兼容旧 fixture。
- **融资占比**：`融资类型分布.占比` 是小数（`0.005`），展示时 ×100；`fin_region.金额` 单位万元。
- **投资金额**：`get_industry_investors` 的 `投资金额单位` 可能是 `万元` 或 `元`，归一化统一折亿元。
- **分类树 ≠ 价值链**：`get_industry_chain_tree` 当前返回的是产业分类树（如摩托车整车 → 电动摩托车/全地形车/两轮/三轮/其他），`链段序号` 为空；只有存在 1/2/3 链段序号时才按上/中/下游渲染。
- **区域口径**：分类树的 `region_code` 暂不生效，节点 `企业数量` 可能为空；报告标注为全国分类树口径。
- **政策检索**：优先用 `get_industry_policy_list`（按产业编码检索，结果已按产业关联）；旧 `policy_advance_search` 仅作回退，其结果按时间排序，需再按标题/产业标签过滤。政策表主旨取自 `get_industry_policy_detail.摘要`，正文只用于关键词统计，不全文入库。
- **研报检索**：`keyword` 结果相关性较好，但同一报告可能由多个来源重复返回，按标题去重。
- **专利关键词**：`get_industry_patent_list` 每年只取前 100 件样本，关键词由名称词典匹配得到，不代表全量专利；报告中已标注样本口径。
- **人才接口**：当前只返回口径说明，不返回计数；不得用 0 填充。

## 平台口径边界（登记 limitation）

- `ent_structure`：`企业类型分布` 的 `名称` 为 null，无法映射上市/专精特新/高新企业结构；
- `fin_index` 旧展示点未使用；`listed_fin` 以 `get_industry_listed_financial` 的上市企业口径替代，不能代表全产业规上口径；
- `patent_value / patent_tech / patent_region / patent_applicant`：创新工具未提供这些展示点；
- `patent_trend`：已可用，来自 `get_industry_innovation.专利趋势`（2016–2023 有值）；
- `patent_keywords`：只基于专利名称样本，未使用专利摘要/全文；
- `fin_round`：融资事件接口按单类型分页，不直出轮次分布；当前未启用轮次汇总；
- `talent`：计数接口未就绪（`总数`/`高层次人才数`/`区域排名` 均为 null）。

## 校验适配

- 专利类型分布合计（如 2,303）与 `专利总量`（如 95，当年口径）不同，报告以类型分布合计作为“累计公开专利”，以 `专利趋势` 末年作为“当年公开”，不把两者相加；
- 融资 `占比` 为小数 → 归一化 ×100；
- `fin_trend` 的补零年份在归一化阶段剔除，避免图表出现 1900–2100 长尾；
- `ent_trend` 的规模序列为登记口径（含历史登记），`企业总数` 为在营口径；报告同时标注两个口径，不直接相减；
- P0 数据集缺失按数据限制降级（warnings），仅 L1/L2 数据错误与 L3 未命中数字阻断。