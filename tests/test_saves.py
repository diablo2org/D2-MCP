"""
The saves group on saves made up in the test with a small bit writer (no real save, no game files): a Legacy save
with stats read through made-up itemstatcost widths, class skills named from a made-up skills.txt, and items (a
simple potion, a socketed runeword sword with two runes in it, an ethereal unique cap, magic, rare, set with a gapped
mask, ear, gold); corpse, mercenary and Iron Golem sections, and a classic save without the last two; its checksum
good and broken; a truncated file; a wrong signature; a save read without tables; a Resurrected version 105 save;
an undocumented version; D2RLoader's extended marker. The item reader is also checked against the codex's ten
recorded 1.14d item streams (specs/items/bitstream.md test vectors B1-B10, CC BY 4.0).
"""

import json
import os
import struct
import sys
import tempfile
from pathlib import Path

import pytest

# Before d2mcp is imported (as test_register does): an empty data folder, never the working directory's.
os.environ["D2MCP_DATA_DIR"] = tempfile.mkdtemp(prefix="d2mcp-test-")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from d2mcp import gamedata as gd  # noqa: E402
from d2mcp import saves as sv  # noqa: E402
from d2mcp.tools_saves import tools  # noqa: E402

V = "9.99"
VEC = "codex"  # the widths and bases the codex's recorded 1.14d vectors need

# Widths as the codex states them for its vectors (specs/items/bitstream.md, "Constants & data dependencies").
VEC_TABLES = {
    "itemstatcost": [["Stat", "ID", "Save Bits", "Save Add", "Save Param Bits"],
                     ["maxmana", "9", "8", "32", ""], ["item_maxdamage_percent", "17", "9", "0", ""],
                     ["item_mindamage_percent", "18", "9", "0", ""], ["tohit", "19", "10", "0", ""],
                     ["mindamage", "21", "6", "0", ""], ["maxdamage", "22", "7", "0", ""],
                     ["armorclass", "31", "11", "10", ""], ["firemindam", "48", "8", "0", ""],
                     ["firemaxdam", "49", "9", "0", ""], ["lifedrainmindam", "60", "7", "0", ""],
                     ["durability", "72", "9", "0", ""], ["maxdurability", "73", "8", "0", ""],
                     ["item_maxdurability_percent", "75", "7", "20", ""], ["item_singleskill", "107", "3", "0", "9"],
                     ["item_numsockets", "194", "4", "0", ""], ["questitemdifficulty", "356", "2", "0", ""]],
    "itemtypes": [["Code", "Equiv1", "Equiv2"], ["armo", "", ""], ["shie", "armo", ""], ["helm", "armo", ""],
                  ["weap", "", ""], ["mele", "weap", ""], ["axe", "mele", ""], ["swor", "mele", ""],
                  ["staf", "mele", ""], ["miss", "weap", ""], ["bow", "miss", ""], ["tkni", "miss", ""],
                  ["misc", "", ""], ["hpot", "misc", ""], ["scro", "misc", ""]],
    "weapons": [["name", "code", "type", "stackable"], ["Hand Axe", "hax", "axe", "0"],
                ["Large Axe", "lax", "axe", "0"],
                ["Scimitar", "scm", "swor", "0"], ["Throwing Knife", "tkf", "tkni", "1"],
                ["Short Bow", "sbw", "bow", "0"], ["Short Staff", "sst", "staf", "0"]],
    "armor": [["name", "code", "type", "stackable"], ["Buckler", "buc", "shie", "0"], ["Cap", "cap", "helm", "0"]],
    "misc": [["name", "code", "type", "stackable", "quest", "questdiffcheck"],
             ["Minor Healing Potion", "hp1", "hpot", "0", "", ""], ["Scroll of Identify", "isc", "scro", "0", "", ""]],
}

