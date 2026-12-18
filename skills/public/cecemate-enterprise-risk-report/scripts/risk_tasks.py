"""Linux stdio task service for enterprise risk reports. Only the Gateway launches workers."""

from __future__ import annotations

import ctypes
import errno
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Literal

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows test environments
    fcntl = None  # type: ignore[assignment]

# The Gateway and the detached worker both use isolated Python (-I).
sys.path.insert(0, str(Path(__file__).resolve().parent))

VALID_SOURCE_TYPES = ("list", "filter", "new_registered", "recent_financing")
VALID_MODES = ("auto", "standard", "overview")
VALID_OUTPUT_FORMATS = ("docx", "docx_pdf")


def _digest(value: Any) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _sync_directory(path: Path) -> None:
    if not hasattr(os, "O_DIRECTORY"):
        return
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write(path: Path, value: Any) -> None:
    with tempfile.NamedTemporaryFile(
        dir=path.parent, delete=False, mode="w", encoding="utf-8"
    ) as stream:
        tmp = Path(stream.name)
        try:
            json.dump(value, stream, ensure_ascii=False, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(path)
        _sync_directory(path.parent)
    finally:
        tmp.unlink(missing_ok=True)


def default_monitoring_period(today: date | None = None) -> tuple[str, str]:
    """Return default inclusive (start_date, end_date).

    Uses the 1st of the current month through today; if today is within the first
    5 days of the month, falls back to the previous full calendar month so the
    report has meaningful coverage.
    """
    ref = today or date.today()
    if ref.day <= 5:
        last_prev = ref.replace(day=1) - timedelta(days=1)
        first_prev = last_prev.replace(day=1)
        return first_prev.isoformat(), last_prev.isoformat()
    return ref.replace(day=1).isoformat(), ref.isoformat()


@contextmanager
def _scope():
    tmp = Path(os.environ["TMPDIR"])
    workspace = tmp.parent.parent
    if (
        not tmp.is_absolute()
        or tmp.parts[-2:] != (".mcp", "tmp")
        or workspace.parts[-2:] != ("user-data", "workspace")
        or len(workspace.parents) < 6
        or workspace.parents[2].name != "threads"
        or workspace.parents[4].name != "users"
        or workspace != Path.cwd()
    ):
        raise ValueError("expected a Gateway-bound thread workspace")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    thread = os.open(workspace.parents[1], flags)
    try:
        data = os.open("user-data", flags, dir_fd=thread)
        try:
            folder = os.open("workspace", flags, dir_fd=data)
        finally:
            os.close(data)
        try:
            if not os.path.samestat(os.stat("."), os.fstat(folder)):
                raise ValueError("thread workspace changed while binding task")
            root = Path(os.environ["RISK_TASK_ROOT"])
            if not root.is_absolute() or root.resolve().is_relative_to(
                workspace.parents[4]
            ):
                raise ValueError(
                    "RISK_TASK_ROOT must be an absolute operator directory outside user storage"
                )
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            owner = _digest(
                [str(workspace), os.fstat(thread).st_ino, os.fstat(folder).st_ino]
            )
            yield root / owner, folder, workspace.parents[0]
        finally:
            os.close(folder)
    finally:
        os.close(thread)


@contextmanager
def _state_lock(task: Path):
    with (task / "state.lock").open("ab") as lock:
        if fcntl is not None:
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _spawn_worker(task: Path, lock_fd: int, workspace_fd: int) -> None:
    private_tmp = task / "tmp"
    private_tmp.mkdir(mode=0o700, exist_ok=True)
    env = {**os.environ, **dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(private_tmp))}
    worker = subprocess.Popen(
        [sys.executable, "-I", str(Path(__file__).resolve()), str(workspace_fd)],
        cwd=task,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        pass_fds=(lock_fd, workspace_fd),
        start_new_session=True,
    )
    threading.Thread(target=worker.wait, daemon=True).start()


