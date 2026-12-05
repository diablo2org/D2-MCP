"""
Character saves (.d2s): what one save file holds, read from a path on the user's own disk. Nothing is written.

Formats read:
- Legacy version 96 (layout from 1.14d): header, checksum, the stats ("gf") and class skills ("if"), and every item
  record (player items with their socketed children, the corpse, the mercenary's items, the Iron Golem's item).
- Resurrected version 105: header, checksum, stats and skills, and the player item list's count. Its item records
  aren't decoded by this reader; nothing past the item count is guessed.
- Any other version: the signature, size field and checksum only. A save in D2RLoader's extended format (bytes 6-7
  read "RD") is named as such and read no further.

Widths come from a table set loaded in gamedata (itemstatcost.txt): the stats section uses each stat's CSvBits,
CSvParam and CSvSigned; item properties use Save Bits, Save Add and Save Param Bits. Items also need weapons, armor,
misc and itemtypes; skill names come from skills.txt. Without a table set, the stats section is read with the
vanilla widths (measured on 1.14d's itemstatcost.txt) and items are counted only.

Layout and rules ported (rewritten here in Python) from:
- "Spec: Formats — Character save (.d2s, version 0x60)" and "Spec: Items — Item bit stream" by Nugwa,
  specs/formats/d2s.md and specs/items/bitstream.md in https://github.com/Nugwa628/d2-114d-codex, licensed CC BY 4.0
  (https://creativecommons.org/licenses/by/4.0/), adapted: the 1.14d header, checksum, sections, stats section and
  the save item record. That work builds on Legbreak's Iblis Codex
  (https://github.com/CaptainLegbreak/Iblis-Codex, MIT), the 1.14d reconstruction it starts from.
- Nugwa628/114d-automated-test-suite, tools/d2s_check.py (MIT): the save checker this reader follows section by
  section, including the grouped item stats.
- Nugwa628/d2rAI-toolkit, modkit/saves.py, knowledge/saves.md and knowledge/item-format.md (MIT): the Resurrected
  version 105 offsets, its hardcore and died bits, and the extended-format marker.
- Nugwa628/d2gamma, crates/d2-formats/src/d2s.rs (MIT): the status bits and section constants.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from . import dropcalc_data as dd
from .gamedata import D2R_VERSIONS, DEFAULT_VERSION, gamedata

SIGNATURE = 0xAA55AA55
LEGACY = 96                      # the version 1.14d writes
D2R_LATEST = 105                 # the Resurrected version whose layout is documented in the sources
MAX_FILE = 1 << 20               # a 1.14d save is at most 8 KB; refuse anything far bigger
STAT_END = 0x1FF

CLASSES = ("Amazon", "Sorceress", "Necromancer", "Paladin", "Barbarian", "Druid", "Assassin")
CLASS_CODES = ("ama", "sor", "nec", "pal", "bar", "dru", "ass")
VANILLA_FIRST_SKILL = (6, 36, 66, 96, 126, 221, 251)  # the first class skill id of each class in vanilla skills.txt

# The stats section's widths in vanilla itemstatcost.txt (CSvBits; no vanilla stat has CSvParam or CSvSigned), used
# when no table set is given. Measured on 1.14d's table by the codex; other versions aren't vouched for.
VANILLA_STATS = {
    0: ("strength", 10), 1: ("energy", 10), 2: ("dexterity", 10), 3: ("vitality", 10), 4: ("statpts", 10),
    5: ("newskills", 8), 6: ("hitpoints", 21), 7: ("maxhp", 21), 8: ("mana", 21), 9: ("maxmana", 21),
    10: ("stamina", 21), 11: ("maxstamina", 21), 12: ("level", 7), 13: ("experience", 32), 14: ("gold", 25),
    15: ("goldbank", 25),
}
FIXED_POINT = {6, 7, 8, 9, 10, 11}  # life, mana and stamina are kept in 1/256 points

# Item property groups: after the leader's value come the followers' values, without their own ids.
GROUPED = {17: (18,), 48: (49,), 50: (51,), 52: (53,), 54: (55, 56), 57: (58, 59)}

QUALITIES = {1: "low quality", 2: "normal", 3: "superior", 4: "magic", 5: "set", 6: "rare", 7: "unique",
             8: "crafted", 9: "tempered"}
BODY = {1: "head", 2: "neck", 3: "torso", 4: "right hand", 5: "left hand", 6: "right ring", 7: "left ring",
        8: "belt", 9: "feet", 10: "gloves", 11: "switch right hand", 12: "switch left hand"}
PAGES = {1: "inventory", 4: "cube", 5: "stash"}

F_IDENTIFIED = 0x10
F_SOCKETED = 0x800
F_EAR = 0x10000
F_STARTER = 0x20000
F_COMPACT = 0x200000
F_ETHEREAL = 0x400000
F_PERSONALIZED = 0x1000000
F_RUNEWORD = 0x4000000


class SaveError(Exception):
    """The file isn't a save, or ends or breaks inside a section; the message says where."""


