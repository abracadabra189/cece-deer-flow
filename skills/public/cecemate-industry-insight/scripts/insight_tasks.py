"""区域产业洞察报告的后台取数任务与原子发布。

与监测、周报技能同一模式：Gateway 启动 stdio MCP 网关（`insight_gateway.py`），
由 `submit_collection` 受理一次批量取数任务，后台 worker 跑完九阶段采集、政策明细与
可选补充，再把材料原子发布到本线程工作区；`status_collection` / `cancel_collection`
负责查询与取消。

取数本身由 `insight_collect.collect` 完成：补充取数先规划任务清单，再由
`insight_fetch.BatchFetcher` 批量（并发）执行，逐任务落盘并可断点续跑。
"""

from __future__ import annotations

from contextlib import contextmanager
import ctypes
from datetime import date
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from typing import Any, Literal

try:
    import fcntl
except ImportError:  # Windows 本地单测用；Linux Gateway 一定有 fcntl
    fcntl = None  # type: ignore[assignment]

sys.path.insert(0, str(Path(__file__).resolve().parent))

PUBLISH_PREFIX = "insight-"


def _digest(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as stream:
            tmp = Path(stream.name)
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def _sync_directory(path: Path) -> None:
    if not hasattr(os, "O_DIRECTORY"):
        return
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def _scope():
    root = Path(os.environ["INSIGHT_TASK_ROOT"])
    if not root.is_absolute():
        raise ValueError("INSIGHT_TASK_ROOT must be an absolute operator directory")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    cwd = Path.cwd().resolve()
    owner_key = _digest(str(cwd))
    owner = root / owner_key
    if hasattr(os, "O_DIRECTORY") and hasattr(os, "O_NOFOLLOW"):
        ws_fd = os.open(cwd, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            yield owner, ws_fd, cwd
        finally:
            os.close(ws_fd)
    else:
        yield owner, None, cwd


@contextmanager
def _state_lock(task: Path):
    task.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock_path = task / "state.lock"
    with lock_path.open("ab") as lock_file:
        if fcntl is not None:
            fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if fcntl is not None:
                fcntl.flock(lock_file, fcntl.LOCK_UN)


def _spawn_worker(
    task: Path, lock_fd: int | None, workspace_fd: int | None, workspace_path: Path
) -> None:
    cmd = [
        sys.executable,
        "-I",
        str(Path(__file__).resolve()),
        str(workspace_fd) if workspace_fd is not None else str(workspace_path),
    ]
    pass_fds = tuple(fd for fd in (lock_fd, workspace_fd) if fd is not None)
    kwargs: dict[str, Any] = {
        "cwd": str(task),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
        "start_new_session": True,
    }
    if pass_fds and os.name != "nt":
        kwargs["pass_fds"] = pass_fds
    subprocess.Popen(cmd, **kwargs)


def _ensure_worker(task: Path, workspace_fd: int | None, workspace_path: Path) -> None:
    with (task / "worker.lock").open("ab") as lock:
        if fcntl is not None:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return
            _spawn_worker(task, lock.fileno(), workspace_fd, workspace_path)
        else:
            _spawn_worker(task, None, None, workspace_path)


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def submit_collection(
    region: str,
    industry: str,
    as_of: str | None = None,
    region_code: str | None = None,
    industry_code: str | None = None,
    industry_type: str | None = None,
    benchmark_regions: list[str] | None = None,
    mode: Literal["full", "quick"] = "full",
    refresh: bool = False,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Submit a durable background data collection task for a region-industry insight report.

    IMPORTANT: Unless the user already provided verified region_code and industry_code, you MUST call
    insight_resolve_scope(region, industry) FIRST to obtain verified codes before calling this tool.
    The task runs the whole batch collection (base collection, policy details and optional
    enrichment) in the background and publishes the materials into this thread's workspace.
    """
    resolved_as_of = as_of or date.today().isoformat()
    if date.fromisoformat(resolved_as_of).isoformat() != resolved_as_of:
        raise ValueError("as_of must use YYYY-MM-DD")
    if mode not in ("full", "quick"):
        raise ValueError("mode must be 'full' or 'quick'")
    if industry_type and not (industry or industry_code):
        raise ValueError("industry_type requires industry or industry_code")
    if refresh and request_id is None:
        raise ValueError("a refresh requires a stable request_id")
    if request_id is not None:
        request_id = _text(request_id, "request_id")

    params: dict[str, Any] = {
        "region": _text(region, "region"),
        "industry": _text(industry, "industry"),
        "as_of": resolved_as_of,
        "mode": mode,
    }
    for field, val in (
        ("region_code", region_code),
        ("industry_code", industry_code),
        ("industry_type", industry_type),
    ):
        if val is not None:
            params[field] = _text(val, field)
    if benchmark_regions:
        params["benchmark_regions"] = sorted(
            {_text(x, "benchmark_region") for x in benchmark_regions}
        )

    with _scope() as (owner, ws_fd, ws_path):
        task_id = _digest([owner.name, {"request_id": request_id} if request_id else params])
        task = owner / task_id
        owner.mkdir(mode=0o700, parents=True, exist_ok=True)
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
                _ensure_worker(task, ws_fd, ws_path)
    return {"task_id": task_id, "status": "running"}


def _get_task(task_id: str, cancel: bool) -> dict[str, Any]:
    with _scope() as (owner, ws_fd, ws_path):
        if (
            not re.fullmatch(r"[0-9a-f]{64}", task_id)
            or not (owner / task_id / "state.json").is_file()
        ):
            return {
                "task_id": task_id,
                "status": "failed",
                "error_code": "task_not_found",
                "error": "Region-industry insight collection task not found",
            }
        task = owner / task_id
        with _state_lock(task):
            path = task / "state.json"
            state = _read(path)
            if state["status"] == "running":
                manifest = task / "publication.json"
                if manifest.exists() and not (task / "publication").exists():
                    _complete(task, ws_fd, ws_path, state, manifest)
                    _write(path, state)
                elif cancel:
                    state["status"] = "cancelled"
                    _write(path, state)
                else:
                    _ensure_worker(task, ws_fd, ws_path)
            return {
                "task_id": task_id,
                **{
                    key: state[key]
                    for key in ("status", "result", "error", "input_required")
                    if key in state
                },
            }


def status_collection(task_id: str) -> dict[str, Any]:
    """Get this thread's insight collection status and recover an interrupted worker."""
    return _get_task(task_id, cancel=False)


def cancel_collection(task_id: str) -> dict[str, Any]:
    """Cancel this thread's insight collection, or return its terminal result."""
    return _get_task(task_id, cancel=True)


class _Cancelled(Exception):
    pass


def _copy_file(src: str | Path, dst: str | Path) -> str:
    if not stat.S_ISREG(os.stat(src, follow_symlinks=False).st_mode):
        raise ValueError("insight evidence must contain only regular files")
    return shutil.copyfile(src, dst)


def _stage_result(task: Path, work: Path, check_cancel: Any) -> int:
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
            raise ValueError("insight evidence may not contain symbolic links")
        return ()

    shutil.copytree(work, stage, copy_function=copy, ignore=check_entries)
    if os.name != "nt":
        for folder, _, files in os.walk(stage):
            os.chmod(folder, 0o700)
            for name in files:
                os.chmod(os.path.join(folder, name), 0o400)
    return stage.stat().st_ino


def _publish(
    task: Path, workspace_fd: int | None, workspace_path: Path, name: str, inode: int
) -> None:
    stage = task / "publication"
    if workspace_fd is not None and sys.platform.startswith("linux"):
        if not stage.exists():
            placed = os.stat(name, dir_fd=workspace_fd, follow_symlinks=False)
            if not stat.S_ISDIR(placed.st_mode) or placed.st_ino != inode:
                raise ValueError("published insight evidence directory has changed")
            return
        rename = ctypes.CDLL(None, use_errno=True).renameat2
        if rename(-100, os.fsencode(stage), workspace_fd, os.fsencode(name), 1) != 0:
            error = ctypes.get_errno()
            if error == errno.EEXIST:
                raise ValueError("insight evidence destination already exists")
            raise OSError(error, os.strerror(error))
        os.fsync(workspace_fd)
        _sync_directory(task)
    else:
        dst = workspace_path / name
        if stage.exists():
            if dst.exists():
                shutil.rmtree(dst)
            shutil.move(str(stage), str(dst))


def _receipt_summary(receipt: dict[str, Any]) -> dict[str, Any]:
    """任务回执摘要：只回模型需要的字段。

    完整回执含政策明细全文等大字段（实测约 3 万字符），整份塞进工具结果会直接放大
    上下文消耗；这里只保留口径、规模摘要、材料清单、取数统计与问题计数。
    """
    checks = receipt.get("checks") or {}
    return {
        "status": receipt.get("status"),
        "scope": receipt.get("scope"),
        "summary": receipt.get("summary"),
        "checks_passed": checks.get("passed"),
        "materials": receipt.get("materials"),
        "dispatch": receipt.get("dispatch"),
        "issues": len(receipt.get("issues") or []),
        "error": receipt.get("error"),
    }


def _complete(
    task: Path,
    ws_fd: int | None,
    ws_path: Path,
    state: dict[str, Any],
    manifest: Path,
) -> None:
    name = PUBLISH_PREFIX + task.name
    _publish(task, ws_fd, ws_path, name, _read(manifest)["inode"])
    state.update(
        status="completed",
        result={
            **_receipt_summary(_read(task / "receipt.json")),
            "workspace_directory": f"/mnt/user-data/workspace/{name}",
        },
    )


def _run_worker(task: Path, workspace_arg: str, collect: Any) -> None:
    ws_fd: int | None = int(workspace_arg) if workspace_arg.isdigit() else None
    ws_path = Path(workspace_arg) if ws_fd is None else Path(".")
    path = task / "state.json"

    def check_cancel() -> None:
        if _read(path)["status"] != "running":
            raise _Cancelled

    try:
        check_cancel()
        work = task / "work"
        work.mkdir(mode=0o700, exist_ok=True)
        receipt_path = task / "receipt.json"
        if not receipt_path.exists():
            _write(receipt_path, collect(work, _read(path)["params"], check_cancel))
        check_cancel()

        receipt = _read(receipt_path)
        status = str(receipt.get("status") or "")
        if status == "needs_clarification":
            with _state_lock(task):
                state = _read(path)
                if state["status"] == "running":
                    state.update(
                        status="input_required",
                        input_required=receipt.get("inspection") or {},
                    )
                    _write(path, state)
            return
        if status != "ok":
            with _state_lock(task):
                state = _read(path)
                if state["status"] == "running":
                    state.update(
                        status="failed",
                        error=str(receipt.get("error") or "采集失败")[:1500],
                    )
                    _write(path, state)
            return

        manifest = task / "publication.json"
        if not manifest.exists():
            _write(manifest, {"inode": _stage_result(task, work, check_cancel)})
        with _state_lock(task):
            check_cancel()
            state = _read(path)
            _complete(task, ws_fd, ws_path, state, manifest)
            _write(path, state)
    except _Cancelled:
        return
    except Exception as exc:  # noqa: BLE001 - 任务失败写入状态，由上层读取
        with _state_lock(task):
            state = _read(path)
            if state["status"] == "running":
                state.update(
                    status="failed",
                    error=str(exc).replace(str(task), "[insight task]")[:1500],
                )
                _write(path, state)


if __name__ == "__main__":
    from insight_collect import collect
    from insight_dispatch import LocalDispatcher

    def _collect(work: Path, params: dict[str, Any], check_cancel: Any) -> dict[str, Any]:
        return collect(work, params, LocalDispatcher(), check_cancel=check_cancel)

    _run_worker(Path.cwd(), sys.argv[1], _collect)