# The codex's recorded 1.14d item streams (test vectors B1-B10 of specs/items/bitstream.md, CC BY 4.0): the record as
# sent to a client, from message byte 8 (0x9C) or 13 (0x9D). Each must end exactly in its last byte.
VECTORS = {
    "B1": ("9c0e1410010000001000a2006508008006170302", 8),
    "B2": ("9c041410060000001000a2006500529236370602", 8),
    "B3": ("9d061e0508000000000100000011008200658408801686078280c0c1e13f", 13),
    "B4": ("9d0620060900000000010000001100820065a40a205637068280f0000606ff01", 13),
    "B5": ("9c0b1e050c000000102880006500c0c416860702c3500f1133218025a2ff", 8),
    "B6": ("9c0b210511000000102080006500063437d6060203a18b5b5858b010801140e03f", 8),
    "B7": ("9c0b1a05140000001020800065000048b766060283404000d47f", 8),
    "B8": ("9c0b21061d00000010208000650070342776070203b10bb0504c88d0a1030fc27f", 8),
    "B9": ("9c0b1f002300000010208000650040321606070203011300348081418292ff", 8),
    "B10": ("9d062105060000000001000000110082006584083037470782804041610d89fc07", 13),
}

# Widths deliberately unlike vanilla (strength 12 bits in the stats section, 8 + 32 on items) so the test shows the
# table's widths are the ones used.
ISC = [["Stat", "ID", "CSvBits", "CSvParam", "CSvSigned", "Save Bits", "Save Add", "Save Param Bits"],
       ["strength", "0", "12", "", "", "8", "32", ""],
       ["maxhp", "7", "21", "", "", "9", "32", ""],
       ["level", "12", "7", "", "", "", "", ""],
       ["experience", "13", "32", "", "", "", "", ""],
       ["gold", "14", "25", "", "", "", "", ""],
       ["item_maxdamage_percent", "17", "", "", "", "9", "0", ""],
       ["item_mindamage_percent", "18", "", "", "", "9", "0", ""],
       ["armorclass", "31", "", "", "", "11", "10", ""],
       ["durability", "72", "", "", "", "8", "0", ""],
       ["maxdurability", "73", "", "", "", "8", "0", ""],
       ["item_singleskill", "107", "", "", "", "3", "0", "9"],
       ["item_numsockets", "194", "", "", "", "4", "0", ""],
       ["questitemdifficulty", "356", "", "", "", "2", "0", ""]]

TABLES = {
    "itemstatcost": ISC,
    "itemtypes": [["Code", "Equiv1", "Equiv2"], ["armo", "", ""], ["helm", "armo", ""], ["weap", "", ""],
                  ["swor", "weap", ""], ["misc", "", ""], ["rune", "misc", ""], ["hpot", "misc", ""],
                  ["gold", "misc", ""]],
    "weapons": [["name", "code", "type", "stackable"], ["Short Sword", "ssd", "swor", "0"]],
    "armor": [["name", "code", "type", "stackable"], ["Cap", "cap", "helm", "0"]],
    "misc": [["name", "code", "type", "stackable", "quest", "questdiffcheck"],
             ["El Rune", "r01", "rune", "0", "", ""], ["Minor Healing Potion", "hp1", "hpot", "0", "", ""],
             ["Gold", "gld", "gold", "0", "", ""]],
    "uniqueitems": [["index", "code"], ["Test Bonnet", "cap"]],
    "setitems": [["index", "item"], ["Test Visor", "cap"]],
    "hireling": [["Hireling", "SubType", "Id", "Difficulty"], ["Test Rogue", "Fire", "0", "1"]],
    "skills": [["skill", "Id", "charclass"], ["Attack", "0", ""], ["Fire Bolt", "1", "sor"], ["Warmth", "2", "sor"],
               ["Ice Bolt", "3", "sor"], ["Jab", "4", "ama"]],
}


