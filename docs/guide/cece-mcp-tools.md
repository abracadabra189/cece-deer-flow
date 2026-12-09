# 全量工具说明（6 个 MCP 服务）

- 生成日期：2026-12-02（2026-12-07 更新路由与部署版本）
- 覆盖范围：6 个 MCP 服务，合计 **98 个 Tool**
- 部署版本：`36bf44b-fix20`
- 说明：按合并后的服务分组整理；入参默认值以工具签名和实际默认口径为准。园区/组织服务的内部端口为 18916，外网通过 18909 映射访问。

## 一、服务总览

| 序号 | 服务 | 业务范围 | 入口 | 端口 | 容器 | Tool 数 |
|---:|---|---|---|---:|---|---:|
| 1 | **NER** | 产业、区域、企业、人物、机构、基金、园区、集团、字典口径解析 | `/cece-mcp-servers/NER/stream` | 18906 | `entity-mcp-ner` | 9 |
| 2 | **industry** | 产业详情、评估、评分、画像、财务、创新、融资、专利/商标/软著/研报/基金/政策明细 | `/cece-mcp-servers/industry/stream` | 18908 | `entity-mcp-industry` | 27 |
| 3 | **enterprise** | 企业工商、股权、人员、融资、风险、资质、知识产权、供应链、招聘 | `/cece-mcp-servers/enterprise/stream` | 18907 | `entity-mcp-enterprise` | 31 |
| 4 | **research+policy+news+patent** | 研报、政策、资讯舆情；patent 专利域后续扩展 | `/cece-mcp-servers/knowledge/stream` | 18914 | `entity-mcp-knowledge` | 7 |
| 5 | **park+group+talent+person** | 园区、科技人才、工商人物；group 集团域后续扩展 | `/cece-mcp-servers/entity/stream` | 18916 | `entity-mcp-organization` | 15 |
| 6 | **PEVC+macro** | 产业基金、基金明细、融资事件、早期获投企业、竞品融资；macro 预留 | `/cece-mcp-servers/finance/stream` | 18910 | `entity-mcp-pevc-macro` | 9 |

## 二、工具明细

## 1. NER

- 入口：`/cece-mcp-servers/NER/stream`
- 容器：`entity-mcp-ner`
- 说明：保留独立服务；原有 Tool 全部保留
- Tool 数：9

### 1.1 工具索引

| Tool | 功能 |
|---|---|
| `search_industry_by_name` | 按产业关键词检索产业节点，返回产业代码、名称、类型、级别、根类目与所属路径。 匹配顺序：简称字典精确匹配 → 名称完全匹配 → 名称前缀匹配 → 名称包含匹配； 最多返回 10 个节点，按匹配优先级、层级升序、名称长度升序排列。 |
| `search_region_by_name` | 获取区域选择器树：优先 Dify 地址打标，失败时降级到本地行政区划。 |
| `search_enterprise_by_name` | 按名称搜索企业：把企业简称/品牌解析为工商全称和统一社会信用代码。 通过上游企业搜索接口查询，返回最匹配企业（第 1 条）及最多 6 家候选企业； 摘要中的企业总数与"1 家匹配 + 候选企业数"保持一致。 |
| `search_person_by_name` | 按名称搜索人物：输入人名或昵称，返回多个人物名称及相关信息。 通过 ES 人物库接口检索，返回人物编号、名称、关联企业数、合作伙伴数、 角色数量分布（法人/实控人/受益所有人/股东/董监高）、区域分布及代表企业。 |
| `search_organization_by_name` | 按机构简称/品牌/别名解析投资机构品牌（VCPE_ID）及其基金管理人。 注意：VCPE 品牌识别接口后端暂未开放，当前固定返回"查询无数据"及说明。 |
| `search_fund_by_name` | 按基金名称/简称检索标准基金，返回基金ID、基金全称与管理人机构ID。 |
| `search_park_by_name` | 按园区名称/关键词检索标准园区，返回园区ID、级别、类型与所属区域。 |
| `search_group_by_name` | 按集团名称/简称检索标准集团（集团ID），或按成员企业反查所属集团。 |
| `search_dictionary_query` | 查询指标业务口径、枚举值解释与实体别名（AI 写报告前的口径校验）。 |

### 1.2 `search_industry_by_name`

**功能**：按产业关键词检索产业节点，返回产业代码、名称、类型、级别、根类目与所属路径。 匹配顺序：简称字典精确匹配 → 名称完全匹配 → 名称前缀匹配 → 名称包含匹配； 最多返回 10 个节点，按匹配优先级、层级升序、名称长度升序排列。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `keyword` | string | 是 | - | 产业关键词，必填，如"新能源汽车""人工智能""储能"。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，可选 SELECTED（新华产业链，默认）/CSF（新华产业节点）/ NSEI（国战新产业）/GB（国标行业）/DE（数字经济产业）；大小写不敏感， 不传时使用 SELECTED。 |

**出参摘要**：状态码、摘要 及 匹配列表。每个节点含 产业代码、产业名称、产业类型、 级别、根类目、所属路径；无匹配时 匹配列表 为空数组。

### 1.3 `search_region_by_name`

**功能**：获取区域选择器树：优先 Dify 地址打标，失败时降级到本地行政区划。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `keyword` | string | 是 | - | 区域关键词，必填，如"江苏省南京市""苏州市""苏州工业园区"。 支持省/市/区县及组合名称；本地降级最多返回 10 个节点。 |

**出参摘要**：状态码 及 数据.tree 区域节点列表；每个节点含 name、code、level （省级/市级/区县级）。Dify 不可用时使用本地行政区划并在摘要中注明； 本地降级时直接命中的区域优先返回，其次是其下级区域，仅作为路径上下文 出现的上级区域排在最后；本地也未匹配时返回"查询无数据"。

### 1.4 `search_enterprise_by_name`

**功能**：按名称搜索企业：把企业简称/品牌解析为工商全称和统一社会信用代码。 通过上游企业搜索接口查询，返回最匹配企业（第 1 条）及最多 6 家候选企业； 摘要中的企业总数与"1 家匹配 + 候选企业数"保持一致。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `query` | string | 是 | - | 企业简称、品牌或名称关键词，必填，如"比亚迪""宁德时代"。 |

**出参摘要**：状态码、摘要、企业总数、候选企业数、企业名称、企业统一社会信用代码、 其他候选企业列表（最多 6 家）。

### 1.5 `search_person_by_name`

**功能**：按名称搜索人物：输入人名或昵称，返回多个人物名称及相关信息。 通过 ES 人物库接口检索，返回人物编号、名称、关联企业数、合作伙伴数、 角色数量分布（法人/实控人/受益所有人/股东/董监高）、区域分布及代表企业。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `keyword` | string | 是 | - | 人物姓名或昵称，如"雷军""程一笑"。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：状态码 及 数据（成功时，数据.matchList 为人物列表）或 error_message。 每个人物包含：no（人物编号）、name（人物名称）、companyAmount（关联 企业总数）、partnerAmount（合作伙伴数）、roleBreakdown（角色数量分布）、 regionDistribution（区域分布，含代表企业）。

### 1.6 `search_organization_by_name`

**功能**：按机构简称/品牌/别名解析投资机构品牌（VCPE_ID）及其基金管理人。 注意：VCPE 品牌识别接口后端暂未开放，当前固定返回"查询无数据"及说明。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `keyword` | string | 是 | - | 机构品牌简称/全称/别名，必填。 |
| `input_mode` | string | 否 | BRAND | 识别方式，可选 BRAND（默认）/MANAGER/FUND/MEMBER。 |
| `org_types` | list[str] | None | 否 | - | 机构类型过滤，可选 FOFs/PE/VC/战略投资者/早期投资者/ 私募证券投资机构/持牌金融机构/政府机构·政府投资平台/事业单位/ 自然人企业/其他；不传不限。 |
| `region_codes` | list[str] | None | 否 | - | 总部地区行政区划码列表；不传不限。 |
| `page` | integer | 否 | 1 | 页码，默认 1（后端未开放，当前不生效）。 |
| `page_size` | integer | 否 | 10 | 每页条数，默认 10（后端未开放，当前不生效）。 |

**出参摘要**：状态码、摘要及 vcpe_id/brand_name/managers/candidates（后端未开放时为空）。

### 1.7 `search_fund_by_name`

**功能**：按基金名称/简称检索标准基金，返回基金ID、基金全称与管理人机构ID。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `keyword` | string | 是 | - | 基金名称或简称，必填，如"苏州元禾重元基金"。 |
| `manager_name` | string | 否 | 空字符串 | 管理人名称，可选，用于同名基金消歧；在接口结果上做包含匹配。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 10 | 每页条数，默认 10，最大 50（超出按 50 处理）。 |

**出参摘要**：状态码、摘要、基金ID、基金名称、管理人机构ID、管理人名称、候选列表（最多 9 家）。

### 1.8 `search_park_by_name`

**功能**：按园区名称/关键词检索标准园区，返回园区ID、级别、类型与所属区域。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `keyword` | string | 是 | - | 园区名称或关键词，必填，如"张江高科""苏州工业园区"。 |
| `region_codes` | list[str] | None | 否 | - | 限定所在区域，行政区划码列表；后端要求提供区域， 当前取列表第一个值作为 regionCode。 |
| `park_level` | string | 否 | 空字符串 | 园区级别，可选 国家级/省级/市级/其他；不传不限。 |
| `park_type` | string | 否 | 空字符串 | 园区类型关键词，如 开发区/产业园；不传不限。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 10 | 每页条数，默认 10，最大 50（超出按 50 处理）。 |

**出参摘要**：状态码、摘要、园区ID、园区名称、级别、类型、所属区域、候选列表（最多 9 家）。

### 1.9 `search_group_by_name`

**功能**：按集团名称/简称检索标准集团（集团ID），或按成员企业反查所属集团。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `keyword` | string | 是 | - | 集团名称/简称，或成员企业名称，必填。 |
| `input_mode` | string | 否 | GROUP | 检索方式，可选 GROUP（按集团名称，默认）/MEMBER（按成员企业反查）。 MEMBER 后端接口暂未开放，当前会退回按集团名称检索并在摘要中注明。 |

**出参摘要**：状态码、摘要、集团ID、集团名称、集团性质、成员数、候选列表（最多 9 家）。

### 1.10 `search_dictionary_query`

**功能**：查询指标业务口径、枚举值解释与实体别名（AI 写报告前的口径校验）。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `dict_type` | string | 是 | - | 查询对象，必填，可选 ENUM（枚举值）/METRIC（指标口径）/ ALIAS（实体别名）。 |
| `keyword` | string | 是 | - | 要查的词，必填，如"融资轮次""营收增速等级""专精特新"。 |
| `scene` | string | 否 | 空字符串 | 所属场景，可选，默认空字符串（当前用于预留筛选，不传不限）。 |

**出参摘要**：状态码、摘要、名称、编码、口径说明、可选值列表；METRIC 额外返回 方向（HIGHER_BETTER/LOWER_BETTER）与 level_thresholds 分档阈值。

## 2. industry

- 入口：`/cece-mcp-servers/industry/stream`
- 容器：`entity-mcp-industry`
- 说明：保留独立服务；原有 Tool 全部保留
- Tool 数：27

### 2.1 工具索引

| Tool | 功能 |
|---|---|
| `get_industry_detail` | 获取产业基本信息与产业链路径：产业简介、上下游节点路径、企业数等。 |
| `get_industry_evaluation` | 获取产业综合评估与评分：产业在各评分维度（规模/成长/盈利/创新等）的等级、得分、 排名，以及优势指标与短板指标。节点对比、地区对比分别由 get_industry_score_node_contrast / get_industry_score_region_contrast 提供。 |
| `get_industry_company_portrait` | 获取产业企业画像：性质/年限/资本/类型分布、区域分布、园区分布、节点-区域矩阵、规模趋势。 |
| `get_industry_listed_financial` | 获取产业财务分析：上市企业财务趋势与上市企业产业概况（趋势最多展示 20 个季度）。 |
| `get_industry_innovation` | 获取产业创新能力：专利/软著/商标/作品著作权总量与新增、专利类型分布。 |
| `get_industry_chain_tree` | 获取产业节点往下的整棵产业链子树（结构+企业数+评分，children 在最后）。 |
| `get_industry_score_region_contrast` | 产业评分·地区对比：同一产业在不同地区的评分（总分/等级/全国位次+六维得分）。 |
| `get_industry_score_node_contrast` | 产业评分·节点对比：同一地区内产业链节点的评分排行（总分/等级/名次 + 六维得分 + 共同最弱维度）。 |
| `get_industry_financing_overview` | 产业融资总览：总笔数、地区分布、金额区间分布、融资类型分布。 |
| `get_industry_financing_trend` | 产业融资年度趋势：逐年笔数/金额、子类拆解与趋势摘要。 |
| `get_industry_financing_events` | 产业融资事件明细：融资方/投资方/担保方、金额、轮次、日期、地区与债券证券字段。 |
| `get_industry_investors` | 产业活跃投资机构榜；传 investor_company_id 时下钻该机构的投资事件。 |
| `get_industry_patent_list` | 查询产业专利列表：专利名称、申请号、类型、法律状态、申请人、评分等。 |
| `get_industry_patent_detail` | 查询专利详情：摘要、申请人、发明人、IPC、法律状态、评分、同族信息等。 |
| `get_industry_patent_status_trend` | 查询产业专利法律状态/状态趋势（按年份）。 |
| `get_industry_patent_type_trend` | 查询产业专利类型趋势（按年份）。 |
| `get_industry_trademark_list` | 查询产业商标列表：商标名称、注册号、分类、状态、申请/注册日期、企业。 |
| `get_industry_software_copyright_list` | 查询产业软件著作权列表。 |
| `get_industry_work_copyright_list` | 查询产业作品著作权列表。 |
| `get_industry_research_report_list` | 查询产业研报列表：标题、摘要、机构、分析师、发布日期、页数、PDF 链接。 |
| `get_industry_research_report_detail` | 查询研报详情：摘要、分析师、图表、PDF、评级变动。 |
| `get_industry_listed_company_financial` | 查询产业内上市企业财务明细（成长/盈利/偿债/运营/现金流）。 |
| `get_industry_listed_company_rank` | 查询产业上市企业财务排行（营收/毛利率/资产负债率/营业周期/销售现金比率）。 |
| `get_industry_fund_list` | 查询产业基金列表：基金名称、类型、组织形式、状态、管理人、资本、区域。 |
| `get_industry_fund_investment_list` | 查询产业基金投资事件：被投企业、投资日期、轮次、参投基金、产业归属。 |
| `get_industry_policy_list` | 查询产业相关政策：标题、文号、级别、类型、发布机构、申报状态、涉及产业。 |
| `get_industry_policy_detail` | 查询政策详情：正文、文号、发布机构、申报时间、附件、涉及产业。 |