# ----------------------------------------------------------------------
# Reading bits


class Bits:
    """An LSB-first bit reader: a field of n bits takes the stream's next n bits, low bit first."""

    def __init__(self, data: bytes, byte: int, what: str):
        self.data = data
        self.pos = byte * 8
        self.what = what

    def read(self, n: int) -> int:
        if n <= 0:
            return 0
        end = self.pos + n
        if end > len(self.data) * 8:
            raise SaveError(f"the file ends inside {self.what} (byte {self.pos >> 3:#x})")
        start = self.pos >> 3
        chunk = int.from_bytes(self.data[start:(end + 7) >> 3], "little")
        self.pos = end
        return (chunk >> (end - n - start * 8)) & ((1 << n) - 1)

    def chars(self, limit: int = 17) -> str:
        """7-bit characters up to and including a 0 (ear and personalized names: at most 16 before the 0)."""
        out = []
        for _ in range(limit):
            c = self.read(7)
            if c == 0:
                return "".join(out)
            out.append(chr(c))
        raise SaveError(f"a name in {self.what} has no end within {limit} characters")

    def end_byte(self) -> int:
        return (self.pos + 7) >> 3


def checksum(data: bytes) -> int:
    """The save's checksum: over every byte, s = rotl32(s, 1) + byte, with the checksum field (0x0C) taken as 0."""
    buf = bytearray(data)
    buf[0x0C:0x10] = b"\0\0\0\0"
    s = 0
    for b in buf:
        s = (((s << 1) | (s >> 31)) + b) & 0xFFFFFFFF
    return s


# ----------------------------------------------------------------------
# Tables


