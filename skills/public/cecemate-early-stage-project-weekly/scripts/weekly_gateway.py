"""Operator-installed stdio MCP. The Gateway starts calls in the thread workspace."""

import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys
from time import monotonic, sleep

# Gateway launches with -I. Import only the operator-mounted, read-only scripts.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import report_data
from fetch_financing import PevcSession
from weekly_queue import ALLOWED, receipt_name, request


def read_plan(folder):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open("gateway-plan.json", flags, dir_fd=folder), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("expected a regular plan file")
        raw = stream.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise ValueError("plan too large")
        return report_data.loads(raw.decode("utf8"))


def publish(folder, filename, record):
    temporary = ".weekly-" + secrets.token_hex(16)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    try:
        with os.fdopen(
            os.open(temporary, flags, 0o644, dir_fd=folder), "w", encoding="utf8"
        ) as stream:
            stream.write(report_data.dumps(record))
        os.replace(temporary, filename, src_dir_fd=folder, dst_dir_fd=folder)
    finally:
        try:
            os.unlink(temporary, dir_fd=folder)
        except FileNotFoundError:
            pass


def collect_weekly(directory: str) -> dict:
    """Execute a weekly report's prepared read-only MCP requests and archive results. Pass the report folder basename under /mnt/user-data/workspace."""
    import fcntl
    from http.client import HTTPException

    if not re.fullmatch(r"[\w-][\w.\-]{0,149}", directory):
        raise ValueError("expected one report folder name")
    folder = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    sessions = {}
    try:
        fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        plan = read_plan(folder)
        deployment = json.loads(
            Path(os.environ["WEEKLY_MCP_CONFIG"]).read_text(encoding="utf-8-sig")
        )
        if deployment.get("mcpInterceptors"):
            raise ValueError(
                "upstream MCP interceptors require Gateway-native dispatch"
            )
        config = deployment["mcpServers"]
        deadline = monotonic() + 65
        completed = 0
        last_enterprise = 0
        page_fingerprints = set()
        for item in plan:
            name, args = item["tool"], item["arguments"]
            server, tool_name = ALLOWED[name]
            filename = receipt_name(item)
            try:
                os.stat(filename, dir_fd=folder, follow_symlinks=False)
                continue
            except FileNotFoundError:
                pass
            if monotonic() >= deadline:
                return {"status": "pending", "written": completed}
            record = dict(item)
            try:
                settings = config[server]
                if (
                    not settings.get("enabled", True)
                    or settings.get("type") != "http"
                    or any(
                        settings.get(key)
                        for key in (
                            "headers",
                            "oauth",
                            "agent_auth",
                            "user_oauth",
                            "user_auth",
                            "headers_from_context",
                        )
                    )
                ):
                    raise ValueError(
                        "upstream requires a supported enabled unauthenticated HTTP deployment"
                    )
                if server not in sessions:
                    sessions[server] = PevcSession(settings["url"], timeout=20)
                if server == "enterprise":
                    sleep(max(0, last_enterprise + 1 - monotonic()))
                    last_enterprise = monotonic()
                record["result"] = sessions[server].call(tool_name, args)
            except (KeyError, ValueError, OSError, HTTPException) as exc:
                record["failure"] = str(exc)
                session = sessions.pop(server, None)
                if session:
                    session.close()
            publish(folder, filename, record)
            completed += 1
            if name == "pevc_search_financing_companies" and "result" in record:
                try:
                    rows = report_data.rows(report_data.unwrap(record["result"]))
                except ValueError:
                    continue  # The sandbox importer records the failure and plans the retry.
                fingerprint = report_data.sha(rows)
                if rows and fingerprint not in page_fingerprints:
                    page_fingerprints.add(fingerprint)
                    plan.append(request(name, **{**args, "page": args["page"] + 1}))
        return {"status": "collected", "written": completed}
    finally:
        for session in sessions.values():
            session.close()
        os.close(folder)


if __name__ == "__main__":
    from mcp.server.fastmcp import FastMCP
    from weekly_collection import resolve_scope
    from weekly_tasks import cancel_collection, status_collection, submit_collection

    server = FastMCP("weekly")
    for tool in (resolve_scope, submit_collection, status_collection, cancel_collection):
        server.tool()(tool)
    server.run()
