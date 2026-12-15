# Excel生成输入契约

调用 `scripts/generate_prospect_excel.py --input data.json --output-dir <目录>`。先用 `--check-only` 校验。JSON使用UTF-8，顶层结构如下。

```json
{
  "request_id": "A1B2C3D4",
  "request_id_type": "本地追溯ID，非上游请求ID",
  "original_input": "用户原始输入",
  "user": "用户标识；无则为-",
  "retrieved_at": "2026-12-01T11:25:32+08:00",
  "generated_at": "2026-12-01T11:25:32+08:00",
  "confirmation": {"status": "confirmed", "evidence": "确认并检索"},
  "conditions": [
    {"field": "区域", "operator": "=", "value": "上海市", "type": "硬条件", "source": "用户输入", "confidence": "高", "default_reason": "-"}
  ],
  "field_mappings": [
    {"output_field": "企业名称", "mcp_field": "数据.企业名称", "tool": "get_enterprise_basic"}
  ],
  "call_log": [
    {"tool": "get_enterprise_basic", "parameters": {"company_name": "MCP返回名称"}, "retrieved_at": "2026-12-01T11:25:32+08:00", "status": "查询成功", "result_count": 1, "request_id": "-", "evidence_file": "raw/get_enterprise_basic_001.json"}
  ],
  "candidate_count": 2,
  "deduplicated_count": 2,
  "manual_review": ["无上游请求ID，使用本地追溯ID"],
  "require_not_recommended_sheet": false,
  "test_only": false,
  "companies": [
    {
      "name": "MCP返回企业全称",
      "credit_code": "MCP返回统信码",
      "registered_capital_wan": 456400,
      "registered_capital_raw": "45.64亿元",
      "established_date": "2011-12-16",
      "legal_representative": "MCP返回法人",
      "organization_type": "MCP返回企业类型",
      "enterprise_nature": "-",
      "operating_status": "存续(在营、开业、在册)",
      "priority": "A",
      "reason": "基于MCP事实且不超过50字的差异化理由",
      "match_score": 95,
      "risks": ["仅放MCP事实摘要"],
      "qualifications": ["仅放有效MCP资质"],
      "source_refs": [0]
    }
  ]
}
```

## 字段规则

- `companies` 只允许放已完成本次MCP取数和逐户判断的企业。`source_refs` 指向 `call_log` 的零基索引，至少一条；关联调用必须含该企业的唯一名称或统信码参数。
- 企业字段不得自行填补。文本缺失可省略或填 `-`；资本缺失用 `null`；日期缺失用 `-`。
- 资本可以填数值 `registered_capital_wan`（单位万元），或填带明确单位的 `registered_capital_raw`；脚本支持万元/亿元及 `万/亿人民币元` 写法。外币或不能明确换算的字符串返回错误，要求人工核实，不猜汇率。
- `priority` 只能是 `A/B/C/不建议营销`。A/B/C进入Sheet1；不建议营销进入Sheet2。
- `match_score` 为内部排序用0–100数值，不是企业事实；默认0。排序依次为A>B>C>不建议、match_score降序、资本降序（未知置后）、企业名称稳定排序。
- `retrieved_at/generated_at` 必须含时区。生成时间可由脚本获取当前本地时间；不要手算Unix时间戳。
- `candidate_count>=deduplicated_count>=输出数`，三项为整数；候选不足用户要求数量时以实际数量为准。
- 用户明确授权跳过时 `confirmation.status="skipped"`，`evidence` 必须是用户授权原话。用户已明确确认时用 `confirmed` 并记录确认原话。无非常难以判断的关键条件、按默认规则直接执行时用 `auto_confirmed`，`evidence` 记录默认执行说明；只有此类关键歧义未澄清时才暂停等待。
- `require_not_recommended_sheet=true` 时即使用户名单无“不建议营销”也生成Sheet2空表。
- `test_only=true` 只供开发测试，Sheet3会醒目标注“合成测试数据，不是企业名单，禁止用于营销”。正式运行必须为false。

## 内置校验与格式

- 正式输入的每条日志必须是已核实的行业洞察MCP工具、成功状态且存在原始响应证据文件；`test_only` 不能豁免正式输出。
- 请求ID只允许1–32位ASCII字母、数字、下划线、连字符，防止路径注入。
- 统信码必须为18位大写数字/字母且不含I/O/Z/S/V；按文本写入，不验证官方校验位也不声称工商真实性。
- 理由去首尾空白后长度1–50字符；拦截“保证贷款、可授信、包过、必过”等承诺性表述。
- 相同理由不得无差别套用：2家企业不完全相同；3家及以上至少存在2种理由，且任何相同理由不得超过总数的50%。理由仍须由主Agent逐户事实检查。
- 若3家及以上全部为A，拒绝输出；主Agent须重新基于事实分层，或说明情况并调整，不能机械降级。
- 总企业数1–200，排序后截取到200；截断数写入Sheet3和摘要。
- 自动设置表头、冻结、筛选、列宽、资本数字格式、日期格式、空值、优先级颜色及Sheet3审计。
- 输出摘要包含文件、总数、各优先级数量、检索时间、候选数、去重数、Sheet2状态、复核项和请求ID。

脚本只消费上述数据，不访问企业数据源。原始MCP响应需另存并由 `evidence_file` 引用，不能用输入JSON本身代替原始证据。
