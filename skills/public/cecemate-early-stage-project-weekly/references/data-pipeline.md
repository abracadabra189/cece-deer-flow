# 原始响应导入与按需读取

脚本只处理已取得的响应，不发起网络请求、不需要凭据。使用固定脚本完成字段转换，不为本期融资数据重新编写转换程序。完整事实留在 evidence 文件，预览仅用于选取当前需要核验的数据。

## 导入清单

在工作目录用 write_file 保存 manifest.json。scope 是本期实际范围，每批保持一致；queries 每项保存真实工具名、实际完整参数和该次响应文件路径。source 使用工具实际提供的落盘路径；未外置的小响应用 result 保存原始 JSON，二者只选一个。失败用 failure 记录真实错误。NER 的标识直接保存在 scope，不导入为企业事实。

```json
{
  "scope": {
    "start_date": "2026-11-23",
    "end_date": "2026-11-29",
    "rounds": ["天使轮", "Pre-A轮", "A轮", "A+轮"],
    "region": "",
    "industry_code": "",
    "as_of": "2026-12-02",
    "timezone": "Asia/Shanghai"
  },
  "queries": [
    {
      "tool": "pevc_search_financing_companies",
      "arguments": {
        "start_date": "2026-11-23",
        "end_date": "2026-11-29",
        "finance_rounds": ["天使轮", "Pre-A轮", "A轮", "A+轮"],
        "page": 1,
        "page_size": 50
      },
      "source": "<该次实际响应文件路径>"
    }
  ]
}
```

日期、轮次按用户条件替换。例如“本周天使轮”只用本周至截至日以及 `["天使轮"]`。限定产业时 scope 与实际入参同时保存已核验的 industry_code、industry_type；日期与参数不一致会拒绝该融资页。

```bash
python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/report_data.py import /mnt/user-data/workspace/<报告名>/data /mnt/user-data/workspace/<报告名>/manifest.json
```

脚本保存 queries.json、data.json 和 evidence/ 原始及解析快照。同 scope、工具、参数的成功结果直接复用；失败后可导入修复的同次响应，保留历史尝试。程序复用不代替模型查进度：发起补查前先核对已有查询与原始证据。

导入返回非零时用 issues 查看原因。主分页尚未到终止空页时出现 `terminal empty page missing` 是待完成状态，继续相同条件的下一页并导入；其他结构、业务错误先处理，不把未知结构当作无数据。每批清单只需添加新响应，已导入结果保留。

## 读取与核验

```bash
python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/report_data.py view /mnt/user-data/workspace/<报告名>/data
python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/report_data.py view /mnt/user-data/workspace/<报告名>/data --module issues
python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/report_data.py view /mnt/user-data/workspace/<报告名>/data --module projects --company '<工商全称>' --limit 5
```

模块有 events、companies、projects、relations、peers、summary、queries、issues，以及 basic、graphy、shareholders、management、history、person、fund。默认 summary 返回范围、分页进度、缺项和重点候选，不是最终去重统计。分页预览用 offset/limit，默认每次 10 条，上限 100 条。

列表与长文本预览会显示条数或长度，不能据预览省略号断言没有其他关系。需要完整事实时从 queries 找 extracted 文件，用其 JSON Pointer 读取具体字段和分页；`.data.json` 已去除 MCP 包装。例如图谱实际返回关系列表时：

```bash
python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/report_data.py view /mnt/user-data/workspace/<报告名>/data --evidence evidence/<实际extracted文件名>.data.json --pointer /关系列表 --offset 0 --limit 10
```

Pointer 按实际字段填写，不猜键名。字符串读取的 offset/limit 单位为字符；对象和数组为字段或条目数。图表和主表程序直接读取保存的完整数据，不将完整文件打印回对话。peer 查询默认标“待业务核验”，需要结合原始简介、产品与目标市场核验，不能将 pending 状态视为失败而无限重复查询。不同关键词返回相同候选的异常另行检查。

## 统计与成稿

融资分页连续且确认空页后运行：

```bash
python3 /mnt/skills/public/cecemate-early-stage-project-weekly/scripts/report_data.py prepare /mnt/user-data/workspace/<报告名>/data --output-dir /mnt/user-data/workspace/<报告名>/processed-v1
```

脚本按固定中文字段转换原始融资行，衔接 prepare_data.py，生成 events.json、summary.json、rankings.json、excluded.json 和统计进度。来源金额单位明确为万元时将精确数字字符串转换为数值；模糊金额不估算。个别行未返回产业标签时保留事件、记录缺项；整页缺少该字段时要求核对结构。原始响应始终不改写。

summary.json 和 rankings.json 是最终统计依据；模型按项目读取证据写分析。全部重点项目、六行关系和同业要求按 report-spec.md 核验，不将导入成功等同业务完整。完成后用 write_file 保存简短 freeze.json，记录 scope、统计目录、重点项目、已核验维度及实际缺口。新增主数据时使用新统计目录重算，避免手动修改不同章节数字。
