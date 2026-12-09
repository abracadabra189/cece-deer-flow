# 企业风险监测报告 · 后台采集与计算管线

本技能采用与 `cecemate-early-stage-project-weekly` 相同的 Gateway 托管 stdio MCP（`risk`）+ detached worker 架构，核心企业/司法/舆情/政策/研报数据来自内网 HTTP MCP，并支持通过 `qwen-enhanced-search`（`search_pro`）在后台补充当期行业动态与重点企业公开进展（不依赖旧版 `hydc`）。

## 三阶段采集流程

1. **集合构建与实体对齐**：
   - 名单 / 上传附件（`.xlsx`/`.csv`/`.txt`）通过 `entity_resolve.search_enterprise_by_name` 对齐工商全称与 18 位信用代码；
   - 条件筛选 / 新注册企业通过 `enterprise.find_companies` 分页圈选；
   - 近期融资企业通过 `pevc.search_financing_companies` 圈选；
   - 匹配总量 `>200` 且 `mode="auto"` 时自动切换 `overview` 模式（保留全量统计总数，按价值评分取头部 50 家轻量扫描）。
2. **全量企业轻量扫描（并发池 + 磁盘缓存）**：
   - 逐户采集 `get_enterprise_basic`、`get_enterprise_tags`、`get_enterprise_risk(risk_group="ALL", date_range)`、`get_enterprise_change_history(date_range)`、`research.search_opinion_events(start_date, end_date)`；
   - 响应按 `sha256(tool + args)` 落盘缓存至 `work/raw/`，worker 异常重启自动断点续跑；单接口失败记入缺口清单不中断整体任务。
   - 确定性清洗与纠偏：同日同类型风险合并、舆情去重、增资负面误判校准、裁判文书匿名主语还原、专利与涉诉分计、自动反推主导区域与行业分节、按风险分锁定重点企业 Top N（用户点名优先）。
3. **深化层、行业背景层与联网增强层**：
   - 重点企业（Top N）并发采集 `get_enterprise_shareholders`、`get_enterprise_controller_beneficial`、`get_company_graphy`、`get_enterprise_outbound_investment`、`get_enterprise_financing_detail`、`get_enterprise_intellectual_property`、`research.get_opinion_analysis`；
   - 行业背景按集合实际行业分节调用 `research.policy_advance_search` + `research.search_reports`；
   - **联网增强（`qwen-enhanced-search.search_pro`，整份报告封顶 15 次）**：
     - 密钥按 `QWEN_ENHANCED_SEARCH_AUTHORIZATION` → `DASHSCOPE_API_KEY` 顺序仅在内存中解析为 `Bearer` Header（绝不落盘），缺失或超时自动降级为纯内网模式；
     - 通道 A（每行业 1–2 次）：按监测周期自动映射 `timeRange`，采集当期行业动态、政策与龙头事件，清洗去重后取 Top 3 写入 `web_news`；
     - 通道 B（重点企业舆情 `<2` 条或高风险时每家最多 1 次）：补充公开进展写入 `web_highlights`（不覆盖内网司法/工商计数）；
   - 当区域明确或 `include_new_registered=True` 时，调用 `enterprise.find_companies` 按成立日期追踪新注册企业，按 `<100` / `100–1000` / `>1000` 三级分级。

## 发布产物

原子只读发布至 `/mnt/user-data/workspace/risk-<task_id>/statistics/`：
- `report-data.json`：全量确定性事实，供 `render_risk.py` 渲染表格、统计、股东表与附录；
- `editorial-input.json`：严格 ≤16KB 紧凑事实包，供第二轮成稿阅读；
- `editorial.template.json`：增量研判结构模板。
