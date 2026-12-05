"""
The internals group: building the function index from Ghidra-style dumps, matching across versions, and the tools.

Everything is synthetic: two tiny made-up "versions" of one binary and a made-up source clone, written to a
temporary folder. No game files, no network.
"""

import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("D2MCP_DATA_DIR", tempfile.mkdtemp(prefix="d2mcp-test-"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

from d2mcp import internals, internals_match, tools_internals  # noqa: E402


def _fn(addr: int, name: str, body: str) -> str:
    return f"/* ==== {addr:08x} {name} ==== */\n\nint {name}(int param_1)\n\n{body.strip()}\n\n"


# Code that is the same in both versions once addresses are taken out: long enough (12+ lines) for the shape rule.
def _long_code(callee: int, data: int) -> str:
    lines = ["{", "  int iVar1;", "  int iVar2;", "  iVar1 = 0;"]
    for i in range(14):
        lines.append(f"  if (param_1 == {i}) {{ iVar1 = iVar1 + {i * 3}; }}")
    lines += [f"  iVar2 = FUN_{callee:08x}(iVar1, DAT_{data:08x});", "  return iVar2;", "}"]
    return "\n".join(lines)


def _version(base: int, shift: int, with_extra: bool) -> str:
    """One binary: loader (unique string, calls helper and small), helper (identical long code), small (structure
    only), and optionally an extra function with nothing distinctive."""
    loader, helper, small, extra, leaf = base + 0x100 + shift, base + 0x400, base + 0x800 - shift, base + 0x900, base + 0xa00
    text = _fn(loader, f"FUN_{loader:08x}", f"""
{{
  int iVar1;
  iVar1 = FUN_{helper:08x}(param_1);
  FUN_{small:08x}(iVar1);
  Ordinal_10042("Data\\\\Global\\\\Excel\\\\Widgets.txt", 0x4d2);  /* 0x4d2 here reads as an assert line */
  return iVar1 + 0x5a5a;
}}""")
    text += _fn(helper, f"FUN_{helper:08x}", _long_code(leaf, base + 0x20000))
    text += _fn(small, f"FUN_{small:08x}", "{\n  return param_1 * 2 + 1;\n}")
    text += _fn(leaf, f"FUN_{leaf:08x}", "{\n  return param_1;\n}")
    if with_extra:
        text += _fn(extra, f"FUN_{extra:08x}", "{\n  return 0;\n}")
    return text


A, B = 0x6FD00000, 0x6FE00000  # the two versions' image bases


@pytest.fixture()
def index(tmp_path, monkeypatch):
    monkeypatch.setattr(internals, "INDEX_DIR", tmp_path / "internals")
    monkeypatch.setattr(internals, "INDEX_FILE", tmp_path / "internals" / "index.sqlite")
    dumps = tmp_path / "decomp"
    for v, base, shift, extra in (("1.10", A, 0, True), ("1.13c", B, 0x40, False)):
        (dumps / v).mkdir(parents=True)
        (dumps / v / "D2Example.dll.c").write_text(_version(base, shift, extra), encoding="latin-1")
    src = tmp_path / "srcclone" / "source" / "D2Example" / "src"
    src.mkdir(parents=True)
    (src / "Widgets.cpp").write_text(
        "//D2Example.0x6FD00100 (#10001)\n"
        "int __stdcall WIDGETS_Load(int nId)\n"
        "{\n    return 0;\n}\n", encoding="utf-8")
    r = internals.build(dumps, log=lambda *a: None)
    assert r["versions"] == ["1.10", "1.13c"]
    assert internals.load_names(tmp_path / "srcclone", tmp_path / "nothing", log=lambda *a: None) == 1
    return tmp_path


def test_fingerprint_basics():
    fp = internals.fingerprint('{ FUN_6fd00400(1); x = 0x4d2; Ordinal_10042("Hello there"); }', 0x6FD00100, None,
                               0x6FD00000, 0x6FE00000)
    assert fp["strs"] == ["Hello there"]
    assert fp["consts"] == [0x4D2]
    assert fp["callees"] == [0x6FD00400]
    assert fp["imports"] == ["Ordinal_10042"]
    # The same code at another address has the same shape.
    one = internals.shape("{ FUN_6fd00400(DAT_6fd20000); }", 0x6FD00000, 0x6FE00000)
    two = internals.shape("{ FUN_6fe00400(DAT_6fe20000); }", 0x6FE00000, 0x6FF00000)
    assert one == two
    assert internals.label_key("Data\\Global\\Excel\\Widgets.txt") == internals.label_key("Data_Global_Excel_Widgets_txt", True)


def test_matching(index):
    db = internals.connect()
    internals_match.ensure(db, "1.10", "1.13c")
    hit = lambda a: internals_match.lookup(db, "1.10", "1.13c", "D2Example.dll", a)  # noqa: E731
    loader = hit(A + 0x100)
    assert loader[:3] == ("D2Example.dll", B + 0x140, "strong") and "Widgets" in loader[3]
    helper = hit(A + 0x400)
    assert helper[:3] == ("D2Example.dll", B + 0x400, "strong") and "identical decompiled code" in helper[3]
    small = hit(A + 0x800)
    assert small[:3] == ("D2Example.dll", B + 0x7C0, "weak")
    assert hit(A + 0x900) is None  # only in 1.10, nothing to go on
    db.close()


def test_tools(index):
    across, fingerprint, status = tools_internals.tools()
    assert [f.__name__ for f in (across, fingerprint, status)] == [
        "function_across_versions", "function_fingerprint", "function_index_status"]
    assert all(f.__doc__ for f in (across, fingerprint, status))

    out = across("WIDGETS_Load", "1.10f")  # the source clone's name and spelling of the version
    assert "1.10 D2Example.dll FUN_6fd00100 @6fd00100" in out and "WIDGETS_Load (D2MOO)" in out
    assert "1.13c: D2Example.dll FUN_6fe00140 @6fe00140" in out and "[strong]" in out

    out = across("0x6fe007c0", "1.13c", "D2Example", ["1.10"])
    assert "1.10: D2Example.dll FUN_6fd00800 @6fd00800" in out and "[weak]" in out

    assert "isn't the start of a function" in across("6fd00104", "1.10")
    assert "no counterpart found" in across("FUN_6fd00900", "1.10")
    assert "isn't in the function index" in across("WIDGETS_Load", "9.99")
    assert "needs binary=" in across("#10001", "1.10")
    assert "Nothing called" in across("NoSuchFunction", "1.10")
    assert "isn't in" in across("WIDGETS_Load", "1.10", to_versions=["1.07"])

    out = fingerprint("FUN_6fd00100", "1.10")
    assert '"Data\\\\Global\\\\Excel\\\\Widgets.txt"' in out and "0x5a5a" in out and "0x4d2" not in out and "Ordinal_10042" in out

    out = status()
    assert "1.10: 5 functions in 1 binaries" in out and "1.13c: 4 functions" in out


def test_not_built(tmp_path, monkeypatch):
    monkeypatch.setattr(internals, "INDEX_DIR", tmp_path / "none")
    monkeypatch.setattr(internals, "INDEX_FILE", tmp_path / "none" / "index.sqlite")
    for f, args in zip(tools_internals.tools(), (("x", "1.10"), ("x", "1.10"), ())):
        assert "isn't built" in f(*args)


def test_build_rejects_missing_version(tmp_path, monkeypatch):
    monkeypatch.setattr(internals, "INDEX_DIR", tmp_path / "internals")
    monkeypatch.setattr(internals, "INDEX_FILE", tmp_path / "internals" / "index.sqlite")
    (tmp_path / "decomp" / "1.10").mkdir(parents=True)
    with pytest.raises(ValueError, match="No folder for version"):
        internals.build(tmp_path / "decomp", versions=["1.13c"], log=lambda *a: None)
