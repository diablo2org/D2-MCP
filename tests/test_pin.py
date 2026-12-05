"""
Pinned code sources: a CodeBase with pin= serves that commit, never the repo's newer ones.

Uses a local git repository as the "remote" (no network). Run with `pytest`.
"""

import asyncio
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

os.environ.setdefault("D2MCP_DATA_DIR", tempfile.mkdtemp(prefix="d2mcp-test-"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from d2mcp import d2moo  # noqa: E402
from d2mcp.d2moo import CodeBase  # noqa: E402

pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="git isn't installed")


def _git(*args: str, cwd: Path) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout.strip()


def _remote(tmp: Path) -> tuple[Path, str, str]:
    """A repo with two commits; returns it and both commit ids."""
    repo = tmp / "remote"
    repo.mkdir()
    _git("init", "-q", "-b", "main", cwd=repo)
    _git("config", "uploadpack.allowAnySHA1InWant", "true", cwd=repo)
    (repo / "skills.c").write_text("int reviewed(void) { return 1; }\n")
    _git("add", ".", cwd=repo)
    _git("commit", "-q", "-m", "one", cwd=repo)
    first = _git("rev-parse", "HEAD", cwd=repo)
    (repo / "skills.c").write_text("int unreviewed(void) { return 2; }\n")
    _git("commit", "-q", "-am", "two", cwd=repo)
    return repo, first, _git("rev-parse", "HEAD", cwd=repo)


def _source(tmp: Path, repo: Path, pin: str, clone: str) -> CodeBase:
    cb = CodeBase("pinned", "example/pinned", pin=pin)
    cb.repo_url = repo.as_uri()
    cb.clone_dir = tmp / clone
    return cb


def test_pin_serves_the_pinned_commit(tmp_path):
    repo, first, _ = _remote(tmp_path)
    cb = _source(tmp_path, repo, first, "clone")
    asyncio.run(cb.sync())
    assert "reviewed" in "".join(cb.files["skills.c"])
    assert "unreviewed" not in "".join(cb.files["skills.c"])
    # A later update still serves the pin, and so does a restart.
    asyncio.run(cb.sync())
    assert "unreviewed" not in "".join(cb.files["skills.c"])
    cb.files = {}
    asyncio.run(cb.load_local())
    assert "unreviewed" not in "".join(cb.files["skills.c"])


def test_unpinned_follows_the_latest(tmp_path):
    repo, _, _ = _remote(tmp_path)
    cb = _source(tmp_path, repo, "", "clone")
    asyncio.run(cb.sync())
    assert "unreviewed" in "".join(cb.files["skills.c"])


def test_a_copy_at_another_commit_is_not_served(tmp_path):
    repo, first, _ = _remote(tmp_path)
    _git("clone", "-q", repo.as_uri(), str(tmp_path / "clone"), cwd=tmp_path)  # at the newer commit
    cb = _source(tmp_path, repo, first, "clone")
    asyncio.run(cb.load_local())
    assert cb.files == {}


def test_pin_must_be_a_full_commit_id():
    with pytest.raises(ValueError):
        CodeBase("bad", "example/bad", pin="abc123")


def test_the_contributor_sources_are_pinned():
    for cb in (d2moo.d2_114d_codex, d2moo.d2gamma, d2moo.d2rai_toolkit):
        assert len(cb.pin) == 40, cb.name