class SaveTables:
    """What the reader needs from one table set: stat widths and names, item bases and types, class skills."""

    def __init__(self, t: dd.Tables):
        self.version = t.version
        self.t = t
        self.stats: dict[int, dict[str, int | str]] = {}
        isc = t.sheet("itemstatcost")
        if isc is not None:
            for i, row in enumerate(isc.rows):
                sid = isc.num(row, "ID", i) if isc.has("ID") else i
                self.stats[sid] = {
                    "name": isc.get(row, "Stat"),
                    "csv_bits": isc.num(row, "CSvBits"), "csv_param": isc.num(row, "CSvParam"),
                    "csv_signed": isc.num(row, "CSvSigned"),
                    "bits": isc.num(row, "Save Bits"), "add": isc.num(row, "Save Add"),
                    "param": isc.num(row, "Save Param Bits"),
                }
        self.items: dict[str, dict[str, str]] = {}
        for file in ("weapons", "armor", "misc"):
            s = t.sheet(file)
            if s is None:
                continue
            for row in s.rows:
                code = s.get(row, "code")
                if code and code not in self.items:
                    self.items[code] = {"name": s.get(row, "name"), "type": s.get(row, "type"),
                                        "stackable": s.get(row, "stackable"), "quest": s.get(row, "quest"),
                                        "questdiffcheck": s.get(row, "questdiffcheck")}
        self.types: dict[str, tuple[str, str]] = {}
        it = t.sheet("itemtypes")
        if it is not None:
            for row in it.rows:
                code = it.get(row, "Code")
                if code:
                    self.types[code] = (it.get(row, "Equiv1"), it.get(row, "Equiv2"))
        self._is: dict[tuple[str, str], bool] = {}
        self._uniques = self._names("uniqueitems")
        self._sets = self._names("setitems")

    def _names(self, file: str) -> list[str]:
        s = self.t.sheet(file)
        return [s.get(r, "index") for r in s.rows] if s is not None else []

    @property
    def has_items(self) -> bool:
        return bool(self.stats) and bool(self.items) and bool(self.types)

    def width(self, sid: int, key: str) -> int:
        return int(self.stats.get(sid, {}).get(key, 0) or 0)

    def stat_name(self, sid: int) -> str:
        name = self.stats.get(sid, {}).get("name")
        return str(name) if name else VANILLA_STATS.get(sid, (f"stat {sid}",))[0]

    def is_type(self, code: str, target: str) -> bool:
        """Whether item type `code` is `target` or counts as it through Equiv1/Equiv2 (each type visited once)."""
        key = (code, target)
        if key not in self._is:
            seen, todo = set(), [code]
            while todo:
                c = todo.pop()
                if not c or c in seen:
                    continue
                if c == target:
                    break
                seen.add(c)
                todo.extend(self.types.get(c, ()))
            else:
                c = None
            self._is[key] = c == target
        return self._is[key]

    def unique_name(self, i: int) -> str | None:
        return self._uniques[i] if 0 <= i < len(self._uniques) else None

    def set_name(self, i: int) -> str | None:
        return self._sets[i] if 0 <= i < len(self._sets) else None

    def class_skills(self, cls: int) -> list[tuple[int, str]]:
        """(skill id, name) of a class's skills in id order: the order of the save's skill bytes."""
        skills = self.t.sheet("skills")
        if skills is None:
            return []
        code = CLASS_CODES[cls] if cls < len(CLASS_CODES) else ""
        pc = self.t.sheet("playerclass")
        if pc is not None and cls < len(pc.rows):
            code = pc.get(pc.rows[cls], "Code") or code
        if not code:
            return []
        id_col = next((c for c in ("Id", "*Id") if skills.has(c)), None)
        out = []
        for i, row in enumerate(skills.rows):
            if skills.get(row, "charclass").lower() == code.lower():
                out.append((skills.num(row, id_col, i) if id_col else i, skills.get(row, "skill")))
        return sorted(out)


def find_tables(version: str | None, family: str) -> tuple[SaveTables | None, str]:
    """The table set to read a save with, and a line saying which (or why none). family: 'legacy' or 'd2r'."""
    loaded = gamedata.versions
    if version and version.strip():
        v = version.strip().lstrip("v")
        if v not in loaded:
            raise SaveError(f"no tables for version '{version}'. Loaded: {', '.join(loaded) or 'none'}. Import a "
                            "version's tables with `python -m d2mcp.tables import <version> <folder, zip or mpq>`")
        return SaveTables(dd.Tables(v)), f"tables: {v}"
    if family == "d2r":
        pick = next((v for v in ("d2r", "d2r-base") if v in loaded), None)
    else:
        legacy = [v for v in loaded if v not in D2R_VERSIONS]
        pick = DEFAULT_VERSION if DEFAULT_VERSION in legacy else (legacy[0] if len(legacy) == 1 else None)
    if pick:
        return SaveTables(dd.Tables(pick)), f"tables: {pick} (chosen for you; pass version for a mod's own tables)"
    why = ("none loaded" if not loaded else
           f"none picked: pass version, one of {', '.join(loaded)}")
    return None, f"tables: {why}"