def _ensure_worker(task: Path, workspace_fd: int) -> None:
    with (task / "worker.lock").open("ab") as lock:
        if fcntl is not None:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return
        _spawn_worker(task, lock.fileno(), workspace_fd)


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _normalize_companies(
    companies: list[dict[str, Any] | str] | None,
) -> list[dict[str, str]]:
    if not companies:
        return []
    if not isinstance(companies, list):
        raise ValueError("companies must be a list")
    normalized: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in companies:
        if isinstance(item, str):
            name = item.strip()
            credit_code = ""
        elif isinstance(item, dict):
            name = str(item.get("name") or item.get("company_name") or "").strip()
            credit_code = str(
                item.get("credit_code") or item.get("unified_code") or ""
            ).strip()
        else:
            raise ValueError("each company entry must be a string or dict")
        if not name and not credit_code:
            continue
        key = credit_code or name
        if key in seen:
            continue
        seen.add(key)
        entry: dict[str, str] = {"name": name}
        if credit_code:
            entry["credit_code"] = credit_code
        normalized.append(entry)
    return normalized


def _resolve_uploaded_file_host_path(
    uploaded_file: str, user_data_dir: Path
) -> str:
    """Map a sandbox upload/workspace path to a validated host path under user-data."""
    raw = _text(uploaded_file, "uploaded_file")
    if raw.startswith("/mnt/user-data/"):
        rel = raw[len("/mnt/user-data/") :]
        candidate = (user_data_dir / rel).resolve()
    else:
        candidate = Path(raw).resolve()
    base = user_data_dir.resolve()
    if not candidate.is_relative_to(base):
        raise ValueError("uploaded_file must stay inside this thread's user-data directory")
    if not candidate.is_file() or candidate.is_symlink():
        raise ValueError("uploaded_file does not exist or is not a regular file")
    return str(candidate)


