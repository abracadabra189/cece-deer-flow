"""Fetch and archive the weekly skill's financing pages via CeCe PEVC MCP."""

import argparse
from contextlib import contextmanager, redirect_stdout
from decimal import Decimal, InvalidOperation
from http.client import HTTPConnection, HTTPException, HTTPSConnection
import io
import os
from pathlib import Path
from subprocess import CalledProcessError
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.parse import urlsplit

import report_data


ENDPOINT_ENV = "CECE_WEEKLY_PEVC_MCP_URL"
TOOL = "search_financing_companies"
PAGE_SIZE = 50
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
DEFAULT_ROUNDS = ["天使轮", "Pre-A轮", "A轮", "A+轮"]


class PevcSession:
    """Streamable HTTP for the one synchronous PEVC tool used by the skill."""

    def __init__(self, url, *, timeout=8):
        self.timeout = timeout
        self.url = urlsplit(url)
        if (
            self.url.scheme not in ("http", "https")
            or not self.url.hostname
            or self.url.username is not None
            or self.url.query
            or self.url.fragment
        ):
            raise ValueError("invalid operator-provided PEVC MCP endpoint")
        self.headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        self.request_id = 0
        self.initialized = False

    def _post(self, method, params=None, *, notification=False):
        message = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        if not notification:
            self.request_id += 1
            message["id"] = self.request_id
        factory = HTTPSConnection if self.url.scheme == "https" else HTTPConnection
        conn = factory(self.url.hostname, self.url.port, timeout=self.timeout)
        try:
            conn.request(
                "POST",
                self.url.path or "/",
                report_data.dumps(message).encode("utf-8"),
                headers=self.headers,
            )
            with conn.getresponse() as response:
                if 500 <= response.status <= 599 or response.status == 429:
                    raise OSError(f"PEVC MCP HTTP {response.status}")
                if response.status != (202 if notification else 200):
                    raise ValueError(f"PEVC MCP HTTP {response.status} during {method}")
                session_id = response.getheader("Mcp-Session-Id")
                if session_id:
                    self.headers["Mcp-Session-Id"] = session_id
                if notification:
                    return None
                payload = self._reply(response)
        finally:
            conn.close()
        if "error" in payload:
            raise ValueError(f"PEVC MCP rejected {method}")
        if not isinstance(payload.get("result"), dict):
            raise ValueError(f"missing PEVC MCP result for {method}")
        return payload["result"]

    def _reply(self, response):
        content_type = response.headers.get_content_type()
        if content_type == "application/json":
            body = response.read(MAX_RESPONSE_BYTES + 1)
            if len(body) > MAX_RESPONSE_BYTES:
                raise ValueError("PEVC response exceeds the per-page size limit")
            payload = report_data.loads(body.decode("utf-8"))
            if isinstance(payload, dict) and payload.get("id") == self.request_id:
                return payload
        elif content_type == "text/event-stream":
            remaining = MAX_RESPONSE_BYTES
            data_lines = []
            deadline = monotonic() + self.timeout
            while remaining and monotonic() < deadline:
                line = response.readline(remaining + 1)
                if not line:
                    break
                remaining -= len(line)
                if remaining < 0:
                    raise ValueError("PEVC response exceeds the per-page size limit")
                if line.startswith(b"data:"):
                    data_lines.append(line[5:].lstrip().rstrip(b"\r\n"))
                elif not line.strip() and data_lines:
                    payload = report_data.loads(b"\n".join(data_lines).decode("utf-8"))
                    if (
                        isinstance(payload, dict)
                        and payload.get("id") == self.request_id
                    ):
                        return payload
                    data_lines.clear()
        raise ValueError("no matching PEVC MCP response")

    def __call__(self, arguments):
        return self.call(TOOL, arguments)

    def call(self, tool, arguments):
        if not self.initialized:
            info = self._post(
                "initialize",
                {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "cecemate-weekly", "version": "1"},
                },
            )
            version = info.get("protocolVersion")
            if version not in ("2025-03-26", "2025-06-18", "2025-11-25"):
                raise ValueError("unsupported PEVC MCP protocol version")
            self.headers["MCP-Protocol-Version"] = version
            self._post("notifications/initialized", notification=True)
            self.initialized = True
        return self._post("tools/call", {"name": tool, "arguments": arguments})

    def close(self):
        if "Mcp-Session-Id" not in self.headers:
            return
        factory = HTTPSConnection if self.url.scheme == "https" else HTTPConnection
        conn = factory(self.url.hostname, self.url.port, timeout=2)
        try:
            conn.request("DELETE", self.url.path or "/", headers=self.headers)
            conn.getresponse().close()
        except (OSError, HTTPException):
            pass  # A completed query does not depend on optional MCP session deletion.
        finally:
            conn.close()