# ----------------------------------------------------------------------
# The save


@dataclass
class Layout:
    family: str              # "legacy" or "d2r"
    label: str
    header: int              # header size, where the quests section starts
    name_at: int
    name_end: int
    status_at: int           # Legacy: u16, flags in the low byte, acts completed in bits 8-12; version 105: u32
    class_at: int
    skill_count_at: int
    level_at: int
    created_at: int
    saved_at: int
    town_at: int
    seed_at: int
    merc_at: int


LEGACY_LAYOUT = Layout("legacy", "Legacy (layout from 1.14d)", 0x14F, 0x14, 0x24, 0x24, 0x28, 0x2A, 0x2B, 0x2C,
                       0x30, 0xA8, 0xAB, 0xAF)
D2R_LATEST_LAYOUT = Layout("d2r", "Resurrected", 0x193, 0x12B, 0x193, 0x14, 0x18, 0x1A, 0x1B, 0x1C, 0x20,
                           0x98, 0x9B, 0x9F)


@dataclass
class Stat:
    id: int
    name: str
    param: int | None
    value: int


@dataclass
class Item:
    offset: int
    length: int = 0
    flags: int = 0
    mode: int = 0
    body: int = 0
    x: int = 0
    y: int = 0
    page: int = 0
    code: str = ""
    name: str = ""
    ear: str | None = None
    compact: bool = False
    filled: int = 0
    level: int | None = None
    quality: int | None = None
    sockets: int | None = None
    quantity: int | None = None
    gold: int | None = None
    defense: int | None = None
    durability: tuple[int, int] | None = None
    runeword: int | None = None
    personalized: str | None = None
    unique: str | None = None
    detail: list[str] = field(default_factory=list)       # quality fields (affix ids, set/unique index)
    props: list[tuple[str, list[Stat]]] = field(default_factory=list)  # (list label, stats)
    children: list["Item"] = field(default_factory=list)


@dataclass
class ItemList:
    label: str
    count: int | None = None
    items: list[Item] = field(default_factory=list)
    error: str | None = None


@dataclass
class Save:
    size: int
    version: int
    layout: Layout | None
    size_field: int
    stored_checksum: int
    computed_checksum: int
    extended: bool = False
    name: str = ""
    status: int = 0
    cls: int = 0
    level: int = 0
    created: int = 0
    saved: int = 0
    town: bytes = b""
    map_seed: int = 0
    merc: dict | None = None
    stats: list[Stat] | None = None
    stats_note: str = ""
    skill_count: int = 0
    skills: list[tuple[int, int | None, str]] | None = None  # (level, skill id, name)
    lists: list[ItemList] = field(default_factory=list)
    golem: ItemList | None = None
    warnings: list[str] = field(default_factory=list)
    end: int | None = None        # where the last section read ends

    @property
    def family(self) -> str:
        return self.layout.family if self.layout else ("d2r" if self.version > LEGACY else "legacy")

    @property
    def checksum_ok(self) -> bool:
        return self.stored_checksum == self.computed_checksum

    @property
    def expansion(self) -> bool:
        return bool(self.status & 0x20)

    @property
    def acts_completed(self) -> int:
        return (self.status >> 8) & 0x1F


def _u16(d: bytes, at: int) -> int:
    return struct.unpack_from("<H", d, at)[0]


def _u32(d: bytes, at: int) -> int:
    return struct.unpack_from("<I", d, at)[0]


def layout_for(version: int) -> Layout | None:
    if version == LEGACY:
        return LEGACY_LAYOUT
    if version == D2R_LATEST:
        return D2R_LATEST_LAYOUT
    return None