class BitWriter:
    def __init__(self):
        self.bits: list[int] = []

    def put(self, value: int, n: int) -> "BitWriter":
        self.bits += [(value >> i) & 1 for i in range(n)]
        return self

    def code(self, text: str) -> "BitWriter":
        return self.put(int.from_bytes(text.ljust(4).encode("latin-1"), "little"), 32)

    def chars(self, text: str) -> "BitWriter":
        for c in text + "\0":
            self.put(ord(c), 7)
        return self

    def bytes(self) -> bytes:
        out = bytearray((len(self.bits) + 7) // 8)
        for i, b in enumerate(self.bits):
            out[i >> 3] |= b << (i & 7)
        return bytes(out)


def _head(w: BitWriter, flags: int, mode: int, body: int = 0, x: int = 0, y: int = 0, page: int = 0) -> BitWriter:
    w.put(0x4D4A, 16).put(flags, 32).put(101, 10).put(mode, 3)
    return w.put(body, 4).put(x, 4).put(y, 4).put(page, 3)


def potion() -> bytes:
    return _head(BitWriter(), sv.F_COMPACT | sv.F_IDENTIFIED, 2, x=0).code("hp1").put(0, 1).bytes()


def rune(socket: int) -> bytes:
    return _head(BitWriter(), sv.F_COMPACT | sv.F_IDENTIFIED, 6, x=socket).code("r01").put(0, 1).bytes()


def runeword_sword() -> bytes:
    w = _head(BitWriter(), sv.F_IDENTIFIED | sv.F_SOCKETED | sv.F_RUNEWORD | sv.F_PERSONALIZED, 1, body=4)
    w.code("ssd").put(2, 3).put(0xDEADBEEF, 32).put(30, 7).put(2, 4).put(0, 1).put(0, 1)  # normal quality
    w.put(42, 16).chars("Bob").put(0, 1)               # runeword field, personalized name, trailer
    w.put(250, 8).put(200, 8)                          # max durability, durability
    w.put(2, 4)                                        # sockets
    w.put(107, 9).put(36, 9).put(3, 3)                 # +3 to skill 36
    w.put(17, 9).put(150, 9).put(140, 9)               # enhanced damage max 150 then min 140 (grouped)
    w.put(0x1FF, 9)
    w.put(0, 9).put(10 + 32, 8).put(0x1FF, 9)          # runeword list: +10 strength
    return w.bytes()


def unique_cap() -> bytes:
    w = _head(BitWriter(), sv.F_IDENTIFIED | sv.F_ETHEREAL, 1, body=1)
    w.code("cap").put(0, 3).put(1234, 32).put(40, 7).put(7, 4).put(0, 1).put(0, 1)
    w.put(0, 12).put(0, 1)                             # unique row 0, trailer
    w.put(25 + 10, 11).put(18, 8).put(9, 8)            # defense 25, max durability 18, durability 9
    w.put(0, 9).put(5 + 32, 8).put(0x1FF, 9)           # +5 strength
    return w.bytes()


def cap(quality: int, fields, flags: int = sv.F_IDENTIFIED, runeword: int | None = None,
        lists=(((0, 5),),), mask: int | None = None) -> bytes:
    """A full cap record: `fields(w)` writes the quality fields; each list is a run of (stat, value) on strength."""
    w = _head(BitWriter(), flags | (sv.F_RUNEWORD if runeword is not None else 0), 0, x=1, y=2, page=1)
    w.code("cap").put(0, 3).put(99, 32).put(20, 7).put(quality, 4).put(0, 1).put(0, 1)
    fields(w)
    if runeword is not None:
        w.put(runeword, 16)
    w.put(0, 1).put(3 + 10, 11).put(12, 8).put(12, 8)  # trailer, defense 3, durability 12/12
    if mask is not None:
        w.put(mask, 5)
    for lst in lists:
        for sid, value in lst:
            w.put(sid, 9).put(value + 32, 8)
        w.put(0x1FF, 9)
    return w.bytes()


def magic_cap() -> bytes:
    return cap(4, lambda w: w.put(186, 11).put(183, 11))


def rare_cap() -> bytes:
    def fields(w):
        w.put(3, 8).put(7, 8)
        for present, affix in ((1, 10), (0, 0), (1, 20), (0, 0), (0, 0), (1, 30)):
            w.put(present, 1)
            if present:
                w.put(affix, 11)
    return cap(6, fields)


def set_cap(mask: int, runeword: bool) -> bytes:
    """A set cap with set mask `mask`: the lists the reader must find, as the 1.14d writer lays them out."""
    slots = []
    for i in range(mask.bit_length()):
        if mask >> i & 1:
            slots.append(((0, i + 1),))
        elif runeword:
            slots.append(())  # an empty slot still gets its terminator on a runeword item
    lists = [((0, 5),)] + slots + ([((0, 9),)] if runeword else [])
    return cap(5, lambda w: w.put(0, 12), runeword=7 if runeword else None, lists=lists, mask=mask)


def ear(name: str, terminate: bool = True) -> bytes:
    w = _head(BitWriter(), sv.F_COMPACT | sv.F_EAR | sv.F_IDENTIFIED, 0, x=3, y=0, page=1).put(3, 3).put(42, 7)
    for c in name:
        w.put(ord(c), 7)
    if terminate:
        w.put(0, 7)
    return w.put(0, 1).bytes()


def gold(amount: int) -> bytes:
    w = _head(BitWriter(), sv.F_COMPACT | sv.F_IDENTIFIED, 0, x=0, y=3, page=1).code("gld")
    w.put(1, 1).put(amount, 32) if amount > 0xFFF else w.put(0, 1).put(amount, 12)
    return w.put(0, 1).bytes()


def stats(entries: list[tuple[int, int, int]]) -> bytes:
    w = BitWriter()
    for sid, bits, value in entries:
        w.put(sid, 9).put(value, bits)
    return b"gf" + w.put(0x1FF, 9).bytes()


def fixed_sections() -> bytes:
    return (b"Woo!" + bytes(294)) + (b"WS" + bytes(78)) + (b"\x01\x77" + bytes(50))


def finish(data: bytearray) -> bytes:
    struct.pack_into("<I", data, 8, len(data))
    struct.pack_into("<I", data, 0x0C, sv.checksum(bytes(data)))
    return bytes(data)


def item_list(*entries: bytes) -> bytes:
    """A 'JM' list; each entry is a root item's record followed by its children's."""
    return b"JM" + struct.pack("<H", len(entries)) + b"".join(entries)


def legacy_save(stat_entries=None, items=True, expansion=True, corpse: bytes | None = None, merc: bytes | None = None,
                golem: bytes | None = None) -> bytes:
    h = bytearray(0x14F)
    struct.pack_into("<II", h, 0, sv.SIGNATURE, 96)
    h[0x14:0x14 + 6] = b"Tester"
    struct.pack_into("<H", h, 0x24, (0x20 if expansion else 0) | 0x04 | (7 << 8))  # hardcore, 7 acts completed
    h[0x28], h[0x2A], h[0x2B] = 1, 30, 12                    # Sorceress, 30 skill bytes, level 12
    h[0xA8:0xAB] = bytes([0, 0x82, 0])                       # last in Nightmare, Act 3
    if merc is not None:
        struct.pack_into("<IIHHI", h, 0xAF, 0x10000, 4242, 21, 0, 39482)  # a dead mercenary, hireling Id 0
    entries = stat_entries or [(0, 12, 40), (7, 21, 60 * 256), (12, 7, 12), (13, 32, 12345)]
    skills = bytearray(30)
    skills[0], skills[2] = 3, 1
    body = fixed_sections() + stats(entries) + b"if" + bytes(skills)
    body += item_list(potion(), runeword_sword() + rune(0) + rune(1), unique_cap()) if items else item_list()
    if corpse is None:
        body += b"JM\0\0"
    else:
        body += b"JM\1\0" + struct.pack("<III", 0x1234, 0, 0) + corpse
    if expansion:
        body += b"jf" + (merc if merc is not None else b"")
        body += b"kf\1" + golem if golem is not None else b"kf\0"
    return finish(h + body)


def d2r_save(marker: bytes = b"\0\0") -> bytes:
    h = bytearray(0x193)
    struct.pack_into("<I", h, 0, sv.SIGNATURE)
    struct.pack_into("<H", h, 4, 105)
    h[6:8] = marker
    struct.pack_into("<H", h, 0x14, 0x20 | (15 << 8))
    h[0x18], h[0x1A], h[0x1B] = 4, 30, 85                    # Barbarian, level 85
    h[0x98:0x9B] = bytes([0, 0, 0x84])                       # Hell, Act 5
    struct.pack_into("<IIHHI", h, 0x9F, 0, 777, 3, 12, 99999)  # a mercenary
    name = "Grünt".encode()  # UTF-8, six bytes
    h[0x12B:0x12B + len(name)] = name
    skills = bytearray(30)
    skills[29] = 20
    body = fixed_sections() + stats([(0, 10, 100), (6, 21, 500 * 256 + 128), (12, 7, 85)]) + b"if" + bytes(skills)
    body += b"JM" + struct.pack("<H", 5) + bytes(40)
    return finish(h + body)


@pytest.fixture()
def tables(tmp_path, monkeypatch):
    manifest = {}
    for version, tabs in ((V, TABLES), (VEC, VEC_TABLES)):
        folder = tmp_path / version
        folder.mkdir()
        for name, rows in tabs.items():
            (folder / f"{name}.txt").write_text("\n".join("\t".join(r) for r in rows) + "\n", encoding="latin-1")
        manifest[version] = {"source": "test", "tables": [f"{n}.txt" for n in tabs], "missing": [], "delta_only": []}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(gd, "DATA", tmp_path)
    gd.gamedata.load()
    yield V
    monkeypatch.undo()
    gd.gamedata.load()


def _inspect(tmp_path, data: bytes, **kw) -> str:
    p = tmp_path / "Tester.d2s"
    p.write_bytes(data)
    return tools()[0](str(p), **kw)


def test_checksum_is_rotate_and_add_with_the_field_zeroed():
    data = bytearray(16)
    data[0], data[1], data[0x0C] = 1, 2, 0xFF  # the byte in the checksum field doesn't count
    assert sv.checksum(bytes(data)) == ((1 << 1) + 2) << 14


def test_legacy_save_with_tables(tmp_path, tables):
    data = legacy_save()
    t, _ = sv.find_tables(V, "legacy")
    s = sv.read_save(data, t)
    assert s.checksum_ok and s.size_field == len(data)
    assert (s.name, s.cls, s.level, s.acts_completed) == ("Tester", 1, 12, 7)
    assert s.expansion and s.status & 0x04 and s.merc is None
    assert [(x.name, x.value) for x in s.stats] == [("strength", 40), ("maxhp", 60 * 256), ("level", 12),
                                                     ("experience", 12345)]
    assert [(lvl, name) for lvl, _, name in s.skills[:3]] == [(3, "Fire Bolt"), (0, "Warmth"), (1, "Ice Bolt")]
    player = s.lists[0]
    assert player.count == 3 and player.error is None
    pot, sword, cap = player.items
    assert (pot.code, pot.compact, sv.location(pot)) == ("hp1", True, "belt slot 0")
    assert (sword.code, sword.level, sword.quality, sword.sockets, sword.runeword, sword.personalized) == \
        ("ssd", 30, 2, 2, 42, "Bob")
    assert sword.durability == (200, 250)
    assert [c.code for c in sword.children] == ["r01", "r01"] and sv.location(sword.children[1]) == "socket 1"
    main, rw = sword.props
    assert [(x.id, x.param, x.value) for x in main[1]] == [(107, 36, 3), (17, None, 150), (18, None, 140)]
    assert rw[0] == "runeword" and [(x.name, x.value) for x in rw[1]] == [("strength", 10)]
    assert (cap.quality, cap.unique, cap.defense, cap.durability) == (7, "Test Bonnet", 25, (9, 18))
    assert cap.flags & sv.F_ETHEREAL
    assert s.end == len(data) and not s.warnings

    text = _inspect(tmp_path, data, version=V, item_detail=True)
    assert "Checksum: matches" in text
    assert "level 12 Sorceress; expansion, hardcore" in text
    assert "7 acts completed (Normal finished); last played in Nightmare, Act 3" in text
    assert "maxhp 60;" in text and "Fire Bolt 3, Ice Bolt 1" in text
    assert "Player items: 3 (+2 socketed)" in text
    assert "Short Sword [ssd]: right hand; normal, ilvl 30; 2 sockets, 2 filled; runeword (id field 42); " \
           "personalized by Bob" in text
    assert "socketed: El Rune [r01]: socket 0; simple" in text
    assert "Cap [cap]: head; unique, ilvl 40; Test Bonnet; ethereal; defense 25; durability 9/18" in text
    assert "item_singleskill[36]=3" in text and "runeword: strength=10" in text
    assert "Problems" not in text

    paged = _inspect(tmp_path, data, version=V, item_start=2)
    assert "3. Cap [cap]" in paged and "1. Minor" not in paged


def test_broken_checksum_is_reported_and_the_rest_still_read(tmp_path, tables):
    data = bytearray(legacy_save())
    data[0x14F + 20] ^= 0xFF  # a byte inside the quest records
    text = _inspect(tmp_path, bytes(data), version=V)
    assert "Checksum: WRONG" in text and "refuses" in text
    assert "Player items: 3" in text


def test_truncated_files(tmp_path, tables):
    data = legacy_save()
    cut = data[:len(data) - 30]  # inside the cap's record
    text = _inspect(tmp_path, cut, version=V)
    assert "Size field says" in text
    assert "Stopped: item 3 of 3" in text and "ends inside" in text
    text = _inspect(tmp_path, data[:200], version=V)
    assert "ends inside the header" in text
    text = _inspect(tmp_path, data[:0x14F + 100], version=V)
    assert "ends inside the quests section" in text


def test_not_a_save(tmp_path):
    text = _inspect(tmp_path, b"\x00\x11\x22\x33" + bytes(400))
    assert "not a character save" in text
    assert "no file" in tools()[0](str(tmp_path / "missing.d2s"))
    assert "too short" in _inspect(tmp_path, b"\x55\xaa")


def test_legacy_save_without_tables_uses_vanilla_widths(tmp_path):
    data = legacy_save(stat_entries=[(0, 10, 40), (7, 21, 60 * 256 + 64), (12, 7, 12)])
    text = _inspect(tmp_path, data)
    assert "tables: none loaded" in text
    assert "strength 40" in text and "maxhp 60.25 (stored 15424)" in text
    assert "read with the vanilla widths" in text
    assert "skill 36 3" in text  # vanilla Sorceress skills start at 36
    assert "the player list holds 3 items" in text and "give a table set" in text


def test_unknown_version_is_named(tmp_path, tables):
    assert "no tables for version 'nope'" in _inspect(tmp_path, legacy_save(), version="nope")


def test_resurrected_105_header_stats_and_item_count(tmp_path):
    data = d2r_save()
    text = _inspect(tmp_path, data)
    assert "Resurrected character save, version 105" in text
    assert "Checksum: matches" in text
    assert "Grünt, level 85 Barbarian; flags word 0x00000f20." in text  # raw: only 0x4 and 0x8 are documented
    assert "Progress: last played in Hell, Act 5 (acts completed aren't decoded" in text
    assert "expansion" not in text and "acts completed (" not in text
    assert "hireling Id 12, experience 99,999" in text and "alive" in text
    assert "strength 100" in text and "hitpoints 500.50 (stored 128128)" in text
    assert "skill 155 20" in text  # vanilla Barbarian's last class skill, no tables
    assert "holds 5 items" in text and "doesn't decode Resurrected's item records" in text


def test_d2rloader_extended_marker(tmp_path):
    text = _inspect(tmp_path, d2r_save(marker=b"RD"))
    assert "extended format" in text and "version 105" in text


def test_versions_without_a_documented_layout(tmp_path):
    data = bytearray(legacy_save())
    struct.pack_into("<I", data, 4, 98)
    text = _inspect(tmp_path, finish(data))
    assert "no layout for version 98" in text and "Checksum: matches" in text
    assert "Character" not in text


@pytest.mark.parametrize("vector", sorted(VECTORS))
def test_codex_vectors(tables, vector):
    """The codex's recorded 1.14d streams decode to their exact length and the values it lists."""
    hexes, start = VECTORS[vector]
    stream = bytes.fromhex(hexes)[start:]
    t, _ = sv.find_tables(VEC, "legacy")
    it = sv.read_item(stream, 0, t, save=False)
    assert it.length == len(stream), vector
    props = [(x.id, x.param, x.value) for _, lst in it.props for x in lst]
    expect = {
        "B1": lambda: (it.code, it.compact, it.mode, sv.location(it)) == ("hp1", True, 2, "belt slot 0"),
        "B2": lambda: (it.code, sv.location(it)) == ("isc", "inventory (9,2)"),
        "B3": lambda: (it.code, it.flags, it.body, it.level, it.quality, it.durability, props) ==
                      ("hax", 0x820011, 4, 1, 2, (28, 28), []),
        "B4": lambda: (it.code, it.body, it.defense, it.durability) == ("buc", 5, 5, (12, 12)),
        "B5": lambda: (it.code, it.level, it.quality, it.durability, it.sockets, props) ==
                      ("lax", 6, 3, (34, 30), 3, [(19, None, 1), (75, None, 14)]),
        "B6": lambda: (it.code, it.detail, props) ==
                      ("scm", ["prefix 186, suffix 183"], [(22, None, 1), (48, None, 1), (49, None, 4)]),
        "B7": lambda: (it.code, it.durability, it.quantity) == ("tkf", (4, 4), 160),
        "B8": lambda: (it.code, it.detail, it.durability, props) ==
                      ("sbw", ["prefix 187, suffix 352"], (19, 20), [(17, None, 29), (18, None, 29), (60, None, 4)]),
        "B9": lambda: (it.code, it.detail, it.defense, props) == ("cap", ["prefix 304, suffix 0"], 3, [(9, None, 5)]),
        "B10": lambda: (it.code, it.quality, props) == ("sst", 2, [(107, 36, 1)]),
    }
    assert expect[vector](), (vector, it)


def test_magic_rare_ear_and_gold(tmp_path, tables):
    data = legacy_save(items=False)
    t, _ = sv.find_tables(V, "legacy")
    assert sv.read_item(magic_cap(), 0, t).detail == ["prefix 186, suffix 183"]
    assert sv.read_item(rare_cap(), 0, t).detail == ["name 3/7, affixes 10, 20, 30"]
    e = sv.read_item(ear("Foe"), 0, t)
    assert (e.code, e.ear, sv.location(e)) == ("ear", "Foe (Paladin, level 42)", "inventory (3,0)")
    assert sv.read_item(gold(4095), 0, t).gold == 4095
    assert sv.read_item(gold(4096), 0, t).gold == 4096
    with pytest.raises(sv.SaveError, match="no end within 17"):
        sv.read_item(ear("x" * 20, terminate=False) + bytes(4), 0, t)
    assert data  # the builder still makes a save without items


@pytest.mark.parametrize("runeword", [False, True])
def test_set_mask_with_a_gap(tables, runeword):
    t, _ = sv.find_tables(V, "legacy")
    record = set_cap(0b101, runeword)
    it = sv.read_item(record, 0, t)
    assert it.length == len(record) and it.unique == "Test Visor"
    got = [(label, [(x.name, x.value) for x in lst]) for label, lst in it.props]
    want = [("", [("strength", 5)]), ("set list 0", [("strength", 1)])]
    want += [("set list 1", [])] if runeword else []
    want += [("set list 2", [("strength", 3)])]
    want += [("runeword", [("strength", 9)])] if runeword else []
    assert got == want


def test_corpse_mercenary_and_golem_sections(tmp_path, tables):
    data = legacy_save(corpse=item_list(magic_cap()), merc=item_list(rare_cap()), golem=runeword_sword() +
                       rune(0) + rune(1))
    t, _ = sv.find_tables(V, "legacy")
    s = sv.read_save(data, t)
    assert [(x.label, x.count) for x in s.lists] == [("player", 3), ("corpse", 1), ("mercenary", 1)]
    assert s.merc == {"dead": True, "seed": 4242, "name_index": 21, "id": 0, "experience": 39482}
    assert s.golem.items[0].code == "ssd" and len(s.golem.items[0].children) == 2
    assert s.end == len(data) and not s.warnings
    text = _inspect(tmp_path, data, version=V)
    assert "Mercenary: hireling Id 0 (Test Rogue, Fire, difficulty 1), experience 39,482, name index 21, dead" in text
    assert "Corpse items: 1" in text and "Mercenary items: 1" in text and "Iron Golem items: 1 (+2 socketed)" in text
    assert "Problems" not in text


def test_two_corpses_are_refused_by_the_game(tmp_path, tables):
    data = bytearray(legacy_save())
    at = data.index(b"JM\0\0", 0x2FD + 40)
    data[at + 2] = 2
    t, _ = sv.find_tables(V, "legacy")
    s = sv.read_save(finish(data), t)
    assert any("the game refuses a save with more than one" in w for w in s.warnings)


def test_classic_save_has_no_mercenary_or_golem_section(tmp_path, tables):
    data = legacy_save(expansion=False, corpse=item_list(magic_cap()))
    t, _ = sv.find_tables(V, "legacy")
    s = sv.read_save(data, t)
    assert not s.expansion and s.end == len(data) and not s.warnings
    assert "level 12 Sorceress; classic, hardcore" in _inspect(tmp_path, data, version=V)


def test_type_equivalence_with_a_cycle(tables):
    t, _ = sv.find_tables(V, "legacy")
    t.types.update({"aaa": ("bbb", ""), "bbb": ("aaa", "ccc"), "ccc": ("", "")})
    assert t.is_type("aaa", "ccc") and not t.is_type("aaa", "weap")


def test_hosted_server_leaves_saves_out():
    from d2mcp.server import LOCAL_FILE_GROUPS
    assert "saves" in LOCAL_FILE_GROUPS


def test_hosted_server_offers_no_tool_that_takes_a_path(monkeypatch):
    """A hosted server must not read its own disk for a caller, whatever groups are added later."""
    import inspect

    from d2mcp import tools
    from d2mcp.server import http_groups
    monkeypatch.delenv("D2MCP_GROUPS", raising=False)
    for group in http_groups():
        if group in tools.CORE_GROUPS:
            continue
        for f in __import__(f"d2mcp.tools_{group}", fromlist=["tools"]).tools():
            taken = {"path", "levels_txt", "listfile", "out", "out_dir"} & set(inspect.signature(f).parameters)
            assert not taken, (group, f.__name__, taken)
