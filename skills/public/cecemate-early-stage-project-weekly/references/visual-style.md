# 周报三种视觉主题

这是早期项目周报专用视觉规则。来源为用户提供的 report-1-stripes.html、report-2-wave.html、report-3-tech.html：共用正文样式，封面装饰不同。取数、统计、重点项目、同业对比和章节内容仍按 report-spec.md，不因视觉样式改变。

## 选择与优先级

默认 wave（波浪版）；用户明确说“竖纹版”选 stripes，“科技版”选 tech。选择一种后整期保持一致，不自动生成三份。assets/visuals/themes.json 是主题清单。

本文件及专用资源控制封面、900px 阅读比例、字号、间距、表格、卡片和蓝白灰颜色；cecemate-format 继续控制官方 Logo、免责声明与品牌校验。专用视觉不沿用通用 web-spec 的 1120–1440px 屏幕宽度与较小封面标题，也不影响其他 Skill。

## 生成时只读取所需资源

1. 读取 assets/visuals/layout.html 与 common.css。
2. 只读取选定的 cover-wave.svg、cover-stripes.svg 或 cover-tech.svg；共同页尾读取 footer.svg。原样复用装饰路径，保留各自 SVG 内的 ID 引用。
3. 以 layout.html 为结构骨架，模型直接写完整 HTML：把 common.css 内联到 style，将所选 SVG 内联到对应位置，theme 填 wave/stripes/tech。所有双花括号槽位替换为真实内容；参考资产不是需要执行的渲染程序。
4. Logo 使用 /mnt/skills/public/cecemate-format/assets/logo.png 的官方完整“行业洞察”标识。页头白色小底板保证蓝色封面上可读，页尾保留完整标识。单文件可内联原始字节；相对资源模式则复制到输出同级 assets/logo.png 并一起交付。无需读取图片的 base64 长文本来理解版式。不重画、不裁切或拉伸 Logo。
5. 报告正文根据真实样本增减项目、产业分组和表格行；不把参考稿样例企业、数字、日期、“合同口径”等文案带入实际报告。用户只限定天使轮时轮次条只展示实际范围，零事件按原零样本分支。

保持现有模型直接输出 HTML 的路径，不引入整页 Python 渲染器、外部字体、联网样式或前端依赖。视觉资源只需生成阶段读取，不在取数阶段提前读取，也不在同一任务反复阅读样式源码。

## 正文组件

| 内容 | 对应结构 |
|---|---|
| 章节标题 | section.sec 内 h2.sec-title；一个文档只保留封面 h1 |
| 轮次及数量 | .rounds 内 .round；小环若用于表达比例，角度必须按实际占比计算，否则省略 |
| 金额前三、产业排行 | .tbl.top3 / .tbl.top10；排行条宽度由同一统计结果计算 |
| 产业分组与融资主表 | .group 加 .tbl.wk；同组表头，序号跨组连续 |
| 项目头部 | .company、.co-head、.co-amount、.co-meta、.co-intro |
| 项目内标题 | .block-h，编号 .bn；按融资、标签、团队、关系、同业组织 |
| 产业标签 | .tags 内 .tag；不把标签改写成主观评价 |
| 关系及事实表 | .kv / .kv2；长表允许自然分页 |
| 同业对比 | .tbl.cmp；仍保留每家重点项目 2–4 家同行的核验要求 |
| 事实与观察 | .reason 的视觉容器，标题用“事实与观察”；不沿用样例“投资理由” |
| 信号与洞察 | .insight、.insight-h；按既有业务要求写证据和限制 |
| 数据说明 | .note；最终 .disclaimer 是 main 的最后一个 section |

宽表放在 `<div class="tbl-wrap" role="region" aria-label="融资事件表" tabindex="0">` 中，表格含 thead、tbody，表头用 th。名称、来源和业务字段需 HTML 转义；文字中的小于号、& 和引号不当作标签或属性拼接。正文可以按真实内容调整长度，但保持共用视觉组件。

## 布局与交付核验

屏幕宽度不超过 900px 且能收缩；720px 以下指标和轮次变两列。宽表仅在表格容器中滚动，页面本身不横向溢出。A4 打印取消滚动裁切、重复表头，长项目自然分页。SVG 封面装饰不参与数据解读，不覆盖文字或拦截交互。

保留单文件离线能力，未嵌入的官方图片必须随报告交付。完成后运行 cecemate-format/scripts/check_web_required.py，再核对默认波浪主题、长企业名、零事件、预览窄栏和打印效果。品牌校验通过不等于视觉或业务完整验收。
