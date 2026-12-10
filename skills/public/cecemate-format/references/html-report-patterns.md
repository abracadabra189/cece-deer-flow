# CeCeMate HTML 报告组件示例

配合 [网页规范](web-spec.md) 使用。HTML 由 `scripts/content_blocks.py` + `templates/web.html`
从 `content.json` 确定性生成；下面记录各类内容块对应的视觉表达与可复用的样式片段，用于
复核模板输出或在扩展模板时保持一致。Logo 使用技能原图，页头、页脚及篇尾免责声明由模板
固定生成。片段中的占位文字必须替换为业务分析得到的真实文字与数值。

## 基础样式

```css
:root {
  --report-blue: #1867d2;
  --report-blue-dark: #0f4fa8;
  --report-blue-mid: #4a90e8;
  --report-blue-soft: #eaf2fd;
  --report-blue-line: #d3e3f8;
  --report-bg: #eef1f6;
  --report-paper: #fff;
  --report-ink: #1d2430;
  --report-text: #3d4757;
  --report-muted: #7d8899;
  --report-line: #e3e9f2;
  --report-line-soft: #eff3f9;
}
* { box-sizing: border-box; }
img, svg { max-width: 100%; height: auto; }
figure { min-width: 0; margin-inline: 0; }
body {
  margin: 0;
  background: var(--report-bg);
  color: var(--report-text);
  font: 15px/1.75 "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif;
  overflow-wrap: anywhere;
}
.report {
  width: min(100%, 1320px);
  margin-inline: auto;
  padding: clamp(16px, 3vw, 40px);
  background: var(--report-paper);
}
.report > * { min-width: 0; }
.report-header, .project-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 16px;
}
.report-title { margin: 0; font-size: clamp(28px, 3vw, 36px); color: var(--report-ink); }
.report-logo { width: auto; height: 34px; object-fit: contain; }
.report-footer .report-logo { height: 22px; }
.report-footer { margin-top: 24px; padding-top: 20px; border-top: 1px solid var(--report-line); }
.report-period { color: var(--report-blue-dark); }
.report-section { margin-block: 32px; }
.section-title { border-left: 3px solid var(--report-blue); padding-left: 12px; color: var(--report-ink); }
.prose { max-width: 48em; }
.meta-strip, .report-lead {
  border: 1px solid var(--report-blue-line);
  border-left: 3px solid var(--report-blue);
  border-radius: 8px;
  padding: 14px 18px;
  background: var(--report-blue-soft);
}
.meta-strip { display: flex; flex-wrap: wrap; gap: 8px 20px; }
.metrics { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 16px; }
.metric, .project-card, .insight {
  min-width: 0;
  border: 1px solid var(--report-line);
  border-radius: 8px;
  padding: 20px;
}
.metric { border-left: 3px solid var(--report-blue); }
.metric-label, .data-note { color: var(--report-muted); font-size: 13px; }
.metric-value { color: var(--report-blue); font-size: 30px; font-weight: 700; font-variant-numeric: tabular-nums; }
.metric-value { overflow-wrap: anywhere; }
.metric-unit { font-size: 13px; color: var(--report-blue-dark); }
.tags { display: flex; flex-wrap: wrap; gap: 8px; }
.tag { border-radius: 12px; padding: 2px 10px; background: var(--report-blue-soft); color: var(--report-blue-dark); font-size: 13px; }
.table-scroll { max-width: 100%; overflow-x: auto; }
table { width: 100%; border-collapse: collapse; }
th, td { text-align: left; vertical-align: top; padding: 10px 12px; border-bottom: 1px solid var(--report-line-soft); }
th { background: #f6f9fe; color: var(--report-text); font-size: 13px; }
tbody tr:nth-child(even) { background: #fbfcfe; }
.numeric { text-align: right; font-variant-numeric: tabular-nums; }
.table-scroll:focus-visible { outline: 2px solid var(--report-blue); outline-offset: 2px; }
.project-header { padding-bottom: 14px; border-bottom: 1px solid var(--report-line-soft); }
.project-title { margin: 0; color: var(--report-ink); font-size: 19px; }
.insight { margin-block: 16px; }
.insight dt { color: var(--report-blue-dark); font-weight: 600; }
.insight dd { margin: 4px 0 14px; }
.distribution-row { display: grid; grid-template-columns: minmax(100px, 1fr) 2fr minmax(72px, auto); align-items: center; gap: 16px; }
.distribution-row meter { width: 100%; accent-color: var(--report-blue); }
.disclaimer { margin-top: 32px; padding: 20px; border-top: 1px solid var(--report-line); background: #f7f9fc; }
@media (max-width: 1024px) {
  .metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 720px) {
  .report-header { align-items: flex-start; }
  .distribution-row { grid-template-columns: 1fr; gap: 4px; }
}
@media (max-width: 400px) {
  .metrics { grid-template-columns: minmax(0, 1fr); }
}
@page { size: A4 portrait; margin: 14mm 14mm 12mm; }
@media print {
  html, body { background: #fff; }
  body { font-size: 10.5pt; print-color-adjust: exact; }
  .report { width: auto; max-width: none; margin: 0; padding: 0; box-shadow: none; }
  .table-scroll { overflow: visible; }
  th, td { overflow-wrap: anywhere; }
  thead { display: table-header-group; }
  .section-title, .project-header { break-after: avoid; }
  .metric, figure { break-inside: avoid; }
  .report-header { position: static; }
}
```

`.prose` 的 48em 只是上限，应根据中文正文量调整至约 40–48 个中文字符。主文与图表可以分栏，宽表格单独占满容器。为宽表格设置最小宽度时，打印媒体中恢复自动宽度或重新分组列，保证打印完整。

## 指标与标签

指标采用标签、大数字、单位的层级，按实际指标数量调整网格列数。下面占位文字需要在生成时替换。

```html
<section class="metrics" aria-label="关键指标">
  <div class="metric">
    <div class="metric-label">指标名称</div>
    <div class="metric-value">实际数值 <span class="metric-unit">单位</span></div>
  </div>
</section>
<div class="tags" aria-label="分类信息">
  <span class="tag">类别与实际数量</span>
</div>
```

## 项目卡片与洞察

```html
<article class="project-card">
  <header class="project-header">
    <h3 class="project-title">实际企业或项目名称</h3>
    <span class="report-period">已核实的轮次或主指标</span>
  </header>
  <p class="prose">业务分析得出的结论及证据。</p>
  <p class="data-note">数据来源、时间范围和必要的口径说明。</p>
</article>
<article class="insight">
  <h3>有明确判断的洞察标题</h3>
  <dl>
    <dt>依据</dt><dd>可核对的事实与来源。</dd>
    <dt>影响</dt><dd>根据事实推导的影响，注明不确定性。</dd>
  </dl>
</article>
```

## 表格与分布

表格容器可聚焦并提供名称，例如 `<div class="table-scroll" tabindex="0" role="region" aria-label="融资事件明细，可横向滚动">`，内部使用语义化 `table`、`caption`、`thead` 和 `th scope="col"`。数值单元格使用 `.numeric`，来源和单位放在表格附近。

简单分布可用原生 `meter` 或静态 SVG，设置实际 `min`、`max`、`value`，相邻文字显示完整数值和单位。需要品牌渐变时可生成等效 CSS 条形图，并保留可访问的文字说明。多维图表根据分析关系另行设计。