def read_header(data: bytes) -> Save:
    if len(data) < 16:
        raise SaveError(f"only {len(data)} bytes: too short for a save")
    if _u32(data, 0) != SIGNATURE:
        raise SaveError(f"not a character save: it starts {data[:4].hex(' ')}, a save starts 55 aa 55 aa")
    extended = data[6:8] == b"RD"
    version = _u16(data, 4) if extended else _u32(data, 4)
    s = Save(size=len(data), version=version, layout=None if extended else layout_for(version),
             size_field=_u32(data, 8), stored_checksum=_u32(data, 0x0C), computed_checksum=checksum(data),
             extended=extended)
    lay = s.layout
    if lay is None:
        return s
    if len(data) < lay.header:
        raise SaveError(f"the file ends inside the header ({len(data)} of {lay.header} bytes)")
    raw = data[lay.name_at:lay.name_end].split(b"\0", 1)[0]
    s.name = raw.decode("utf-8" if lay.family == "d2r" else "latin-1", "replace")
    s.status = (_u16 if lay.family == "legacy" else _u32)(data, lay.status_at)
    s.cls = data[lay.class_at]
    s.skill_count = data[lay.skill_count_at]
    s.level = data[lay.level_at]
    s.created = _u32(data, lay.created_at)
    s.saved = _u32(data, lay.saved_at)
    s.town = data[lay.town_at:lay.town_at + 3]
    s.map_seed = _u32(data, lay.seed_at)
    flags, seed, name, kind, exp = struct.unpack_from("<IIHHI", data, lay.merc_at)
    if seed or name or exp:
        s.merc = {"dead": bool(flags & 0x10000), "seed": seed, "name_index": name, "id": kind, "experience": exp}
    return s


def _check_fixed_sections(data: bytes, s: Save) -> int:
    """Checks the quest, waypoint and NPC section markers; returns where the stats section starts."""
    at = s.layout.header
    for marker, size, what in ((b"Woo!", 298, "quests"), (b"WS", 80, "waypoints"), (b"\x01\x77", 52, "NPC flags")):
        if len(data) < at + size:
            raise SaveError(f"the file ends inside the {what} section (byte {at:#x})")
        if data[at:at + len(marker)] != marker:
            s.warnings.append(f"the {what} section at {at:#x} doesn't start with its marker {marker!r}")
        at += size
    return at


def read_stats(data: bytes, at: int, t: SaveTables | None) -> tuple[list[Stat], int]:
    if data[at:at + 2] != b"gf":
        raise SaveError(f"no stats section ('gf') at byte {at:#x}")
    use_table = t is not None and any(v["csv_bits"] for v in t.stats.values())
    r = Bits(data, at + 2, "the stats section")
    out: list[Stat] = []
    while True:
        sid = r.read(9)
        if sid == STAT_END:
            break
        if use_table:
            n, p, signed = t.width(sid, "csv_bits"), t.width(sid, "csv_param"), t.width(sid, "csv_signed")
            name = t.stat_name(sid)
        else:
            name, n = VANILLA_STATS.get(sid, (f"stat {sid}", 0))
            p, signed = 0, 0
        if not n:
            raise SaveError(f"stat {sid} in the stats section has no CSvBits in "
                            f"{'the ' + t.version + ' tables' if use_table else 'the vanilla widths'}: the save was "
                            "written with other tables (a mod's?); pass that table set as version")
        param = r.read(p) if p else None
        v = r.read(n)
        if signed and n < 32 and v >> (n - 1):
            v -= 1 << n
        out.append(Stat(sid, name, param, v))
    return out, r.end_byte()


def read_skills(data: bytes, at: int, s: Save, t: SaveTables | None) -> int:
    if data[at:at + 2] != b"if":
        raise SaveError(f"no skills section ('if') at byte {at:#x}")
    n = s.skill_count
    if len(data) < at + 2 + n:
        raise SaveError(f"the file ends inside the skills section (byte {at:#x})")
    levels = data[at + 2:at + 2 + n]
    known = t.class_skills(s.cls) if t is not None else []
    out = []
    for i, lvl in enumerate(levels):
        if i < len(known):
            sid, name = known[i]
        elif not known and s.cls < len(VANILLA_FIRST_SKILL):
            sid, name = VANILLA_FIRST_SKILL[s.cls] + i, ""
        else:
            sid, name = None, ""
        out.append((lvl, sid, name))
    s.skills = out
    return at + 2 + n


