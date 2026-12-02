# CeCe MCP 取数指南

本文件记录早期项目投资周报需要的 CeCe MCP 能力。工具名、参数与字段可能迭代，调用前以当前会话中模型可见的工具说明为准；下列映射用于确定取数目标、调用顺序与失败处理。

## 服务分工

| 服务 | 主要职责 | 在本报告中的级别 |
| --- | --- | --- |
| NER | 企业名称、产业与区域规范化 | 按需 |
| PEVC | 融资事件主检索、机构投资与 LP 信息 | 融资主检索必需，其余按需 |
| enterprise | 企业基础信息、图谱、股东、高管、历史融资 | 重点项目必需 |
| person | 由企业图谱主体标识继续查询控制、持股与关联 | 有可用实控人标识时必需 |

## 工具映射

### NER

| 当前映射 | 用途 | 约束 |
| --- | --- | --- |
| `search_enterprise_by_name` | 品牌或简称规范为工商全称 | 已有一致的工商全称与信用代码时复用；有歧义才解析，同名时保留待核 |
| `search_industry_by_name` | 将用户产业词规范为检索条件 | 仅在用户指定产业时调用，编码与体系成对取自返回 |
| `search_region_by_name` | 将用户区域词规范为检索条件 | 仅在用户指定区域时调用；融资筛选使用区域名称 |
| `search_person_by_name` | 人名检索 | 不用于实控人消歧，仅作非关键补充 |

### PEVC

| 当前映射 | 用途 | 级别 |
| --- | --- | --- |
| `search_financing_companies` | 周期内融资事件主检索 | 必需 |
| `get_fund_detail_investment_list` | 机构近期开出，辅助赛道信号反查 | 可选 |
| `get_fund_detail_investor_list` | 机构 LP 结构，辅助说明机构属性 | 可选 |

融资主检索的实际参数与默认口径见下方“172 实际工具契约”。

- 从第一页开始持续翻页，直到当前实时工具返回空列表才停止；不要将某页摘要中的数量视为总数。
- 每页原样落盘后再进入同一标准事件集合，按 `data-contract.md` 的事件 ID 优先、复合键回退规则去重。
- 先取全量事件，再统一筛选和汇总；不要在生成 HTML 时边查边算。

### enterprise

| 当前映射 | 用途 | 级别 |
| --- | --- | --- |
| `get_enterprise_basic` | 注册资本、成立日期、地址、经营范围、经营状态 | 重点项目必需 |
| `get_company_graphy` | 对外投资、融资来源方、实际控制人、股东、高管、受益所有人 | 重点项目必需 |
| `get_enterprise_shareholders` | 前三大股东及比例 | 重点项目优先 |
| `get_enterprise_management` | 董监高名单 | 重点项目优先 |
| `get_enterprise_financing_detail` | 历史轮次与历史投资方 | 重点项目优先，types 取创投融资，历史查询不套用本周日期或早期轮次限制 |
| `get_enterprise_controller_beneficial` | 补充实控人与受益所有人核验 | 图谱相关信息不足时按需 |
| `get_enterprise_tags` | 产业、科技资质或风险标签 | 可选 |

`get_company_graphy` 返回的“实际控制人”关系是人物核验的起点。只有实时契约或可信返回证据明确该标识可用于人物服务的 `person_no` 时才继续人物查询；关系对象只有“编号”、`personID` 或被标为企业类型时，不自行认定等价。图谱中的融资来源方可与本轮投资方、历史融资记录交叉比对，以识别老股东加注；无法证实就不下结论。

### person

| 当前映射 | 用途 | 级别 |
| --- | --- | --- |
| `get_person_enterprise_relations`，relation_types=["HOLDER"] | 直接经济权益与持股路径 | 有人物主体标识时优先，区分直接与穿透持股 |
| `get_person_partner` | 合作伙伴、共同企业及角色 | 有人物主体标识时优先，控制比例须另行核验 |
| `get_person_enterprise_relations`，relation_types=["CONTROLLER"] | 实控企业清单 | 可选 |
| `get_person_enterprise_relations`，relation_types=["UNION","OFFICE","LEGAL","BENEFICIAL"] | 关联企业、任职、法人、受益所有人 | 可选，按所需关系查询并分页 |
| `get_person_basic` | 人物基础信息、当前任职 | 辅助核验 |

