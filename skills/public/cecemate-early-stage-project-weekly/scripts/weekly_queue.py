"""Shared read-only query contracts and deterministic evidence dependencies."""

import report_data

SERVICES = {
    "enterprise": (
        "get_enterprise_basic",
        "get_company_graphy",
        "get_enterprise_controller_beneficial",
        "get_enterprise_shareholders",
        "get_enterprise_management",
        "get_enterprise_financing_detail",
        "get_enterprise_product_service",
        "get_enterprise_tags",
        "find_companies",
    ),
    "pevc": (
        "search_financing_companies",
        "get_query_competitive_Finance",
        "get_fund_detail_investment_list",
        "get_fund_detail_basic",
        "get_fund_detail_investor_list",
    ),
    "park": (
        "get_person_enterprise_relations",
        "get_person_basic",
        "get_person_partner",
    ),
    "entity_resolve": (
        "search_region_by_name",
        "search_industry_by_name",
        "search_enterprise_by_name",
    ),
}
ALLOWED = {
    server + "_" + name: (server, name)
    for server, names in SERVICES.items()
    for name in names
}


def request(tool, **arguments):
    return {"tool": tool, "arguments": arguments}


def receipt_name(item):
    return (
        "gateway-"
        + report_data.sha([item["tool"], item["arguments"], item.get("attempt", 1)])
        + ".json"
    )


def next_queries(item, data):
    if not isinstance(data, dict):
        return []
    tool, args = item["tool"], item["arguments"]
    if tool == "enterprise_get_enterprise_financing_detail":
        paging = data.get("分页") or {}
        page = args.get("page", 1)
        if (
            isinstance(paging, dict)
            and paging.get("页码") == page
            and isinstance(paging.get("总页数"), int)
            and page < paging["总页数"]
        ):
            return [request(tool, **{**args, "page": page + 1})]
    if tool == "pevc_get_query_competitive_Finance":
        for key in (
            "竞品对比列表",
            "列表",
            "竞品列表",
            "可比企业",
            "竞争企业",
            "竞品企业",
            "竞品",
        ):
            rows = data.get(key)
            if isinstance(rows, list):
                names = [
                    row.get("企业名称") or row.get("公司名称") or row.get("企业全称")
                    for row in rows
                    if isinstance(row, dict)
                ]
                return [
                    request("enterprise_get_enterprise_basic", company_name=name)
                    for name in dict.fromkeys(n for n in names if isinstance(n, str) and n.strip())
                    if name != args["company_name"]
                ][:4]
    return []


def controller_queries(graph, details):
    """A graph ID alone cannot distinguish a person from a corporate controller."""
    if not isinstance(graph, dict) or not isinstance(details, dict):
        return []
    people, companies = set(), set()
    controllers = details.get("实际控制人") or []
    for member in controllers if isinstance(controllers, list) else [controllers]:
        if not isinstance(member, dict):
            continue
        name = member.get("姓名") or member.get("名称") or member.get("控制人名称")
        kind = member.get("类型") or member.get("控制人类型")
        if not isinstance(name, str):
            continue
        if kind in ("自然人", "个人", "人物"):
            people.add(name)
        elif kind in ("企业", "公司", "法人", "企业法人", "法人主体"):
            companies.add(name)
    identities = {}
    relations = graph.get("关系列表")
    for relation in relations if isinstance(relations, list) else []:
        if not isinstance(relation, dict) or relation.get("关系名称") != "实际控制人":
            continue
        nodes = relation.get("关联对象")
        for row in nodes if isinstance(nodes, list) else []:
            if isinstance(row, dict) and isinstance(row.get("名称"), str):
                number = row.get("编号")
                identities.setdefault(row["名称"], set()).add(number if isinstance(number, (str, int)) else None)
    result = []
    for name, numbers in identities.items():
        if name in companies - people and len(numbers) == 1:
            result.extend(
                [
                    request("enterprise_get_enterprise_basic", company_name=name),
                    request("enterprise_get_company_graphy", company_name=name, depth=3),
                    request(
                        "enterprise_get_enterprise_controller_beneficial", company_name=name
                    ),
                ]
            )
        elif name in people - companies and len(numbers) == 1 and (number := next(iter(numbers))):
            result.append(
                request(
                    "park_get_person_enterprise_relations",
                    person_no=number,
                    relation_types=["HOLDER", "CONTROLLER", "OFFICE"],
                )
            )
    return result