# ----------------------------------------------------------------------
# Items (Legacy version 96)


def _props(r: Bits, t: SaveTables) -> list[Stat]:
    out = []
    while True:
        sid = r.read(9)
        if sid == STAT_END:
            return out
        if sid == 326:  # only its id is saved (1.14d's own table never writes it: Save Bits 0)
            out.append(Stat(sid, t.stat_name(sid), None, 1))
            continue
        bits = t.width(sid, "bits")
        if sid not in t.stats or not bits:
            raise SaveError(f"property {sid} has no Save Bits in the {t.version} tables: the save was written with "
                            "other tables, or the record is damaged")
        pb = t.width(sid, "param")
        param = r.read(pb) if pb and sid not in GROUPED else None
        out.append(Stat(sid, t.stat_name(sid), param, r.read(bits) - t.width(sid, "add")))
        for follower in GROUPED.get(sid, ()):
            out.append(Stat(follower, t.stat_name(follower), None,
                            r.read(t.width(follower, "bits")) - t.width(follower, "add")))


def _trailer(r: Bits) -> None:
    if r.read(1):  # two 32-bit realm values, then 32 zero bits
        r.read(32), r.read(32), r.read(32)


def read_item(data: bytes, at: int, t: SaveTables, save: bool = True) -> Item:
    """One Legacy item record starting at byte `at` (its own 'JM'), without its socketed children.

    save=False reads the record as the game sends it to a client instead (no 'JM', seed or trailer; an unidentified
    item stops before its affixes' values and lists): the form of the codex's recorded test vectors, which is how
    this reader is checked against real 1.14d data."""
    if save and data[at:at + 2] != b"JM":
        raise SaveError(f"no item record ('JM') at byte {at:#x}")
    it = Item(offset=at)
    r = Bits(data, at + 2 if save else at, f"the item at byte {at:#x}")
    it.flags = r.read(32)
    r.read(10)  # item format version
    it.mode = r.read(3)
    if it.mode in (3, 5):
        it.x, it.y = r.read(16), r.read(16)
    else:
        it.body, it.x, it.y, it.page = r.read(4), r.read(4), r.read(4), r.read(3)
    it.compact = bool(it.flags & F_COMPACT)
    if it.compact:
        if it.flags & F_EAR:
            cls, lvl = r.read(3), r.read(7)
            it.ear = f"{r.chars()} ({CLASSES[cls] if cls < len(CLASSES) else cls}, level {lvl})"
            it.code, it.name = "ear", "Ear"
        else:
            it.code = r.read(32).to_bytes(4, "little").decode("latin-1").strip()
            base = t.items.get(it.code)
            if base is None:
                raise SaveError(f"item code '{it.code}' at byte {at:#x} isn't in the {t.version} tables")
            it.name = base["name"]
            if t.is_type(base["type"], "gold"):
                it.gold = r.read(32 if r.read(1) else 12)
            if dd.to_int(base["quest"]) and dd.to_int(base["questdiffcheck"]):
                it.detail.append(f"quest difficulty {r.read(t.width(356, 'bits')) - t.width(356, 'add')}")
        if save:
            _trailer(r)
        it.length = r.end_byte() - at
        return it

    it.code = r.read(32).to_bytes(4, "little").decode("latin-1").strip()
    base = t.items.get(it.code)
    if base is None:
        raise SaveError(f"item code '{it.code}' at byte {at:#x} isn't in the {t.version} tables")
    it.name = base["name"]
    kind = base["type"]
    it.filled = r.read(3)
    if save:
        r.read(32)  # the item's seed
    it.level = r.read(7)
    q = it.quality = r.read(4)
    if r.read(1):
        r.read(3)  # graphic variant
    if r.read(1):
        it.detail.append(f"auto affix {r.read(11)}")
    shown = save or bool(it.flags & F_IDENTIFIED)
    if q in (1, 3):
        r.read(3)
    elif not shown and q in (4, 5, 7, 9):
        pass
    elif not shown and q in (6, 8):
        [r.read(11) for _ in range(6) if r.read(1)]
    elif q == 4:
        it.detail.append(f"prefix {r.read(11)}, suffix {r.read(11)}")
    elif q in (5, 7):
        index = r.read(12)
        name = (t.set_name if q == 5 else t.unique_name)(index)
        it.unique = name
        it.detail.append(f"{QUALITIES[q]} row {index}" + (f" ({name})" if name else ""))
    elif q in (6, 8):
        names = (r.read(8), r.read(8))
        affixes = [r.read(11) for _ in range(6) if r.read(1)]
        it.detail.append(f"name {names[0]}/{names[1]}, affixes {', '.join(map(str, affixes)) or 'none'}")
    elif q == 9:
        r.read(8), r.read(8)
    else:
        if t.is_type(kind, "char") and shown:
            r.read(1)
            r.read(11)
        if t.is_type(kind, "body") and not t.is_type(kind, "play"):
            r.read(10)
        if t.is_type(kind, "scro") or t.is_type(kind, "book"):
            r.read(5)
    if it.flags & F_RUNEWORD:
        it.runeword = r.read(16)
    if it.flags & F_EAR:
        cls, lvl = r.read(3), r.read(7)
        it.ear = f"{r.chars()} ({CLASSES[cls] if cls < len(CLASSES) else cls}, level {lvl})"
    elif it.flags & F_PERSONALIZED:
        it.personalized = r.chars()
    if save:
        _trailer(r)
    if t.is_type(kind, "armo"):
        it.defense = r.read(t.width(31, "bits")) - t.width(31, "add")
        top = r.read(t.width(73, "bits"))
        it.durability = (r.read(t.width(72, "bits")) if top else 0, top)
    elif t.is_type(kind, "weap"):
        top = r.read(t.width(73, "bits"))
        it.durability = (r.read(t.width(72, "bits")) if top else 0, top)
    elif t.is_type(kind, "gold"):
        it.gold = r.read(32 if r.read(1) else 12)
    if dd.to_int(base["stackable"]):
        it.quantity = r.read(9)
    if it.flags & F_SOCKETED:
        it.sockets = r.read(t.width(194, "bits"))
    if not shown:
        it.length = r.end_byte() - at
        return it
    if q in QUALITIES:
        mask = r.read(5) if q == 5 else 0
        it.props.append(("", _props(r, t)))
        # One list per set bit of the set mask; a runeword item has a terminator in every slot below the highest bit,
        # whether the slot has a list or not, then the runeword list.
        rw = bool(it.flags & F_RUNEWORD)
        for i in range(mask.bit_length()):
            if mask >> i & 1 or rw:
                it.props.append((f"set list {i}", _props(r, t)))
        if rw:
            it.props.append(("runeword", _props(r, t)))
    elif r.read(9) != STAT_END:
        raise SaveError(f"the item at byte {at:#x} has quality {q} and a property list")
    it.length = r.end_byte() - at
    return it


