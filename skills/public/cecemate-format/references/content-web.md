# HTML 与 PDF 扩展组件

本页仅适用于结构化 JSON 渲染。新 HTML 报告默认按 [HTML 设计与交付](html-design.md) 自主排版。

以下 block 在 HTML / PDF 中按组件排版；DOCX 与 Markdown 降级为纯文本段落或列表，
不会新增标题层级，因此标题编号与目录在四种格式中保持一致。

```json
{ "type": "hero", "title": "产业风险简报", "lead": "一句话导语。",
  "chips": ["报告编号：A-1", "更新时间：2026-11-24"],
  "tags": [{ "text": "信息", "tone": "info" }] }
```

```json
{ "type": "metrics", "items": [
  { "label": "成交额", "value": "18,426", "unit": "万元",
    "change": "↑ 23.8% 同比", "tone": "success" }
] }
```

```json
{ "type": "chart_row",
  "primary": { "src": "figures/a.svg", "caption": "图 1　趋势", "source": "来源：..." },
  "secondary": { "src": "figures/b.svg", "caption": "图 2　结构", "source": "来源：..." } }
```

```json
{ "type": "conclusion", "title": "综合研判",
  "paragraphs": ["判断正文。"],
  "findings_title": "关键发现",
  "findings": ["发现一", "发现二", "发现三"] }
```

```json
{ "type": "matrix", "items": [
  { "title": "主体 A", "status": "风险", "tone": "danger", "text": "说明。" }
] }
```

```json
{ "type": "timeline", "items": [
  { "date": "2026-11-24", "title": "事件", "text": "说明。" }
] }
```

```json
{ "type": "data_note", "source": "测试数据", "scope": "全量",
  "period": "2026 年", "limitations": ["样本有限"] }
```

```json
{ "type": "actions", "items": [
  { "label": "下载", "href": "#", "variant": "primary" }
] }
```

## 使用范围

HTML 与 PDF 打印版支持上述扩展内容块；它们是否使用、使用多少由内容需要决定。
这些块的视觉表达遵循 [`web-spec.md`](web-spec.md)，由确定性模板实现，不由模型手写页面。
