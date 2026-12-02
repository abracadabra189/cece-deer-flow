# 周报取数批次与执行记录

所有业务维度与报告内容按 report-spec.md 保留。复用只省重复请求，不省缺失维度。工具名与参数按 mcp-playbook.md 的实时契约。

## 查询范围

用户明确日期、轮次优先于默认值。“本周”按当前自然周周一至数据截至日；“近一个月”按当前日期向前一个日历月至截至日，明确实际起止日期；未指定日期才取上一完整自然周。天使轮限定仅传天使轮；其他未指定轮次使用技能默认值。使用日期库计算并记录时区与数据截至时间。

## 批次

1. 产业、区域的识别可并行；有可信标准标识则复用。记录 query-plan.json 的日期、轮次、产业、区域与来源。
2. 融资主分页串行，逐页原样写 raw/。每页检查业务状态与结构，确认空列表后标记分页完成。响应大结果已被外置时直接按工具提供的文件读取，不先整份打印。不臆造分页总数或字段映射。
3. 明确响应列表及字段映射后在工作区形成标准事件，运行 prepare_data.py 做完整性校验、去重和汇总。只向对话返回统计、异常与重点候选，不重复打印全量 JSON；主表仍使用完整 events.json。
4. 从统一事件集选重点项目。已确认主体的不同项目可并行，同一项目的工商、图谱与历史融资可并行。每批最多 3 个独立工具调用作为执行约定，服务要求更严格时从其要求。这个约定不是运行层硬限流。
5. 检查图谱覆盖后补齐股东、高管、员工持股平台、投资关系等全部所需维度。人物链路依赖可信实控人标识，关系查询合并所需类型并核对各自分页。每个主体分别保存结果，禁止跨主体串写。
6. 保留每个重点项目 2–4 家同业对比要求。先在本期事件中找同业务候选，不足时用企业筛选获取候选；核对产品、市场和产业链位置，逐家获取实际比较所需字段。只有共同维度可比较，证据不足记录缺口，不为凑数量编造主体或排名。基金投资与 LP 依原有条件补充。
7. 每批更新 progress.json，记录工具名、参数、对象、时间、页码、已完成维度、受影响缺口与下一步。续做先读进度与摘要，再读所需项目文件；同条件已成功完成的调用不重跑。
8. 将重点项目事实、来源与关系口径汇入 project_evidence.json，保存 freeze.json 的输入清单与核验状态。模型按章读取 summary.json 和所需项目证据，主表由同一事件集合填充，禁止生成时重新取数或重新计算。完成全部业务核验、HTML 校验和 present_files 交付。

## 上下文读取

原始资料全部保留，模型不反复回读全量响应。大 JSON 在沙箱用脚本按企业、字段和分页提取，向对话输出必要证据与缺口；读取摘要不能替代完整主分页和事实核验。不要把主轨迹交给额外子 Agent 再重复查同一批数据。

融资主数据失败仍按 mcp-playbook.md 中止或经用户允许交付不完整结果。每个维度保留成功、空结果、失败、未查询与部分覆盖的区别。

## 中间文件最小契约

query-plan.json 记录 schema_version、as_of、timezone、start_date、end_date、finance_rounds、industry_code、industry_type、region。变更查询条件生成新计划，不混用旧分页。

project_evidence.json 的 projects 以核验的 credit_code 为键，未取得时用工商全称并标 identity_verified=false。每个项目的 dimensions 按工商、图谱、股东、团队、历史融资、实控人、员工持股、投资方、任职、关联企业、同业记录 status（complete、partial、empty、failed、not_queried）、source_files、query、as_of、limitations。自然人另记可信 person_no 与关联企业证据，不用姓名作为唯一身份。

progress.json 对每次查询记录 subject_key、tool、完整 params、plan_id、status、last_completed_page、source_files、next_action。先保存原始结果成功后再标记完成，失败页不覆盖成功进度。prepare_data.py 自己输出的统计进度采用其输入输出契约，模型补充的查询进度不得冒充脚本验证结果。

freeze.json 记录 plan_id、生成时间、事件数、输入文件清单与摘要、各维度缺口。冻结前核对数据来源和文件存在，冻结后新数据必须重新统计，不能只手工改某章数字。

## 统计脚本输入与输出

标准输入是对象，含 pagination_complete=true、amount_unit="万元"、events 数组，可带 start_date、end_date、rounds。逐条必须包含 company_name、event_date、finance_round、amount_wan、investors、industry_node、evidence_level。金额须为来源明确的 JSON 数值或 null，不把“数千万元”等模糊描述转成数值。原字段映射及原始分页独立保存在 raw/。明确日期和轮次通过 CLI 或输入范围传入，本周和近一个月不能使用默认日期。

运行 python /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/prepare_data.py /mnt/user-data/workspace/<报告名>/standard-input.json --output-dir /mnt/user-data/workspace/<报告名>/processed-v1 --start-date YYYY-MM-DD --end-date YYYY-MM-DD --rounds 天使轮 Pre-A轮 A轮 A+轮。轮次以用户范围替换。输出目录须全新；重算用新版本目录，避免旧统计与新结果混用。

输出 events.json、summary.json、rankings.json、excluded.json、progress.json 和 raw/input.json。金额输出为精确十进制字符串或 null，生成展示时再按万元或亿元格式化，不把字符串重新拼接求和。脚本进度仅证明该输入的离线处理情况，原始主分页终止证据、项目取数与最终交付另行核验。小于五万元的披露金额保留在合计中，标待核并排除金额主排名。脚本不代替模型的身份、同业及事实来源判断。
