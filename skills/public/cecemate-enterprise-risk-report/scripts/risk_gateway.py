"""Operator-installed stdio MCP server for enterprise risk monitoring reports."""

from pathlib import Path
import sys

# Gateway launches with -I. Import only operator-mounted, read-only scripts.
sys.path.insert(0, str(Path(__file__).resolve().parent))

if __name__ == "__main__":
    from mcp.server.fastmcp import FastMCP
    from risk_collection import resolve_scope
    from risk_tasks import cancel_collection, status_collection, submit_collection

    server = FastMCP("risk")
    for tool in (resolve_scope, submit_collection, status_collection, cancel_collection):
        server.tool()(tool)
    server.run()
