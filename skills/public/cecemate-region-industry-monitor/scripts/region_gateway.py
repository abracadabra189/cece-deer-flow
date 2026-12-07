"""Operator-installed stdio FastMCP server for region-industry monitoring reports."""

from __future__ import annotations

from pathlib import Path
import sys

# Gateway launches with -I. Import only the operator-mounted, read-only scripts.
sys.path.insert(0, str(Path(__file__).resolve().parent))

if __name__ == "__main__":
    from mcp.server.fastmcp import FastMCP
    from region_tasks import cancel_collection, status_collection, submit_collection

    server = FastMCP("region")
    for tool in (submit_collection, status_collection, cancel_collection):
        server.tool()(tool)
    server.run()