def read_entry(data: bytes, at: int, t: SaveTables) -> tuple[Item, int]:
    """An item and the socketed children that follow it."""
    it = read_item(data, at, t)
    end = at + it.length
    for _ in range(0 if it.compact else it.filled):
        child = read_item(data, end, t)
        it.children.append(child)
        end += child.length
    return it, end


def read_list(data: bytes, at: int, t: SaveTables | None, label: str) -> tuple[ItemList, int | None]:
    """A 'JM' + count list. Returns the list and where it ends (None when it couldn't be read to the end)."""
    out = ItemList(label)
    if data[at:at + 2] != b"JM" or len(data) < at + 4:
        out.error = f"no item list ('JM') at byte {at:#x}"
        return out, None
    out.count = _u16(data, at + 2)
    if t is None:
        return out, None
    at += 4
    for i in range(out.count):
        try:
            it, at = read_entry(data, at, t)
        except SaveError as e:
            out.error = f"item {i + 1} of {out.count}: {e}; the rest of the file isn't read"
            return out, None
        out.items.append(it)
    return out, at


def read_legacy_items(data: bytes, at: int, s: Save, t: SaveTables) -> None:
    player, at = read_list(data, at, t, "player")
    s.lists.append(player)
    if at is None:
        return
    if data[at:at + 2] != b"JM" or len(data) < at + 4:
        s.warnings.append(f"no corpse section at byte {at:#x}")
        return
    corpses = _u16(data, at + 2)
    at += 4
    if corpses > 1:
        s.warnings.append(f"{corpses} corpses: the game refuses a save with more than one")
    for n in range(corpses):
        lst, at = read_list(data, at + 12, t, "corpse")  # 12 bytes the game skips, then the list
        s.lists.append(lst)
        if at is None:
            return
    if s.expansion and len(data) - at >= 2:
        if data[at:at + 2] != b"jf":
            s.warnings.append(f"no mercenary section ('jf') at byte {at:#x}")
            return
        at += 2
        if s.merc is not None:
            lst, at = read_list(data, at, t, "mercenary")
            s.lists.append(lst)
            if at is None:
                return
        if len(data) - at >= 2:
            if data[at:at + 2] != b"kf":
                s.warnings.append(f"no Iron Golem section ('kf') at byte {at:#x}")
                return
            if len(data) < at + 3:
                s.warnings.append("the file ends inside the Iron Golem section")
                return
            has = data[at + 2]
            at += 3
            if has:
                golem = ItemList("Iron Golem", 1)
                try:
                    it, at = read_entry(data, at, t)
                    golem.items.append(it)
                except SaveError as e:
                    golem.error = str(e)
                    at = None
                s.golem = golem
    s.end = at


