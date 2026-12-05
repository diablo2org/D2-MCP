"""
The Ghidra export script (scripts/ghidra/ExportForD2MCP.java) and what it writes: the header format taken from the
Java source must match the decomp tools' HEADER_RE, and a folder in the layout the script writes must be readable by
decomp.search and decomp.function. Ghidra is not needed; the folder is made up in the test.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from d2mcp import decomp  # noqa: E402

JAVA = (ROOT / "scripts" / "ghidra" / "ExportForD2MCP.java").read_text(encoding="utf-8")


def _java_string(name: str) -> str:
    m = re.search(rf'static final String {name}\s*=\s*((?:"(?:[^"\\]|\\.)*"\s*\+?\s*)+);', JAVA)
    assert m, f"{name} not found in the script"
    return "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', m[1]))


HEADER = _java_string("HEADER")
HEADER_TABLE_ONLY = _java_string("HEADER_TABLE_ONLY")


def _line(template: str, addr: int, name: str) -> str:
    return template.replace("%s", "{}", 2).format(f"{addr:08x}", name)  # Java's %s %s -> hex address, name


def test_headers_match_the_reader():
    plain = _line(HEADER, 0x6FCE44F0, "FUN_6fce44f0")
    assert plain == "/* ==== 6fce44f0 FUN_6fce44f0 ==== */"
    m = decomp.HEADER_RE.fullmatch(plain)
    assert m and m[1] == "6fce44f0" and m[2] == "FUN_6fce44f0" and not m[3]
    table = _line(HEADER_TABLE_ONLY, 0x401000, "FUN_00401000")
    m = decomp.HEADER_RE.fullmatch(table)
    assert m and m[1] == "00401000" and m[2] == "FUN_00401000" and m[3]


def test_version_pattern_matches_the_reader():
    m = re.search(r'Pattern\.compile\("((?:[^"\\]|\\.)*)"\)', JAVA)
    pat = re.compile(m[1].replace("\\\\", "\\"))
    for v in ("1.09d", "1.10", "1.13c", "1.14d"):
        assert pat.fullmatch(v) and decomp.VERSION_RE.fullmatch(v)
    for v in ("1.9d", "114d", "1.14dd", "../1.10", "1.10/"):
        assert not pat.fullmatch(v) and not decomp.VERSION_RE.fullmatch(v)


def test_script_credits_its_source():
    assert "Nugwa628/d2-114d-codex" in JAVA and "MIT" in JAVA


def test_script_formats_addresses_and_names_as_the_reader_expects():
    assert 'String.format("%08x", entry.getOffset())' in JAVA  # lowercase hex, at least 8 digits
    assert 'f.getName().replaceAll("\\\\s", "_")' in JAVA  # a name with whitespace would not match (\S+)
    # what that cleanup does to a name Ghidra can produce, written out the way the script does it
    name = re.sub(r"\s", "_", "operator new  [])")
    assert decomp.HEADER_RE.fullmatch(_line(HEADER, 0x401000, name))


def test_two_functions_with_one_name_both_parse():
    """Ghidra can name a thunk and its target alike; each keeps its own header."""
    text = _function(0x401000, "Foo", "  return 1;") + _function(0x402000, "Foo", "  return 2;", table_only=True)
    found = [(m[1], m[2], bool(m[3])) for m in decomp.HEADER_RE.finditer(text)]
    assert found == [("00401000", "Foo", False), ("00402000", "Foo", True)]


def _function(addr: int, name: str, body: str, table_only: bool = False) -> str:
    """What the script writes for one function: header, Ghidra's C (signature, blank line, body), blank line."""
    head = _line(HEADER_TABLE_ONLY if table_only else HEADER, addr, name)
    return f"{head}\n\nint {name}(int param_1)\n\n{{\n{body}\n}}\n\n"


@pytest.fixture
def dump(tmp_path, monkeypatch):
    v = tmp_path / "1.13c"
    v.mkdir()
    (v / "D2Game.dll.c").write_text(
        _function(0x6FC21000, "FUN_6fc21000", '  return FUN_6fc21040(param_1, 0x1f4);')
        + _function(0x6FC21040, "FUN_6fc21040", '  puts(s_Unable_to_open_the_file__s_6fd5a010);\n  return 0x2a;')
        + _function(0x6FC21100, "Handler", "  return 7;", table_only=True)
        + "/* ==== 6fc21200 FUN_6fc21200 ==== */\n/* decompilation failed: timeout */\n\n",
        encoding="latin-1",
    )
    (v / "Game.exe.c").write_text(_function(0x401000, "entry", "  return 0;"), encoding="latin-1")
    (v / "D2Game.dll.c.part").write_text("not a finished file", encoding="latin-1")  # an interrupted export
    (tmp_path / "notes").mkdir()  # not a version folder
    monkeypatch.setattr(decomp, "DECOMP_DIR", tmp_path)
    return tmp_path


def test_folder_in_the_scripts_layout_is_read(dump):
    assert decomp.versions() == ["1.13c"]
    assert decomp.binaries("1.13c") == ["D2Game.dll", "Game.exe"]  # the .part file isn't a binary
    out = decomp.search("1.13c", "0x1f4", "D2Game.dll")
    assert "D2Game.dll FUN_6fc21000 @6fc21000" in out
    out = decomp.search("1.13c", "Unable to open the file %s")
    assert "FUN_6fc21040 @6fc21040" in out and "Ghidra labels" in out
    text = decomp.function("1.13c", "d2game", "FUN_6fc21040")
    assert text.startswith("1.13c D2Game.dll FUN_6fc21040 @6fc21040") and "return 0x2a;" in text
    assert "FUN_6fc21100" not in text  # stops at the next header


def test_table_only_and_failed_functions(dump):
    text = decomp.function("1.13c", "D2Game.dll", "Handler")
    assert "(table-only: reached only through a function-pointer table)" in text and "return 7;" in text
    assert "table-only" in decomp.search("1.13c", "return 7;", "D2Game.dll")
    # an address inside a function finds the function that starts at or before it
    assert "FUN_6fc21040" in decomp.function("1.13c", "D2Game.dll", "6fc21060")
    assert "decompilation failed" in decomp.function("1.13c", "D2Game.dll", "6fc21200")


def test_script_survives_characters_latin1_cannot_hold():
    assert "onUnmappableCharacter(CodingErrorAction.REPLACE)" in JAVA
    assert "ATOMIC_MOVE" in JAVA and "AtomicMoveNotSupportedException" in JAVA