### 2.2 `get_industry_detail`

**功能**：获取产业基本信息与产业链路径：产业简介、上下游节点路径、企业数等。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_code` | string | 是 | - | 产业节点编码（需先通过 search_industry 获取）。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，默认 SELECTED。 |
| `region_code` | string | 否 | 空字符串 | 行政区划代码（如上海市=310000），不传为全国。 |

**出参摘要**：状态码 及 产业基本信息与路径。

### 2.3 `get_industry_evaluation`

**功能**：获取产业综合评估与评分：产业在各评分维度（规模/成长/盈利/创新等）的等级、得分、 排名，以及优势指标与短板指标。节点对比、地区对比分别由 get_industry_score_node_contrast / get_industry_score_region_contrast 提供。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_code` | string | 是 | - | 产业节点编码（需先通过 search_industry_by_name 获取）。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，默认 SELECTED。 |
| `region_code` | string | 否 | 空字符串 | 行政区划代码（该接口必填，如上海市=310000）。 |
| `year` | string | 否 | 空字符串 | 评估年份；不传时由接口返回可用年份。 |

**出参摘要**：状态码 及 评分维度、优势指标、短板指标。

### 2.4 `get_industry_company_portrait`

**功能**：获取产业企业画像：性质/年限/资本/类型分布、区域分布、园区分布、节点-区域矩阵、规模趋势。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_code` | string | 是 | - | 产业编码。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，候选 SELECTED/CSF/NSEI/GB/DE，默认 SELECTED。 |
| `region_code` | string | 否 | 空字符串 | 行政区划代码，不传为全国。 |
| `park_top_n` | integer | 否 | 10 | 园区分布返回条数，默认 10，上限 50。 |
| `scale_years` | integer | 否 | 12 | 规模趋势返回年数，默认 12，上限 24。 |
| `scale_months` | int | None | 否 | - | 已废弃，兼容旧调用；传入时按年数处理。 |

**出参摘要**：状态码 及 company_total、四组分布、区域分布、园区分布、节点-区域矩阵、规模趋势。

### 2.5 `get_industry_listed_financial`

**功能**：获取产业财务分析：上市企业财务趋势与上市企业产业概况（趋势最多展示 20 个季度）。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_code` | string | 是 | - | 产业节点编码。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，默认 SELECTED。 |
| `region_code` | string | 否 | 空字符串 | 行政区划代码，不传为全国。 |

**出参摘要**：状态码 及 listed_enterprise_trend/listed_overview。

### 2.6 `get_industry_innovation`

**功能**：获取产业创新能力：专利/软著/商标/作品著作权总量与新增、专利类型分布。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_code` | string | 是 | - | 产业节点编码。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，默认 SELECTED。 |
| `region_code` | string | 否 | 空字符串 | 行政区划代码，不传为全国。 |

**出参摘要**：状态码 及 创新成果统计。

### 2.7 `get_industry_chain_tree`

**功能**：获取产业节点往下的整棵产业链子树（结构+企业数+评分，children 在最后）。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `root_code` | string | 是 | - | 根节点编码（search_industry_by_name 解析）。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，候选 SELECTED/CSF/GB/NSEI/DE，默认 SELECTED，须与 root_code 同体系。 |
| `region_code` | string | 否 | 空字符串 | 行政区划代码；不传=全国。 |
| `depth` | integer | 否 | 4 | 返回产业树的最大层级深度，默认 4；传 -1 表示不限层数（全展开）。 |

**出参摘要**：状态码 及 root_code/root_name/industry_type/region_code/data_date/node_count/tree。

### 2.8 `get_industry_score_region_contrast`

**功能**：产业评分·地区对比：同一产业在不同地区的评分（总分/等级/全国位次+六维得分）。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_code` | string | 是 | - | 产业编码，必填（search_industry_by_name 解析）。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，可选 SELECTED（默认）/CSF/NSEI/GB/DE。 |
| `region_code` | str | None | 否 | - | 基准地区行政区划码；传空表示全国。 |
| `contrast_type` | string | 否 | 空字符串 | 对比层级，候选仅中文：省级/城市级/区县级。 |
| `contrast_range` | string | 否 | 空字符串 | 对比范围，候选仅中文：全国/本省/本市；不传按对比层级推导。 |
| `focus_region_codes` | list[str] | None | 否 | - | 只看这些地区，最多 10 个；不传则按 top_n 取头部。 |
| `top_n` | integer | 否 | 10 | 返回条数，默认 10，上限 50。 |
| `dimensions` | list[str] | None | 否 | - | 维度过滤，候选仅中文：产业规模/优质企业/创新能力/融资能力/产业效益/成长能力。 |
| `region_level` | string | 否 | 空字符串 | 基准地区层级，候选 省级/市级/区县级；不传按 region_code 推导。 |
| `pARENT` | string | 否 | 空字符串 | 基准地区父级行政区划代码；不传按 region_code 推导。 |
| `same_level_comparison` | string | 否 | 空字符串 | 同层级对比，候选 是/否。 |
| `subordinate_level_comparison` | string | 否 | 空字符串 | 下属层级对比，候选 是/否。 |

**出参摘要**：状态码 及对比口径、匹配总数、返回条数、地区评分列表 itemList （不返回地区差距与集合内名次，按需由调用方按 industryScore 自行相减/排序）。

### 2.9 `get_industry_score_node_contrast`

**功能**：产业评分·节点对比：同一地区内产业链节点的评分排行（总分/等级/名次 + 六维得分 + 共同最弱维度）。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_code` | string | 是 | - | 锚点产业编码（单个，search_industry_by_name 解析）。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，候选 SELECTED/CSF/NSEI/GB/DE，默认 SELECTED。 |
| `region_code` | string | 否 | 空字符串 | 对比所在地区行政区划码（单个，如 310000），必填。 |
| `contrast_range` | string | 否 | 空字符串 | 节点集合口径，必填，候选 TREE（全产业链）/SIBLINGS（同级）/ DESCENDANTS（所有下级）/CHILDREN（下一层级）。 |
| `focus_industry_codes` | list[str] | None | 否 | - | 只看这些节点，最多 10 个；不传则按 top_n 取头部。 |
| `contrast_type` | string | 否 | 空字符串 | 可选，实测传空字符串，与地区对比的取值不是同一套。 |
| `top_n` | integer | 否 | 10 | 返回条数，默认 10，上限 50。 |
| `dimensions` | list[str] | None | 否 | - | 维度过滤，候选 产业规模/优质企业/创新能力/融资能力/产业效益/成长能力； 不传默认六个维度全取。 |

**出参摘要**：状态码 及节点集合口径、节点数、节点评分列表（itemList/nodes）、最优节点、 共同最弱维度、组内名次与首位差距等。

### 2.10 `get_industry_financing_overview`

**功能**：产业融资总览：总笔数、地区分布、金额区间分布、融资类型分布。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_codes` | list[str] | 是 | - | 产业编码列表，必填，1~10 个。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，可选 SELECTED（默认）/CSF/GB/NSEI/DE。 |
| `region_code` | string | 否 | 空字符串 | 下钻锚点行政区划码；不传为全国（null）。 |
| `year` | string | 否 | 2026 | 年份，默认 2026。 |

**出参摘要**：状态码 及 event_count/by_region/by_amount_range/by_financing_type/dominant_type。 by_amount_range 固定 8 档、by_financing_type 固定 8 类，无数据补 0。

### 2.11 `get_industry_financing_trend`

**功能**：产业融资年度趋势：逐年笔数/金额、子类拆解与趋势摘要。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_codes` | list[str] | 是 | - | 产业编码列表，必填，1~10 个。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，可选 SELECTED（默认）/CSF/GB/NSEI/DE。 |
| `region_code` | string | 否 | 空字符串 | 行政区划码；不传为全国。 |
| `year_range` | dict | None | 否 | - | 年份区间 {"start_year","end_year"}，默认 2016-2026。 |
| `financing_type` | string | 否 | 空字符串 | 融资类型，可选；不传默认全部类型。候选 创投融资/股票融资/ 债券融资/应收账款/租赁融资/信托融资/银行借款/其他融资。 |

**出参摘要**：状态码 及 year_span/yearly_trend/breakdown/trend_summary/data_notes。

### 2.12 `get_industry_financing_events`

**功能**：产业融资事件明细：融资方/投资方/担保方、金额、轮次、日期、地区与债券证券字段。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_codes` | list[str] | 是 | - | 产业编码列表（必填）。 |
| `financing_type` | string | 是 | - | 融资类型（必填），候选 创投融资/股票融资/债券融资/应收账款/租赁融资/信托融资/银行借款/其他融资。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，默认 SELECTED。 |
| `region_code` | string | 否 | 空字符串 | 行政区划码，不传为全国。 |
| `date_range` | dict | None | 否 | - | 时间区间 {"start_date","end_date"}，支持到日；默认 2026-01-01 至 2026-12-02。 |
| `rounds` | list[str] | None | 否 | - | 融资轮次（仅创投融资有效），候选 种子/天使轮/A轮/B轮/C轮/D轮/E轮及以上/战略投资/基石投资/其他。 |
| `sort_by` | string | 否 | 融资日期 | 排序字段，候选 融资日期/融资金额/到期日期，默认融资日期。 |
| `sort_desc` | boolean | 否 | True | 是否降序，默认 true。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20（上限 100）。 |

**出参摘要**：状态码 及 total_count/page/page_size/has_more/events/round_dictionary/data_notes。

### 2.13 `get_industry_investors`

**功能**：产业活跃投资机构榜；传 investor_company_id 时下钻该机构的投资事件。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_codes` | list[str] | 是 | - | 产业编码列表（必填，1~10 个）。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，默认 SELECTED。 |
| `region_code` | string | 否 | 空字符串 | 被投企业所在地行政区划码，不传为全国。 |
| `date_range` | dict | None | 否 | - | 时间区间 {"start_date","end_date"}；默认 2026-01-01 至 2026-12-02。 |
| `investor_company_id` | string | 否 | 空字符串 | 投资机构 ID（来自榜里的 company_id）；传则返回该机构的投资事件明细。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20（上限 100）。 |
| `sort_by` | string | 否 | 投资金额 | 排序字段，候选 投资金额/投资事件数/首次投资时间，默认投资金额。 |

**出参摘要**：状态码 及 is_drilldown/total_count/investors（或 events）。

### 2.14 `get_industry_patent_list`

**功能**：查询产业专利列表：专利名称、申请号、类型、法律状态、申请人、评分等。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_code` | string | 是 | - | 产业编码（search_industry_by_name 解析）。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，默认 SELECTED。 |
| `region_code` | string | 否 | 空字符串 | 区域编码，不传为全国。 |
| `keyword` | string | 否 | 空字符串 | 关键词。 |
| `name_like` | string | 否 | 空字符串 | 专利名称模糊查询。 |
| `patent_types` | list[str] | None | 否 | - | 专利类型，候选 发明申请/发明授权/实用新型/外观设计 等。 |
| `legal_statuses` | list[str] | None | 否 | - | 法律状态，如 公开/授权/未缴年费。 |
| `application_year` | string | 否 | 空字符串 | 申请年份，如 "2025"。 |
| `company_name` | string | 否 | 空字符串 | 企业名称，可选，用于限定某企业。 |
| `sort_by` | string | 否 | 申请日期 | 排序字段，候选 申请日期/公开日期/专利价值/技术先进性/技术稳定度/保护范围。 |
| `sort_desc` | boolean | 否 | True | 是否降序，默认 True。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20，最大 100。 |

**出参摘要**：状态码、摘要、数据（总数/专利列表/分页）。

### 2.15 `get_industry_patent_detail`