def build_collection_params(
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    source_type: Literal["list", "filter", "new_registered", "recent_financing"] = "list",
    companies: list[dict[str, Any] | str] | None = None,
    uploaded_file: str | None = None,
    region: str | None = None,
    regions: list[str] | None = None,
    region_codes: list[str] | None = None,
    industry: str | None = None,
    industry_code: str | None = None,
    industry_type: str | None = None,
    focus_companies: list[str] | None = None,
    focus_limit: int = 5,
    include_new_registered: bool | None = None,
    mode: Literal["auto", "standard", "overview"] = "auto",
    output_format: Literal["docx", "docx_pdf"] = "docx_pdf",
    report_title: str | None = None,
    refresh: bool = False,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Validate and normalize submit_collection parameters."""
    if not start_date and not end_date:
        start_date, end_date = default_monitoring_period()
    elif not start_date or not end_date:
        raise ValueError("start_date and end_date must either both be provided or both omitted")

    for value in (start_date, end_date):
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError("dates must use YYYY-MM-DD")
    if end_date < start_date:
        raise ValueError("end_date precedes start_date")
    if source_type not in VALID_SOURCE_TYPES:
        raise ValueError(f"source_type must be one of {VALID_SOURCE_TYPES}")
    if mode not in VALID_MODES:
        raise ValueError(f"mode must be one of {VALID_MODES}")
    if output_format not in VALID_OUTPUT_FORMATS:
        raise ValueError(f"output_format must be one of {VALID_OUTPUT_FORMATS}")
    if not isinstance(focus_limit, int) or not 1 <= focus_limit <= 10:
        raise ValueError("focus_limit must be an integer between 1 and 10")
    if industry_type and not (industry or industry_code):
        raise ValueError("industry_type requires industry or industry_code")
    if refresh and request_id is None:
        raise ValueError("a refresh requires a stable request_id")

    norm_companies = _normalize_companies(companies)
    region_list: list[str] = []
    for raw_list in (regions or [], [region] if region else []):
        for item in raw_list:
            for part in re.split(r"[、,，/]+", _text(item, "region")):
                cleaned = part.strip()
                if cleaned and cleaned != "全国" and cleaned not in region_list:
                    region_list.append(cleaned)
    if len(region_list) > 10:
        raise ValueError("at most 10 regions are supported per collection")

    code_list: list[str] = []
    if region_codes is not None:
        if not isinstance(region_codes, list):
            raise ValueError("region_codes must be a list of strings")
        for c in region_codes:
            cleaned = _text(c, "region_code")
            if cleaned not in code_list:
                code_list.append(cleaned)

    focus_list: list[str] = []
    if focus_companies:
        for item in focus_companies:
            cleaned = _text(item, "focus_company")
            if cleaned not in focus_list:
                focus_list.append(cleaned)

    if source_type == "list":
        if not norm_companies and not uploaded_file:
            raise ValueError("source_type='list' requires companies or uploaded_file")
    elif source_type in ("filter", "new_registered", "recent_financing"):
        if not (region_list or code_list or industry or industry_code or norm_companies):
            raise ValueError(
                f"source_type='{source_type}' requires at least a region or industry scope"
            )

    params: dict[str, Any] = {
        "start_date": start_date,
        "end_date": end_date,
        "source_type": source_type,
        "focus_limit": focus_limit,
        "mode": mode,
        "output_format": output_format,
    }
    if norm_companies:
        params["companies"] = norm_companies
    if uploaded_file:
        params["uploaded_file"] = _text(uploaded_file, "uploaded_file")
    if region_list:
        params["regions"] = region_list
    if code_list:
        params["region_codes"] = code_list
    if industry:
        params["industry"] = _text(industry, "industry")
    if industry_code:
        params["industry_code"] = _text(industry_code, "industry_code")
    if industry_type:
        params["industry_type"] = _text(industry_type, "industry_type")
    if focus_list:
        params["focus_companies"] = focus_list
    if include_new_registered is not None:
        params["include_new_registered"] = bool(include_new_registered)
    if report_title:
        params["report_title"] = _text(report_title, "report_title")
    return params


def submit_collection(
    start_date: str | None = None,
    end_date: str | None = None,
    source_type: Literal["list", "filter", "new_registered", "recent_financing"] = "list",
    companies: list[dict[str, Any] | str] | None = None,
    uploaded_file: str | None = None,
    region: str | None = None,
    regions: list[str] | None = None,
    region_codes: list[str] | None = None,
    industry: str | None = None,
    industry_code: str | None = None,
    industry_type: str | None = None,
    focus_companies: list[str] | None = None,
    focus_limit: int = 5,
    include_new_registered: bool | None = None,
    mode: Literal["auto", "standard", "overview"] = "auto",
    output_format: Literal["docx", "docx_pdf"] = "docx_pdf",
    report_title: str | None = None,
    refresh: bool = False,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Submit a durable background enterprise risk monitoring collection task.

    Call risk_resolve_scope first to normalize company names, regions, or industry
    codes whenever there is any potential ambiguity.
    """
    if request_id is not None:
        request_id = _text(request_id, "request_id")
    params = build_collection_params(
        start_date=start_date,
        end_date=end_date,
        source_type=source_type,
        companies=companies,
        uploaded_file=uploaded_file,
        region=region,
        regions=regions,
        region_codes=region_codes,
        industry=industry,
        industry_code=industry_code,
        industry_type=industry_type,
        focus_companies=focus_companies,
        focus_limit=focus_limit,
        include_new_registered=include_new_registered,
        mode=mode,
        output_format=output_format,
        report_title=report_title,
        refresh=refresh,
        request_id=request_id,
    )

    with _scope() as (owner, workspace, user_data_dir):
        if "uploaded_file" in params:
            params["uploaded_file_host"] = _resolve_uploaded_file_host_path(
                params["uploaded_file"], user_data_dir
            )
        task_id = _digest(
            [owner.name, {"request_id": request_id} if request_id else params]
        )
        task = owner / task_id
        owner.mkdir(mode=0o700, exist_ok=True)
        task.mkdir(mode=0o700, exist_ok=True)
        with _state_lock(task):
            path = task / "state.json"
            if path.exists():
                state = _read(path)
                if state["params"] != params or state["refresh"] != refresh:
                    raise ValueError("request_id already belongs to another collection")
            else:
                state = {"params": params, "refresh": refresh, "status": "running"}
                _write(path, state)
            if state["status"] == "running":
                _ensure_worker(task, workspace)
    return {"task_id": task_id, "status": "running"}


def _get_task(task_id: str, cancel: bool) -> dict[str, Any]:
    with _scope() as (owner, workspace, _user_data_dir):
        if (
            not re.fullmatch(r"[0-9a-f]{64}", task_id)
            or not (owner / task_id / "state.json").is_file()
        ):
            return {
                "task_id": task_id,
                "status": "failed",
                "error_code": "task_not_found",
                "error": "Risk collection task not found",
            }
        task = owner / task_id
        with _state_lock(task):
            path = task / "state.json"
            state = _read(path)
            if state["status"] == "running":
                manifest = task / "publication.json"
                if manifest.exists() and not (task / "publication").exists():
                    _complete(task, workspace, state, manifest)
                    _write(path, state)
                elif cancel:
                    state["status"] = "cancelled"
                    _write(path, state)
                else:
                    _ensure_worker(task, workspace)
            return {
                "task_id": task_id,
                **{
                    key: state[key]
                    for key in ("status", "result", "error")
                    if key in state
                },
            }


def status_collection(task_id: str) -> dict[str, Any]:
    """Get this thread's risk collection status and recover an interrupted worker."""
    return _get_task(task_id, cancel=False)


def cancel_collection(task_id: str) -> dict[str, Any]:
    """Cancel this thread's risk collection, or return its existing terminal result."""
    return _get_task(task_id, cancel=True)


class _Cancelled(Exception):
    pass


def _copy_file(src: str, dst: str) -> str:
    if not stat.S_ISREG(os.stat(src, follow_symlinks=False).st_mode):
        raise ValueError("risk evidence must contain only regular files")
    return shutil.copyfile(src, dst)


def _stage_result(task: Path, work: Path, check_cancel) -> int:
    stage = task / "publication"
    if stage.exists():
        for folder, _, _ in os.walk(stage):
            os.chmod(folder, 0o700)
        shutil.rmtree(stage)

    def copy(src: str, dst: str) -> str:
        check_cancel()
        return _copy_file(src, dst)

    def check_entries(directory: str, names: list[str]) -> tuple[str, ...]:
        if any((Path(directory) / name).is_symlink() for name in names):
            raise ValueError("risk evidence may not contain symbolic links")
        return ()

    shutil.copytree(work, stage, copy_function=copy, ignore=check_entries)
    for folder, _, files in os.walk(stage):
        os.chmod(folder, 0o555)
        for name in files:
            os.chmod(Path(folder) / name, 0o444)
    return stage.stat().st_ino


def _publish(task: Path, workspace_fd: int, name: str, inode: int) -> None:
    stage = task / "publication"
    if not stage.exists():
        placed = os.stat(name, dir_fd=workspace_fd, follow_symlinks=False)
        if not stat.S_ISDIR(placed.st_mode) or placed.st_ino != inode:
            raise ValueError("published risk evidence directory has changed")
        return
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    if rename(-100, os.fsencode(stage), workspace_fd, os.fsencode(name), 1) != 0:
        error = ctypes.get_errno()
        if error == errno.EEXIST:
            raise ValueError("risk evidence destination already exists")
        raise OSError(error, os.strerror(error))
    os.fsync(workspace_fd)
    _sync_directory(task)


def _complete(task: Path, workspace_fd: int, state: dict[str, Any], manifest: Path) -> None:
    name = "risk-" + task.name
    _publish(task, workspace_fd, name, _read(manifest)["inode"])
    state.update(
        status="completed",
        result={
            **_read(task / "receipt.json"),
            "workspace_directory": f"/mnt/user-data/workspace/{name}",
        },
    )


def _run_worker(task: Path, workspace_fd: int, collect) -> None:
    path = task / "state.json"

    def check_cancel() -> None:
        if _read(path)["status"] != "running":
            raise _Cancelled

    try:
        check_cancel()
        work = task / "work"
        work.mkdir(mode=0o700, exist_ok=True)
        receipt = task / "receipt.json"
        if not receipt.exists():
            _write(receipt, collect(work, _read(path)["params"], check_cancel))
        check_cancel()
        manifest = task / "publication.json"
        if not manifest.exists():
            _write(manifest, {"inode": _stage_result(task, work, check_cancel)})
        with _state_lock(task):
            check_cancel()
            state = _read(path)
            _complete(task, workspace_fd, state, manifest)
            _write(path, state)
    except _Cancelled:
        return
    except Exception as exc:
        with _state_lock(task):
            state = _read(path)
            if state["status"] == "running":
                state.update(
                    status="failed",
                    error=str(exc).replace(str(task), "[risk task]")[:1500],
                )
                _write(path, state)


if __name__ == "__main__":
    from risk_collection import run_collection

    _run_worker(Path.cwd(), int(sys.argv[1]), run_collection)