# ----------------------------------------------------------------------


def read_save(data: bytes, t: SaveTables | None) -> Save:
    """Everything this reader understands in a save. Raises SaveError when the file isn't a save at all."""
    s = read_header(data)
    if s.layout is None or (s.family == "legacy" and s.status & 1):
        return s
    try:
        at = _check_fixed_sections(data, s)
        s.stats, at = read_stats(data, at, t)
        if t is None or not any(v["csv_bits"] for v in t.stats.values()):
            s.stats_note = "read with the vanilla widths (no table set with itemstatcost given)"
        at = read_skills(data, at, s, t)
    except SaveError as e:
        s.warnings.append(str(e))
        return s
    if s.family == "d2r":
        lst = ItemList("player")
        if data[at:at + 2] == b"JM" and len(data) >= at + 4:
            lst.count = _u16(data, at + 2)
        else:
            lst.error = f"no item list ('JM') at byte {at:#x}"
        s.lists.append(lst)
        return s
    if t is None or not t.has_items:
        lst, _ = read_list(data, at, None, "player")
        s.lists.append(lst)
        return s
    read_legacy_items(data, at, s, t)
    return s


def location(it: Item) -> str:
    if it.mode == 0:
        return f"{PAGES.get(it.page, f'page {it.page}')} ({it.x},{it.y})"
    if it.mode == 1:
        return BODY.get(it.body, f"body slot {it.body}")
    if it.mode == 2:
        return f"belt slot {it.x}"
    if it.mode in (3, 5):
        return f"{'ground' if it.mode == 3 else 'dropping'} ({it.x},{it.y})"
    if it.mode == 4:
        return "cursor"
    if it.mode == 6:
        return f"socket {it.x}"
    return f"mode {it.mode}"
