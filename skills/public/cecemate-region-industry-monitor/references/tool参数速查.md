# tool 参数速查

查表用。什么时候调哪个接口、参数从哪来、字段进哪张表，看 `references/取数逻辑.md`；这里只列入参、枚举值与返回字段。

状态标记为历史记录。以当前 MCP 在线工具清单和 schema 为准，已发现工具先按实际参数调用，返回缺数时记录缺项。

---

## 一、主体识别 NER

| Tool | 状态 | 入参 | 返回 |
|---|---|---|---|
| `search_region_by_name` | ⚪ | `keyword` | 树：区域名称、区域代码、区域级别 |
| `search_industry_by_name` | ⚪ | `keyword`、`industry_type`（默认 SELECTED） | 匹配列表：产业代码、名称、类型、级别、根类目、所属路径 |
| `search_enterprise_by_name` | 🟢 | `query` | 企业名称、统一社会信用代码、第 2~6 候选 |
| `search_park_by_name` | ⚪ | `query`（≥2 字） | 园区候选，无行政区划码 |

---

## 二、产业洞察 industry

`industry_code` 与 `industry_type` 必须同体系。五套：`SELECTED`（产业节点）、`CSF`（企业标准）、`GB`（国标）、`NSEI`（战新）、`DE`（数字经济）。本报告统一 `SELECTED`。

| Tool | 状态 | `region_code` | 其他入参 | 返回要点 |
|---|---|---|---|---|
| `get_industry_detail` | ⚪ | 可选，空＝全国 | `industry_code`、`industry_type` | 产业简介、企业数、产业链路径 |
| `get_industry_evaluation` | ⚪ | **必填** | `year` 不传取最新 | 六维评分、优势指标、短板指标 |
| `get_industry_company_portrait` | ⚪ | 可选 | `park_top_n`（默认 10，上限 50）、`scale_months`（默认 12，上限 24） | 五组分布、区域分布、园区分布、存量与增量趋势、`coverage_note` |
| `get_industry_chain_tree` | 🟢 | 产业树 | `root_code` 必填，`industry_type`、`region_code` 可选 | 嵌套产业树及业务节点编码 |
| `get_industry_innovation` | 🟢 | 可选 | — | 专利/软著/商标/著作权总量与新增、专利类型分布、年份 |
| `get_industry_listed_financial` | ⚪ | 可选 | — | 上市企业财务趋势（年/季）、口径说明 |
| `get_industry_score_region_contrast` | ⚪ | **必填（锚点）** | `contrast_type`、`contrast_range`、`focus_region_codes`（≤10）、`top_n`（默认 10，上限 50）、`dimensions`（默认六维） | 地区对比榜 |
| `get_industry_score_node_contrast` | ⚪ | **必填** | `contrast_range`、`top_n`、`dimensions` | 节点对比榜 |
| `get_industry_financing_overview` | ⚪ | 可选 | `industry_codes`（数组）、`date_range` | 融资概览 |
| `get_industry_financing_trend` | ⚪ | 可选 | + `financing_type` | 年度趋势 |
| `get_industry_financing_events` | ⚪ | 可选 | + `financing_type` **必填**、`rounds`、`sort_by`、`sort_desc`、`page_size`（上限 100） | 事件列表 |
| `get_industry_investors` | ⚪ | 可选 | + `sort_by`、`page_size`、`investor_company_id`（传则下钻） | 机构榜 |

### 枚举与字段

**`contrast_type`**：`PROVINCE_CONTRAST`（省级）/ `CITY_CONTRAST`（地级）/ `COUNTY_CONTRAST`（区县级）

**`contrast_range`**：`IN_NATION` / `IN_PROVINCE` / `IN_CITY`，与 `contrast_type` 成对，合法组合只有五种（见取数逻辑第六节）。

**`dimensions`**：产业规模 / 优质企业 / 创新能力 / 融资能力 / 产业效益 / 成长能力，对应字段 `scoreScale / scoreLeading / scoreInnovation / scoreFinance / scoreProfit / scoreGrowth`。

**`financing_type`**：创投融资 / 股票融资 / 债券融资 / 应收账款 / 租赁融资 / 信托融资 / 银行借款 / 其他融资。