不得从同名人搜索结果猜测 `person_no`。直接持股与控制比例是不同口径，必须分开写；图谱无法穿透至自然人时，明确写“未能穿透至自然人”，不能以法定代表人替代。

## 调用顺序与结果复用

1. 确认对象、产业、区域、日期与轮次。融资结果或已核验资料中的工商全称、信用代码和产业标识可复用，有歧义或缺标识时再调用 NER。
2. 用 PEVC 完成融资主检索，每页原样落盘后继续翻页，按 data-contract.md 标准化、核验和去重。主分页完整性遵循下方失败处理。
3. 基于同一标准事件集合选择重点项目。所有图表、排名、正文与交付格式共用该集合。
4. 针对重点项目获取企业基础信息与图谱，先检查实际返回的字段、关系类型、深度、条数限制和时间范围，再补齐股东、高管、历史融资、实控人与受益人。某维度已完整返回且口径满足报告要求时直接复用；缺失、截断、过期或口径不同才调用对应明细工具。不得把图谱默认的局部结果当作完整明细。
5. 仅以图谱已确认的实控人身份和可核验主体标识进入人物链路。将需要的 HOLDER、CONTROLLER、UNION、OFFICE、LEGAL、BENEFICIAL 合并为一次关系查询；若返回按关系独立分页或无法确认覆盖范围，再按关系补查。分页结果必须保留关系类型，直接持股与穿透权益分别记录。合作伙伴及人物档案仅在现有结果不足以支撑所需分析时补查。
6. 基金投资与 LP 属于可选增强，仅在机构背景或赛道信号需要证据时查询。相同基金、人物、企业和相同查询条件的结果在本期报告内复用。

工作区记录查询对象、实际工具、参数、数据截至时间、分页进度、返回字段和覆盖限制。复用只限同一对象、条件、时点与口径；新鲜度不足或来源冲突时补查并注明差异。所有原有报告取数维度保留，复用不能省略缺失维度。

执行细节统一按本指南，标准化规则按 data-contract.md，交付前按 quality-checklist.md 核对。默认串行处理同一企业的依赖链路；有配额或限流提示时遵循服务要求，不因减少重复调用而跳过分页或核验，不枚举无关主体。

## 失败处理

| 情况 | 处理 |
| --- | --- |
| 融资主检索失败 | 中止本期报告，说明数据源不可用；不换用其他数据源 |
| 融资主检索分页中途失败 | 默认中止，不以已取得的页面生成完整周报；用户明确接受时才标注为不完整交付 |
| 单家企业详情失败 | 重试至多 2 次；仍失败则只保留融资信息，改选次优项目 |
| 图谱失败 | 标记“图谱取数失败，实控人待核”；不以法人替代 |
| 人物持股无返回 | 写“当前数据源未返回人物持股信息，待核”，不推断客观未公开，不补造比例 |
| 核心字段整列为空 | 先检查实时工具字段与映射是否漂移；未确认前不生成该项结论 |

## 172 实际工具契约（2026-12-01）

本次实际读取 entity_resolve 9 项、pevc 9 项、enterprise 31 项、person 3 项工具。以下参数取自 tools/list，运行时以实时契约为准。通过 tool_search 获取带服务前缀的完整名称，原始工具名不能直接代替完整名称。