**功能**：查询专利详情：摘要、申请人、发明人、IPC、法律状态、评分、同族信息等。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `patent_id` | string | 是 | - | 专利编号（来自专利列表）。 |

**出参摘要**：状态码、摘要、数据（专利详情）。

### 2.16 `get_industry_patent_status_trend`

**功能**：查询产业专利法律状态/状态趋势（按年份）。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_code` | string | 是 | - | 产业编码。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，默认 SELECTED。 |
| `region_code` | string | 否 | 空字符串 | 区域编码。 |
| `application_year` | string | 否 | 空字符串 | 申请年份。 |
| `application_date_from` | string | 否 | 空字符串 | 申请日期起始，格式 YYYY-MM-DD。 |

**出参摘要**：状态码、摘要、数据（产业代码/体系/区域/状态趋势）。

### 2.17 `get_industry_patent_type_trend`

**功能**：查询产业专利类型趋势（按年份）。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_code` | string | 是 | - | 产业编码。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，默认 SELECTED。 |
| `region_code` | string | 否 | 空字符串 | 区域编码。 |
| `application_year` | string | 否 | 空字符串 | 申请年份。 |
| `application_date_from` | string | 否 | 空字符串 | 申请日期起始，格式 YYYY-MM-DD。 |

**出参摘要**：状态码、摘要、数据（产业代码/体系/区域/类型趋势）。

### 2.18 `get_industry_trademark_list`

**功能**：查询产业商标列表：商标名称、注册号、分类、状态、申请/注册日期、企业。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_code` | string | 是 | - | 产业编码。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，默认 SELECTED。 |
| `region_code` | string | 否 | 空字符串 | 区域编码。 |
| `keyword` | string | 否 | 空字符串 | 关键词。 |
| `name_like` | string | 否 | 空字符串 | 商标名称模糊查询。 |
| `categories` | list[str] | None | 否 | - | 商标分类代码列表。 |
| `statuses` | list[str] | None | 否 | - | 商标状态列表，如 有效/无效。 |
| `date_range` | dict | None | 否 | - | 申请日期区间 {"startDate","endDate"}。 |
| `company_name` | string | 否 | 空字符串 | 企业名称，可选。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：状态码、摘要、数据（总数/商标列表/分页）。

### 2.19 `get_industry_software_copyright_list`

**功能**：查询产业软件著作权列表。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_code` | string | 是 | - | 产业编码。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，默认 SELECTED。 |
| `region_code` | string | 否 | 空字符串 | 区域编码。 |
| `keyword` | string | 否 | 空字符串 | 关键词。 |
| `full_name_like` | string | 否 | 空字符串 | 软件全称模糊查询。 |
| `date_range` | dict | None | 否 | - | 登记日期区间 {"startDate","endDate"}。 |
| `company_name` | string | 否 | 空字符串 | 企业名称，可选。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：状态码、摘要、数据（总数/软件著作权列表/分页）。

### 2.20 `get_industry_work_copyright_list`

**功能**：查询产业作品著作权列表。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_code` | string | 是 | - | 产业编码。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，默认 SELECTED。 |
| `region_code` | string | 否 | 空字符串 | 区域编码。 |
| `keyword` | string | 否 | 空字符串 | 关键词。 |
| `name_like` | string | 否 | 空字符串 | 作品名称模糊查询。 |
| `date_range` | dict | None | 否 | - | 登记日期区间 {"startDate","endDate"}。 |
| `company_name` | string | 否 | 空字符串 | 企业名称，可选。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：状态码、摘要、数据（总数/作品著作权列表/分页）。

### 2.21 `get_industry_research_report_list`

**功能**：查询产业研报列表：标题、摘要、机构、分析师、发布日期、页数、PDF 链接。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_code` | string | 是 | - | 产业编码。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，默认 SELECTED。 |
| `keyword` | string | 否 | 空字符串 | 关键词。 |
| `keyword_range` | list[str] | None | 否 | - | 检索范围，可选。 |
| `org_codes` | list[str] | None | 否 | - | 研究机构代码列表。 |
| `analysts` | list[str] | None | 否 | - | 分析师姓名列表。 |
| `publish_date` | string | 否 | 空字符串 | 发布日期，格式 YYYY-MM-DD。 |
| `search_mode` | string | 否 | TEXT | 检索方式，TEXT（默认）/GRAPH。 |
| `sort_by` | string | 否 | 发布日期 | 排序字段，候选 发布日期/页数。 |
| `sort_desc` | boolean | 否 | True | 是否降序，默认 True。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：状态码、摘要、数据（总数/研报列表/分页）。

### 2.22 `get_industry_research_report_detail`

**功能**：查询研报详情：摘要、分析师、图表、PDF、评级变动。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `report_id` | string | 否 | 空字符串 | 研报编号（优先）。 |
| `research_id` | string | 否 | 空字符串 | 研报 researchId；report_id 为空时使用。 |

**出参摘要**：状态码、摘要、数据（研报详情）。

### 2.23 `get_industry_listed_company_financial`

**功能**：查询产业内上市企业财务明细（成长/盈利/偿债/运营/现金流）。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_code` | string | 是 | - | 产业编码。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，默认 SELECTED。 |
| `dimension` | string | 否 | 成长能力 | 维度，候选 成长能力/盈利能力/偿债能力/运营能力/现金流量。 |
| `region_code` | string | 否 | 空字符串 | 区域编码。 |
| `year` | string | 否 | 空字符串 | 报告年份，如 "2025"。 |
| `quarter` | string | 否 | 空字符串 | 报告季度，如 "2025Q4"。 |
| `sort_by` | string | 否 | 空字符串 | 排序字段（填维度内的中文指标名，如 营业收入/毛利率/资产负债率）。 |
| `sort_desc` | boolean | 否 | True | 是否降序，默认 True。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：状态码、摘要、数据（维度/企业财务列表/分页/口径说明）。

### 2.24 `get_industry_listed_company_rank`

**功能**：查询产业上市企业财务排行（营收/毛利率/资产负债率/营业周期/销售现金比率）。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_code` | string | 是 | - | 产业编码。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，默认 SELECTED。 |
| `dimension` | string | 否 | 营业总收入 | 排行维度，候选 营业总收入/毛利率/资产负债率/营业周期/销售现金比率。 |
| `region_code` | string | 否 | 空字符串 | 区域编码。 |
| `year` | string | 否 | 空字符串 | 报告年份。 |
| `quarter` | string | 否 | 空字符串 | 报告季度。 |
| `sort_desc` | boolean | 否 | True | 是否降序，默认 True。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：状态码、摘要、数据（维度/排行列表/分页）。

### 2.25 `get_industry_fund_list`

**功能**：查询产业基金列表：基金名称、类型、组织形式、状态、管理人、资本、区域。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `keyword` | string | 否 | 空字符串 | 基金编号/名称/管理人关键词。 |
| `region_code` | string | 否 | 空字符串 | 基金所属区域编码。 |
| `fund_types` | list[str] | None | 否 | - | 基金类型，候选 股权投资基金/创业投资基金/私募股权投资基金/私募股权投资类FOF基金/创业投资类FOF基金/并购基金。 |
| `form_kinds` | list[str] | None | 否 | - | 组织形式，候选 有限合伙制/信托制/公司制。 |
| `working_states` | list[str] | None | 否 | - | 运作状态，候选 正在运作/正常清算/提前清算/延期清算/已终止/已注销。 |
| `guide_fund_levels` | list[str] | None | 否 | - | 政府引导基金级别，候选 国家级/省级/地市级/区县级。 |
| `is_fof_fund` | bool | None | 否 | - | 是否为 FOF 基金。 |
| `is_guide_fund` | bool | None | 否 | - | 是否为政府引导基金。 |
| `manager_type` | string | 否 | 空字符串 | 管理类型，候选 受托管理/自我管理。 |
| `establish_date_range` | dict | None | 否 | - | 成立日期区间 {"startDate","endDate"}。 |
| `sort_by` | string | 否 | 成立日期 | 排序字段，候选 成立日期/备案日期/注册资本。 |
| `sort_desc` | boolean | 否 | True | 是否降序，默认 True。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：状态码、摘要、数据（总数/基金列表/分页）。

### 2.26 `get_industry_fund_investment_list`

**功能**：查询产业基金投资事件：被投企业、投资日期、轮次、参投基金、产业归属。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_code` | string | 是 | - | 产业编码。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，默认 SELECTED。 |
| `region_code` | string | 否 | 空字符串 | 被投企业所属区域编码。 |
| `keyword` | string | 否 | 空字符串 | 被投企业/基金关键词。 |
| `date_range` | dict | None | 否 | - | 投资日期区间 {"startDate","endDate"}。 |
| `rounds` | list[str] | None | 否 | - | 投资轮次，候选 种子轮/天使轮/A轮/B轮/C轮/D轮及以上/战略投资/基石投资/其他。 |
| `company_statuses` | list[str] | None | 否 | - | 被投企业状态，候选 存续/迁入/迁出/注销/吊销/撤销/停业/其他。 |
| `investee_ages` | list[str] | None | 否 | - | 被投年限，候选 三个月内/半年内/一年内/1-3年/3-5年/5-10年/10年以上/未披露。 |
| `sort_desc` | boolean | 否 | True | 投资日期是否降序，默认 True。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：状态码、摘要、数据（总数/投资事件列表/分页）。

### 2.27 `get_industry_policy_list`

**功能**：查询产业相关政策：标题、文号、级别、类型、发布机构、申报状态、涉及产业。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_code` | string | 是 | - | 产业编码。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，默认 SELECTED。 |
| `keyword` | string | 否 | 空字符串 | 关键词。 |
| `region_code` | string | 否 | 空字符串 | 政策所属区域编码。 |
| `levels` | list[str] | None | 否 | - | 政策级别，候选 国家级/省级/市级/区县级。 |
| `policy_types` | list[str] | None | 否 | - | 政策类型，候选 申报通知/政策文件/公示公告/政策解读。 |
| `declare_statuses` | list[str] | None | 否 | - | 申报状态，候选 未开始/进行中/已截止。 |
| `date_range` | dict | None | 否 | - | 发布时间区间 {"startDate","endDate"}。 |
| `sort_desc` | boolean | 否 | True | 发布时间是否降序，默认 True。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：状态码、摘要、数据（政策列表/类型统计/分页）。

### 2.28 `get_industry_policy_detail`

**功能**：查询政策详情：正文、文号、发布机构、申报时间、附件、涉及产业。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `policy_id` | string | 是 | - | 政策编号（来自 get_industry_policy_list）。 |

**出参摘要**：状态码、摘要、数据（政策详情）。

## 3. enterprise

- 入口：`/cece-mcp-servers/enterprise/stream`
- 容器：`entity-mcp-enterprise`
- 说明：保留独立服务；原有 Tool 全部保留
- Tool 数：31

### 3.1 工具索引

| Tool | 功能 |
|---|---|
| `find_companies` | 按企业客观属性（工商/地区/产业/规模/评分/财务/经营行为/融资/风险/知产/资质）圈定企业名单。 区间参数统一为对象：数值 `{min,max}`（万元/人/分），日期 `{startDate,endDate}`； 两端可缺省；`min > max` 返回参数不合法。枚举参数用中文，工具内部转换后端枚举码。 |
| `find_business_opportunity_companies` | 按商机事件（融资到期/新增项目/新增融资/并购抵押等）圈定企业。 |
| `get_enterprise_tags` | 获取企业标签信息：资本市场标签、科技标签、榜单荣誉标签、标准制定标签、 产业标签、风险标签。 |
| `get_enterprise_basic` | 获取企业工商信息：经营状态、企业规模、组织机构代码、工商注册号、 纳税人识别号、登记机关、注册地址、经营范围、注册资本、法定代表人、 成立日期等基础工商登记内容。 |
| `get_enterprise_shareholders` | 获取企业股东信息：整合上市公告口径与工商登记口径的股东构成，包括股东 名称、类型、持股比例、持股数及股份变动情况。 |
| `get_enterprise_management` | 获取企业主要人员/董监高：整合上市公告高管、工商登记高管，以及公司董事、 监事、高级管理人员在其他企业的投资任职情况。 |
| `get_company_graphy` | 查询企业关系网络：法定代表人、实际控制人、股东、对外投资、分支机构等。 |
| `get_businessFinance_graphy` | 查询融资关系网络：创投、股票、债券、银行借款、租赁、信托、应收账款等。 |
| `get_query_winTenderer_tenderee` | 查询企业招投标记录：招标方（发标）与投标方（中标）两组列表。 |
| `get_enterprise_outbound_investment` | 获取企业对外直接投资布局，不含多层穿透。 |
| `get_enterprise_credit_line` | 获取企业授信额度信息。 |
| `get_enterprise_bondHolder` | 获取债券持有人信息：企业债券在不同报告期的持有情况，呈现债券简称、 代码、持有人名称、持仓市值、较上期变动、持仓数量及管理人等信息。 |
| `get_enterprise_change_history` | 查询企业工商变更历史，含变更前/后内容、日期与汇总统计。 |
| `get_enterprise_financing_detail` | 查询企业八类融资的逐笔事件明细。 |
| `get_enterprise_financing_stats` | 查询企业融资统计：按渠道、按年、按类型、按金额四个维度汇总。 |
| `get_enterprise_controller_beneficial` | 查询企业实际控制人与受益所有人。 |
| `get_enterprise_finance_report` | 查询企业财务指标与主营构成。 |
| `get_enterprise_score` | 查询企业价值评分与科创能力评分。 |
| `get_enterprise_supply_chain` | 查询企业供应商 / 客户供销关系与前五大集中度。 |
| `get_enterprise_listing_process` | 查询企业上市状态与 IPO 申报进程。 |
| `get_enterprise_credit_rating` | 查询企业税务评级、进出口信用评级与债券主体评级。 |
| `get_enterprise_product_service` | 查询企业产品服务清单与介绍。 |
| `get_enterprise_branch` | 查询企业分支机构清单。 |
| `get_enterprise_recruitment` | 查询企业公开招聘岗位与学历/趋势/城市统计。 |
| `get_enterprise_risk` | 查询企业风险全量盘点：司法风险 + 经营风险，含分类计数与明细。 |
| `get_enterprise_qualification_honor` | 查询企业资质荣誉全量：科技/绿色/管理体系/荣誉/榜单/标准。 |
| `get_enterprise_intellectual_property` | 查询企业知识产权全量：专利/商标/软著/作品/网站。 |
| `get_enterprise_opinion` | 查询企业舆情事件：事件标题、来源、情绪方向、重要程度、舆情时间等。 |
| `get_enterprise_announcement` | 查询企业公告：A股/H股/新三板公告标题、类型、发布日期、链接等。 |
| `get_enterprise_research_report` | 查询企业研报：研报标题、评级、发布机构、分析师、发布日期、来源链接等。 |
| `search_policy` | 搜索相关政策：按关键词/区域检索政策库，返回政策标题、文号、级别、发布机构、 发布时间、申报状态、涉及产业等。 |

