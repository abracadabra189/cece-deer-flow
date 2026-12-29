"""Operator-installed stdio MCP server for enterprise profile collection."""

from pathlib import Path
import sys

# Gateway launches with -I. Import only operator-mounted, read-only scripts.
sys.path.insert(0, str(Path(__file__).resolve().parent))


def resolve_scope(company_name: str) -> dict:
    """Resolve enterprise short name or full name against entity_resolve NER before submitting collection.

    Always call this FIRST when the user specifies an enterprise name without a verified credit_code.
    Returns status: 'unique' (with submit_args), 'ambiguous' (show Chinese candidates via ask_clarification),
    or 'not_found' (ask user to verify the enterprise name).
    """
    from profile_client import UpstreamDispatcher
    from profile_collection import inspect_scope

    return inspect_scope(UpstreamDispatcher(), company_name)


if __name__ == "__main__":
    from mcp.server.fastmcp import FastMCP
    from profile_tasks import cancel_collection, status_collection, submit_collection

    server = FastMCP("profile")
    for tool in (
        resolve_scope,
        submit_collection,
        status_collection,
        cancel_collection,
    ):
        server.tool()(tool)
    server.run()
