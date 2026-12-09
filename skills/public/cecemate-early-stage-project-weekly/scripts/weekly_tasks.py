"""Linux stdio task service for weekly reports. Only the Gateway launches workers."""

import ctypes
import errno
import fcntl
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
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

# The Gateway and the detached worker both use isolated Python (-I).
sys.path.insert(0, str(Path(__file__).resolve().parent))
from weekly_brief import DEFAULT_QUERY_ROUNDS as DEFAULT_ROUNDS


def _digest(value):
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(encoded.encode()).hexdigest()


def _read(path):
    return json.loads(path.read_text(encoding="utf8"))


def _write(path, value):
    with tempfile.NamedTemporaryFile(
        dir=path.parent, delete=False, mode="w", encoding="utf8"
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


def _sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def _scope():
    # task_tool_caller._prepare_stdio_connection sets TMPDIR before exec/chdir.
    # getcwd alone could name another thread when a sandbox replaces workspace
    # with a symlink. Compare the lexical Gateway binding and the pinned inode.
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
            root = Path(os.environ["WEEKLY_TASK_ROOT"])
            if not root.is_absolute() or root.resolve().is_relative_to(
                workspace.parents[4]
            ):
                raise ValueError(
                    "WEEKLY_TASK_ROOT must be an absolute operator directory outside user storage"
                )
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            # Scope survives a stdio/container restart and changes on thread
            # recreation. The user/thread names also distinguish bind mounts.
            owner = _digest(
                [str(workspace), os.fstat(thread).st_ino, os.fstat(folder).st_ino]
            )
            yield root / owner, folder
        finally:
            os.close(folder)
    finally:
        os.close(thread)


@contextmanager
def _state_lock(task):
    with (task / "state.lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _spawn_worker(task, lock, workspace):
    private_tmp = task / "tmp"
    private_tmp.mkdir(mode=0o700, exist_ok=True)
    env = {**os.environ, **dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(private_tmp))}
    worker = subprocess.Popen(
        [sys.executable, "-I", str(Path(__file__).resolve()), str(workspace)],
        cwd=task,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        pass_fds=(lock, workspace),
        start_new_session=True,
    )
    threading.Thread(target=worker.wait, daemon=True).start()


def _ensure_worker(task, workspace):
    # The child inherits the same open file description: there is no interval
    # between launching and taking the worker lease. Process death releases it.
    with (task / "worker.lock").open("ab") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        _spawn_worker(task, lock.fileno(), workspace)


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def submit_collection(
    start_date: str,
    end_date: str,
    rounds: list[str] | None = None,
    region: str | None = None,
    regions: list[str] | None = None,
    industry: str | None = None,
    industry_code: str | None = None,
    industry_type: str | None = None,
    tech_only: bool = False,
    project_limit: int = 5,
    mode: Literal["quick", "standard", "full"] = "standard",
    funds: list[str] | None = None,
    angel_threshold_wan: str | None = None,
    refresh: bool = False,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Collect weekly financing and company evidence. Use inclusive ISO dates.

    You MUST call weekly_resolve_scope first whenever the user specifies a concrete
    single industry (without a verified industry_code) or one/multiple non-nationwide
    regions (pass regions=["上海市", "北京市"] for multi-region requests).
    For broad tech requests (硬科技/科技赛道/科技领域), omit industry/industry_code
    and set tech_only=True to filter locally to the 14 tech chains.
    Set refresh and a new stable request_id only for a fresh collection.
    """
    for value in (start_date, end_date):
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError("dates must use YYYY-MM-DD")
    if end_date < start_date:
        raise ValueError("end_date precedes start_date")
    if not 1 <= project_limit <= 10 or mode not in ("quick", "standard", "full"):
        raise ValueError(
            "expected project_limit 1–10 and mode quick, standard, or full"
        )
    if industry_type and not (industry or industry_code):
        raise ValueError("industry_type requires industry or industry_code")
    if refresh and request_id is None:
        raise ValueError("a refresh requires a stable request_id")
    if request_id is not None:
        request_id = _text(request_id, "request_id")
    params = {
        "start_date": start_date,
        "end_date": end_date,
        "rounds": sorted({_text(item, "round") for item in (rounds or DEFAULT_ROUNDS)}),
        "project_limit": project_limit,
        "mode": mode,
        "funds": sorted({_text(item, "fund") for item in (funds or [])}),
    }
    if tech_only:
        params["tech_only"] = True
    region_list: list[str] = []
    if regions is not None:
        if not isinstance(regions, list):
            raise ValueError("regions must be a list of non-empty strings")
        for item in regions:
            for part in re.split(r"[、,，/]+", _text(item, "region")):
                cleaned = part.strip()
                if cleaned and cleaned != "全国" and cleaned not in region_list:
                    region_list.append(cleaned)
    if region is not None:
        for part in re.split(r"[、,，/]+", _text(region, "region")):
            cleaned = part.strip()
            if cleaned and cleaned != "全国" and cleaned not in region_list:
                region_list.append(cleaned)
    if len(region_list) > 10:
        raise ValueError("at most 10 regions are supported per collection")
    if len(region_list) == 1:
        params["region"] = region_list[0]
    elif len(region_list) > 1:
        params["regions"] = region_list
    for field, value in (
        ("industry", industry),
        ("industry_code", industry_code),
        ("industry_type", industry_type),
    ):
        if value is not None:
            params[field] = _text(value, field)
    if angel_threshold_wan is not None:
        try:
            threshold = Decimal(angel_threshold_wan)
        except InvalidOperation:
            raise ValueError(
                "angel_threshold_wan must be positive and finite"
            ) from None
        if not threshold.is_finite() or threshold <= 0:
            raise ValueError("angel_threshold_wan must be positive and finite")
        params["angel_threshold_wan"] = str(threshold.normalize())

    with _scope() as (owner, workspace):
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
    # OrdinaryMcpTaskDriver expects running even on a terminal submit replay.
    return {"task_id": task_id, "status": "running"}


def _get_task(task_id, cancel):
    with _scope() as (owner, workspace):
        if (
            not re.fullmatch(r"[0-9a-f]{64}", task_id)
            or not (owner / task_id / "state.json").is_file()
        ):
            return {
                "task_id": task_id,
                "status": "failed",
                "error_code": "task_not_found",
                "error": "Weekly task not found",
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
    """Get this thread's weekly collection status and recover an interrupted worker."""
    return _get_task(task_id, cancel=False)


def cancel_collection(task_id: str) -> dict[str, Any]:
    """Cancel this thread's weekly collection, or return its existing terminal result."""
    return _get_task(task_id, cancel=True)


class _Cancelled(Exception):
    pass


def _copy_file(src, dst):
    if not stat.S_ISREG(os.stat(src, follow_symlinks=False).st_mode):
        raise ValueError("weekly evidence must contain only regular files")
    return shutil.copyfile(src, dst)


def _stage_result(task, work, check_cancel):
    stage = task / "publication"
    if stage.exists():
        for folder, _, _ in os.walk(stage):
            os.chmod(folder, 0o700)
        shutil.rmtree(stage)  # interrupted private copy, never a sandbox path

    def copy(src, dst):
        check_cancel()
        return _copy_file(src, dst)

    def check_entries(directory, names):
        if any((Path(directory) / name).is_symlink() for name in names):
            raise ValueError("weekly evidence may not contain symbolic links")
        return ()

    shutil.copytree(work, stage, copy_function=copy, ignore=check_entries)
    for folder, _, files in os.walk(stage):
        os.chmod(folder, 0o555)
        for name in files:
            os.chmod(Path(folder) / name, 0o444)
    return stage.stat().st_ino


def _publish(task, workspace, name, inode):
    # Staging and the workspace share the Gateway data volume. Linux
    # RENAME_NOREPLACE cannot follow or replace a concurrent sandbox entry.
    # The staged inode also identifies a rename committed just before a crash.
    stage = task / "publication"
    if not stage.exists():
        placed = os.stat(name, dir_fd=workspace, follow_symlinks=False)
        if not stat.S_ISDIR(placed.st_mode) or placed.st_ino != inode:
            raise ValueError("published weekly evidence directory has changed")
        return
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    if rename(-100, os.fsencode(stage), workspace, os.fsencode(name), 1) != 0:
        error = ctypes.get_errno()
        if error == errno.EEXIST:
            raise ValueError("weekly evidence destination already exists")
        raise OSError(error, os.strerror(error))
    os.fsync(workspace)
    _sync_directory(task)


def _complete(task, workspace, state, manifest):
    name = "weekly-" + task.name
    _publish(task, workspace, name, _read(manifest)["inode"])
    state.update(
        status="completed",
        result={
            **_read(task / "receipt.json"),
            "workspace_directory": f"/mnt/user-data/workspace/{name}",
        },
    )


def _run_worker(task, workspace, collect):
    path = task / "state.json"

    def check_cancel():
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
            _complete(task, workspace, state, manifest)
            _write(path, state)
    except _Cancelled:
        return
    except Exception as exc:
        with _state_lock(task):
            state = _read(path)
            if state["status"] == "running":
                state.update(
                    status="failed",
                    error=str(exc).replace(str(task), "[weekly task]")[:1500],
                )
                _write(path, state)


if __name__ == "__main__":
    # Private temporary files inherit this mask. Published directories must
    # also be readable by the separate sandbox user.
    from weekly_collection import run_collection

    _run_worker(Path.cwd(), int(sys.argv[1]), run_collection)