### 3.2 `find_companies`

**功能**：按企业客观属性（工商/地区/产业/规模/评分/财务/经营行为/融资/风险/知产/资质）圈定企业名单。 区间参数统一为对象：数值 `{min,max}`（万元/人/分），日期 `{startDate,endDate}`； 两端可缺省；`min > max` 返回参数不合法。枚举参数用中文，工具内部转换后端枚举码。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `keyword` | string | 否 | 空字符串 | 关键词，全字段模糊检索。 |
| `keyword_scope_types` | list[str] | None | 否 | - | 关键词范围，候选 企业名称/产品服务/企业简介/经营范围/法定代表人/高管/股东/商标/软件著作权/专利/网站；不传=全部。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20（建议 ≤100）。 |
| `sort_by` | string | 否 | 综合评分 | 排序字段，候选 综合评分/科创评分/注册资本/营业收入/空壳风险/集团层级与持股/匹配度。 |
| `sort_order` | string | 否 | 降序 | 排序方向，候选 降序/升序。 |
| `credit_codes` | list[str] | None | 否 | - | 统一社会信用代码列表（18 位）。 |
| `company_ids` | list[str] | None | 否 | - | 内部企业 ID 列表（32 位，仅来自上次检索结果）。 |
| `status_types` | list[str] | None | 否 | - | 经营状态，候选 存续/迁出/吊销/注销/清除/停业/其他。 |
| `org_types` | list[str] | None | 否 | - | 组织类型，候选 有限责任公司/股份有限公司/国有企业/集体所有制/集体/合资/独资/普通合伙/有限合伙/其他内资/分支机构/农民专业合作社/个体工商户/事业单位/社会团体/社会组织/其他。 |
| `nature_types` | list[str] | None | 否 | - | 企业性质，候选 国有/民营/港澳台/外资。 |
| `scale_levels` | list[str] | None | 否 | - | 规模划型，候选 大型/中型/小型/微型。 |
| `employee_range` | dict | None | 否 | - | 员工人数区间（人），`{min,max}`。 |
| `has_phone` | bool | None | 否 | - | 是否披露联系电话。 |
| `has_address` | bool | None | 否 | - | 是否披露经营地址。 |
| `region_codes` | list[str] | None | 否 | - | 所属地区行政区划码列表（6 位，省级含下级）。 |
| `industry_codes` | list[str] | None | 否 | - | 产业编码列表（search_industry_by_name 解析，默认递归下级）。 |
| `industry_type` | string | 否 | 空字符串 | 产业体系，候选 SELECTED/CSF/NSEI/GB/DE（不设默认，须与 industry_codes 成对）。 |
| `geo_center` | dict | None | 否 | - | 圆心坐标 `{longitude,latitude}`（WGS84），须与 geo_radius_km 同给。 |
| `geo_radius_km` | float | None | 否 | - | 检索半径（公里，>0）。 |
| `geo_address_scope` | string | 否 | 空字符串 | 地址口径，候选 全部地址/注册地址/经营地址。 |
| `registered_capital_range` | dict | None | 否 | - | 注册资本区间（万元），`{min,max}`。 |
| `paid_capital_range` | dict | None | 否 | - | 实缴资本区间（万元），`{min,max}`。 |
| `insured_count_range` | dict | None | 否 | - | 社保人数区间（人），`{min,max}`。 |
| `established_date_range` | dict | None | 否 | - | 成立日期区间 `{startDate,endDate}`（YYYY-MM-DD）。 |
| `pe_single_amount_range` | dict | None | 否 | - | 单轮融资金额区间（万元）——后端待改造，传了返回参数不合法。 |
| `pe_total_amount_range` | dict | None | 否 | - | 累计融资金额区间（万元）——后端待改造。 |
| `ipo_date_range` | dict | None | 否 | - | 上市日期区间 `{startDate,endDate}`——后端待改造。 |
| `value_score_levels` | list[str] | None | 否 | - | 综合评分等级，候选 A/B/C/D/E。 |
| `value_score_range` | dict | None | 否 | - | 综合评分原始分区间——后端待改造。 |
| `tech_score_levels` | list[str] | None | 否 | - | 科创评分等级，候选 A+/A/B+/B/C/D。 |
| `tech_score_range` | dict | None | 否 | - | 科创评分原始分区间——后端待改造。 |
| `shell_risk_levels` | list[str] | None | 否 | - | 空壳风险等级，候选 L1/L2/L3/L4/L5。 |
| `shell_risk_score_range` | dict | None | 否 | - | 空壳风险原始分区间——后端待改造。 |
| `marketing_score_levels` | list[str] | None | 否 | - | 营销评分等级，候选 A+/A/B/C/D。 |
| `marketing_score_range` | dict | None | 否 | - | 营销评分原始分区间——后端待改造。 |
| `revenue_levels` | list[str] | None | 否 | - | 营收规模等级 L1~L6（L1 金额最大档）。 |
| `revenue_range` | dict | None | 否 | - | 营收规模区间（万元）——后端待改造。 |
| `total_assets_levels` | list[str] | None | 否 | - | 资产总额等级 L1~L6。 |
| `total_assets_range` | dict | None | 否 | - | 资产总额区间（万元）——后端待改造。 |
| `total_liabilities_levels` | list[str] | None | 否 | - | 负债总额等级 L1~L6。 |
| `total_liabilities_range` | dict | None | 否 | - | 负债总额区间（万元）——后端待改造。 |
| `tax_paid_levels` | list[str] | None | 否 | - | 纳税总额等级 L1~L6。 |
| `tax_paid_range` | dict | None | 否 | - | 纳税总额区间（万元）——后端待改造。 |
| `total_profit_levels` | list[str] | None | 否 | - | 利润总额等级 L1~L6。 |
| `total_profit_range` | dict | None | 否 | - | 利润总额区间（万元）——后端待改造。 |
| `net_profit_levels` | list[str] | None | 否 | - | 净利润总额等级 L1~L6。 |
| `net_profit_range` | dict | None | 否 | - | 净利润区间（万元）——后端待改造。 |
| `net_profit_margin_levels` | list[str] | None | 否 | - | 净利率等级 L1~L6（L1 最优）。 |
| `net_profit_margin_range` | dict | None | 否 | - | 净利率区间（0~1）——后端待改造。 |
| `roa_levels` | list[str] | None | 否 | - | 资产回报率等级 L1~L6。 |
| `roa_range` | dict | None | 否 | - | 资产回报率区间（0~1）——后端待改造。 |
| `roe_levels` | list[str] | None | 否 | - | 股本回报率等级 L1~L6。 |
| `roe_range` | dict | None | 否 | - | 股本回报率区间（0~1）——后端待改造。 |
| `revenue_growth_levels` | list[str] | None | 否 | - | 营收增速等级 L1~L6。 |
| `revenue_growth_range` | dict | None | 否 | - | 营收增速区间（0~1）——后端待改造。 |
| `net_profit_growth_levels` | list[str] | None | 否 | - | 净利润增速等级 L1~L6。 |
| `net_profit_growth_range` | dict | None | 否 | - | 净利润增速区间（0~1）——后端待改造。 |
| `asset_growth_levels` | list[str] | None | 否 | - | 资产总额增速等级 L1~L6。 |
| `asset_growth_range` | dict | None | 否 | - | 资产总额增速区间（0~1）——后端待改造。 |
| `debt_asset_ratio_levels` | list[str] | None | 否 | - | 资产负债率等级 L1~L6（L1 杠杆最重）。 |
| `debt_asset_ratio_range` | dict | None | 否 | - | 资产负债率区间（0~1）——后端待改造。 |
| `finance_report_type` | string | 否 | 空字符串 | 报表口径，候选 合并报表/母公司报表——后端待改造。 |
| `finance_period` | string | 否 | 空字符串 | 统计期间，候选 最新年报/最新季报/滚动 12 个月（TTM）——后端待改造。 |
| `annual_report` | dict | None | 否 | - | 工商年报 `{latest,previous,prior}`，取值 已申报/未申报。 |
| `tax_credit` | dict | None | 否 | - | 税务信用 `{latest,previous,prior}`，取值 是A级/非A级。 |
| `import_export_credit` | dict | None | 否 | - | 进出口信用 `{has}`，取值 是/否。 |
| `recruit` | dict | None | 否 | - | 招聘 `{has,count_levels,within}`；count_levels 多于5/多于10/多于20/多于50。 |
| `invest` | dict | None | 否 | - | 对外投资 `{has,count_levels,within}`。 |
| `tenderee` | dict | None | 否 | - | 招标 `{has,count_levels,within}`。 |
| `win_bid` | dict | None | 否 | - | 中标 `{has,count_levels,within}`。 |
| `change` | dict | None | 否 | - | 工商变更 `{has,within,one_year_types}`；one_year_types 候选 股东变更/经营范围变更/主要人员变更/地址变更/法定代表人变更/企业名称变更。 |
| `branch` | dict | None | 否 | - | 分支机构 `{has,is_branch,count_levels,within}`。 |
| `supplier` | dict | None | 否 | - | 供应商 `{has,count_levels}`。 |
| `customer` | dict | None | 否 | - | 客户 `{has,count_levels}`。 |
| `pe` | dict | None | 否 | - | 创投融资 `{has,within}`。 |
| `pe_round_types` | list[str] | None | 否 | - | 融资轮次，候选 未融资/天使轮/A轮/B轮/C轮/D轮及以后/战略投资/基石投资/其他。 |
| `listed_exchange_types` | list[str] | None | 否 | - | 上市板块，候选 上交所主板/科创板/深交所主板/创业板/北交所/新三板/港交所主板/港交所创业板/未上市。 |
| `ipo_applying_boards` | list[str] | None | 否 | - | 上市申报中板块，候选 主板/科创板/创业板/北交所。 |
| `ipo_terminated_boards` | list[str] | None | 否 | - | 上市申报终止板块，候选 主板/科创板/创业板/北交所。 |
| `delisted_exchange_types` | list[str] | None | 否 | - | 退市板块，候选 上交所主板/科创板/深交所主板/创业板/北交所/新三板/港交所主板/港交所创业板。 |
| `stock_add_within_levels` | list[str] | None | 否 | - | 股票增发时间，候选 近1个月/近3个月/近1年/近3年。 |
| `bond` | dict | None | 否 | - | 债券融资 `{has,within,due_within}`。 |
| `receivable_finance` | dict | None | 否 | - | 应收账款融资 `{has,within,due_within}`。 |
| `lease_finance` | dict | None | 否 | - | 租赁融资 `{has,within,due_within}`。 |
| `trust_finance` | dict | None | 否 | - | 信托融资 `{has,within,due_within}`。 |
| `bank_loan` | dict | None | 否 | - | 银行借款 `{has,within,due_within}`。 has_penalty ~ has_reorg: 21 个风险信号布尔（行政处罚/经营异常/严重违法/欠税/税收违法/环保处罚/债券违约/股权出质/动产抵押/土地抵押/清算/失信/被执行/限高/终本/立案/法院公告/开庭公告/裁判文书/股权冻结/破产重整）。 patent ~ website: 知识产权对象 `{has,count_levels,within}`（专利/发明申请/发明授权/实用新型/外观设计/高价值专利/软著/作品著作权/商标/网站）。 has_circuit_layout ~ has_plant_variety: 专项资质布尔（集成电路布图/农作物新品种/国家新药/一级中药保护品种/植物新品种）。 |
| `has_penalty` | bool | None | 否 | - |  |
| `has_operate_exception` | bool | None | 否 | - |  |
| `has_serious_violation` | bool | None | 否 | - |  |
| `has_tax_owe` | bool | None | 否 | - |  |
| `has_tax_illegal` | bool | None | 否 | - |  |
| `has_env_punishment` | bool | None | 否 | - |  |
| `has_bond_default` | bool | None | 否 | - |  |
| `has_stock_pledge` | bool | None | 否 | - |  |
| `has_movable_pledge` | bool | None | 否 | - |  |
| `has_land_mortgage` | bool | None | 否 | - |  |
| `has_liquidation` | bool | None | 否 | - |  |
| `has_dishonest` | bool | None | 否 | - |  |
| `has_executed` | bool | None | 否 | - |  |
| `has_limit_high_consume` | bool | None | 否 | - |  |
| `has_final_case` | bool | None | 否 | - |  |
| `has_register_party` | bool | None | 否 | - |  |
| `has_court_party` | bool | None | 否 | - |  |
| `has_court_notice_party` | bool | None | 否 | - |  |
| `has_judgement` | bool | None | 否 | - |  |
| `has_assistance` | bool | None | 否 | - |  |
| `has_reorg` | bool | None | 否 | - |  |
| `patent` | dict | None | 否 | - |  |
| `invention_application` | dict | None | 否 | - |  |
| `invention_grant` | dict | None | 否 | - |  |
| `utility_patent` | dict | None | 否 | - |  |
| `design_patent` | dict | None | 否 | - |  |
| `high_value_patent` | dict | None | 否 | - |  |
| `software_copyright` | dict | None | 否 | - |  |
| `work_copyright` | dict | None | 否 | - |  |
| `trademark` | dict | None | 否 | - |  |
| `website` | dict | None | 否 | - |  |
| `has_circuit_layout` | bool | None | 否 | - |  |
| `has_crop_variety` | bool | None | 否 | - |  |
| `has_new_drug` | bool | None | 否 | - |  |
| `has_chinese_medicine_variety` | bool | None | 否 | - |  |
| `has_plant_variety` | bool | None | 否 | - |  |
| `has_tech_score` | bool | None | 否 | - | 是否有科技评分。 |
| `org_subject_only` | bool | None | 否 | - | 仅看非企业组织机构。 |
| `honor_types` | list[str] | None | 否 | - | 荣誉类目，候选 科技资质/排行榜单/标准制定/荣誉奖项/绿色资质/资质证书（多类目为 AND）。 |
| `honor_codes` | list[str] | None | 否 | - | 荣誉叶子编码列表（来自 get_honor_tree，如 tech_qual_010101）。 |

