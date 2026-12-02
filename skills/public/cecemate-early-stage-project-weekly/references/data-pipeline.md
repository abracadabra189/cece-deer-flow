# 固定数据命令

只导入已返回的融资响应，不联网。使用report_data.py，不读源码或另写转换程序。

## 来源清单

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

日期与轮次按用户要求替换；有产业、区域筛选时把真实条件同时写入scope和arguments。source直接使用工具返回的原始落盘路径，小响应用result保存原始JSON，二者择一。不要把整份响应抄进对话。原始页自动保存在evidence，queries.json记录导入和分页，成功数据可复用。

## 导入和一次统计

```bash
python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/report_data.py import /mnt/user-data/workspace/<报告名>/data /mnt/user-data/workspace/<报告名>/manifest.json
python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/report_data.py prepare /mnt/user-data/workspace/<报告名>/data --output-dir /mnt/user-data/workspace/<报告名>/processed-v1
```

尚未取得终止空页时，import可能返回terminal empty page missing，继续相同条件下一页并导入即可；其他明确错误按提示处理，失败不能冒充空页。分页完整后prepare衔接既有统计脚本，成功即继续成稿，不重复人工检查。输出目录必须全新，恢复时直接用已存在的成功统计。

## 读取成稿数据

```bash
python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/report_data.py view /mnt/user-data/workspace/<报告名>/data --statistics-dir /mnt/user-data/workspace/<报告名>/processed-v1
python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/report_data.py view /mnt/user-data/workspace/<报告名>/data --statistics-dir /mnt/user-data/workspace/<报告名>/processed-v1 --module rankings
python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/report_data.py view /mnt/user-data/workspace/<报告名>/data --statistics-dir /mnt/user-data/workspace/<报告名>/processed-v1 --module events --offset 0 --limit 10
```

第一条是最终KPI、轮次、排除原因和产业链；第二条是金额前三和节点前十；第三条按需分页读取主表。大主表可由页面数据处理直接读取完整events.json，避免全量打印回上下文。金额为精确十进制字符串或null，直接使用格式化金额，不重复计算。

需要项目简介时，默认view（不传statistics-dir）有前5个金额候选及融资列表里的company_profile；最多选3家写短述。简介预览不足就只写已有标签和融资事实，不继续钻取。列表预览的count是总数，items最多前8项，投资方“等N家”用count，不把items长度当总数。

queries.json/data.json/evidence是原始记录，processed-v1内events/summary/rankings/excluded是统一主口径。无需维护项目维度状态、核查档案或freeze。旧数据需要新版解析时在新目录重导已有快照，不重新请求成功页面。
