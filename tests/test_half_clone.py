import asyncio
from pathlib import Path

from d2mcp.d2moo import CodeBase


def test_half_clone_is_recloned(tmp_path, monkeypatch):
    cb = CodeBase("x", "owner/x")
    cb.clone_dir = tmp_path / "x_repo"
    (cb.clone_dir / ".git").mkdir(parents=True)
    calls = []

    async def fake_sync():
        calls.append(cb.clone_dir.exists())

    monkeypatch.setattr(cb, "sync", fake_sync)
    asyncio.run(cb.load_local())
    assert calls == [False]  # removed, then cloned again


def test_full_clone_is_not_half(tmp_path):
    cb = CodeBase("x", "owner/x")
    cb.clone_dir = tmp_path / "x_repo"
    (cb.clone_dir / ".git").mkdir(parents=True)
    (cb.clone_dir / "README.md").write_text("hi")
    assert not cb._half_cloned()
