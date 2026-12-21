# HTML 设计与交付

先判断读者需要做什么决策，选择最有解释力的事实作为首屏焦点。直接写完整 UTF-8 的 report.html。按内容改变布局、留白和信息密度，保留原数字、单位、时点、证据和数据缺口。无需另写设计说明。

- 产业链研究可突出上下游关系、节点和证据。区域对比可把同一尺度的排名图与差异解读并列。银行筛选清单侧重可查找的表格，投研侧重时间、金额分布和核心判断。长文可采用窄栏正文配旁注。依据真实数据取舍，不要求固定章节或指标数量。
- 使用有主次的字号、对齐和颜色。可用品牌变量 `var(--blue-700)`、`var(--font-body)`，辅以灰蓝、青绿、暖橙等。局部深色区需有足够对比度。避免每段套卡片、无意义渐变、装饰性图标、重复摘要。
- 优先使用流式布局，正文控制行长，图表和表格按需通栏。小屏分栏变单栏，使用 minmax(0,1fr)、换行、相对宽高。避免固定画布、绝对定位堆文本、写死高度、100vw。表格自动提供横向滚动容器。
- 以静态 CSS、原生 SVG 和语义 HTML 组织图文。图表注明数值、单位和来源，颜色之外提供文字标识。SVG 使用 viewBox 并预留标签空间，渐变和箭头用唯一 id 与 url(#id)。无数据时不绘图。核心正文、图表和明细在禁用脚本时也必须可读。

## 草稿契约

```html
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>实际报告标题</title>
  <style>
    .comparison { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:2rem }
    @media (max-width:720px) { .comparison { grid-template-columns:1fr } }
  </style>
</head>
<body><main>
  <h1>实际报告标题</h1>
  <nav><a href="#facts">查看依据</a></nav>
  <section id="facts"><h2>关键依据</h2><p>这里替换为真实分析。</p></section>
</main></body>
</html>
```

示意仅说明语法，按任务自由设计。title 决定下载文件名。body 只包含一个无属性 main，所有布局放在 main 内。品牌页头、Logo、页脚、免责声明由程序添加，不自行绘制或重复。不要写占位符。

- 在 head 用 style 或同目录相对路径的 CSS。只用普通规则与 @media，不写嵌套规则、@import、字体加载或远程资源。选择器只匹配 main 的后代，不针对 html、body、main、:root。图片用 img 引用草稿目录内 PNG、JPG、WEBP、静态 SVG 文件，提供 alt，脚本自动内联。不要手写 Base64。
- 导航仅用本页 #id。用 details/summary 展开补充说明，SVG title 展示提示。禁止自写脚本、事件属性、iframe、表单、外链或请求接口。
- 手写简单表格可用 `<table data-interactive>`，含一行 thead 与一个 tbody。脚本提供搜索、筛选及表头排序，禁用脚本仍有完整表格。
- 大名单直接引用已落盘的非空 JSON 对象数组，如 `<div data-cece-table="companies.json" data-columns="企业名称,地区,融资金额"></div>`。按实际字段名选列，值为文本、数字、布尔或 null，缺失字段会报错。嵌套结果用本地脚本批量提取所需列，不逐行重写，不回读全部明细。工作目录只放本报告的公开交付素材。
- 按 SKILL.md 调用 render.py。一次校验通过就交付成品 HTML，不交付草稿或校验文件。失败根据具体报错局部修正一次，禁止绕过校验。不要因排版重新取数。
