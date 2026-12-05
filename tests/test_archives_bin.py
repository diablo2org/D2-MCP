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
    ("modes_lookup", "modes.txt", "modes.bin", "4", "1.5", "code", "-", "compile-only lookup; overwritten"),
    ("modes", "modes.txt", "modes.bin", "8", "6", "", "x/modes.bin", ""),
    ("weapons", "weapons.txt", "weapons.bin", "4", "7", "code", "x/weapons.bin", ""),
    ("armor", "armor.txt", "armor.bin", "4", "8", "code", "x/armor.bin", ""),
    ("misc", "misc.txt", "misc.bin", "4", "9", "code", "x/misc.bin", ""),
    ("recipes", "recipes.txt", "recipes.bin", "328", "10", "", "x/recipes.bin", ""),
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
    ("modes_lookup", "0", "code", "10", "key(code4)", "0", "0", "modes_lookup.code"),
    ("weapons", "0", "code", "10", "key(code4)", "0", "0", "items.code"),
    ("armor", "0", "code", "10", "key(code4)", "0", "0", "items.code"),
    ("misc", "0", "code", "10", "key(code4)", "0", "0", "items.code"),
    # Callback fields: offset is a slot number (callbacks.md), the bytes are elsewhere in the record.
    ("recipes", "0", "input 1", "23", "cb", "0", "0", "cb(cubemain.input)"),
    ("recipes", "1", "input 2", "23", "cb", "0", "1", "cb(cubemain.input)"),
    ("recipes", "2", "output b", "23", "cb", "0", "1", "cb(cubemain.output)"),
    ("recipes", "3", "S8v", "23", "cb", "0", "15", "cb(monstats2.composit)"),
    ("recipes", "4", "odd", "23", "cb", "0", "2", "cb(recipes.odd)"),
    ("recipes", "5", "param", "25", "cb", "0", "300", "param"),
    ("recipes", "6", "bonus", "2", "u32", "0", "304", ""),
    ("recipes", "7", "item", "11", "link32", "0", "308", "items.code"),
    ("recipes", "8", "mode", "13", "link8", "0", "312", "modes_lookup.code"),
    ("recipes", "9", "itype", "15", "link16", "0", "314", "itemtypes.code"),
    ("recipes", "10", "missing", "11", "link32", "0", "316", "items.code"),
]


def gizmo(code: bytes, name: bytes, level: int, kind: int, flags: int, calc: int, strkey: int, spirit: int) -> bytes:
    rec = code + name.ljust(8, b"\0") + struct.pack("<HBBIHH", level, kind, flags, calc, strkey, spirit)
    assert len(rec) == 24
    return rec


GIZMOS = struct.pack("<I", 2) + gizmo(b"gz1 ", b"Sprocket"[:7], 5, 1, 0x01, 0xFFFFFFFF, 0, 0xFFFF) \
    + gizmo(b"gz2 ", b"Cog", 300, 0xFF, 0x08, 12, 77, 3)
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
    assert {"gizmos", "kinds", "kinds_lookup", "spirits"} <= set(lay.tables) and "ghost" not in lay.tables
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
                      "calc": 12, "namestr": 77, "spirit": 3}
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
    assert "namestr = string id 77" in out and "formula at byte 12" in out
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


def recipe() -> bytes:
    rec = bytearray(328)
    struct.pack_into("<HHHBB", rec, 20 + 8, 0x0002, 17, 0, 4, 3)          # input 2 (slot 1): item type 17, x3
    struct.pack_into("<HHHBBB", rec, 76 + 84, 0x0001, 5, 2, 7, 1, 0xFC)   # output b (slot 1)
    struct.pack_into("<3H3H", rec, 76 + 84 + 12, 4, 0, 0, 9, 0, 0)
    rec[21 + 15] = 3                                                       # S8v (slot 15): 3 choices
    rec[38 + 12 * 15: 38 + 12 * 16] = bytes([6, 1, 2]) + b"\xff" * 9
    struct.pack_into("<iIIBxHI", rec, 300, -5, 0xFFFFFFFB, 4, 0, 0, 0xFFFFFFFF)
    return bytes(rec)