**出参摘要**：total / page / page_size / has_more / effective_filters / items。

### 3.3 `find_business_opportunity_companies`

**功能**：按商机事件（融资到期/新增项目/新增融资/并购抵押等）圈定企业。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `opportunity_time_window` | string | 否 | 空字符串 | 商机时间窗，候选 近3天/近一周/近1个月/近3个月/近6个月/自定义。 |
| `opportunity_date_range` | dict | None | 否 | - | 自定义时间区间 `{startDate,endDate}`（仅时间窗=自定义时传）。 |
| `opportunity_types` | list[str] | None | 否 | - | 商机类型，候选 融资到期/新增项目/新增融资/并购抵押/新设机构/新增资质/新增知识产权/专利交易/经营扩张/资金理财。 |
| `value_score_levels` | list[str] | None | 否 | - | 综合评分等级，候选 A/B/C/D/E。 |
| `industry_codes` | list[str] | None | 否 | - | 产业编码列表（search_industry_by_name 解析）。 |
| `industry_type` | string | 否 | 空字符串 | 产业体系，候选 SELECTED/CSF/NSEI/GB/DE。 |
| `region_codes` | list[str] | None | 否 | - | 所属地区行政区划码列表。 |
| `scale_levels` | list[str] | None | 否 | - | 规模划型，候选 大型/中型/小型/微型。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：total / page / page_size / has_more / effective_filters / items。

### 3.4 `get_enterprise_tags`

**功能**：获取企业标签信息：资本市场标签、科技标签、榜单荣誉标签、标准制定标签、 产业标签、风险标签。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称（简称请先用主体识别服务的 search_enterprise_by_name 解析）。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码（需求要求补充的入参，可选），与名称 一并传给上游做主体校验。 |

**出参摘要**：status 及 data（成功时）或 error_message。

### 3.5 `get_enterprise_basic`

**功能**：获取企业工商信息：经营状态、企业规模、组织机构代码、工商注册号、 纳税人识别号、登记机关、注册地址、经营范围、注册资本、法定代表人、 成立日期等基础工商登记内容。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码，可选核验入参。 |

**出参摘要**：status 及 data（成功时）或 error_message。

### 3.6 `get_enterprise_shareholders`

**功能**：获取企业股东信息：整合上市公告口径与工商登记口径的股东构成，包括股东 名称、类型、持股比例、持股数及股份变动情况。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码，可选核验入参。 |

**出参摘要**：status 及 data（成功时，data.上市公告股东 / data.工商登记股东）或 error_message。

### 3.7 `get_enterprise_management`

**功能**：获取企业主要人员/董监高：整合上市公告高管、工商登记高管，以及公司董事、 监事、高级管理人员在其他企业的投资任职情况。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码，可选核验入参。 |

**出参摘要**：status 及 data（成功时，data.上市公告主要人员 / data.工商登记主要 人员 / data.董监高投资任职）或 error_message。

### 3.8 `get_company_graphy`

**功能**：查询企业关系网络：法定代表人、实际控制人、股东、对外投资、分支机构等。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称，精确匹配。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码，可选核验入参。 |
| `depth` | integer | 否 | 1 | 穿透层数，默认 1，最大 3。 |
| `limit` | integer | 否 | 50 | 单层节点上限，默认 50，最大 100。 |
| `relation_types` | list[str] | None | 否 | - | 关系类型，候选 SHAREHOLDER/INVEST/BRANCH/EXECUTIVE。 |

**出参摘要**：状态码、摘要、数据（关系列表/是否被截断）。

### 3.9 `get_businessFinance_graphy`

**功能**：查询融资关系网络：创投、股票、债券、银行借款、租赁、信托、应收账款等。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码，可选核验入参。 |
| `depth` | integer | 否 | 1 | 展开层数，默认 1，最大 3。 |
| `limit` | integer | 否 | 50 | 单侧节点上限，默认 50，最大 100。 |

**出参摘要**：状态码、摘要、数据（名称/左侧/右侧/是否被截断）。

### 3.10 `get_query_winTenderer_tenderee`

**功能**：查询企业招投标记录：招标方（发标）与投标方（中标）两组列表。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码，可选核验入参。 |
| `role` | string | 否 | BOTH | 角色，候选 TENDERING/WINNING/BOTH，默认 BOTH。 |
| `date_range` | dict | None | 否 | - | 公告日期区间 {"startDate":"YYYY-MM-DD","endDate":"YYYY-MM-DD"}。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20，上限 50。 |

**出参摘要**：状态码、摘要、数据（招标项目/投标项目/统计）。

### 3.11 `get_enterprise_outbound_investment`

**功能**：获取企业对外直接投资布局，不含多层穿透。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码，可选核验入参。 |
| `status_list` | list[str] | None | 否 | - | 被投企业状态筛选，如 ["存续"]。 |
| `sort` | string | 否 | INVEST_AMOUNT | 排序，候选 INVEST_AMOUNT（默认）/RATIO/ESTABLISH_DATE。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20，上限 100。 |

**出参摘要**：状态码、摘要、数据（总数/被投企业列表/分页/口径说明）。

### 3.12 `get_enterprise_credit_line`

**功能**：获取企业授信额度信息。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码，可选核验入参。 |
| `date_range` | dict | None | 否 | - | 披露日期区间 {"startDate":"YYYY-MM-DD","endDate":"YYYY-MM-DD"}。 |
| `report_period` | string | 否 | 空字符串 | 报告期，格式 YYYY-MM-DD。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：状态码、摘要、数据（总数/列表）。

### 3.13 `get_enterprise_bondHolder`

**功能**：获取债券持有人信息：企业债券在不同报告期的持有情况，呈现债券简称、 代码、持有人名称、持仓市值、较上期变动、持仓数量及管理人等信息。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：status 及 data（成功时）或 error_message。

### 3.14 `get_enterprise_change_history`

**功能**：查询企业工商变更历史，含变更前/后内容、日期与汇总统计。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码，可选核验入参。 |
| `change_types` | list[str] | None | 否 | - | 变更事项关键词，多选取并集；如 注册资本变更/名称变更。 |
| `date_range` | dict | None | 否 | - | 变更日期区间 {"startDate":"YYYY-MM-DD","endDate":"YYYY-MM-DD"}。 |
| `page` | integer | 否 | 1 | 页码，默认 1；上游分页暂未生效，保留参数。 |

**出参摘要**：状态码、摘要、数据（企业名称/统一社会信用代码/变更记录/统计/分页/口径说明）。

### 3.15 `get_enterprise_financing_detail`

**功能**：查询企业八类融资的逐笔事件明细。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码，可选核验入参。 |
| `types` | list[str] | None | 否 | - | 融资类型，候选 创投融资/股票融资/债券融资/应收账款/租赁融资/信托融资/银行借款/其他融资，默认全部。 |
| `rounds` | list[str] | None | 否 | - | 融资轮次，仅创投融资生效。 |
| `stock_types` | list[str] | None | 否 | - | 股票融资子类型，候选 A股IPO/A股增发/A股配股/港股IPO/港股增发/新三板发行。 |
| `bond_rating` | list[str] | None | 否 | - | 债券评级，仅债券融资生效，候选 AAA/AA+/AA/AA-/A+/A/A-及以下。 |
| `date_range` | dict | None | 否 | - | 融资日期区间 {"startDate":"YYYY-MM-DD","endDate":"YYYY-MM-DD"}。 |
| `amount_range` | dict | None | 否 | - | 折人民币金额区间（万元）{"min":10000,"max":50000}。 |
| `sort` | dict | None | 否 | - | 排序 {"field":"融资日期\|融资金额","order":"desc\|asc"}，默认融资日期降序。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20，上限 1000。 |

**出参摘要**：状态码、摘要、数据（融资事件/分页/口径说明）。

### 3.16 `get_enterprise_financing_stats`

**功能**：查询企业融资统计：按渠道、按年、按类型、按金额四个维度汇总。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码，可选核验入参。 |
| `types` | list[str] | None | 否 | - | 融资类型，默认全部（八类）。 |
| `date_range` | dict | None | 否 | - | 融资日期区间 {"startDate":"YYYY-MM-DD","endDate":"YYYY-MM-DD"}。 |
| `dimension` | list[str] | None | 否 | - | 维度，候选 按渠道/按年/按类型/按金额，默认全部。 |

**出参摘要**：状态码、摘要、数据（按渠道汇总/按年汇总/年份未知/类型分布/金额分布）。

### 3.17 `get_enterprise_controller_beneficial`

**功能**：查询企业实际控制人与受益所有人。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码，可选核验入参。 |
| `include_beneficial` | boolean | 否 | True | 是否同时返回受益所有人，默认 True。 |

**出参摘要**：状态码、摘要、数据（实际控制人/受益所有人/合规声明）。

### 3.18 `get_enterprise_finance_report`

**功能**：查询企业财务指标与主营构成。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码，可选核验入参。 |
| `indicators` | list[str] | None | 否 | - | 指标，候选 营业收入/营收同比/净利润/净利同比/总资产/净资产/总负债/资产负债率/流动比率/速动比率/主营构成，默认全部。 |
| `business_dimension` | string | 否 | 按产品 | 主营构成口径，候选 按产品（默认）/按行业/按地区。 |
| `year` | int | None | 否 | - | 主营构成报告年度；不传时由接口返回可用年报。 |
| `top_n` | integer | 否 | 0 | 分部 Top N，默认 0 = 全部。 |

**出参摘要**：状态码、摘要、数据（财务指标/主营构成-当年/主营构成-历年/可选年份/口径说明）。

### 3.19 `get_enterprise_score`

**功能**：查询企业价值评分与科创能力评分。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码，可选核验入参。 |
| `score_types` | list[str] | None | 否 | - | 评分类型，候选 价值分/科创分，默认全部。 |

**出参摘要**：状态码、摘要、数据（价值评分/科创评分/评分日期）。

### 3.20 `get_enterprise_supply_chain`

**功能**：查询企业供应商 / 客户供销关系与前五大集中度。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码，可选核验入参。 |
| `role` | string | 否 | 全部 | 角色，候选 供应商/客户/全部，默认全部。 |
| `top_n` | integer | 否 | 20 | 每类返回条数，默认 20。 |

**出参摘要**：状态码、摘要、数据（供应商/客户/集中度）。

### 3.21 `get_enterprise_listing_process`

**功能**：查询企业上市状态与 IPO 申报进程。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码，可选核验入参。 |
| `include_unlock` | boolean | 否 | True | 是否返回解禁记录（当前上游未接入，保留参数）。 |

**出参摘要**：状态码、摘要、数据（上市状态/IPO进程/解禁记录）。

### 3.22 `get_enterprise_credit_rating`

