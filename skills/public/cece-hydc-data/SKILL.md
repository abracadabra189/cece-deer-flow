---
name: cece-hydc-data
catalog_category: general_tool
reference_cases: []
starter_prompt: 请检索指定企业的基本信息、融资动态和主要经营风险，并注明数据来源。
starter_references: []
display_description: display_description_cece-hydc-data_ABC。
example_queries:
  - "上海人工智能产业有哪些重点企业？主要分布在哪些园区？"
  - cece-hydc-data_query2
  - cece-hydc-data_query3
display_name: CECE 产业数据
description: 当需要宏观经济、国别贸易、行情、通用行业资讯等当前 MCP 未覆盖的数据，或需要补充 MCP 缺少的业务字段时使用；已由 MCP 满足的事实不重复查询。
icon_path: /images/skills/cece-hydc-data.svg
---

# CECE HYDC 产业数据

本技能是 CeCeMate 的补充业务数据源，已接入的 MCP 为优先数据源。它通过固定封装调用 CECE 管理的 HYDC 服务；凭据、服务地址和超时时间由运维配置，不属于模型输入。

## 数据源选择

- 企业、产业、园区、人物、人才、基金、融资事件、政策、研报及企业舆情优先发现和使用当前可用的 MCP 工具；已经满足的事实不再通过本技能重复查询。
- 宏观、国别贸易、行情、图表参数、区域综合经济画像、通用行业资讯与快讯及 MCP 未覆盖的财务报表，可直接使用本技能。
- MCP 空结果先核对主体、条件和时间范围，不自动改查 HYDC。明确缺少能力或字段、或调用故障时才按任务需要补缺，注明来源和限制。业务技能规定主检索失败中止时，不用 HYDC 静默替代。
- 不同来源的主体标识分别解析，不能直接复用；统计口径和时间窗不一致时分别呈现，不拼成完整统计。
- 命令清单仅用于发现能力，不改变上述来源优先规则；本次未禁用任何 HYDC 命令。

## Invocation

Run the bundled script with Node. Do not copy the API key into a prompt, shell command, file, or output.

```bash
node /mnt/skills/public/cece-hydc-data/scripts/hydc.mjs help
node /mnt/skills/public/cece-hydc-data/scripts/hydc.mjs help "economicData help"
node /mnt/skills/public/cece-hydc-data/scripts/hydc.mjs query "economicData querySecuMain --keyword PAYH --limit 5"
```

The wrapper accepts only `help` or `query` plus the HYDC business command. Command parameters such as `--keyword`, `--limit`, dates, entity identifiers, and regions remain part of that business command.

## Query method

1. For an unfamiliar HYDC domain, use `help` once to verify command names, parameters, returned fields, and data scope.
2. Use the discovered command with the narrowest entity, date range, region, and result limit that answers the question.
3. Reuse a confirmed command schema rather than repeating `help`. Stop once the evidence is sufficient.

Use `references/commands.md` only as a discovery hint; live `help` is authoritative.

## Analysis boundaries

- State data scope and time range with factual conclusions.
- Separate retrieved facts from analysis and inference. Name missing data instead of filling gaps from guesswork.
- Treat an empty result, authorization failure, or service error as a data limitation, not evidence that an entity or event does not exist.
- The CECE deployment policy caps calls: ordinary questions up to 2, normal research up to 8, and user-requested deep research up to 16. Do not batch enumerate or query unrelated interfaces merely to appear comprehensive.

## Errors

- `HYDC_API_KEY is not configured`: the server operator must set the sandbox environment variable. Do not attempt a workaround.
- HTTP, non-JSON, or `success:false`: check the command with `help`, then narrow or correct the business parameters.
- Unknown command or field: use `help` to obtain the current schema; do not invent identifiers or URLs.