**`rounds`**：种子/天使轮、A 轮、B 轮、C 轮、D 轮、E 轮及以上。只认二级轮次，Pre-A / A+ / B+ 筛不出来。

**`sort_by`**：融资事件用「融资日期 / 融资金额 / 到期日期」；机构榜用「投资金额 / 投资事件数 / 首次投资时间」。

**企业画像返回字段**：企业性质分布、经营年限分布、注册资本分布、企业类型分布、企业资质分布（均为 `{名称, 数量, 占比}`）、企业区域分布（`{区域, 企业数, 集中度, 综合评分}`）、规模趋势-存量、规模趋势-增量、园区分布（`{park_id, park_name, park_class, company_count, park_total_company_count, ratio}`）、`coverage_note`。

**创新返回字段**：`year`、`patent_total / patent_new`、`software_total / software_new`、`trademark_total / trademark_new`、`work_copyright_total / work_copyright_new`、`patent_type_distribution`。

---

## 三、政策 policy

| Tool | 状态 | 入参 | 返回 |
|---|---|---|---|
| `policy_advance_search` | ⚪ | 见下 | 政策列表 |
| `get_policy_detail` | ⚪ | `policy_id`（int） | 全文、附件、AI 摘要 |

**常用枚举**

- `level`：国家级 / 省级 / 市级 / 区县级
- `status`：征求意见稿 / 试点试行文件 / 正式印发稿 / 政策文件修订 / 政策文件废止 / 转发文件 / 暂行规定 / 暂停执行规定
- `theme`：园区政策、资金补助、减税降费、科技创新、设备更新、荣誉资质、专家人才、就业创业、品牌建设、产业发展、上市并购、转型转产、技术改造、招商引资、产业基金、社会保障、知识产权、消费促进、乡村振兴
- `dept_type`：人民政府、发改部门、经信部门、科技部门、财税部门、人社部门、住建部门、农业农村、商务部门、文旅部门、市监部门(知识产权)、管委会、其他
- `regulation_type`：培育类、限制类、淘汰类、规范类、保障类、监管类
- `tp`：政策文件 / 申报通知 / 公示公告 / 政策解读
- `tech_qual`、`green_qual`、`company_scale`、`company_nature`、`large_ent`、`declare_status`：按需筛，报告默认不传

`region_code` 是**数组**（如 `["310000"]`），与产业接口的单值不同。`page_size` 上限 100。

---

## 四、研报 research

| Tool | 状态 | 入参 | 返回 |
|---|---|---|---|
| `search_reports` | ⚪ | `keyword`、`report_type`、`org_type`、`industry_code`、`industry_type`、`publisher_name`、`analyst`、`related_company`、`rating_change`、`publish_time_start/end`、`page_size` | 报告列表 |
| `get_report_detail` | ⚪ | `report_id` | 全文、`sourceUrl`、封面、摘要 |
| `search_report_graphs` | ⚪ | 同 `search_reports` | 图表图片与所属报告 |

**`report_type` 十二类**：产业观察、行业策略、行业分析、行业数据、公司研究、行业定期报告、宏观经济、行业深度研究、行业专题、行业资讯、行业事件点评、行业调研。

**`org_type`**：券商 / 基金期货 / 投行 / 银行 / 其他机构。**`rating_change`**：首次评级 / 评级调高 / 评级维持 / 评级调低 / 未评级。

图片字段已拼绝对地址，直接用；取 `sourceUrl`，不用 `reportUrl`。

---

## 五、资讯 news

| Tool | 状态 | 入参 | 返回 |
|---|---|---|---|
| `search_opinion_events` | ⚪ | `company_name` 或 `credit_code`（至少一个）、`start_date`/`end_date`、`event_type`、`emotion_direction`、`emotion_importance`、`page_size` | 标题、摘要、情感倾向、重要度 |
| `get_opinion_analysis` | ⚪（暂不做） | 同上 | 情绪分布、趋势、热词 |

**`event_type` 九类**：违法违规、财务预警、管理预警、经营预警、市场预警、信用预警、资本运作、公司经营、其他类型。风险与舆情取前六类，企业动向取后两类。

**`emotion_direction`**：正面 / 负面 / 中性。**`emotion_importance`**：一星 / 二星 / 三星。

`company_name` 必须是工商全称，取自 `search_enterprise_by_name` 或融资事件返回的企业名。
