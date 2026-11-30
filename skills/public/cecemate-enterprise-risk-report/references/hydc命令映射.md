# hydc 命令映射（报告取数口径）

本表保留 HYDC 补缺命令，不是首选取数路径。优先按当前 MCP 契约使用以下工具：

| 环节 | MCP 优先工具（原始名称，通过 tool_search 发现实际带前缀名称） |
| --- | --- |
| 主体与区域 | search_enterprise_by_name、search_region_by_name |
| 已有筛选条件对应的企业集 | find_companies；成立日期等筛选参数以实际契约为准 |
| 企业风险与舆情 | get_enterprise_risk、get_enterprise_opinion；聚合舆情使用 get_opinion_analysis |
| 股东、融资和关系 | get_enterprise_shareholders、get_enterprise_financing_detail、get_company_graphy |
| 财务与经营 | get_enterprise_finance_report、get_enterprise_basic |
| 通用行业新闻背景 | 当前企业舆情 MCP 不覆盖通用行业新闻，可使用下列 HYDC 资讯命令 |

MCP 缺少所需字段、明确不支持能力或调用失败时，才按任务需要使用下面的 HYDC 命令补充。空结果先核对主体和范围，不自动回退。MCP 与 HYDC 主体标识分别解析；补充结果注明来源与口径。HYDC 命令和参数以实时 help 为准，鉴权失败记录缺口，不影响已经取得的 MCP 事实。

## 步骤 → 命令 → 取数

### 1. 新注册企业（当月、某区域）
```
economicData advanceSearchCompany --regionCode <区划码> --ageIn PAST_ONE_MONTH --format json
```
- 区划码先用 `economicData queryRegion --keyword <区域名>` 取得（返回6位区划码）
- 按行业筛：加 `--companyScopeIn COMPANY_SCOPE --companyKeyword 人工智能`（经营范围匹配；**勿用 industryKeyword**，匹配面太窄）

### 2. 企业风险 / 舆情事件
```
economicData queryCompanyEvents --companyId <id> --event 2,4 --startDate <起> --endDate <止> --format json
```
- event：1 商机 / 2 通用风险 / 3 银行风险 / 4 舆情
- 返回：事件类型/摘要/情绪/重要度/来源/链接

### 3. 股东结构 / 投融资 / 图谱布局
```
economicData queryCompanyProfile --companyId <id> --category basic,invest,graph
```
- basic=基本信息+股东，invest=投融资，graph=图谱

### 4. 行业资讯 / 舆情背景
```
news queryElasticInfo --category 9 --keyword <行业关键词>
```

## 说明

- 本表为当前取数口径；**具体命令与字段以取数工具 `help` 查询的当前 schema 为准**，工具调整后按 help 结果更新。
- 企业集合 >200 家：默认聚合画像（分批取统计），不逐家展开；用户要逐家深度时按批次分片取数（断点续跑）
- 按需取数、取够即停
- 已确认过的命令与参数不重复 `help`；单条命令失败时按 `help` 校正并重试一次，仍失败则记录受影响企业与环节，交付时列出缺失清单。
- 返回为空时记录查询条件和该口径下无记录；不推断为企业或事件不存在。
