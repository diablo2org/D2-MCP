"""
Compiled tables decoded field by field: the layout files, the container checks, the field types and links, and
read_bin_table's replies.

The layouts are a made-up pair of tables written in the codex's TSV shape into a temporary clone folder, and the
.bin files are bytes built here: no game files, no network. Run with `pytest`.
"""

import os
import struct
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("D2MCP_DATA_DIR", tempfile.mkdtemp(prefix="d2mcp-test-"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

from d2mcp import archives_bin as binfmt  # noqa: E402
from d2mcp import archives_mpq as mpq  # noqa: E402
from d2mcp import tools_archives as tools  # noqa: E402

TABLES = [
    ("table", "txt_name", "bin_name", "record_size", "load_step", "key_column", "live_source", "notes"),
    ("kinds_lookup", "kinds.txt", "kinds.bin", "2", "1", "kind", "-", "compile-only lookup; overwritten"),
    ("kinds", "kinds.txt", "kinds.bin", "4", "2", "code", "x/kinds.bin", ""),
    ("gizmos", "gizmos.txt", "gizmos.bin", "24", "3", "code", "x/gizmos.bin", ""),
    ("spirits", "spirits.txt", "spirits.bin", "4", "4", "Id", "x/spirits.bin", ""),
    ("ghost", "", "", "2", "5", "", "-", "a loader with no file"),
]
FIELDS = [
    ("table", "seq", "column", "type_id", "type", "length", "offset", "link"),
    ("kinds_lookup", "0", "kind", "17", "key(name16)", "0", "0", "kinds_lookup.kind"),
    ("kinds", "0", "code", "10", "key(code4)", "0", "0", "kinds.code"),
    ("gizmos", "0", "code", "10", "key(code4)", "0", "0", "gizmos.code"),
    ("gizmos", "1", "name", "1", "str", "7", "4", ""),
    ("gizmos", "2", "level", "3", "u16", "0", "12", ""),
    ("gizmos", "3", "kind", "13", "link8", "0", "14", "kinds.code"),
    ("gizmos", "4", "shiny", "26", "bit", "0", "15", ""),
    ("gizmos", "5", "heavy", "26", "bit", "3", "15", ""),
    ("gizmos", "6", "calc", "25", "cb", "0", "16", "calc(gizmocode)"),
    ("gizmos", "7", "namestr", "22", "strkey", "0", "20", ""),
    ("gizmos", "8", "spirit", "20", "link16", "0", "22", "spirits.Id"),
    ("spirits", "0", "Id", "17", "key(name16)", "0", "0", "spirits.Id"),
    ("spirits", "1", "power", "2", "u32", "0", "0", ""),
]


def gizmo(code: bytes, name: bytes, level: int, kind: int, flags: int, calc: int, strkey: int, spirit: int) -> bytes:
    rec = code + name.ljust(8, b"\0") + struct.pack("<HBBIHH", level, kind, flags, calc, strkey, spirit)
    assert len(rec) == 24
    return rec


GIZMOS = struct.pack("<I", 2) + gizmo(b"gz1 ", b"Sprocket"[:7], 5, 1, 0x01, 0xFFFFFFFF, 0, 0xFFFF) \
    + gizmo(b"gz2 ", b"Cog", 300, 0xFF, 0x08, 12, 5382, 3)
KINDS = struct.pack("<I", 2) + b"aaa " + b"bbb "


@pytest.fixture
def codex(tmp_path, monkeypatch):
    repo = tmp_path / "repos" / "d2-114d-codex"
    folder = repo / "specs" / "data"
    folder.mkdir(parents=True)
    for name, rows in (("tables.tsv", TABLES), ("fields.tsv", FIELDS)):
        (folder / name).write_text("".join("\t".join(r) + "\n" for r in rows), encoding="utf-8")
    monkeypatch.setattr(binfmt, "REPO", repo)
    return repo


@pytest.fixture
def excel(tmp_path):
    folder = tmp_path / "excel"
    folder.mkdir()
    (folder / "gizmos.bin").write_bytes(GIZMOS)
    (folder / "kinds.bin").write_bytes(KINDS)
    return folder


def test_not_set_up(tmp_path, monkeypatch):
    monkeypatch.setattr(binfmt, "REPO", tmp_path / "nothing")
    assert binfmt.layouts() is None
    reply = tools.read_bin_table(str(tmp_path / "gizmos.bin"))
    assert "aren't set up" in reply and "git clone https://github.com/Nugwa628/d2-114d-codex" in reply


def test_layouts_and_container(codex):
    lay = binfmt.layouts()
    assert sorted(lay.tables) == ["gizmos", "kinds", "kinds_lookup", "spirits"]
    assert [t.name for t in lay.for_bin("KINDS.BIN")] == ["kinds_lookup", "kinds"]
    t = binfmt.load("data\\global\\excel\\gizmos.bin", GIZMOS, lay)
    assert t.table.name == "gizmos" and len(t.records) == 2
    # Of two layouts for one file name, the record size picks; the later one is what the game reads.
    assert binfmt.load("kinds.bin", KINDS, lay).table.name == "kinds"
    with pytest.raises(binfmt.BinError, match="cut short"):
        binfmt.load("gizmos.bin", GIZMOS[:-1], lay)
    with pytest.raises(binfmt.BinError, match="records of 12 bytes, .* or damaged"):
        binfmt.load("gizmos.bin", GIZMOS[:-24], lay)            # a whole record missing reads as another stride
    with pytest.raises(binfmt.BinError, match="1 bytes more than its count says"):
        binfmt.load("gizmos.bin", GIZMOS + b"\0", lay)
    with pytest.raises(binfmt.BinError, match="2 records of 28 bytes, but 1.14d's gizmos records are 24"):
        binfmt.load("gizmos.bin", struct.pack("<I", 2) + bytes(56), lay)
    with pytest.raises(binfmt.BinError, match="too short"):
        binfmt.load("gizmos.bin", b"\1\0", lay)
    with pytest.raises(binfmt.BinError, match="no 1.14d layout"):
        binfmt.load("widgets.bin", GIZMOS, lay)
    with pytest.raises(binfmt.BinError, match="formula code"):
        binfmt.load("skillscode.bin", GIZMOS, lay)
    assert binfmt.load("gizmos.bin", struct.pack("<I", 0), lay).records == []


def test_field_values(codex):
    lay = binfmt.layouts()
    t = binfmt.load("gizmos.bin", GIZMOS, lay)
    first, second = ({f.column: binfmt.value(f, r) for f in t.table.fields} for r in t.records)
    assert first == {"code": "gz1", "name": "Sprocke", "level": 5, "kind": 1, "shiny": 1, "heavy": 0,
                     "calc": 0xFFFFFFFF, "namestr": 0, "spirit": 0xFFFF}
    assert second == {"code": "gz2", "name": "Cog", "level": 300, "kind": 255, "shiny": 0, "heavy": 1,
                      "calc": 12, "namestr": 5382, "spirit": 3}
    fields = {f.column: f for f in t.table.fields}
    assert binfmt.is_empty(fields["calc"], 0xFFFFFFFF) and binfmt.is_empty(fields["kind"], 255)
    assert not binfmt.is_empty(fields["kind"], 0)
    links = binfmt.Links(lay, lambda name: {"kinds.bin": KINDS}.get(name))
    assert binfmt.render(fields["kind"], 1, links) == "1 = 'bbb'"
    assert binfmt.render(fields["kind"], 255, links) == "none (-1)"
    assert "past its 2 rows" in binfmt.render(fields["kind"], 7, links)
    assert "kinds.bin isn't beside this file" in binfmt.render(fields["kind"], 0, binfmt.Links(lay, lambda n: None))
    assert binfmt.render(fields["spirit"], 3, links) == "3 (index in spirits.Id, a name key)"
    assert binfmt.render(fields["calc"], 12, links) == "formula at byte 12 of gizmocode.bin (bytecode not decoded)"


def test_tool_read_bin_table(codex, excel):
    out = tools.read_bin_table(str(excel / "gizmos.bin"), limit=1)
    assert "gizmos.bin: gizmos (gizmos.txt compiled), 2 records of 24 bytes, decoded with the 1.14d layout" in out
    assert "doesn't\nprove" not in out and "doesn't prove the file is 1.14d" in out
    assert "Record 0:\n  code = 'gz1'\n  name = 'Sprocke'\n  level = 5\n  kind = 1 = 'bbb'\n  shiny = 1\n" in out
    assert "calc =" not in out and "spirit =" not in out            # -1: left out
    assert "Records 1-1 follow: start=1." in out
    out = tools.read_bin_table(str(excel / "gizmos.bin"), key="gz2")
    assert "Record 1:" in out and "heavy = 1" in out and "kind = none (-1)" not in out
    assert "namestr = string id 5382" in out and "formula at byte 12" in out
    assert "spirit = 3 (index in spirits.Id, a name key)" in out and "names themselves are only in the .txt" in out
    out = tools.read_bin_table(str(excel / "gizmos.bin"), columns="kind, calc,SHINY")
    assert "Record 0:\n  kind = 1 = 'bbb'\n  calc = none\n  shiny = 1\nRecord 1:\n  kind = none (-1)" in out
    assert "has no column named nope" in tools.read_bin_table(str(excel / "gizmos.bin"), columns=["nope"])
    assert "No record of gizmos has code 'zzz'" in tools.read_bin_table(str(excel / "gizmos.bin"), key="zzz")
    assert "No record 5" in tools.read_bin_table(str(excel / "gizmos.bin"), start=5)
    out = tools.read_bin_table(str(excel / "gizmos.bin"), layout=True)
    assert "+14 kind: link8 (1 bytes), kinds.code" in out and "+15 heavy: bit (bit 3)" in out
    (excel / "spirits.bin").write_bytes(struct.pack("<I", 1) + struct.pack("<I", 9))
    assert "isn't keyed by a code (Id is stored as an index" in tools.read_bin_table(str(excel / "spirits.bin"), key="x")
    # Refused: the checks reach the reply.
    (excel / "gizmos.bin").write_bytes(GIZMOS + b"\0")
    assert tools.read_bin_table(str(excel / "gizmos.bin")).startswith("Couldn't do that: gizmos.bin has 1 bytes more")
    (excel / "gizmos.bin").write_bytes(GIZMOS[:-5])
    assert "is cut short" in tools.read_bin_table(str(excel / "gizmos.bin"))
    (excel / "gizmos.bin").write_bytes(struct.pack("<I", 2) + bytes(40))
    assert "records of 20 bytes, but 1.14d's gizmos records are 24" in tools.read_bin_table(str(excel / "gizmos.bin"))
    # A link target that's missing, or under a layout that doesn't fit, is named rather than guessed.
    (excel / "gizmos.bin").write_bytes(GIZMOS)
    (excel / "kinds.bin").unlink()
    assert "kind = 1 (index in kinds.code; kinds.bin isn't beside this file)" in tools.read_bin_table(str(excel / "gizmos.bin"))


def test_tool_read_bin_table_in_an_mpq(codex, tmp_path):
    archive = tmp_path / "patch.mpq"
    mpq.write_mpq(archive, {"data\\global\\excel\\gizmos.bin": GIZMOS, "data\\global\\excel\\kinds.bin": KINDS})
    out = tools.read_bin_table(str(archive), "data\\global\\excel\\gizmos.bin", start=1)
    assert "gizmos.bin in patch.mpq: gizmos" in out and "level = 300" in out and "Record 0" not in out
    assert "kind = 1 = 'bbb'" in tools.read_bin_table(str(archive), "data/global/excel/gizmos.bin")
    assert "pass member=" in tools.read_bin_table(str(archive))
    assert "no member named" in tools.read_bin_table(str(archive), "data\\global\\excel\\nope.bin")
    assert "read_bin_table decodes" in tools.bin_table_info(str(archive), "data\\global\\excel\\gizmos.bin")
