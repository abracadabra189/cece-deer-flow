# MCP 能力与核验路径

Gateway 暴露的工具带服务前缀，实际能力以当前运行时工具定义为准。下列名称标识后台采集器的证据来源。Agent 从本次任务材料核对字段，采集器复用同一范围、主体、参数和来源的已有证据。

| 业务 | 已验证的路径 | 覆盖边界 |
| --- | --- | --- |
| 周融资清单 | `pevc_search_financing_companies`。全国第 47 周 2026-11-16 至 2026-11-22 实测 50、4、空页，现有流水线去重后 50 起 | 两条没有新华产业标签。报告如实写未公开。以本次实时数据为准 |
| 规范范围和企业 | `entity_resolve_search_region_by_name(keyword)`、`entity_resolve_search_industry_by_name(keyword, industry_type)`、`entity_resolve_search_enterprise_by_name(query)` | 区域使用核对过的区域名称，产业使用返回的产业编码和产业体系。简称可能返回多家，按周清单的工商全称、地区和信用代码核对 |
| 工商、股东、任职 | `enterprise_get_enterprise_basic`、`enterprise_get_enterprise_shareholders`、`enterprise_get_enterprise_management` | 传 `company_name`，已知时加 `credit_code`。按返回的实际字段写注册资本、成立日期、地址、经营范围、股东和任职。任职快照不能证明创始人身份或履历 |
| 实控人、关系图谱 | `enterprise_get_company_graphy(company_name, depth=3)`、`enterprise_get_enterprise_controller_beneficial(company_name)` | 图谱返回关系名称和关联对象。使用「实际控制人」关系，结合控制人详情核实类型。图谱返回的 `编号` 可用于人物核验，但类型标签可能有误且同一人在不同关系下的编号可能不同 |
| 人物持股与控制 | `park_get_person_enterprise_relations(person_no, relation_types=["HOLDER","CONTROLLER","OFFICE"])`，需要时用 `park_get_person_basic` 或 `park_get_person_partner` | 已实测图谱实控人编号可返回人物与企业关系。核对人物、企业、关系及编号，控制人关系中的比例仅按该关系口径使用。人物接口的任职、伙伴和持股返回并不保证包含完整穿透链 |
| 企业创投历史 | `enterprise_get_enterprise_financing_detail(company_name, types=["创投融资"], page=1)` | 按实际分页补历史，区分「原始轮次」与归并子类型。投后持股比例与单轮出让比例口径不同 |
| 同业和基金 | `pevc_get_query_competitive_Finance(company_name, page_size=4)` 已实调有结果。基金近 90 日可用 `pevc_get_fund_detail_investment_list(fund_name,start_date,end_date)`，必要时按基金 ID 核实 | 竞品查询结果是候选，逐家验证可比性。基金查询实测有周清单中的机构全称未命中。首次投资、CVC 与国资身份需要对应证据与明确历史覆盖范围 |

## 周主表与重点项目

- 周主表的实控人可使用融资源明示原值，列内用「待核」清楚标识并在口径说明注明。重点项目的实控人使用图谱，已核实的结论可回填主表。融资事件空值用「未公开」。
- 对每个候选依次获取工商、图谱及实控人详情、股东和任职、创投融资历史。人物与同行按证据需要调用。分开记录控制比例、直接持股、持股路径，每项各自给出处。控制详情中的「持股比例」与受益股份不自动映射成直接持股。直接持股可由同名且同一主体的股东记录核实。路径只写返回可核实的节点和关系。企业控制主体可沿明确企业关系继续穿透，止于最后能确认的主体。
- 历史投资方仅对比本轮之前的事件，补充看图谱融资来源。名称无法归一，或只有笼统关联时，保留待核。用「此前可查融资记录」描述历史范围。存在源字段冲突时，分辨原始和归并口径，未解决的冲突不写确定结论。
- 只有任职或文件证据证实员工持股性质时才计入该类平台。依据企业名称筛出的平台只记为疑似。注册资本、实际控制人、持股、团队、投资机构、投后比例均独立核查。
- 企业详情失败可重试两次，连续详情查询间隔至少 1 秒。失败点名并注明影响字段。返回「含个人信息，仅限合规尽调场景」的数据按源声明限制使用，报告只展示可授权用于该报告的事实。未经确认的个人联系方式、履历留空或标未公开。
- 机构反查为可选取数。主融资查询无法完成则交付失败说明，企业分支失败仍可保留主融资统计并标注缺口。
