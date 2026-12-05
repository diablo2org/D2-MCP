"""Search synthetic code, research specs and D2R notes from local folders."""

from __future__ import annotations

import asyncio
from copy import copy
from unittest.mock import AsyncMock

import pytest

from d2mcp import CodeBase, build_tools, d2moo, default_codebases


@pytest.mark.parametrize(
    "source,path,content,excluded,label",
    [
        ("iblis-codex", "Source/Game/Fake.CPP", "int example() {", "build/example.json", "Legbreak"),
        ("d2-114d-codex", "specs/data/fields.tsv", "example\tfield", "re/example.md", "CC BY 4.0"),
        ("d2gamma", "crates/mock/src/bin/main.rs", "    pub(crate) fn example<T>() {}", "tools/example.rs", "reimplementation"),
        ("d2rai-toolkit", "modkit/example.py", "def example():", "docs/hdfx.md", "Resurrected"),
        ("d2rai-toolkit", "knowledge/mock.md", "example from a public Plugin SDK", "docs/hdfx.md", "Resurrected"),
    ],
)
def test_search_and_read_public_sources(tmp_path, source, path, content, excluded, label):
    cb = copy(default_codebases()[source])
    cb.clone_dir = tmp_path
    for file, text in {
        path: content,
        excluded: "example",
        "knowledge/nested/example.md": "example",
    }.items():
        target = tmp_path / file
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    commit = "a" * 40
    (tmp_path / ".commit").write_text(commit, encoding="utf-8")
    cb._load()
    assert list(cb.files) == [path]

    tools = build_tools({source: cb}, groups=("code",))
    assert label in tools["search_code"]("example", source=source)
    result = tools["read_code"](path, start=1, source=source)
    assert label in result
    assert f"{cb.web_url}/blob/{commit}/{path}#L1" in result
    if not path.endswith((".md", ".tsv")):
        result = tools["find_symbol"]("example", source=source)
        assert path in result
        assert label in result


@pytest.mark.parametrize(
    "pattern,path,expected",
    [
        ("/specs/**/*.tsv", "/specs/fields.tsv", True),
        ("/specs/**/*.tsv", "/specs/data/game/fields.tsv", True),
        ("/specs/**/*.tsv", "/specs/data/game/fields.md", False),
        ("/specs/**/*.tsv", "/backup/specs/fields.tsv", False),
        ("/docs/*.md", "/docs/note.md", True),
        ("/docs/*.md", "/docs/nested/note.md", False),
        ("/Source/", "/Source/Example.h", True),
        ("/Source/", "/Source/Game/Example.cpp", True),
        ("/Source/", "/Source", False),
        ("/Source/", "/Sources/Example.h", False),
    ],
)
def test_in_scope(pattern, path, expected):
    cb = CodeBase("Example", "example/example", paths=(pattern,))
    assert cb._in_scope(path) is expected


def test_rejects_conflicting_or_unrooted_patterns():
    with pytest.raises(ValueError, match="either paths or sparse"):
        CodeBase("Example", "example/example", paths=("/docs/*.md",), sparse=("*.md",))
    with pytest.raises(ValueError, match="must start with '/'"):
        CodeBase("Example", "example/example", paths=("docs/*.md",))


def test_paths_are_applied_to_sparse_checkout(tmp_path, monkeypatch):
    paths = ("/Source/", "/docs/*.md")
    cb = CodeBase("Example", "example/example", paths=paths)
    cb.clone_dir = tmp_path / "example_repo"
    git = AsyncMock(return_value=(0, ""))
    monkeypatch.setattr(d2moo, "_git", git)
    monkeypatch.setattr(d2moo.shutil, "which", lambda command: "/usr/bin/git")

    asyncio.run(cb.sync())

    clone, sparse, checkout = git.await_args_list
    assert clone.args[:5] == ("clone", "--depth", "1", "--filter=blob:none", "--no-checkout")
    assert sparse.args == ("sparse-checkout", "set", "--no-cone", *paths)
    assert sparse.kwargs == {"cwd": cb.clone_dir}
    assert checkout.args == ("checkout", "-q")


@pytest.mark.parametrize("paths", [(), ("/Source/",)])
def test_skips_build_directories_with_and_without_paths(tmp_path, paths):
    cb = CodeBase("Example", "example/example", paths=paths)
    cb.clone_dir = tmp_path
    for name in ("Source/main.cpp", "Source/build/example.cpp"):
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("int example() {}\n", encoding="utf-8")

    cb._load()

    assert list(cb.files) == ["Source/main.cpp"]


@pytest.mark.parametrize(
    "definition",
    [
        "pub struct Example;",
        "pub(super) trait Example {}",
        "    type Example = i32;",
        "    enum Example {}",
        "    union Example {}",
        "    const Example: u32 = 2;",
        "    static Example: u32 = 2;",
        "    macro_rules! Example {",
    ],
)
def test_rust_symbol_types(definition):
    cb = CodeBase("Example", "example/example")
    cb.files = {"src/lib.rs": [definition, "    Example,", "    Example = 2,"]}

    assert [(hit.kind, hit.line) for hit in cb.find_symbol("Example")] == [("type", 1)]


def test_rust_results_put_tests_and_generated_code_last(tmp_path):
    cb = copy(default_codebases()["d2gamma"])
    cb.clone_dir = tmp_path
    primary = "crates/z-game/src/lib.rs"
    for file in (primary, "crates/a-game/tests/mock.rs", "crates/b-game/src/generated.rs"):
        target = tmp_path / file
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("pub fn example() {}\n", encoding="utf-8")
    cb._load()

    assert cb.search("example", limit=1)[0].path == primary
    assert cb.find_symbol("example", limit=1)[0].path == primary


def test_symlinks_are_not_followed(tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("SECRET=1\n", encoding="utf-8")
    clone = tmp_path / "x_repo"
    (clone / "docs").mkdir(parents=True)
    (clone / "docs" / "real.md").write_text("ok\n", encoding="utf-8")
    (clone / "docs" / "leak.md").symlink_to(outside)
    (clone / "docs" / "inside.md").symlink_to(clone / "docs" / "real.md")
    cb = CodeBase("x", "a/b")
    cb.clone_dir = clone
    cb._load()
    assert list(cb.files) == ["docs/real.md"]