- 产业识别传 keyword 和 industry_type。industry_code 与 industry_type 必须成对使用识别结果。缩写或细分产业（如 CPO）可补充明确全称或同义词，核对候选名称与路径。无等价节点时不得静默改成上位产业或全部产业，不猜编码；说明范围缺口，必要时确认可接受范围。
- 融资主检索显式传 start_date、end_date，按用户指定区间计算，未指定才用上一完整自然周；本周和近一个月的解析见 execution-plan.md，避免接口默认最近七天改变口径。finance_rounds 默认传 ["天使轮","Pre-A轮","A轮","A+轮"]。不传 amount_min、amount_max，保留未披露金额事件。region 接受区域名称，不是区划码。未限定区域或产业时相应条件为空。
- 企业工具传工商全称 company_name，可用 credit_code 核验。历史创投融资查询 types=["创投融资"]，历史记录不限制到本周或当前早期轮次，以保留历史融资和老股东核验。明细按实际分页契约获取所需完整历史。
- 人物关系工具保留原持股、实控、任职、法人、受益人和关联企业全部维度，只将旧的独立接口合并为 relation_types 参数。HOLDER 可传 holder_level，默认 4。关系工具 page_size 上限 50，继续分页获取所需关系。直接持股、穿透权益、控制比例分别记录。
- 人物服务要求可核验的 person_no。图谱只给姓名或其他类型 ID 且无法建立可信标识对应时保持待核，不通过同名搜索替代实控人身份，不把信用代码直接当 person_no，不以法人替代实控人。
- 响应先判定业务成功、无数据或失败，再提取事件列表。错误、未知结构不能当作空列表结束分页。实时工具未声明固定输出结构时保留原始响应并记录到标准字段的映射；标准化与字段体检按 data-contract.md，分页和失败处理按本指南执行。

### 输入参数速查

| 服务 | 原始工具名 | 必填参数 | 可选参数 |
| --- | --- | --- | --- |
| entity_resolve | search_industry_by_name | keyword | industry_type |
| entity_resolve | search_region_by_name | keyword | 无 |
| entity_resolve | search_enterprise_by_name | query | 无 |
| entity_resolve | search_person_by_name | keyword | page、page_size |
| pevc | search_financing_companies | 无 | start_date、end_date、industry_code、industry_type、region、finance_rounds、amount_min、amount_max、page、page_size |
| pevc | get_fund_detail_investor_list | fund_name | page、page_size |
| pevc | get_fund_detail_investment_list | fund_name | start_date、end_date、finance_rounds、industry_code、industry_type、region、status |
| enterprise | get_enterprise_tags | company_name | credit_code |
| enterprise | get_enterprise_basic | company_name | credit_code |
| enterprise | get_enterprise_shareholders | company_name | credit_code |
| enterprise | get_enterprise_management | company_name | credit_code |
| enterprise | get_company_graphy | company_name | credit_code、depth、limit、relation_types |
| enterprise | get_enterprise_financing_detail | company_name | credit_code、types、rounds、stock_types、bond_rating、date_range、amount_range、sort、page、page_size |
| enterprise | get_enterprise_controller_beneficial | company_name | credit_code、include_beneficial |
| person | get_person_enterprise_relations | person_no | relation_types、holder_level、page、page_size |
| person | get_person_basic | person_no | sections |
| person | get_person_partner | person_no | page、page_size |

### 同业候选查询

当前企业服务的 find_companies 支持 keyword、keyword_scope_types、industry_codes（数组）、industry_type、region_codes（数组）、page、page_size。以实时契约为准，只传所需条件。先复用本期同业务企业，缺候选时按已确认产业和产品关键词筛选；同一候选用于多个重点项目时复用。候选结果不自动视为可比，分别核对业务简介、产品和目标市场。取数维度沿用 report-spec.md，不自行构建投资评级。候选充足并完成核验后停止候选检索，不把候选筛选变成全国企业全量抓取。

同行筛选每页先核对“生效筛选”、响应结构及候选业务。不同专业关键词返回相同全国名单或明显不相关主体时，记录筛选有效性待核，不继续翻这种无效候选的分页，不把返回条数或排名作为行业结论。保留原业务对比目标，改用已核验的产业条件或有来源的具体同行名称重新核验；仍无可靠候选时如实记录缺口。总数很大本身不能证明筛选失效，也不能仅凭名称判断业务可比。

用户范围写入任务 scope 后固定：明确“天使轮”只传 ["天使轮"]；只有未指定轮次才传默认四轮次。合法空列表核对实际入参和业务状态后走零事件报告，不扩展日期或轮次寻找非零结果，不根据最新事件日期断言数据入库延迟。
