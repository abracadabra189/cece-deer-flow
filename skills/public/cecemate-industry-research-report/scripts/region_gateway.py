"""Operator-installed stdio FastMCP server for region-industry monitoring reports."""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Any

# Gateway launches with -I. Import only the operator-mounted, read-only scripts.
sys.path.insert(0, str(Path(__file__).resolve().parent))


def resolve_scope(region: str, industry: str) -> dict[str, Any]:
    """Inspect and disambiguate a target region and industry before submitting background collection.

    Returns structured candidates with XHICC level-1 root nodes strictly preferred over child nodes.
    """
    from region_client import UpstreamDispatcher
    from region_collection import inspect_scope

    return inspect_scope(UpstreamDispatcher(), region, industry)


if __name__ == "__main__":
    from mcp.server.fastmcp import FastMCP
    from region_tasks import cancel_collection, status_collection, submit_collection

    server = FastMCP("region")
    for tool in (resolve_scope, submit_collection, status_collection, cancel_collection):
        server.tool()(tool)
    server.run()
