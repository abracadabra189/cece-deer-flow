"""Durable background task runner and atomic workspace publisher for marketing financial analysis."""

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
from typing import Any

try:
    import fcntl
except ImportError:  # Windows local unit tests only; Linux Gateway always has fcntl
    fcntl = None  # type: ignore[assignment]

sys.path.insert(0, str(Path(__file__).resolve().parent))
from marketing_collection import NeedsClarification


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
    root = Path(os.environ["MARKETING_TASK_ROOT"])
    if not root.is_absolute():
        raise ValueError("MARKETING_TASK_ROOT must be an absolute operator directory")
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


def _spawn_worker(task: Path, lock_fd: int | None, workspace_fd: int | None, workspace_path: Path) -> None:
    cmd = [
        sys.executable,
        "-I",
        str(Path(__file__).resolve()),
        str(workspace_fd) if workspace_fd is not None else str(workspace_path),
        str(workspace_path),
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
    company_name: str,
    credit_code: str | None = None,
    uploaded_files: list[str] | None = None,
    pasted_financials: str | None = None,
    allow_unverified_entity: bool = False,
    as_of: str | None = None,
    refresh: bool = False,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Submit a durable background data collection task for marketing financial screening.

    IMPORTANT: Unless the user already provided a verified company_name + credit_code from
    marketing_resolve_scope (or allow_unverified_entity=True with uploaded financial statements),
    call marketing_resolve_scope(company_name) FIRST before calling this tool.
    """
    resolved_as_of = as_of or date.today().isoformat()
    if date.fromisoformat(resolved_as_of).isoformat() != resolved_as_of:
        raise ValueError("as_of must use YYYY-MM-DD")
    if refresh and request_id is None:
        raise ValueError("refresh=True requires a stable request_id")
    if request_id is not None:
        request_id = _text(request_id, "request_id")

    params: dict[str, Any] = {
        "company_name": _text(company_name, "company_name"),
        "as_of": resolved_as_of,
    }
    if credit_code:
        params["credit_code"] = _text(credit_code, "credit_code")
    if uploaded_files:
        cleaned_files = [_text(f, "uploaded_files[]") for f in uploaded_files if str(f).strip()]
        if cleaned_files:
            params["uploaded_files"] = cleaned_files
    if pasted_financials and str(pasted_financials).strip():
        params["pasted_financials"] = str(pasted_financials).strip()
    if allow_unverified_entity:
        params["allow_unverified_entity"] = True

    with _scope() as (owner, ws_fd, ws_path):
        task_id = _digest([owner.name, {"request_id": request_id} if request_id else params])
        task = owner / task_id
        owner.mkdir(mode=0o700, parents=True, exist_ok=True)
        task.mkdir(mode=0o700, parents=True, exist_ok=True)
        with _state_lock(task):
            path = task / "state.json"
            if path.exists():
                state = _read(path)
                if state["params"] != params or state["refresh"] != refresh:
                    raise ValueError("request_id already belongs to another marketing collection")
            else:
                state = {"params": params, "refresh": refresh, "status": "running"}
                _write(path, state)
            if state["status"] == "running":
                _ensure_worker(task, ws_fd, ws_path)
    return {"task_id": task_id, "status": "running"}


def _get_task(task_id: str, *, cancel: bool) -> dict[str, Any]:
    with _scope() as (owner, ws_fd, ws_path):
        if not re.fullmatch(r"[0-9a-f]{64}", task_id) or not (owner / task_id / "state.json").is_file():
            return {
                "task_id": task_id,
                "status": "failed",
                "error_code": "task_not_found",
                "error": "Marketing financial collection task not found",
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
                **{k: state[k] for k in ("status", "result", "error") if k in state},
            }


def status_collection(task_id: str) -> dict[str, Any]:
    """Get this thread's marketing financial collection status and recover an interrupted worker."""
    return _get_task(task_id, cancel=False)


def cancel_collection(task_id: str) -> dict[str, Any]:
    """Cancel this thread's marketing financial collection, or return its existing terminal result."""
    return _get_task(task_id, cancel=True)


class _Cancelled(Exception):
    pass


def _copy_file(src: str, dst: str) -> str:
    if not stat.S_ISREG(os.stat(src, follow_symlinks=False).st_mode):
        raise ValueError("marketing evidence must contain only regular files")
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
            raise ValueError("marketing evidence may not contain symbolic links")
        return ()

    shutil.copytree(work, stage, copy_function=copy, ignore=check_entries)
    if os.name != "nt":
        for folder, _, files in os.walk(stage):
            os.chmod(folder, 0o555)
            for name in files:
                os.chmod(Path(folder) / name, 0o444)
    return stage.stat().st_ino


def _publish(task: Path, ws_fd: int | None, ws_path: Path, name: str, inode: int) -> None:
    stage = task / "publication"
    if not stage.exists():
        target = ws_path / name
        if not target.is_dir():
            raise ValueError("published marketing evidence directory missing")
        return
    if os.name != "nt" and ws_fd is not None:
        rename = ctypes.CDLL(None, use_errno=True).renameat2
        if rename(-100, os.fsencode(stage), ws_fd, os.fsencode(name), 1) != 0:
            err = ctypes.get_errno()
            if err == errno.EEXIST:
                raise ValueError("marketing evidence destination already exists")
            raise OSError(err, os.strerror(err))
        os.fsync(ws_fd)
    else:
        os.replace(stage, ws_path / name)


def _complete(
    task: Path,
    ws_fd: int | None,
    ws_path: Path,
    state: dict[str, Any],
    manifest_path: Path,
) -> None:
    manifest = _read(manifest_path)
    _publish(task, ws_fd, ws_path, manifest["name"], manifest["inode"])
    state["status"] = "completed"
    state["result"] = manifest["result"]
    state.pop("error", None)


def _run_worker(workspace_arg: str, workspace_path_arg: str | None = None) -> None:
    task = Path.cwd().resolve()
    ws_fd: int | None = int(workspace_arg) if workspace_arg.isdigit() else None
    ws_path = Path(workspace_path_arg).resolve() if workspace_path_arg else (
        Path(workspace_arg).resolve() if ws_fd is None else Path.cwd()
    )

    def check_cancel() -> None:
        if _read(task / "state.json").get("status") == "cancelled":
            raise _Cancelled()

    from marketing_collection import run_collection

    try:
        with _state_lock(task):
            state = _read(task / "state.json")
            if state["status"] != "running":
                return
            params = state["params"]
            refresh = state["refresh"]

        work = task / "work"
        if refresh and work.exists():
            shutil.rmtree(work)
        work.mkdir(mode=0o700, parents=True, exist_ok=True)

        summary = run_collection(work, params, check_cancel, workspace_dir=ws_path)
        check_cancel()

        inode = _stage_result(task, work, check_cancel)
        pub_name = f"marketing-{task.name[:12]}"
        result = {
            "workspace_directory": f"/mnt/user-data/workspace/{pub_name}",
            "company_name": summary["scope"]["company_name"],
            "credit_code": summary["scope"].get("credit_code"),
            "data_mode": summary["scope"].get("data_mode"),
            "as_of": summary["scope"]["as_of"],
            "materials": {
                k: f"/mnt/user-data/workspace/{pub_name}/{v}"
                for k, v in summary["materials"].items()
                if isinstance(v, str)
            },
            "summary": summary["summary"],
            "next_steps": [
                f"并行 read_file 仅读取 /mnt/user-data/workspace/{pub_name}/editorial_input.json 与 /mnt/user-data/workspace/{pub_name}/editorial.template.json（不读取 references/ 或脚本源码）",
                "一次 write_file 在 /mnt/user-data/workspace/editorial.json 填写营销评级、一句话决策理由、四维营销解读、八维与造假排查结论及首访10问",
                f"一次 bash 运行 python3 /mnt/skills/public/cecemate-marketing-financial-analysis/scripts/render_marketing.py /mnt/user-data/workspace/{pub_name} /mnt/user-data/outputs/{summary['scope']['company_name']}对公营销财务初筛报告.html --excel /mnt/user-data/outputs/{summary['scope']['company_name']}财务分析与首访核查总表.xlsx --editorial /mnt/user-data/workspace/editorial.json",
                "收到 status=ready 后立即调用 present_files 同时交付 HTML 报告与 Excel 指标附件",
            ],
        }
        manifest_path = task / "publication.json"
        _write(manifest_path, {"name": pub_name, "inode": inode, "result": result})

        with _state_lock(task):
            state = _read(task / "state.json")
            if state["status"] == "running":
                _complete(task, ws_fd, ws_path, state, manifest_path)
                _write(task / "state.json", state)
    except _Cancelled:
        pass
    except NeedsClarification as exc:
        with _state_lock(task):
            state = _read(task / "state.json")
            if state["status"] == "running":
                state["status"] = "failed"
                state["error"] = json.dumps(exc.payload, ensure_ascii=False)
                _write(task / "state.json", state)
    except BaseException as exc:  # noqa: BLE001
        with _state_lock(task):
            state = _read(task / "state.json")
            if state["status"] == "running":
                state["status"] = "failed"
                state["error"] = f"{type(exc).__name__}: {exc}"
                _write(task / "state.json", state)
    finally:
        if ws_fd is not None:
            try:
                os.close(ws_fd)
            except OSError:
                pass


if __name__ == "__main__":
    if len(sys.argv) >= 2:
        _run_worker(sys.argv[1], sys.argv[2] if len(sys.argv) >= 3 else None)
