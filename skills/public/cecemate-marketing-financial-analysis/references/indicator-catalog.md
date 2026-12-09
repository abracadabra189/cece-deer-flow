# 指标字典与脚本契约

## 1. 计算前置条件

先通过 `scripts/normalize_financials.py` 校验和标准化，再运行 `scripts/calculate_indicators.py`。所有计算使用十进制定点数，禁止二进制浮点直接生成财务结果。比率在 JSON 中以小数保存，HTML 默认显示为百分比；流动比率等“倍”型指标必须设置 `display: "multiple"`，不得误显示为百分比。

只有主体、期间、单位、币种、合并口径一致且必需字段齐全才计算。缺失保持 `null` 并输出 `not_calculable`，不得补零。脚本是字段标准化和确定性计算工具，不替代原始文档解析。

## 2. 标准化输入

```json
{
  "schema_version": "1.0",
  "company": {"name": "示例企业", "company_id": "id"},
  "scenario": "marketing_screen",
  "records": [
    {
      "field": "revenue",
      "value": 20000,
      "period": "2024",
      "period_type": "duration",
      "scope": "consolidated",
      "currency": "CNY",
      "unit": "万元",
      "source_type": "user_upload",
      "source_location": "文档/页码/行",
      "original_label": "营业收入",
      "value_origin": "original"
    }
  ],
  "source_inventory": [],
  "conflicts": [],
  "data_gaps": []
}
```

支持字段：

| 标准字段 | 中文含义 | 期间类型 |
|---|---|---|
| `total_assets` / `total_liabilities` / `total_equity` | 总资产/总负债/所有者权益 | instant |
| `current_assets` / `current_liabilities` | 流动资产/流动负债 | instant |
| `cash` / `restricted_cash` / `cash_equivalents` | 货币资金/受限资金/现金及现金等价物 | instant |
| `inventory` / `accounts_receivable` / `other_receivables` | 存货/应收账款/其他应收款 | instant |
| `other_payables` / `advances_from_customers` | 其他应付款/预收款项 | instant |
| `short_term_borrowings` / `current_portion_long_term_debt` | 短期借款/一年内到期非流动负债 | instant |
| `long_term_borrowings` / `bonds_payable` | 长期借款/应付债券 | instant |
| `revenue` / `operating_cost` / `operating_profit` / `net_profit` | 营业收入/营业成本/营业利润/净利润 | duration |
| `finance_expense` / `selling_expense` / `admin_expense` | 财务/销售/管理费用 | duration |
| `capitalized_rd` / `total_rd_investment` | 研发资本化金额/研发投入总额 | duration |
| `government_grants` / `non_recurring_net_gains` | 政府补助/非经常性净收益 | duration |
| `asset_impairment_loss` / `credit_impairment_loss` | 资产/信用减值损失，损失以正数表示 | duration |
| `operating_cash_flow` / `investing_cash_flow` / `financing_cash_flow` | 经营/投资/筹资现金流净额 | duration |
| `cash_received_from_sales` / `cash_paid_for_goods` | 销售收现/购货付现 | duration |
| `borrowings_received` / `debt_repaid` / `interest_paid` | 取得借款/偿还债务/偿付利息现金 | duration |

金额单位支持 `元`、`万元`、`亿元`；比率原始记录使用 `unit: "ratio"`。统一默认输出为万元。若资料为外币，当前脚本拒绝自动换算并要求提供同币种或已核对换算数据。

期间支持 `YYYY`、`YYYY-MM-DD`、`YYYYQn` 和 `YYYYQ1-Qm`（明确累计期间）。季度／累计仅用于利润、现金流等期间记录，资产负债表使用具体期末日期。累计期初／期末现金取首末季度对应余额，不能对季度余额加总。单季指标不自动年化，不与年度数据直接比较；季度周转和权益滚动必须另有完整可比口径。调整与未调整报表跨表计算时，只作线索并保留口径警告。

## 3. 核心指标

