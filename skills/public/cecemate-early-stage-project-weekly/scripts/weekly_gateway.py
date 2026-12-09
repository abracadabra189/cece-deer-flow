"""Operator-installed stdio MCP server for early-stage project weekly reports."""

from pathlib import Path
import sys

# Gateway launches with -I. Import only operator-mounted, read-only scripts.
sys.path.insert(0, str(Path(__file__).resolve().parent))

if __name__ == "__main__":
    from mcp.server.fastmcp import FastMCP
    from weekly_collection import resolve_scope
    from weekly_tasks import cancel_collection, status_collection, submit_collection

    server = FastMCP("weekly")
    for tool in (resolve_scope, submit_collection, status_collection, cancel_collection):
        server.tool()(tool)
    server.run()
