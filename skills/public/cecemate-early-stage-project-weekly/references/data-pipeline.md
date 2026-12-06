# 固定数据命令

快速速览直接使用 --output。标准监测先生成统计，再核查入选企业。以下分步命令供完整周报核查和 Gateway 补页使用。

## 脚本取数

```bash
python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/fetch_financing.py /mnt/user-data/workspace/weekly-2026-11-23 --start-date 2026-11-23 --end-date 2026-11-29
```

工作目录用本次报告名，续跑使用同一目录和参数。默认天使轮、Pre-A轮、A轮、A+轮。覆盖时用多个 `--round`，例如只查天使轮用 `--round 天使轮`。地区用 `--region`，产业用已解析的 `--industry-code` 和对应 `--industry-type`。用 `--angel-threshold-wan` 设置本地大小天使分界，默认 10000 万元。默认每页 50 条，真实空页才算取完。查询全量时省略区域与产业参数，所有分页省略金额筛选。

脚本返回 `pending` 时原命令续跑。返回 `complete` 时，直接进入「读取成稿数据」。失败会指出页码；可恢复的连接错误用原命令续跑，成功页已经保存。缺页、重复页或业务响应异常时说明取数不完整。

运维通过沙箱命令环境提供 `CECE_WEEKLY_PEVC_MCP_URL`。脚本固定调用 PEVC 的 `search_financing_companies`，与 Gateway 显示的 `pevc_search_financing_companies` 对应。脚本端点未配置或沙箱无法直连时使用以下 Gateway 工具路径。复用已有成功页，未确认的页通过 Gateway 补齐。

## Gateway 工具路径的来源清单

用write_file保存manifest.json，每批可只包含新页；scope始终与实际查询一致。

从直连分页切换时，把 manifest.json 放在原工作目录。沿用 request.json 中的 scope 和 arguments，将 pages 内连续的成功页以对应 page 和相对路径（如 pages/1.json）列入 queries，直接导入这些文件。Gateway 从第一个缺页继续。生成 statistics 后，标准看板运行 `report_data.py brief <工作目录>/statistics` 生成同一套核验清单与文案模板；快速速览可重放原 --output 命令。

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

自定义天使分界时，在 scope 增加数值 `"angel_threshold_wan"`。企业和人物核验也可按相同 scope 以独立批次导入现有 data 目录，使用真实工具名、参数和响应，融资统计仍复用原目录。

## 导入和一次统计

```bash
python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/report_data.py import /mnt/user-data/workspace/<报告名>/data /mnt/user-data/workspace/<报告名>/manifest.json
python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/report_data.py prepare /mnt/user-data/workspace/<报告名>/data --output-dir /mnt/user-data/workspace/<报告名>/statistics
```

尚未取得终止空页时，import可能返回terminal empty page missing，继续相同条件下一页并导入即可；其他明确错误按提示处理，失败不能冒充空页。分页完整后prepare衔接既有统计脚本，成功即继续成稿，不重复人工检查。输出目录必须全新，恢复时直接用已存在的成功统计。

## 读取成稿数据

标准看板只审阅 brief.json 的 node_review。优先入选企业与可能影响前十或三起集中信号的事件，默认最多 15 条。node_choices 使用事件 input_index、工商全称、原始标签及具体证据。其余待核数量和披露金额在表下单列。

在脚本目录执行以下命令。requests.json 是按入选名单生成的请求数组，按实际 Gateway 契约补充参数后也可传自己的数组。同一报告范围、工具全名、完整参数相同即复用，参数中的企业名称或信用代码参与匹配。

```bash
python3 report_data.py evidence <工作目录>/data <工作目录>/statistics/requests.json
python3 report_data.py evidence <工作目录>/data <工作目录>/batch.json
python3 report_data.py view <工作目录>/data --module project_evidence --company <工商全称>
```

第一步仅执行 missing、retry 的 Gateway 查询。第二步将刚刚执行的查询组成一个数组，每项保留 tool、arguments 和回执给出的 attempt，再加 source（相对于 batch.json 的真实响应路径）、result（小响应原文）或 failure（实际错误）之一。重放同一失败批次只计一次。cached 和 empty 直接复用，failed 表示已用尽两次重试。摘要附有证据路径，需要具体字段时使用 view --evidence 和 --pointer。

```bash
python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/report_data.py view /mnt/user-data/workspace/<报告名>/data --statistics-dir /mnt/user-data/workspace/<报告名>/statistics
```

摘要返回最终KPI、轮次、排除原因、产业链、地区分布、金额前三和节点前十。生成主表的代码直接读取 `statistics/events.json`。只需查看少量明细时才加 `--module events --offset 0 --limit 10`。金额为精确十进制字符串或null，直接使用格式化金额。

重点项目采用 brief.json 的名单，资格或证据不足时可缩减并在 project_gap 说明。金额前三引用 top_projects，金额异常阈值按 report-spec.md 取天使分界的 5 倍。列表预览的 count 是总数，items 最多前 8 项。

pages保存脚本直接收到的响应，data内的queries.json和evidence保存导入记录。statistics内的events、summary、rankings和excluded是统一口径。旧数据需要新版解析时在新目录重导已有快照，不重新请求成功页面。
