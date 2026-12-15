"""Operator-installed stdio FastMCP server for region-industry insight reports."""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Any

# Gateway 以 -I 启动：只导入操作者挂载的只读脚本目录。
sys.path.insert(0, str(Path(__file__).resolve().parent))


def resolve_scope(region: str, industry: str) -> dict[str, Any]:
    """Inspect and disambiguate a target region and industry before submitting background collection.

    Returns structured candidates with XHICC level-1 root nodes strictly preferred over child nodes.
    """
    from insight_collect import resolve_scope as _resolve_scope
    from insight_dispatch import LocalDispatcher

    return _resolve_scope(LocalDispatcher(), {"region": region, "industry": industry})


if __name__ == "__main__":
    from mcp.server.fastmcp import FastMCP
    from insight_tasks import cancel_collection, status_collection, submit_collection

    server = FastMCP("insight")
    for tool in (resolve_scope, submit_collection, status_collection, cancel_collection):
        server.tool()(tool)
    server.run()
