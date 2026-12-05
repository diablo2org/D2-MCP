"""
The saves group on saves made up in the test with a small bit writer (no real save, no game files): a Legacy save
with stats read through made-up itemstatcost widths, class skills named from a made-up skills.txt, and items (a
simple potion, a socketed runeword sword with two runes in it, an ethereal unique cap); its checksum good and
broken; a truncated file; a wrong signature; a save read without tables; a Resurrected version 105 save; and
D2RLoader's extended marker.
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


def legacy_save(stat_entries=None, items=True) -> bytes:
    h = bytearray(0x14F)
    struct.pack_into("<II", h, 0, sv.SIGNATURE, 96)
    h[0x14:0x14 + 6] = b"Tester"
    struct.pack_into("<H", h, 0x24, 0x20 | 0x04 | (7 << 8))  # expansion, hardcore, 7 acts completed
    h[0x28], h[0x2A], h[0x2B] = 1, 30, 12                    # Sorceress, 30 skill bytes, level 12
    h[0xA8:0xAB] = bytes([0, 0x82, 0])                       # last in Nightmare, Act 3
    entries = stat_entries or [(0, 12, 40), (7, 21, 60 * 256), (12, 7, 12), (13, 32, 12345)]
    skills = bytearray(30)
    skills[0], skills[2] = 3, 1
    body = fixed_sections() + stats(entries) + b"if" + bytes(skills)
    if items:
        body += b"JM" + struct.pack("<H", 3) + potion() + runeword_sword() + rune(0) + rune(1) + unique_cap()
    else:
        body += b"JM" + struct.pack("<H", 0)
    body += b"JM\0\0" + b"jf" + b"kf\0"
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
    folder = tmp_path / V
    folder.mkdir()
    for name, rows in TABLES.items():
        (folder / f"{name}.txt").write_text("\n".join("\t".join(r) for r in rows) + "\n", encoding="latin-1")
    manifest = {V: {"source": "test", "tables": [f"{n}.txt" for n in TABLES], "missing": [], "delta_only": []}}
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
    assert "Resurrected 3.0 on character save, version 105" in text
    assert "Checksum: matches" in text
    assert "Grünt, level 85 Barbarian; expansion" in text
    assert "15 acts completed (Normal, Nightmare, Hell finished); last played in Hell, Act 5" in text
    assert "hireling Id 12, experience 99,999" in text and "alive" in text
    assert "strength 100" in text and "hitpoints 500.50 (stored 128128)" in text
    assert "skill 155 20" in text  # vanilla Barbarian's last class skill, no tables
    assert "holds 5 items" in text and "aren't decoded" in text


def test_d2rloader_extended_marker(tmp_path):
    text = _inspect(tmp_path, d2r_save(marker=b"RD"))
    assert "extended format" in text and "version 105" in text
