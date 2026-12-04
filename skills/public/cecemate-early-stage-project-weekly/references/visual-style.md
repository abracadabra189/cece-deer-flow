# 周报唯一视觉样式

使用《早期科技项目融资周报_2026年第47周.html》样式。封面使用原稿蓝色背景、点阵、居中标题和四张指标卡，概述紧随封面。正文沿用原稿的轮次卡、排行榜、分组表格、项目卡、洞察块和波纹页脚。

## 填充模板

1. 从文件读取 assets/visuals/layout.html、common.css 和 header-logo.html。读取 cover.jpg 和 cecemate-format/assets/logo.png，分别编码成 `data:image/jpeg;base64,…` 和 `data:image/png;base64,…`。不要打印这些资源或长数据 URI。
2. 用封面 URI 填 CSS 的 `{{cover_src}}`，把完整 CSS 填入 `{{common_css}}`。左上角 `{{header_logo}}` 原样填入 header-logo.html 内容，保留参考稿的透明蓝色图标和白色 SVG 字标。页脚 `{{logo_src}}` 使用官方 PNG 原字节。期次、日期、范围和指标填本期值。
3. 在 `{{report_sections}}` 填入按实际样本生成的章节。正文数据用 HTML 转义，生成明细的代码直接读取统计文件。保留模板内的免责声明，保存为单个离线 HTML，检查没有剩余槽位，再运行 `python3 /mnt/skills/public/cecemate-format/scripts/check_web_required.py <报告路径> --weekly-header`。

## 正文结构

| 内容 | 使用结构 |
|---|---|
| 轮次数量 | `section.sec.rounds-sec`、`.rounds` 内的 `.round`，按实际轮次输出 |
| 金额前三和产业排行 | `section.sec.top3-sec` 和 `section.sec.top10-sec`，表格使用 `.tbl.top3` 和 `.tbl.top10` |
| 融资明细 | `section.sec.weekly-sec`，每组用 `.group` 包住 `.g-head` 和 `.tbl-wrap`，内表用 `.tbl.wk`，含实控人的固定八列，序号跨组连续 |
| 重点项目 | `section.sec.project-sec`，每家用 `.company`，卡内沿用 `.co-head`、`.co-amount`、`.block-h`、`.kv2`、`.reason` 和 `.cmp` 排列六块 |
| 赛道信号 | 独立 `section.sec.insight-sec`，`.insight-h` 下用 `.tag` 标示信号产业 |
| 核心洞察 | 另一独立 `section.sec.insight-sec`，用 `.insight` 与 `.kv` 排列现象、解读与线索 |
| 数据说明 | `.note`，只填写本期口径、缺失和排除情况 |

每个正文区块使用 `h2.sec-title`。概述、表格、项目卡与信号和洞察区块随内容自然增高，成稿时不要给这些容器设置固定高度。宽表外包 `.tbl-wrap`，使用 `thead`、`tbody` 和表头 `th`。无样本按 report-spec.md 输出。参考稿中的企业、金额、日期和尽调段落均为示例数据。
