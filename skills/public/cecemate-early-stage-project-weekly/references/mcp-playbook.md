# 轻量周报取数

配置依据deploy/cece-harness-dev172/extensions_config.example.json。默认只调用pevc_search_financing_companies；不调用企业、人物、同行、基金、政策、研报或资讯工具。

主查询显式传start_date、end_date、finance_rounds数组、page、page_size。默认["天使轮","Pre-A轮","A轮","A+轮"]，指定天使轮只传["天使轮"]。不传amount_min/amount_max，保留未披露事件。每页除page外保持相同条件，顺序到实际空列表结束；不把摘要数量当总数。业务失败或未知结构不当作空页。

用户指定产业时，缺编码才查entity_resolve_search_industry_by_name，keyword为产业词，industry_type依实际契约；返回industry_code和industry_type成对用于融资查询。指定区域且有歧义才查entity_resolve_search_region_by_name，融资region传区域名称。不能匹配时只说明范围歧义，不擅自改为全部产业。

融资列表已含企业简介、地区、投资方、注册资本等时直接复用；简报不展示需要核实的控制权、团队或历史判断，因此不补工商和图谱。只在真实请求失败时按错误修正或同条件恢复，不为证明数据可靠重复成功查询，不查其他日期验证零结果。
