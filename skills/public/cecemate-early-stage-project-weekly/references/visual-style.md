# 周报三种视觉主题

这是早期项目周报专用视觉规则。来源为用户提供的 report-1-stripes.html、report-2-wave.html、report-3-tech.html：共用正文样式，封面装饰不同。当前采用report-spec.md的轻量内容：融资概况、事件表、最多3个项目短述和少量观察；原稿的深度项目与同业结构不再适用。

## 选择与优先级

用户明确说“竖纹版”选 stripes、“科技版”选 tech、“波浪版”选 wave；未指定时在三种样式中随机抽一种，每次交付不固定同一主题。抽到一种后整期保持一致，不自动生成三份。assets/visuals/themes.json 是主题清单。

本文件及专用资源控制封面、900px 阅读比例、字号、间距、表格、卡片和蓝白灰颜色；cecemate-format 继续控制官方 Logo、免责声明与品牌校验。专用视觉不沿用通用 web-spec 的 1120–1440px 屏幕宽度与较小封面标题，也不影响其他 Skill。

## 生成时只读取所需资源

1. 读取 assets/visuals/layout.html 与 common.css。
2. 只读取选定的 cover-wave.svg、cover-stripes.svg 或 cover-tech.svg；共同页尾读取 footer.svg。原样复用装饰路径，保留各自 SVG 内的 ID 引用。
3. 以 layout.html 为结构骨架，模型直接写完整 HTML：把 common.css 内联到 style，将所选 SVG 内联到对应位置，theme 填 wave/stripes/tech。所有双花括号槽位替换为真实内容；参考资产不是需要执行的渲染程序。
4. Logo 使用 /mnt/skills/public/cecemate-format/assets/logo.png 的官方完整“行业洞察”标识。页头白色小底板保证蓝色封面上可读，页尾保留完整标识。最终单文件必须原字节base64内嵌；不另外交付相对图片资源。无需读取图片的 base64 长文本来理解版式。不重画、不裁切或拉伸 Logo。
5. 报告正文根据真实样本增减简述项目、产业分组和表格行；不把参考稿样例企业、数字、日期、“合同口径”等文案带入实际报告。用户只限定天使轮时轮次条只展示实际范围，零事件按原零样本分支。

保持现有模型直接输出 HTML 的路径，不引入整页 Python 渲染器、外部字体、联网样式或前端依赖。视觉资源只需生成阶段读取，不在取数阶段提前读取，也不在同一任务反复阅读样式源码。

## 正文组件

| 内容 | 对应结构 |
|---|---|
| 章节标题 | section.sec 内 h2.sec-title；一个文档只保留封面 h1 |
| 轮次及数量 | .rounds 内 .round；小环若用于表达比例，角度必须按实际占比计算，否则省略 |
| 金额前三、产业排行 | .tbl.top3 / .tbl.top10；排行条宽度由同一统计结果计算 |
| 产业分组与融资主表 | .group 加 .tbl.wk.wk--brief；轻量七列、同组表头，序号跨组连续 |
| 项目头部 | .company、.co-head、.co-amount、.co-meta、.co-intro |
| 项目简述 | .company、.co-head、.co-intro；每家1–2句，不展开深度板块 |
| 产业标签 | .tags 内 .tag；不把标签改写成主观评价 |
| 事实与观察 | .reason 的视觉容器，标题用“事实与观察”；不沿用样例“投资理由” |
| 本期观察 | .insight；最多3条短句，不重复分成信号与洞察 |
| 数据说明 | .note；最终 .disclaimer 是 main 的最后一个 section |

宽表放在 `<div class="tbl-wrap" role="region" aria-label="融资事件表" tabindex="0">` 中，表格含 thead、tbody，表头用 th。名称、来源和业务字段需 HTML 转义；文字中的小于号、& 和引号不当作标签或属性拼接。正文可以按真实内容调整长度，但保持共用视觉组件。

## 布局与交付核验

屏幕宽度不超过 900px 且能收缩；720px 以下指标和轮次变两列。宽表仅在表格容器中滚动，页面本身不横向溢出。A4 打印取消滚动裁切、重复表头，长项目自然分页。SVG 封面装饰不参与数据解读，不覆盖文字或拦截交互。

最终只交付一个HTML，官方图片必须原字节内嵌；不使用JS、外部链接、外部字体或其他资源依赖。完成后运行 cecemate-format/scripts/check_web_required.py，只在明确出现缺字、溢出或文件错误时局部修正，不为逐项视觉核查反复重写或追加查询。
