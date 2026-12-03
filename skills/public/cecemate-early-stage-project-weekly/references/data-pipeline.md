# 固定数据命令

优先用脚本完成取数、落盘和统计。普通执行只需要下列取数和摘要命令。

## 脚本取数

```bash
python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/fetch_financing.py /mnt/user-data/workspace/weekly-2026-11-23 --start-date 2026-11-23 --end-date 2026-11-29
```

工作目录用本次报告名，续跑使用同一目录和参数。默认天使轮、Pre-A轮、A轮、A+轮；覆盖时用多个 `--round`，例如只查天使轮用 `--round 天使轮`。地区用 `--region`，产业用已解析的 `--industry-code` 和对应 `--industry-type`。默认每页50条，真实空页才算取完。

脚本返回 `pending` 时原命令续跑。返回 `complete` 时，直接进入「读取成稿数据」。失败会指出页码；可恢复的连接错误用原命令续跑，成功页已经保存。缺页、重复页或业务响应异常时说明取数不完整。

运维通过沙箱命令环境提供 `CECE_WEEKLY_PEVC_MCP_URL`，启用前确认沙箱获准访问 PEVC。脚本固定调用 PEVC 的 `search_financing_companies`，与 Gateway 显示的 `pevc_search_financing_companies` 对应。退出码2且提示未配置时，才使用以下 Gateway 工具路径。

## Gateway 工具路径的来源清单

用write_file保存manifest.json，每批可只包含新页；scope始终与实际查询一致。

```json
{
  "scope": {"start_date":"2026-11-23","end_date":"2026-11-29","rounds":["天使轮","Pre-A轮","A轮","A+轮"]},
  "queries": [{
    "tool":"pevc_search_financing_companies",
    "arguments":{"start_date":"2026-11-23","end_date":"2026-11-29","finance_rounds":["天使轮","Pre-A轮","A轮","A+轮"],"page":1,"page_size":50},
    "source":"<实际响应文件路径>"
  }]
}
```

日期与轮次按用户要求替换；有产业、区域筛选时把真实条件同时写入scope和arguments。source直接使用工具返回的原始落盘路径，小响应用result保存原始JSON，二者择一。保留响应原文，禁止逐条手写重构。原始页自动保存在evidence，queries.json记录导入和分页，成功数据可复用。

## 导入和一次统计

```bash
python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/report_data.py import /mnt/user-data/workspace/<报告名>/data /mnt/user-data/workspace/<报告名>/manifest.json
python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/report_data.py prepare /mnt/user-data/workspace/<报告名>/data --output-dir /mnt/user-data/workspace/<报告名>/statistics
```

尚未取得终止空页时，import可能返回terminal empty page missing，继续相同条件下一页并导入即可；其他明确错误按提示处理，失败不能冒充空页。分页完整后prepare衔接既有统计脚本，成功即继续成稿，不重复人工检查。输出目录必须全新，恢复时直接用已存在的成功统计。

## 读取成稿数据

```bash
python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/report_data.py view /mnt/user-data/workspace/<报告名>/data --statistics-dir /mnt/user-data/workspace/<报告名>/statistics
```

摘要返回最终KPI、轮次、排除原因、产业链、地区分布、金额前三和节点前十。生成主表的代码直接读取 `statistics/events.json`。只需查看少量明细时才加 `--module events --offset 0 --limit 10`。金额为精确十进制字符串或null，直接使用格式化金额。

重点项目使用 `featured_projects` 的最多5家不同企业及其自带的 `company_profile`，金额前三使用 `top_projects`。赛道信号与核心洞察直接引用 `sector_signals`、`insight_metrics` 和现有分布。旧统计缺这些字段时允许省略对应内容。列表预览的count是总数，items最多前8项，投资方“等N家”用count。

pages保存脚本直接收到的响应，data内的queries.json和evidence保存导入记录。statistics内的events、summary、rankings和excluded是统一口径。旧数据需要新版解析时在新目录重导已有快照，不重新请求成功页面。