| ID | 指标 | 公式及条件 |
|---|---|---|
| `debt_to_assets` | 资产负债率 | 总负债/总资产；同主体同期末；总资产非零 |
| `current_ratio` | 流动比率 | 流动资产/流动负债；分母非零 |
| `cash_to_short_borrowings` | 货币资金/短期借款 | 货币资金/短期借款；不得命名“全部短债覆盖”；分母非零 |
| `unrestricted_cash_to_short_borrowings` | 非受限货币资金/短期借款 | 货币资金－受限资金；只有两者均有明确数据时计算；受限资金不得默认0 |
| `revenue_growth` | 营收增长率 | 本期收入/上年同期收入－1；须相邻同长度期间且上期非零 |
| `receivables_growth` | 应收增长率 | 同上；不以期末应收直接计算周转 |
| `revenue_receivables_growth_gap` | 营收与应收增速差 | 应收增速－营收增速；仅提示，不单独判定造假 |
| `receivable_increment_to_revenue_increment` | 应收增量/收入增量 | 两者均用相邻同长度期间；收入增量为0则不计算；结果可负，不作独立评级 |
| `gross_margin` | 毛利率 | (营业收入－营业成本)/营业收入；收入非零 |
| `net_margin` | 净利率 | 净利润/营业收入；收入非零 |
| `expense_ratio` | 期间费用率 | (销售+管理+财务费用)/营业收入；缺一项即不可计算 |
| `rd_capitalization_rate` | 研发资本化率 | 资本化研发/研发投入总额；分母非零；不据此直接认定调节 |
| `non_recurring_share_of_net_profit` | 非经常性净收益/净利润 | 只有原始明确净额时计算；不得将补助总额直接当净利润贡献 |
| `government_grant_to_profit` | 政府补助/净利润 | 仅作规模和持续性分析，不等同扣非 |
| `cash_conversion_operating_profit` | 经营现金流/营业利润 | 营业利润非正时不计算该比率，保留两原值并文字分析 |
| `cash_received_to_revenue` | 销售收现/营业收入 | 现金流含税、收入不含税等口径差异须提示，不设通用合格线 |
| `cash_paid_to_operating_cost` | 购货付现/营业成本 | 口径可能含税及存货变动，仅作线索 |
| `net_financing_cash_flow_check` | 净借款现金流 | 取得借款－偿还债务；不据此判断续贷能力或金融机构支持 |
| `average_receivables` | 平均应收账款 | 相邻期初、期末同口径平均值 |
| `receivable_turnover_days` | 应收周转天数 | 365×平均应收/营业收入；仅年度同口径计算，其他期间须年化参数明确 |
| `average_inventory` | 平均存货 | 相邻期初、期末同口径平均值 |
| `inventory_turnover_days` | 存货周转天数 | 365×平均存货/营业成本；成本非正时不计算 |
| `equity_rollforward_difference` | 权益变动简化校验差额 | 期末权益－期初权益－本期净利润；包含注资、分红、其他综合收益等，不作异常定论 |

## 4. 不直接自动生成的指标

以下需要额外明细或假设，不得以现有字段硬算：

- 可自由支配现金：缺少受限和可支配证据时不可计算。
- 有息债务总额及综合融资成本：缺少完整债务范围、日均余额和利息费用明细时不可计算。
- 扣非净利润：缺少非经常性损益明细及税务影响时不可计算。
- 调整后持续利润：调整依据不完整时仅列调整清单。
- 现金周期：缺少应收、存货、应付的同口径平均余额时不可计算。
- 大客户流失后的利润、存货减值及还款现金流：仅作有假设的情景分析。
- 隐性负债规模：不得由权益差额、财务费用或往来科目直接倒推出确定金额。

## 5. 脚本输出

```json
{
  "company": {},
  "scenario": "marketing_screen",
  "normalized_records": [],
  "metrics": [],
  "not_calculable": [{"metric_id": "", "reason": "", "missing_fields": []}],
  "warnings": [],
  "conflicts": [],
  "source_inventory": [],
  "data_gaps": []
}
```

每个 `metric` 包含 `metric_id`、`name`、`value`、`unit`、`period`、`scope`、`formula`、`inputs`、`source_locations`、`value_origin`。其中 `value_origin` 为 `derived`；原资料提供的指标可另存 `original` 并参与复算。

## 6. 解释边界

指标脚本只生成数值和口径警告，不自动给风险分或审批结论。书籍和专家方法可以引用这些数值，但必须结合行业、经营阶段、结算方式、季节性、主体及资料质量。书中出现的历史阈值不得作为当前通用阈值。