def test_callbacks_params_and_links(codex, tmp_path):
    folder = tmp_path / "items"
    folder.mkdir()
    (folder / "recipes.bin").write_bytes(struct.pack("<I", 1) + recipe())
    for name, codes in (("weapons", [b"axe "]), ("armor", [b"cap ", b"hlm "]), ("misc", [b"r01 ", b"gld "])):
        (folder / f"{name}.bin").write_bytes(struct.pack("<I", len(codes)) + b"".join(codes))
    (folder / "modes.bin").write_bytes(struct.pack("<I", 1) + bytes(8))
    out = tools.read_bin_table(str(folder / "recipes.bin"))
    assert "input 1" not in out                                          # slot 0 wrote nothing
    assert ("  input 2 = flags 0x0002, item 17, unique/set+1 0, quality 4, quantity 3 (slot 1, written by "
            "cb(cubemain.input), see the codex's specs/data/callbacks.md §2)") in out
    assert "output b = flags 0x0001, item 5, unique/set+1 2, quality 7, quantity 1, kind 252, prefixes 4, 0, 0, " \
        "suffixes 9, 0, 0 (slot 1" in out
    assert "S8v = count 3, choices 6, 1, 2 (slot 15, written by cb(monstats2.composit)" in out
    assert "param = -5\n" in out and "bonus = 4294967291 (-5 if signed)" in out
    assert "item = 4 = 'gld'" in out                                     # weapons 1 + armor 2 + misc 2: index 4
    assert "mode = 0 (index in modes_lookup.code; its codes are modes.txt's code column; modes.bin doesn't keep " \
        "them, the game overwrites that file with another table)" in out
    assert "itype = 0 = '' (record 0, empty code)" in out
    assert "missing" not in out                                          # -1: left out
    out = tools.read_bin_table(str(folder / "recipes.bin"), columns="odd,input 1,missing")
    assert "odd = (slot 2, written by cb(recipes.odd), see the codex's specs/data/callbacks.md; not decoded)" in out
    assert "input 1 = flags 0x0000, item 0" in out and "missing = none (-1)" in out
    out = tools.read_bin_table(str(folder / "recipes.bin"), layout=True)
    assert "slot 1 output b: written by cb(cubemain.output): flags +160, item +162" in out
    assert "prefixes +172 (3x2)" in out and "(callbacks.md §3)" in out
    assert "slot 15 S8v: written by cb(monstats2.composit): count +36, choices +218 (12x1) (callbacks.md §5)" in out
    assert "slot 2 odd: written by cb(recipes.odd): bytes not given in callbacks.md" in out
    lay = binfmt.layouts()
    f = lay.tables["gizmos"].column("namestr")
    assert binfmt.render(f, 5382, None) == "string id 5382 (no string)" and binfmt.is_empty(f, 5382)
    assert binfmt.render(lay.tables["gizmos"].column("level"), 65535, None) == "65535 (-1 if signed)"
    assert binfmt.render(lay.tables["gizmos"].column("level"), 300, None) == "300"


def test_reply_cap(codex, excel, monkeypatch):
    monkeypatch.setattr(tools, "BIN_REPLY_MAX", 200)
    out = tools.read_bin_table(str(excel / "gizmos.bin"), limit=2)
    assert "Record 0:" in out and "Record 1:" not in out
    assert "Records 1-1 follow: start=1 (the reply was long, so it stopped early)." in out
    monkeypatch.setattr(tools, "BIN_FILE_MAX", 10)
    assert "too big for a compiled table" in tools.read_bin_table(str(excel / "gizmos.bin"))


@pytest.mark.parametrize("table, field, message", [
    (("dupe", "d.txt", "kinds.bin", "4", "9", "", "", ""), None, "lists dupe twice"),
    (("odd", "o.txt", "odd.bin", "four", "9", "", "", ""), None, "record_size isn't readable"),
    (("odd", "o.txt", "odd.bin", "4", "soon", "", "", ""), None, "load_step isn't readable"),
    (None, ("gizmos", "9", "bad", "x", "u8", "0", "1", ""), "type_id, length or offset isn't readable"),
])
def test_bad_layout_rows(codex, table, field, message):
    folder = codex / "specs" / "data"
    if table:
        rows = TABLES + [table] + ([("dupe", "d.txt", "kinds.bin", "4", "9", "", "", "")] if table[0] == "dupe" else [])
        (folder / "tables.tsv").write_text("".join("\t".join(r) + "\n" for r in rows), encoding="utf-8")
    if field:
        (folder / "fields.tsv").write_text("".join("\t".join(r) + "\n" for r in FIELDS + [field]), encoding="utf-8")
    with pytest.raises(binfmt.BinError, match=message):
        binfmt.layouts()
    assert message in tools.read_bin_table(str(folder / "gizmos.bin"))


def test_bad_layout_encoding_and_ties(codex):
    folder = codex / "specs" / "data"
    (folder / "fields.tsv").write_bytes("\t".join(FIELDS[0]).encode() + b"\n\xff\xfe\n")
    with pytest.raises(binfmt.BinError, match="isn't UTF-8"):
        binfmt.layouts()
    (folder / "fields.tsv").write_text("".join("\t".join(r) + "\n" for r in FIELDS), encoding="utf-8")
    rows = TABLES + [("kinds_too", "k.txt", "kinds.bin", "4", "9", "", "", "")]
    (folder / "tables.tsv").write_text("".join("\t".join(r) + "\n" for r in rows), encoding="utf-8")
    with pytest.raises(binfmt.BinError, match="2 tables with 4-byte records"):
        binfmt.load("kinds.bin", KINDS, binfmt.layouts())


@pytest.mark.skipif(not os.environ.get("D2_114D_CODEX"), reason="set D2_114D_CODEX to a d2-114d-codex clone")
def test_every_real_layout_decodes(monkeypatch):
    """With the real codex layouts: a made-up record of every table decodes, field by field, without an error."""
    monkeypatch.setattr(binfmt, "REPO", Path(os.environ["D2_114D_CODEX"]))
    lay = binfmt.layouts()
    assert len(lay.tables) > 80
    for t in lay.tables.values():
        rec = bytes((i * 37) & 0xFF for i in range(t.record_size))
        for f in t.fields:
            binfmt.render(f, binfmt.value(f, rec), binfmt.Links(lay, lambda name: None))