**功能**：查询企业税务评级、进出口信用评级与债券主体评级。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码，可选核验入参。 |
| `types` | list[str] | None | 否 | - | 评级类型，候选 税务评级/进出口信用评级/债券主体评级，默认全部。 |

**出参摘要**：状态码、摘要、数据（税务评级/进出口信用评级/债券主体评级）。

### 3.23 `get_enterprise_product_service`

**功能**：查询企业产品服务清单与介绍。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码，可选核验入参。 |
| `top_n` | integer | 否 | 20 | 返回条数，默认 20。 |

**出参摘要**：状态码、摘要、数据（产品清单）。

### 3.24 `get_enterprise_branch`

**功能**：查询企业分支机构清单。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码，可选核验入参。 |
| `province` | string | 否 | 空字符串 | 按分支机构所在省份筛选，如 广西壮族自治区。 |
| `top_n` | integer | 否 | 50 | 返回条数，默认 50。 |

**出参摘要**：状态码、摘要、数据（总数/分支机构）。

### 3.25 `get_enterprise_recruitment`

**功能**：查询企业公开招聘岗位与学历/趋势/城市统计。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码，可选核验入参。 |
| `keyword` | string | 否 | 空字符串 | 职位名称/描述包含匹配。 |
| `province` | list[str] | None | 否 | - | 办公省份列表。 |
| `city` | list[str] | None | 否 | - | 办公地市列表。 |
| `education_levels` | list[str] | None | 否 | - | 学历要求列表。 |
| `experience_levels` | list[str] | None | 否 | - | 经验要求列表。 |
| `date_range` | dict | None | 否 | - | 公告日期区间 {"startDate":"YYYY-MM-DD","endDate":"YYYY-MM-DD"}。 |
| `sort` | string | 否 | 公告日期降序 | 公告日期降序（默认）/公告日期升序。 |
| `include_stats` | boolean | 否 | True | 是否返回学历结构/招聘趋势/城市分布，默认 True。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20，最大 100。 |

**出参摘要**：状态码、摘要、数据（概览/学历结构/招聘趋势/城市分布/岗位列表/分页/口径说明）。

### 3.26 `get_enterprise_risk`

**功能**：查询企业风险全量盘点：司法风险 + 经营风险，含分类计数与明细。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `risk_group` | string | 否 | ALL | 风险分组，候选 JUDICIAL/OPERATION/ALL，默认 ALL。 |
| `risk_types` | list[str] | None | 否 | - | 风险类型名称筛选（如 行政处罚/失信被执行人）。 |
| `date_range` | dict | None | 否 | - | 日期区间 {"startDate":"YYYY-MM-DD","endDate":"YYYY-MM-DD"}。 |
| `date_within` | string | 否 | ALL | 时间范围，候选 ALL/1Y/3Y（兼容旧参数）。 |
| `detail_limit` | integer | 否 | 10 | 每类明细条数，默认 10，最大 50。 |

**出参摘要**：状态码、摘要、数据（分类计数/风险总数/明细/风险等级）。

### 3.27 `get_enterprise_qualification_honor`

**功能**：查询企业资质荣誉全量：科技/绿色/管理体系/荣誉/榜单/标准。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码，可选核验入参。 |
| `categories` | list[str] | None | 否 | - | 分类，候选 TECH/GREEN/MANAGEMENT/HONOR/RANKING/STANDARD，默认全部。 |
| `qualify_year` | int | list[int] | None | 否 | - | 限定获证年份，可传单年或年份列表。 |

**出参摘要**：状态码、摘要、数据（科技资质/绿色资质/管理体系认证/荣誉奖项/榜单排名/标准制定/计数）。

### 3.28 `get_enterprise_intellectual_property`

**功能**：查询企业知识产权全量：专利/商标/软著/作品/网站。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码，可选核验入参。 |
| `types` | list[str] | None | 否 | - | 类型，候选 专利/发明专利/实用新型/外观设计/商标/软件著作权/作品著作权/网站备案，默认全部。 |
| `top_n` | integer | 否 | 20 | 每类明细条数，默认 20，最大 100。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |

**出参摘要**：状态码、摘要、数据（分类计数/有效性汇总/明细/趋势/分页）。

### 3.29 `get_enterprise_opinion`

**功能**：查询企业舆情事件：事件标题、来源、情绪方向、重要程度、舆情时间等。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |

**出参摘要**：状态码 及 舆情事件列表（成功时）。

### 3.30 `get_enterprise_announcement`

**功能**：查询企业公告：A股/H股/新三板公告标题、类型、发布日期、链接等。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |

**出参摘要**：状态码 及 公告列表（成功时）。

### 3.31 `get_enterprise_research_report`

**功能**：查询企业研报：研报标题、评级、发布机构、分析师、发布日期、来源链接等。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称。 |

**出参摘要**：状态码 及 研报列表（成功时）。

### 3.32 `search_policy`

**功能**：搜索相关政策：按关键词/区域检索政策库，返回政策标题、文号、级别、发布机构、 发布时间、申报状态、涉及产业等。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `keyword` | string | 否 | 空字符串 | 政策关键词，如"新能源汽车"、"专精特新"，不筛选传空字符串。 |
| `region` | string | 否 | 空字符串 | 区域名称（如"江苏省"），不筛选传空字符串。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：状态码 及 政策列表（成功时）。

## 4. research+policy+news+patent

- 入口：`/cece-mcp-servers/knowledge/stream`
- 容器：`entity-mcp-knowledge`
- 说明：research + policy + news；现有专利工具仍留在 industry
- Tool 数：7

### 4.1 工具索引

| Tool | 功能 |
|---|---|
| `search_reports` | 研报检索：按关键词+报告类型/时间/机构/页数/产业/分析师/公司/评级变动筛选，分页返回。 |
| `get_report_detail` | 研报详情：PDF 链接、封面、原始来源、摘要、产业标签、分析师与关联公司。 |
| `search_report_graphs` | 研报图表检索：按关键词（仅图表标题）检索研报图表，返回图片链接与所属报告信息。 |
| `policy_advance_search` | 高级政策搜索：按关键词与多维度标签筛选政策文件，分页返回政策列表。 |
| `get_policy_detail` | 获取单条政策的完整信息：政策全文、附件列表、AI 摘要、产业标签与申报时间。 |
| `search_opinion_events` | 按企业检索舆情事件，返回标题、摘要、发布时间、事件类型、情感倾向等。 |
| `get_opinion_analysis` | 聚合企业舆情分析：情绪分布、舆情趋势、事件热词。 |

### 4.2 `search_reports`

**功能**：研报检索：按关键词+报告类型/时间/机构/页数/产业/分析师/公司/评级变动筛选，分页返回。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `keyword` | string | 否 | 空字符串 | 标题/正文关键词。 |
| `report_type` | list[str] | str | None | 否 | - | 报告类型，候选 产业观察/行业策略/行业分析/行业数据/公司研究/行业定期报告/ 宏观经济/行业深度研究/行业专题/行业资讯/行业事件点评/行业调研。 |
| `publish_time_start` | string | 否 | 空字符串 | 发布时间起（YYYY-MM-DD）。 |
| `publish_time_end` | string | 否 | 空字符串 | 发布时间止（YYYY-MM-DD）。 |
| `org_type` | list[str] | None | 否 | - | 机构类型，候选 券商/基金期货/投行/银行/其他机构。 |
| `report_page` | string | 否 | 空字符串 | 报告页数，候选 0-10页/11-50页/50页以上。 |
| `industry_code` | string | 否 | 空字符串 | 产业代码（search_industry_by_name 解析）。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，候选 SELECTED/CSF/NSEI/GB/DE，默认 SELECTED。 |
| `publisher_name` | string | 否 | 空字符串 | 研究机构名称关键词。 |
| `analyst` | string | 否 | 空字符串 | 分析师姓名。 |
| `related_company` | string | 否 | 空字符串 | 关联公司简称或股票代码。 |
| `rating_change` | list[str] | str | None | 否 | - | 评级变动，候选 首次评级/评级调高/评级维持/评级调低/未评级。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20（上限 100）。 |

**出参摘要**：状态码 及 总数/页码/每页数量/报告列表。

### 4.3 `get_report_detail`

**功能**：研报详情：PDF 链接、封面、原始来源、摘要、产业标签、分析师与关联公司。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `report_id` | string | 是 | - | 报告ID（来自 search_reports 返回的报告ID）。 |

**出参摘要**：状态码 及 报告详情字段。

### 4.4 `search_report_graphs`

**功能**：研报图表检索：按关键词（仅图表标题）检索研报图表，返回图片链接与所属报告信息。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `keyword` | string | 否 | 空字符串 | 图表标题关键词。 |
| `report_type` | list[str] | str | None | 否 | - | 报告类型，候选同 search_reports。 |
| `publish_time_start` | string | 否 | 空字符串 | 发布时间起（YYYY-MM-DD）。 |
| `publish_time_end` | string | 否 | 空字符串 | 发布时间止（YYYY-MM-DD）。 |
| `org_type` | list[str] | None | 否 | - | 机构类型，候选 券商/基金期货/投行/银行/其他机构。 |
| `industry_code` | string | 否 | 空字符串 | 产业代码（search_industry_by_name 解析）。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，默认 SELECTED。 |
| `publisher_name` | string | 否 | 空字符串 | 研究机构名称关键词。 |
| `analyst` | string | 否 | 空字符串 | 分析师姓名。 |
| `related_company` | string | 否 | 空字符串 | 关联公司简称或股票代码。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20（上限 100）。 |

**出参摘要**：状态码 及 总数/页码/每页数量/图表列表。

### 4.5 `policy_advance_search`

**功能**：高级政策搜索：按关键词与多维度标签筛选政策文件，分页返回政策列表。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `keyword` | string | 否 | 空字符串 | 关键词（标题/正文/文号）。 |
| `level` | list[str] | None | 否 | - | 政策级别，候选 国家级/省级/市级/区县级。 |
| `region_code` | list[str] | None | 否 | - | 区域行政区划码列表，如 ["310000"]。 |
| `theme` | list[str] | None | 否 | - | 政策主题，候选 园区政策/资金补助/减税降费/科技创新/设备更新/荣誉资质/专家人才/ 就业创业/品牌建设/产业发展/上市并购/转型转产/技术改造/招商引资/产业基金/ 社会保障/知识产权/消费促进/乡村振兴。 |
| `status` | list[str] | None | 否 | - | 政策阶段，候选 征求意见稿/试点试行文件/正式印发稿/政策文件修订/政策文件废止/ 转发文件/暂行规定/暂停执行规定。 |
| `regulation_type` | list[str] | None | 否 | - | 调控类型，候选 培育类/限制类/淘汰类/规范类/保障类/监管类。 |
| `dept_type` | list[str] | None | 否 | - | 发布机构类型，候选 人民政府/发改部门/经信部门/科技部门/财税部门/人社部门/ 住建部门/农业农村/商务部门/文旅部门/市监部门(知识产权)/管委会/其他。 |
| `tp` | string | 否 | 空字符串 | 政策类型，候选 政策文件/申报通知/公示公告/政策解读。 |
| `company_scale` | list[str] | str | None | 否 | - | 企业规模，候选 大型企业/中型企业/小型企业/微型企业。 |
| `company_nature` | list[str] | str | None | 否 | - | 企业性质，候选 国有企业/民营企业/港澳台投资企业/外商投资企业。 |
| `large_ent` | string | 否 | 空字符串 | 规上企业，候选 是/否。 |
| `tech_qual` | list[str] | str | None | 否 | - | 科技资质名称列表（如 高新技术企业/专精特新小巨人企业）。 |
| `green_qual` | list[str] | str | None | 否 | - | 绿色资质名称列表（如 绿色工厂/绿色制造企业）。 |
| `industry_code` | string | 否 | 空字符串 | 产业编码（search_industry_by_name 解析）。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，候选 SELECTED/CSF/NSEI/GB/DE，默认 SELECTED。 |
| `publish_time_start` | string | 否 | 空字符串 | 发布时间起（YYYY-MM-DD）。 |
| `publish_time_end` | string | 否 | 空字符串 | 发布时间止（YYYY-MM-DD）。 |
| `declare_status` | list[str] | None | 否 | - | 申报状态，候选 申报未开始/申报进行中/申报已截止。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20（上限 100）。 |

**出参摘要**：状态码 及 总数/页码/每页数量/政策列表。

### 4.6 `get_policy_detail`

**功能**：获取单条政策的完整信息：政策全文、附件列表、AI 摘要、产业标签与申报时间。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `policy_id` | integer | 是 | - | 政策ID（来自 policy_advance_search 返回的政策ID）。 |

**出参摘要**：状态码 及 政策详情字段。

### 4.7 `search_opinion_events`

**功能**：按企业检索舆情事件，返回标题、摘要、发布时间、事件类型、情感倾向等。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 否 | 空字符串 | 企业工商登记全称；与 credit_code 至少传一个。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码；与 company_name 至少传一个，优先使用。 |
| `start_date` | string | 否 | 空字符串 | 发布时间起，YYYY-MM-DD，可选。 |
| `end_date` | string | 否 | 空字符串 | 发布时间止，YYYY-MM-DD，可选。 |
| `event_type` | list[str] | None | 否 | - | 事件类型，候选 违法违规/财务预警/管理预警/经营预警/市场预警/ 信用预警/资本运作/公司经营/其他类型；不传不限。 |
| `emotion_direction` | list[str] | None | 否 | - | 情感倾向，候选 正面/中性/负面；不传不限。 |
| `emotion_importance` | list[str] | None | 否 | - | 情感重要度，候选 一星/二星/三星；不传不限。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页数量，默认 20，最大 100。 |