@contextmanager
def exclusive_directory(directory):
    directory.mkdir(parents=True, exist_ok=True)
    # The OS releases the lock if the sandbox terminates mid-query.
    with (directory / ".fetch.lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("another fetch is already using this directory") from exc
        yield


def collect(directory, scope, call_page, *, should_pause=lambda: False):
    report_data.validate_scope(scope)
    arguments = {
        "start_date": scope["start_date"],
        "end_date": scope["end_date"],
        "finance_rounds": scope["rounds"],
        "page_size": PAGE_SIZE,
        **{
            key: scope[key]
            for key in ("region", "industry_code", "industry_type")
            if scope.get(key)
        },
    }
    report_data.validate_arguments(scope, arguments)
    request_path = directory / "request.json"
    request = {"scope": scope, "arguments": arguments}
    if request_path.exists():
        if report_data.read(request_path) != request:
            raise ValueError(
                "different scope or page size requires a different directory"
            )
    else:
        report_data.write(request_path, request)

    data_dir = directory / "data"
    statistics = directory / "statistics"
    if statistics.exists():
        # The final directory appears only after the terminal page was imported
        # and validated statistics were atomically renamed into place.
        journal = report_data.read(data_dir / "queries.json")
        page_count = sum(q["kind"] == "financing" for q in journal["queries"])
        return collected_statistics(data_dir, statistics, page_count)

    queries = []
    seen = set()
    page = 1
    while True:
        path = directory / "pages" / f"{page}.json"
        page_arguments = {**arguments, "page": page}
        if path.exists():
            response = report_data.read(path)
        else:
            if should_pause():
                return {"status": "pending", "next_page": page}
            for attempt in range(2):
                try:
                    response = call_page(page_arguments)
                    break
                except (OSError, HTTPException) as exc:
                    if attempt or should_pause():
                        raise ValueError(
                            f"PEVC page {page} unavailable: {exc}"
                        ) from exc
                except ValueError as exc:
                    raise ValueError(f"PEVC page {page}: {exc}") from exc
        try:
            rows = report_data.rows(report_data.unwrap(response))
            fingerprint = report_data.sha(rows)
            if rows and fingerprint in seen:
                raise ValueError("repeated financing page")
            if not path.exists():
                report_data.financing_events(rows, str(path))
        except (ValueError, TypeError, KeyError) as exc:
            raise ValueError(f"PEVC page {page}: {exc}") from exc
        if not path.exists():
            report_data.write(path, response)
        queries.append(
            {"tool": TOOL, "arguments": page_arguments, "source": f"pages/{page}.json"}
        )
        if not rows:
            break
        seen.add(fingerprint)
        page += 1

    result = report_data.import_results(
        data_dir, {"scope": scope, "queries": queries}, directory
    )
    if not result["pagination_complete"] or result["issues"]:
        raise ValueError("financing pages could not be imported completely")
    with TemporaryDirectory(dir=directory, prefix="prepare-") as temporary:
        output = Path(temporary) / "statistics"
        with redirect_stdout(io.StringIO()):
            if report_data.prepare(data_dir, output):
                raise ValueError("financing statistics failed")
        output.rename(statistics)
    return collected_statistics(data_dir, statistics, page)


def collected_statistics(data_dir, statistics, page_count):
    summary = report_data.read(statistics / "summary.json")
    return {
        "status": "complete",
        "pages": page_count,
        "input_count": summary["input_count"],
        "event_count": summary["event_count"],
        "company_count": summary["company_count"],
        "data_directory": str(data_dir),
        "statistics_directory": str(statistics),
    }


class GatewayRequired(Exception):
    pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--start-date", required=True)
    parser.add_argument("--end-date", required=True)
    parser.add_argument("--round", dest="rounds", action="append")
    parser.add_argument("--region")
    parser.add_argument("--industry-code")
    parser.add_argument("--industry-type")
    parser.add_argument("--angel-threshold-wan")
    parser.add_argument("--gateway-pages", action="store_true", help="resume from programmatic Gateway page receipts")
    parser.add_argument("--project-limit", type=int, choices=range(1, 11), default=5)
    parser.add_argument("--output", type=Path, help="render and validate the standard HTML dashboard")
    args = parser.parse_args()
    scope = {
        "start_date": args.start_date,
        "end_date": args.end_date,
        "rounds": args.rounds or DEFAULT_ROUNDS,
        **{
            key: value
            for key in ("region", "industry_code", "industry_type")
            if (value := getattr(args, key))
        },
    }
    try:
        if args.angel_threshold_wan is not None:
            threshold = Decimal(args.angel_threshold_wan)
            if not threshold.is_finite() or threshold <= 0:
                raise ValueError("--angel-threshold-wan must be positive and finite")
            scope["angel_threshold_wan"] = threshold
        if args.industry_type and not args.industry_code:
            raise ValueError("--industry-type requires --industry-code")
        statistics = args.directory / "statistics"
        with exclusive_directory(args.directory):
            if args.output and statistics.exists():
                stored_scope = report_data.read(statistics / "raw/input.json")["scope"]
                if {k: v for k, v in stored_scope.items() if v is not None} != scope:
                    raise ValueError("different scope requires a different directory")
                result = {"status": "complete"}
            elif args.gateway_pages:
                from weekly_queue import receipt_name, request

                def gateway_page(arguments):
                    item = request("pevc_search_financing_companies", **arguments)
                    for attempt in range(1, 4):
                        item["attempt"] = attempt
                        path = args.directory / receipt_name(item)
                        if not path.exists():
                            report_data.write(args.directory / "gateway-plan.json", [item])
                            raise GatewayRequired()
                        record = report_data.read(path)
                        if "result" in record:
                            try:
                                report_data.rows(report_data.unwrap(record["result"]))
                            except ValueError:
                                continue
                            return record["result"]
                    raise ValueError("Gateway financing page failed after three attempts")

                try:
                    result = collect(args.directory, scope, gateway_page)
                except GatewayRequired:
                    result = {"status": "needs_gateway", "directory": args.directory.name}
            else:
                endpoint = os.environ.get(ENDPOINT_ENV)
                if not endpoint:
                    print(f"PEVC script endpoint is not configured ({ENDPOINT_ENV})", file=sys.stderr)
                    return 2
                deadline = monotonic() + 28
                session = PevcSession(endpoint)
                try:
                    result = collect(args.directory, scope, session, should_pause=lambda: monotonic() >= deadline)
                finally:
                    session.close()
            if args.output and result["status"] == "complete":
                from render_weekly import render

                result = render(statistics, args.output)
            elif result["status"] == "complete":
                with exclusive_directory(statistics):
                    result.update(report_data.create_brief(statistics, args.project_limit))
                    from collect_evidence import synchronize

                    result["collection"] = synchronize(args.directory)
        print(report_data.dumps(result))
        return 0
    except (ValueError, TypeError, KeyError, OSError, InvalidOperation, CalledProcessError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
