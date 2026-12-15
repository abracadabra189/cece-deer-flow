"""取数任务清单与批量执行。

补充取数（政策明细、专利样本、研报、龙头明细、区县节点、同体量对标）先拆成显式任务，
再由 `BatchFetcher` 批量（并发）执行：

- 每个任务仍走监测技能的 `QueryRunner`，因此天然线程安全、幂等，并按查询落盘到
  `取数记录.json` 与 `evidence/`；重跑时直接回放快照，等价于断点续跑；
- 任务清单与逐任务状态写入 `fetch_tasks.json`，便于审计与排查；
- 单任务失败只记录错误，不影响其余任务；结果按任务顺序返回，装配顺序与串行一致。

并发度默认 4，可用环境变量 `INSIGHT_FETCH_WORKERS` 调整（上限 16）。
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

FETCH_MANIFEST_FILE = "fetch_tasks.json"
DEFAULT_WORKERS = 4
MAX_WORKERS = 16


def default_workers() -> int:
    """并发度：环境变量优先，非法值回退到默认值。"""
    raw = str(os.environ.get("INSIGHT_FETCH_WORKERS") or "").strip()
    if raw.isdigit() and int(raw) > 0:
        return min(int(raw), MAX_WORKERS)
    return DEFAULT_WORKERS


@dataclass(frozen=True)
class FetchTask:
    """一条取数任务：工具 + 入参 + 取数记录模块 + 业务归属。"""

    key: str
    group: str
    tool: str
    arguments: dict[str, Any]
    module: str
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class FetchResult:
    """任务执行结果：响应或错误，二者必居其一。"""

    task: FetchTask
    response: Any = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and isinstance(self.response, Mapping)


def make_task(
    group: str,
    tool: str,
    arguments: Mapping[str, Any],
    module: str,
    *,
    meta: Mapping[str, Any] | None = None,
) -> FetchTask:
    """构造任务；key 由工具与入参确定性生成，重复任务自动去重。"""
    canonical = json.dumps(
        {"tool": tool, "arguments": dict(arguments)},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha1(canonical.encode("utf-8")).hexdigest()[:12]
    return FetchTask(
        key=f"{group}:{tool}:{digest}",
        group=group,
        tool=tool,
        arguments=dict(arguments),
        module=module,
        meta=dict(meta or {}),
    )


class BatchFetcher:
    """批量执行取数任务：并发调用线程安全的 `QueryRunner`，逐任务记录状态。"""

    def __init__(
        self,
        runner: Any,
        *,
        workers: int | None = None,
        check_cancel: Callable[[], None] | None = None,
        manifest_path: Path | str | None = None,
    ) -> None:
        self._runner = runner
        self._workers = max(1, min(int(workers or default_workers()), MAX_WORKERS))
        self._check_cancel = check_cancel or (lambda: None)
        self._manifest_path = Path(manifest_path) if manifest_path else None
        self._lock = threading.Lock()
        self._records: dict[str, dict[str, Any]] = {}
        self._load_existing()

    @property
    def workers(self) -> int:
        return self._workers

    def run(self, tasks: Sequence[FetchTask]) -> list[FetchResult]:
        """并发执行任务，按任务顺序返回结果。"""
        ordered = list(tasks)
        if not ordered:
            self._write_manifest()
            return []

        results: list[FetchResult | None] = [None] * len(ordered)

        def execute(index: int) -> None:
            task = ordered[index]
            try:
                self._check_cancel()
                response, error = self._runner.call(
                    task.tool, dict(task.arguments), module=task.module
                )
            except Exception as exc:  # noqa: BLE001 - 单任务失败只记录，不影响其余任务
                response, error = None, f"{type(exc).__name__}: {exc}"
            result = FetchResult(task=task, response=response, error=error)
            results[index] = result
            with self._lock:
                self._records[task.key] = {
                    "key": task.key,
                    "group": task.group,
                    "tool": task.tool,
                    "module": task.module,
                    "arguments": task.arguments,
                    "meta": task.meta,
                    "status": "ok" if result.ok else "error",
                    "error": result.error,
                    "finished_at": datetime.now(timezone.utc).isoformat(),
                }

        pool_size = max(1, min(self._workers, len(ordered)))
        with ThreadPoolExecutor(max_workers=pool_size) as pool:
            list(pool.map(execute, range(len(ordered))))
        self._write_manifest()
        return [result for result in results if result is not None]

    def _load_existing(self) -> None:
        """沿用同一工作目录已有的任务记录，政策明细与可选补充分批执行时清单会累积。"""
        if self._manifest_path is None or not self._manifest_path.is_file():
            return
        try:
            loaded = json.loads(self._manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):  # pragma: no cover - 清单损坏时按空处理
            return
        for record in loaded.get("tasks") or []:
            if isinstance(record, dict) and record.get("key"):
                self._records[str(record["key"])] = record

    def manifest(self) -> dict[str, Any]:
        with self._lock:
            return {
                "workers": self._workers,
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "tasks": list(self._records.values()),
            }

    def _write_manifest(self) -> None:
        if self._manifest_path is None:
            return
        payload = self.manifest()
        self._manifest_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._manifest_path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(temporary, self._manifest_path)


def group_results(results: Sequence[FetchResult], group: str) -> list[FetchResult]:
    """按任务组筛选结果，保持任务顺序。"""
    return [result for result in results if result.task.group == group]