**出参摘要**：状态码、摘要、总数、页码、每页数量、舆情列表。

### 4.8 `get_opinion_analysis`

**功能**：聚合企业舆情分析：情绪分布、舆情趋势、事件热词。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 否 | 空字符串 | 企业工商登记全称；与 credit_code 至少传一个。 |
| `credit_code` | string | 否 | 空字符串 | 统一社会信用代码；与 company_name 至少传一个。 |
| `start_date` | string | 否 | 空字符串 | 统计开始日期，YYYY-MM-DD，可选；不传默认最近 30 天。 |
| `end_date` | string | 否 | 空字符串 | 统计结束日期，YYYY-MM-DD，可选；不传默认当天。 |

**出参摘要**：状态码、摘要、情绪分布、舆情趋势、事件热词。

## 5. park+group+talent+person

- 入口：`/cece-mcp-servers/entity/stream`
- 容器：`entity-mcp-organization`
- 说明：park + talent + person；现有集团解析仍留在 NER
- Tool 数：15

### 5.1 工具索引

| Tool | 功能 |
|---|---|
| `find_park` | 按行政区划、级别、类型与名称关键词检索园区。 |
| `find_development_zone` | 按行政区划、级别与名称关键词检索开发区（仅开发区）。 |
| `get_park_region_overview` | 统计区域园区格局：总量、级别分布、类型分布，可选返回园区点位。 |
| `get_park_detail` | 获取单个园区完整档案与子园区清单。 |
| `get_park_company_profile` | 获取园区企业资质计数与注册资本/规模/成立年限/性质分布。 |
| `get_park_industry_distribution` | 获取园区产业分布 Top N。 |
| `get_talent_basic` | 查询科技人才基本信息：档案、研究方向、产业标签、荣誉。 |
| `get_talent_career` | 查询科技人才任职履历与流动情况。 |
| `get_talent_research` | 查询科技人才科研成果（期刊/会议论文、专利、年度活跃度）。 |
| `find_talents` | 检索科技人才候选名单（按产业/机构/关键词/评分指数等）。 |
| `get_talent_industry_links` | 查询某产业的人才规模与区域分布（按研究方向归属产业）。 |
| `get_talent_person_link` | 人才（科研域）与工商人物（person_id）映射关系。 |
| `get_person_enterprise_relations` | 查询人物与企业的全部关联关系（法人/持股/受益所有人/实控人/任职/关联汇总）。 |
| `get_person_basic` | 查询人物基本信息（工商人物域）：基本信息、当前任职、所属集团、标签。 |
| `get_person_partner` | 查询人物的合作伙伴，包含合作详情（共同企业、角色、持股比例等）。 |

### 5.2 `find_park`

**功能**：按行政区划、级别、类型与名称关键词检索园区。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `region_code` | string | 否 | 空字符串 | 6 位行政区划码，如 450000；与 province/city/district 二选一。 province / city / district: 行政区划中文名，可只传 province。 |
| `province` | string | 否 | 空字符串 |  |
| `city` | string | 否 | 空字符串 |  |
| `district` | string | 否 | 空字符串 |  |
| `park_class` | list[str] | None | 否 | - | 级别筛选，候选 国家级/省级/市级/其他，多值并集。 |
| `park_type` | string | 否 | 空字符串 | 园区类型，单选，如 经济技术开发区/高新技术产业开发区。 |
| `keyword` | string | 否 | 空字符串 | 园区名片段，如「汽车」。 |
| `order_by` | string | 否 | 企业数量 | 排序字段，候选 企业数量（默认）/子园区数/面积/级别/类型。 |
| `order_type` | string | 否 | 降序 | 排序方向，候选 降序（默认）/升序。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20，最大 100。 |

**出参摘要**：状态码、摘要、总数、页码、每页数量、园区列表。

### 5.3 `find_development_zone`

**功能**：按行政区划、级别与名称关键词检索开发区（仅开发区）。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `region_code` | string | 否 | 空字符串 | 6 位行政区划码；与 province/city/district 二选一。 province / city / district: 行政区划中文名。 |
| `province` | string | 否 | 空字符串 |  |
| `city` | string | 否 | 空字符串 |  |
| `district` | string | 否 | 空字符串 |  |
| `park_class` | list[str] | None | 否 | - | 级别筛选，候选 国家级/省级，多值并集。 |
| `keyword` | string | 否 | 空字符串 | 开发区名片段，如「高新」。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20，最大 100。 |

**出参摘要**：状态码、摘要、总数、页码、每页数量、开发区列表。

### 5.4 `get_park_region_overview`

**功能**：统计区域园区格局：总量、级别分布、类型分布，可选返回园区点位。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `scope` | string | 否 | 全部园区 | 统计范围，候选 全部园区（默认）/仅开发区。 region_code / province / city: 行政区划码或中文名，省级统计只需 province。 |
| `region_code` | string | 否 | 空字符串 |  |
| `province` | string | 否 | 空字符串 |  |
| `city` | string | 否 | 空字符串 |  |
| `park_class` | list[str] | None | 否 | - | 先按级别筛选，候选 国家级/省级/市级/其他。 |
| `park_type` | string | 否 | 空字符串 | 先按类型筛选，单选。 |
| `bbox` | dict | None | 否 | - | 地图范围 {"min_lng","min_lat","max_lng","max_lat"}，传入时尝试返回园区点位。 |

**出参摘要**：状态码、摘要、总量、级别分布、类型分布、园区点位、数据说明。

### 5.5 `get_park_detail`

**功能**：获取单个园区完整档案与子园区清单。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `park_id` | string | 是 | - | 园区 ID，来自 find_park / find_development_zone。 |
| `with_son_park` | boolean | 否 | True | 是否返回子园区清单，默认 true。 |
| `addr_type` | string | 否 | 全部 | 企业统计口径，候选 全部（默认）/按注册地址/按经营地址。 |

**出参摘要**：状态码、摘要、园区基础信息与子园区列表。

### 5.6 `get_park_company_profile`

**功能**：获取园区企业资质计数与注册资本/规模/成立年限/性质分布。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `park_name` | string | 是 | - | 园区正式全名，如「柳州高新技术产业开发区」。 |
| `company_type` | string | 否 | 全部企业 | 细分口径，默认 全部企业；候选 高新技术企业/科技型中小企业/ 专精特新中小企业/专精特新小巨人/制造业单项冠军/企业技术中心/标准制定企业/ A股上市/新三板企业/发债企业/私募创投企业。 |
| `addr_type` | string | 否 | 全部 | 统计口径，候选 全部（默认）/按注册地址/按经营地址。 |

**出参摘要**：状态码、摘要、园区名称、企业总数、资质企业计数、四个维度分布。

### 5.7 `get_park_industry_distribution`

**功能**：获取园区产业分布 Top N。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `park_id` | string | 是 | - | 园区 ID，来自 find_park / find_development_zone。 |
| `industry_type` | string | 否 | GB | 产业体系，候选 GB（国标行业，默认）/NSEI（国战新产业）/SELECTED（新华产业链）。 |
| `top_n` | integer | 否 | 10 | 返回前 N 个节点，默认 10，最大 50。 |

**出参摘要**：状态码、摘要、产业体系、产业分布。

### 5.8 `get_talent_basic`

**功能**：查询科技人才基本信息：档案、研究方向、产业标签、荣誉。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `talent_id` | string | 是 | - | 人才编号（来自 find_talents）。 |
| `sections` | list[str] | None | 否 | - | 需要的板块，候选 PROFILE/RESEARCH_AREAS/INDUSTRY/HONORS，默认全部。 |

**出参摘要**：状态码 及 人才档案（basic/research_areas/industry_tags/honors/counts）。

### 5.9 `get_talent_career`

**功能**：查询科技人才任职履历与流动情况。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `talent_id` | string | 是 | - | 人才编号。 |
| `date_range` | dict | None | 否 | - | 任职开始时间区间 `{startDate,endDate}`（可选）。 |
| `include_current` | boolean | 否 | True | 是否包含当前任职，默认 true。 |

**出参摘要**：状态码 及 履历列表、流动情况、coverage_note。

### 5.10 `get_talent_research`

**功能**：查询科技人才科研成果（期刊/会议论文、专利、年度活跃度）。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `talent_id` | string | 是 | - | 人才编号。 |
| `types` | list[str] | None | 否 | - | 成果类型，候选 JOURNAL_PAPER/CONFERENCE_PAPER/PATENT/BOOK/PROJECT/AWARD；默认全部。 |
| `date_range` | dict | None | 否 | - | 年份区间 `{startDate,endDate}`（可选）。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：状态码 及 counts/list/publication_trend/patent_activity/coverage_note。

### 5.11 `find_talents`

