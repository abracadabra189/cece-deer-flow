"""Snapshot capture and Fork copy real files without blocking the event loop."""

import asyncio
import os
from types import SimpleNamespace

import pytest

from app.gateway import extension_artifacts, share_fork
from app.gateway.persistent_writes import run_drained_write
from deerflow.config.paths import Paths


@pytest.mark.asyncio
async def test_chat_evidence_file_operations_leave_the_loop(tmp_path, monkeypatch):
    from app.gateway import citations
    from deerflow.config.app_config import McpCitationConfig
    from deerflow.utils.file_io import run_file_io

    paths = await asyncio.to_thread(Paths, base_dir=tmp_path)
    monkeypatch.setattr(citations, "get_paths", lambda: paths)
    record = SimpleNamespace(user_id="alice", run_id="r")
    config = SimpleNamespace(mcp_citations=McpCitationConfig(enabled=True, web_servers=["search"]))
    assert await citations.interactive_session(config, record, "t", "inc", interactive=False) is None
    active = await citations.interactive_session(config, record, "t", "inc", interactive=True)
    assert active is not None
    assert active.store.web_servers == frozenset({"search"})
    key = await run_file_io(active.store.save, "r", "c", "e", {"server": "s", "tool": "q", "result": 1}, "full")
    await run_file_io(active.store.bind, "r", "llm", "m", {key})
    history = await run_file_io(active.store.history, ["m"])
    assert history["m"].allowed_keys == {"M1"}
    assert not history["m"].excluded_web_keys
    await run_file_io(active.store.sweep)


@pytest.mark.asyncio
@pytest.mark.skipif(os.name != "posix", reason="Descriptor-confined snapshots require POSIX")
async def test_share_capture_and_fork_file_publication(tmp_path, monkeypatch):
    paths = await asyncio.to_thread(Paths, base_dir=tmp_path)
    monkeypatch.setattr(extension_artifacts, "get_paths", lambda: paths)
    monkeypatch.setattr(share_fork, "get_paths", lambda: paths)
    monkeypatch.setattr(extension_artifacts, "get_sandbox_provider", lambda: SimpleNamespace(uses_thread_data_mounts=True))
    content = b"share data\x00\xff" * 1024
    artifact = {"path": "nested/report.txt", "content": content}
    await run_drained_write("Write source outputs", share_fork._write_fork_files, (), "alice", "source", [artifact])
    captured = await extension_artifacts.read_snapshot(None, "alice", "source", "/mnt/user-data/outputs/nested/report.txt", max_bytes=20 * 1024 * 1024)
    await run_drained_write("Import shared outputs", share_fork._write_fork_files, (), "bob", "copy", [{**artifact, "content": captured}])
    actual = await asyncio.to_thread((paths.sandbox_outputs_dir("copy", user_id="bob") / artifact["path"]).read_bytes)
    assert actual == content