**功能**：检索科技人才候选名单（按产业/机构/关键词/评分指数等）。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_codes` | list[str] | None | 否 | - | 产业编码列表（search_industry_by_name 解析；人才域支持 SELECTED/CSF/GB/NSEI）。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，候选 SELECTED/CSF/GB/NSEI，默认 SELECTED。 |
| `keyword` | string | 否 | 空字符串 | 中英文关键词。 |
| `org_names` | list[str] | None | 否 | - | 机构名列表（支持简称）。 |
| `company_name` | string | 否 | 空字符串 | 按企业反查技术人才。 |
| `region_names` | list[str] | None | 否 | - | 地区名列表（如 广东省/广州市）。 |
| `org_type` | string | 否 | 空字符串 | 机构类型，候选 UNIVERSITY/ENTERPRISE/RESEARCH_INSTITUTE。 |
| `sum_index_min` | float | None | 否 | - | 综合指数下限。 |
| `sum_index_level` | list[str] | None | 否 | - | 综合指数等级列表，如 ["A_PLUS"]。 |
| `publication_count_min` | int | None | 否 | - | 论文数下限。 |
| `patent_count_min` | int | None | 否 | - | 专利数下限。 |
| `transferability_min` | float | None | 否 | - | 可引进指数下限。 |
| `match_threshold` | float | None | 否 | - | 人才-企业匹配置信度阈值。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：状态码 及 total/page/page_size/query_echo/list/coverage_note。 list 中每个人才含"人才ID"，可直接作为 get_talent_* 的 talent_id。

### 5.12 `get_talent_industry_links`

**功能**：查询某产业的人才规模与区域分布（按研究方向归属产业）。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `industry_code` | string | 是 | - | 产业编码。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，默认 SELECTED。 |
| `region_code` | string | 否 | 空字符串 | 行政区划代码，可选。 |
| `talent_level` | string | 否 | ALL | 人才层级，候选 ALL/HIGH_LEVEL，默认 ALL。 |
| `include_region_rank` | boolean | 否 | False | 是否返回区域排名（需后端 rank 接口）。 |

**出参摘要**：状态码 及 total/high_level_count/research_area_breakdown/region_distribution/coverage_note。

### 5.13 `get_talent_person_link`

**功能**：人才（科研域）与工商人物（person_id）映射关系。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `talent_id` | string | 否 | 空字符串 | 人才编号（与 person_id 二选一）。 |
| `person_id` | string | 否 | 空字符串 | 工商人物编号（与 talent_id 二选一）。 |
| `match_threshold` | number | 否 | 0.8 | 匹配置信度阈值，默认 0.8。 |

**出参摘要**：状态码 及 link_status/confidence/candidates/evidence/coverage_note。

### 5.14 `get_person_enterprise_relations`

**功能**：查询人物与企业的全部关联关系（法人/持股/受益所有人/实控人/任职/关联汇总）。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `person_no` | string | 是 | - | 32 位人物编号，请先通过 search_person_by_name 获取。 |
| `relation_types` | list[str] | None | 否 | - | 关联类型列表，候选 LEGAL（法定代表人）/HOLDER（持股，含穿透）/ BENEFICIAL（受益所有人）/CONTROLLER（实控人）/OFFICE（对外任职）/UNION（关联企业汇总）； 不传=全部。 |
| `holder_level` | integer | 否 | 4 | 持股层级（仅 HOLDER 生效），默认 4。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20（上限 50）。 |

**出参摘要**：状态码 及 数据：查询条件、关联企业列表、持股企业列表（含穿透路径）。

### 5.15 `get_person_basic`

**功能**：查询人物基本信息（工商人物域）：基本信息、当前任职、所属集团、标签。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `person_no` | string | 是 | - | 32 位人物编号，请先通过 search_person_by_name 获取。 |
| `sections` | list[str] | None | 否 | - | 需要的板块，候选 BASIC（基本信息）/CAREER_CURRENT（当前任职）/GROUP（所属集团）/ TAGS（标签）；不传=全部。 |

**出参摘要**：状态码 及 数据（各板块 + coverage_note）。

### 5.16 `get_person_partner`

**功能**：查询人物的合作伙伴，包含合作详情（共同企业、角色、持股比例等）。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `person_no` | string | 是 | - | 32 位人物编号，请先通过 search_person_by_name 获取。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：状态码 及 数据（成功时）。 列表每个元素：name/totalCount/no/companyName/amount + detailTotal/detailTop10。

## 6. PEVC+macro

- 入口：`/cece-mcp-servers/finance/stream`
- 容器：`entity-mcp-pevc-macro`
- 说明：保留 PEVC 工具；macro 后续扩展
- Tool 数：9

### 6.1 工具索引

| Tool | 功能 |
|---|---|
| `search_financing_companies` | 获取近期早期获投企业列表，支持融资时间/产业/区域/融资轮次/融资金额 多维筛选（需求 p0 工具）。 出参已按需求补全获投企业的所属产业、实控人、法人、注册资本、成立年限、 所属省/市/区、企业简介、官网。 |
| `get_industryFund_list` | 查询产业基金列表：获取所有产业基金（如私募股权基金、创投基金等）， 包含基金名称、运作状态、基金类型、注册资本、实缴资本、国企持股比例、 基金管理人、所属区域、成立日期等。 province 区域筛选与 keyword 名称检索生效，fundName 参数不生效）。 |
| `search_industryFund_investmen_list` | 批量查询多只基金投资事件列表：识别基金直接投资偏好、产业热点和资金 流向，包括投资日期、被投企业、参投产业基金、投资轮次、被投年限、所属 地区、所属产业。 |
| `get_industryFund_exit_list` | 批量查询多只基金退出事件列表：评估从被投项目中退出基金的情况与收益， 包含退出基金、被投企业、退出日期、退出方式、交易场所、账面回报倍数、 内部收益率、总投资、退出金额、持股变动。 100 条事件。 |
| `get_fund_detail_basic` | 查询基金基本信息：基金类型、基金管理人、管理类型、成立日期、资本类型、 目标规模、募集状态、简介等。 定位基金（fundName/fundNo 都不生效），工具内部先用基金名称关键词检索 基金列表解析 fundOrgId（纯数字入参视为 fundOrgId 直接使用；名称匹配到 多只基金时返回候选列表请用户确认）。 |
| `get_fund_detail_investor_list` | 查询基金出资人：基金背后的关键出资方，包括出资人名称、出资人类型、 所属地区、是否国企、持股比例、认缴出资额。 定位，见 get_fund_detail_basic 说明）。 |
| `get_fund_detail_investment_list` | 查询基金投资事件：该基金通过直接或间接投资的全部项目明细，反映资金 流向与布局偏好，包含投资日期、被投企业、参投产业基金、投资轮次、被投 年限、投资方式、所属地区、所属产业。返回接口获取到的全部数据。 |
| `get_fund_detail_exit_list` | 查询退出事件：该基金通过直接或间接投资方式从已投项目中退出的方式、 收益表现，包含退出基金、被投企业、退出日期、投资方式、退出方式、交易 场所、账面回报倍数、内部收益率、总投资、退出金额、持股变动。 |
| `get_query_competitive_Finance` | 查询竞品公司融资差异：查询竞品与本公司融资阶段差异（需求标注的新接口）。 实现方式（按需求给出的相似度维度做组合）： 1. 取目标企业工商信息与标签，得到所属产业代码、区域、企业性质、注册资本； 2. 按相似类型（相同产业/相同区域/相同企业性质/相似融资经历等）搜索同业 公司；相似注册规模在候选里按注册资本接近度排序； 3. 逐家取创投融资快照（最新轮次、投资方组合、投资年份区间、累计金额）， 与本公司的快照对比，输出融资阶段差异表。 |

### 6.2 `search_financing_companies`

**功能**：获取近期早期获投企业列表，支持融资时间/产业/区域/融资轮次/融资金额 多维筛选（需求 p0 工具）。 出参已按需求补全获投企业的所属产业、实控人、法人、注册资本、成立年限、 所属省/市/区、企业简介、官网。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `start_date` | string | 否 | 空字符串 | 融资开始日期，格式 yyyy-MM-dd（如 2026-08-10），不传 默认最近 7 天。 |
| `end_date` | string | 否 | 空字符串 | 融资结束日期，格式 yyyy-MM-dd，不传默认今天。 |
| `industry_code` | string | 否 | 空字符串 | 产业编码（如 "xh_005002002004"），需先通过主体识别服务 （NER）的 search_industry_by_name 获取产业编码与产业体系； 不筛选传空字符串。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，与 industry_code 配套，取 search_industry_by_name 返回的 industryType（SELECTED/CSF/NSEI/GB/DE），默认 SELECTED。 |
| `region` | string | 否 | 空字符串 | 区域名称（如"江苏省"），不筛选传空字符串。 |
| `finance_rounds` | list[str] | None | 否 | - | 融资轮次筛选，如 ["种子轮", "天使轮", "Pre-A轮", "A轮", "A+轮"]，不筛选不传。 |
| `amount_min` | float | None | 否 | - | 融资金额区间下限（单位：万元），仅传该值代表筛选金额 >= 该值的企业。 |
| `amount_max` | float | None | 否 | - | 融资金额区间上限（单位：万元），仅传该值代表筛选金额 <= 该值的企业。金额未披露的事件在设了区间时会被过滤。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：status 及 data（成功时，事件列表已带工商信息/所属产业补全字段）或 error_message。

### 6.3 `get_industryFund_list`

**功能**：查询产业基金列表：获取所有产业基金（如私募股权基金、创投基金等）， 包含基金名称、运作状态、基金类型、注册资本、实缴资本、国企持股比例、 基金管理人、所属区域、成立日期等。 province 区域筛选与 keyword 名称检索生效，fundName 参数不生效）。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `region` | string | 否 | 空字符串 | 区域名称（如"江苏省"），不筛选传空字符串。 |
| `keyword` | string | 否 | 空字符串 | 基金名称关键词（如"毅达"），不筛选传空字符串。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：status 及 data（成功时）或 error_message。

### 6.4 `search_industryFund_investmen_list`

**功能**：批量查询多只基金投资事件列表：识别基金直接投资偏好、产业热点和资金 流向，包括投资日期、被投企业、参投产业基金、投资轮次、被投年限、所属 地区、所属产业。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `start_date` | string | 否 | 空字符串 | 投资开始日期，格式 yyyy-MM-dd，不筛选传空字符串。 |
| `end_date` | string | 否 | 空字符串 | 投资结束日期，格式 yyyy-MM-dd。 |
| `finance_rounds` | string | 否 | 空字符串 | 投资轮次筛选，仅可输入以下汉字枚举值，多个以"；" 或";"分隔：未披露/种子/天使轮/A轮/B轮/C轮/D轮及以上/战略投资/ 基石投资/其他；不筛选传空字符串。 |
| `industry_code` | string | 否 | 空字符串 | 产业编码（如 "xh_005002002004"），需先通过主体识别服务 （NER）的 search_industry_by_name 获取产业编码与产业体系； 不筛选传空字符串。 |
| `industry_type` | string | 否 | 空字符串 | 产业体系，与 industry_code 配套，取 search_industry_by_name 返回的 industryType（SELECTED/CSF/NSEI/GB/DE）；不传则跨全部产业体系匹配。 |
| `region` | string | 否 | 空字符串 | 区域名称（如"江苏省"），不筛选传空字符串。 |
| `status` | string | 否 | 空字符串 | 被投企业经营状态筛选（如"存续"），不筛选传空字符串。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：status 及 data（成功时）或 error_message。

### 6.5 `get_industryFund_exit_list`

**功能**：批量查询多只基金退出事件列表：评估从被投项目中退出基金的情况与收益， 包含退出基金、被投企业、退出日期、退出方式、交易场所、账面回报倍数、 内部收益率、总投资、退出金额、持股变动。 100 条事件。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `start_date` | string | 否 | 空字符串 | 退出开始日期，格式 yyyy-MM-dd，不筛选传空字符串。 |
| `end_date` | string | 否 | 空字符串 | 退出结束日期，格式 yyyy-MM-dd。 |
| `exit_types` | list[str] | None | 否 | - | 退出方式筛选，如 ["IPO","股权转让"]，不筛选不传。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：status 及 data（成功时）或 error_message。

### 6.6 `get_fund_detail_basic`

**功能**：查询基金基本信息：基金类型、基金管理人、管理类型、成立日期、资本类型、 目标规模、募集状态、简介等。 定位基金（fundName/fundNo 都不生效），工具内部先用基金名称关键词检索 基金列表解析 fundOrgId（纯数字入参视为 fundOrgId 直接使用；名称匹配到 多只基金时返回候选列表请用户确认）。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `fund_name` | string | 是 | - | 基金名称（如"国家制造业转型升级基金股份有限公司"）或 fundOrgId。 |

**出参摘要**：status 及 data（成功时）或 error_message；多候选时返回候选列表。

### 6.7 `get_fund_detail_investor_list`

**功能**：查询基金出资人：基金背后的关键出资方，包括出资人名称、出资人类型、 所属地区、是否国企、持股比例、认缴出资额。 定位，见 get_fund_detail_basic 说明）。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `fund_name` | string | 是 | - | 基金名称或 fundOrgId。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：status 及 data（成功时）或 error_message；多候选时返回候选列表。

### 6.8 `get_fund_detail_investment_list`

**功能**：查询基金投资事件：该基金通过直接或间接投资的全部项目明细，反映资金 流向与布局偏好，包含投资日期、被投企业、参投产业基金、投资轮次、被投 年限、投资方式、所属地区、所属产业。返回接口获取到的全部数据。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `fund_name` | string | 是 | - | 基金名称或 fundOrgId。 |
| `start_date` | string | 否 | 空字符串 | 投资开始日期，格式 yyyy-MM-dd，不筛选传空字符串。 |
| `end_date` | string | 否 | 空字符串 | 投资结束日期，格式 yyyy-MM-dd。 |
| `finance_rounds` | string | 否 | 空字符串 | 融资轮次筛选，仅可输入以下汉字枚举值，多个以"；" 或";"分隔：未披露/种子/天使轮/A轮/B轮/C轮/D轮及以上/战略投资/ 基石投资/其他；不筛选传空字符串。 |
| `industry_code` | string | 否 | 空字符串 | 产业编码，多个以 "；" 或 ";" 分隔（如 "xh_005002002004"）， 需先通过主体识别服务（NER）的 search_industry_by_name 获取产业编码与产业体系；不筛选传空字符串。 |
| `industry_type` | string | 否 | SELECTED | 产业体系，与 industry_code 配套，取 search_industry_by_name 返回的 industryType（SELECTED/CSF/NSEI/GB/DE），默认 SELECTED。 |
| `region` | string | 否 | 空字符串 | 区域名称（如"江苏省"），不筛选传空字符串。 |
| `status` | string | 否 | 空字符串 | 被投企业经营状态筛选（如"存续"），不筛选传空字符串。 |

**出参摘要**：status 及 data（成功时）或 error_message；多候选时返回候选列表。

### 6.9 `get_fund_detail_exit_list`

**功能**：查询退出事件：该基金通过直接或间接投资方式从已投项目中退出的方式、 收益表现，包含退出基金、被投企业、退出日期、投资方式、退出方式、交易 场所、账面回报倍数、内部收益率、总投资、退出金额、持股变动。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `fund_name` | string | 是 | - | 基金名称或 fundOrgId。 |
| `start_date` | string | 否 | 空字符串 | 退出开始日期，格式 yyyy-MM-dd，不筛选传空字符串。 |
| `end_date` | string | 否 | 空字符串 | 退出结束日期，格式 yyyy-MM-dd。 |
| `exit_types` | list[str] | None | 否 | - | 退出方式筛选，如 ["IPO","股权转让"]，不筛选不传。 |
| `page` | integer | 否 | 1 | 页码，默认 1。 |
| `page_size` | integer | 否 | 20 | 每页条数，默认 20。 |

**出参摘要**：status 及 data（成功时）或 error_message；多候选时返回候选列表。

### 6.10 `get_query_competitive_Finance`

**功能**：查询竞品公司融资差异：查询竞品与本公司融资阶段差异（需求标注的新接口）。 实现方式（按需求给出的相似度维度做组合）： 1. 取目标企业工商信息与标签，得到所属产业代码、区域、企业性质、注册资本； 2. 按相似类型（相同产业/相同区域/相同企业性质/相似融资经历等）搜索同业 公司；相似注册规模在候选里按注册资本接近度排序； 3. 逐家取创投融资快照（最新轮次、投资方组合、投资年份区间、累计金额）， 与本公司的快照对比，输出融资阶段差异表。

**入参**

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `company_name` | string | 是 | - | 企业工商登记全称（如"比亚迪股份有限公司"）。 |
| `similar_types` | list[str] | None | 否 | - | 相似类型，可多选：相同产业/相同区域/相似注册规模/ 相似融资经历/相同科技资质/相同荣誉榜单/相同组织类型/相同企业 性质；不传默认按"相同产业"检索竞品。各维度对应搜索筛选： 产业→industryIn；区域→regionCodeIn；注册规模→capitalRange； 融资经历→peNested；科技资质→hasTechScore；荣誉榜单→honorStat； 组织类型→typeIn（有限/股份）；企业性质→natureIn（民营/国有/ 外商/港澳台/其他）。 |
| `page_size` | integer | 否 | 20 | 参与对比的竞品数量上限，默认 20。 |

**出参摘要**：status 及 data（成功时，data.本公司 / data.竞品对比列表）或 error_message。
