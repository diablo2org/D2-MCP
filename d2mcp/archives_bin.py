"""
Compiled Legacy data tables (.bin): the fields of each record, decoded with the 1.14d field layouts published in
Nugwa628/d2-114d-codex.

In normal play the game reads only the compiled .bin form of a data table: a 32-bit little-endian record count,
then the records packed back to back, with no magic, version or padding. The record size isn't in the file; the
game's code fixes it per table, and it fixes where each column of the .txt lands in a record and how it's stored
(integers of 1, 2 or 4 bytes, single bits, fixed-length text, 4-byte codes, indexes into other tables, string ids,
offsets into compiled formula code). Those layouts differ between patches, so this module decodes only files whose
record size is the one 1.14d uses for that table, and says so in every reply: a file from another version with the
same record size would decode wrongly.

The layouts are read at runtime from a clone of the codex, never copied here:

    git clone https://github.com/Nugwa628/d2-114d-codex <data dir>/repos/d2-114d-codex

(git pull there to update). Its specs/data/tables.tsv names each table's .txt and .bin, record size and key
column; specs/data/fields.tsv gives each column's type, length, offset and the table it links to;
specs/data/loading.md and field-types.md explain both.

Field layouts: "d2-114d-codex" by Nugwa628, https://github.com/Nugwa628/d2-114d-codex, specs licensed CC BY 4.0
(https://creativecommons.org/licenses/by/4.0/); read at runtime and not redistributed; the decoding rules here are
adapted from its specs/data/loading.md and field-types.md. The codex builds on Legbreak's Iblis Codex
(https://github.com/CaptainLegbreak/Iblis-Codex, MIT), the 1.14d reconstruction it starts from.

What is decoded and what isn't:
- Integers, bits, text and codes are shown as stored. The layouts don't record whether an integer is signed (the
  game's code decides how it reads the bytes), so a 2- or 4-byte value in the top half of its range also shows what
  it is read as signed.
- A link to a table keyed by a code (item types, items, body locations...) is shown with that code, read from the
  linked table's .bin beside the file (or in the same MPQ folder). A link to a table keyed by a name (skills,
  monsters, states...) is shown as its index: a .bin keeps only the index, the name is in the .txt.
- String ids (strkey) are shown as numbers (5382 is the game's "no string" id); read_strings looks them up.
- Formula fields hold an offset into the matching *code.bin buffer; the bytecode isn't decoded.
- For a field a table-specific callback writes (cubemain's inputs and outputs, monstats' skill modes, monstats2's
  composite choices, monpreset's placement), fields.tsv gives a slot number, not a byte offset. The bytes each slot
  writes are the codex's specs/data/callbacks.md §2-6; they're shown as the parts that section names (an item
  index, flags, a quantity...), with codes and names left as the indexes the record holds.
- The game rewrites some bytes after loading (codex specs/data/fixups.md); records are shown as they are in the
  file, before that.
"""

from __future__ import annotations

import csv
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .config import DATA_DIR

REPO = DATA_DIR / "repos" / "d2-114d-codex"
CLONE_URL = "https://github.com/Nugwa628/d2-114d-codex"
VERSION = "1.14d"
CODE_BUFFERS = ("misscode", "skillscode", "skilldesccode", "itemscode")   # raw formula code, no count header
ITEMS = ("weapons", "armor", "misc")      # one code linker, items.code, filled by the three in this order

# Field type ids, as the codex numbers them (field-types.md §3): id -> bytes.
_INTS = {2: 4, 3: 2, 4: 1, 5: 1, 6: 1, 8: 4}
_TEXT = {1, 7}                    # str(N): up to N bytes, then a NUL
_CODES = {9: 4, 10: 4, 12: 1, 14: 2}   # code4, key(code4), key(code1), key(code2): the code's bytes
_KEY_TEXT = 16                    # key(str(N))
_NAME_KEYS = {17: 2, 18: 4}       # key(name16), key(name32): a name's index, not the name
_CODE_LINKS = {13: 1, 15: 2, 11: 4}
_NAME_LINKS = {21: 1, 20: 2, 19: 4}
_STRKEY = 22
_CALLBACKS = {23, 24, 25}
_BIT = 26
_EMPTY_FIRST = ("itemtypes", "bodylocs", "elemtypes", "hitclass", "hiredesc")   # record 0 owns the empty code
NO_STRING = 5382                  # the string id an empty or unknown string key compiles to

# What each table-specific callback writes for slot i (codex specs/data/callbacks.md §2-6): the section, and its
# parts as (name, byte offset in the record for slot i, bytes per value, how many values).
CALLBACKS: dict[str, tuple[str, list[tuple[str, Callable[[int], int], int, int]]]] = {
    "cb(cubemain.input)": ("§2", [("flags", lambda i: 20 + 8 * i, 2, 1), ("item", lambda i: 22 + 8 * i, 2, 1),
                                  ("unique/set+1", lambda i: 24 + 8 * i, 2, 1), ("quality", lambda i: 26 + 8 * i, 1, 1),
                                  ("quantity", lambda i: 27 + 8 * i, 1, 1)]),
    "cb(cubemain.output)": ("§3", [("flags", lambda i: 76 + 84 * i, 2, 1), ("item", lambda i: 78 + 84 * i, 2, 1),
                                   ("unique/set+1", lambda i: 80 + 84 * i, 2, 1),
                                   ("quality", lambda i: 82 + 84 * i, 1, 1), ("quantity", lambda i: 83 + 84 * i, 1, 1),
                                   ("kind", lambda i: 84 + 84 * i, 1, 1), ("prefixes", lambda i: 88 + 84 * i, 2, 3),
                                   ("suffixes", lambda i: 94 + 84 * i, 2, 3)]),
    "cb(monstats.skillmode)": ("§4", [("mode", lambda i: 384 + i, 1, 1), ("sequence", lambda i: 392 + 2 * i, 2, 1)]),
    "cb(monstats2.composit)": ("§5", [("count", lambda i: 21 + i, 1, 1), ("choices", lambda i: 38 + 12 * i, 1, 12)]),
    "cb(monpreset.place)": ("§6", [("kind", lambda i: 1, 1, 1), ("index", lambda i: 2, 2, 1)]),
}


class BinError(ValueError):
    """The file can't be decoded with the layouts: the message says why."""


def not_set_up() -> str:
    return (f"The {VERSION} table layouts aren't set up: clone github.com/Nugwa628/d2-114d-codex into the data "
            f"folder: `git clone {CLONE_URL} {REPO}`.")


@dataclass(frozen=True)
class Field:
    column: str
    type: str
    type_id: int
    length: int
    offset: int
    link: str

    @property
    def is_calc(self) -> bool:
        return self.type_id in _CALLBACKS and self.link.startswith("calc(")

    @property
    def is_param(self) -> bool:
        return self.type_id in _CALLBACKS and self.link == "param"

    @property
    def is_callback(self) -> bool:
        """Written by a table-specific callback: offset is then a slot number, not a byte offset."""
        return self.type_id in _CALLBACKS and not (self.is_calc or self.is_param)


@dataclass
class Table:
    name: str
    txt_name: str
    bin_name: str
    record_size: int
    load_step: float
    key_column: str
    notes: str
    fields: list[Field] = field(default_factory=list)

    def column(self, name: str) -> Field | None:
        want = name.strip().lower()
        return next((f for f in self.fields if f.column.lower() == want), None)

    @property
    def key_field(self) -> Field | None:
        return self.column(self.key_column) if self.key_column else None


@dataclass
class Layouts:
    tables: dict[str, Table]
    by_bin: dict[str, list[Table]]

    def for_bin(self, name: str) -> list[Table]:
        return self.by_bin.get(name.lower(), [])


_cache: dict[tuple, Layouts] = {}


def _rows(path: Path, need: tuple[str, ...]) -> list[dict[str, str]]:
    try:
        with path.open(encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
            missing = [c for c in need if c not in (reader.fieldnames or [])]
            if missing:
                raise BinError(f"{path.name} in the codex clone has no {', '.join(missing)} column; update the clone")
            return [{k: (v or "").strip() for k, v in r.items() if k} for r in reader]
    except UnicodeDecodeError as e:
        raise BinError(f"{path.name} in the codex clone isn't UTF-8 text (byte {e.start}); update the clone") from None


def _bad(file: str, r: dict[str, str], what: str) -> BinError:
    return BinError(f"{file} in the codex clone has a row whose {what} isn't readable ({r.get('table', '?')}, "
                    f"{r.get('column') or r.get('bin_name') or '?'}); update the clone")


def layouts() -> Layouts | None:
    """The 1.14d layouts from the codex clone, or None when it isn't there. Read again when the files change."""
    folder = REPO / "specs" / "data"
    tables_tsv, fields_tsv = folder / "tables.tsv", folder / "fields.tsv"
    if not (tables_tsv.is_file() and fields_tsv.is_file()):
        return None
    stamp = (str(folder), tables_tsv.stat().st_mtime_ns, fields_tsv.stat().st_mtime_ns)
    if stamp in _cache:
        return _cache[stamp]
    tables: dict[str, Table] = {}
    for r in _rows(tables_tsv, ("table", "txt_name", "bin_name", "record_size", "load_step", "key_column")):
        if not r["bin_name"]:
            continue          # a loader with no file of its own
        if not r["record_size"].isdigit() or int(r["record_size"]) == 0:
            raise _bad("tables.tsv", r, "record_size")
        try:
            step = float(r["load_step"])
        except ValueError:
            raise _bad("tables.tsv", r, "load_step") from None
        if r["table"] in tables:
            raise BinError(f"tables.tsv in the codex clone lists {r['table']} twice; update the clone")
        tables[r["table"]] = Table(r["table"], r["txt_name"], r["bin_name"], int(r["record_size"]), step,
                                   r["key_column"], r.get("notes", ""))
    for r in _rows(fields_tsv, ("table", "column", "type_id", "type", "length", "offset", "link")):
        t = tables.get(r["table"])
        if t is None:
            continue
        try:
            t.fields.append(Field(r["column"], r["type"], int(r["type_id"]), int(r["length"] or 0),
                                  int(r["offset"]), r["link"]))
        except ValueError:
            raise _bad("fields.tsv", r, "type_id, length or offset") from None
    by_bin: dict[str, list[Table]] = {}
    for t in tables.values():
        by_bin.setdefault(t.bin_name.lower(), []).append(t)
    _cache.clear()
    _cache[stamp] = Layouts(tables, by_bin)
    return _cache[stamp]


# ----------------------------------------------------------------------
# The container
# ----------------------------------------------------------------------


@dataclass
class BinTable:
    table: Table
    records: list[bytes]


def is_code_buffer(file_name: str) -> bool:
    return Path(file_name.replace("\\", "/")).stem.lower() in CODE_BUFFERS


def load(file_name: str, data: bytes, lay: Layouts) -> BinTable:
    """Split a .bin into records after checking it against its 1.14d layout: count x record size must be exactly
    the bytes after the count, and the record size must be the layout's. Raises BinError otherwise."""
    name = Path(file_name.replace("\\", "/")).name
    if is_code_buffer(name):
        raise BinError(f"{name} is compiled formula code that table fields point into by byte offset, not a record "
                       "table: it has no count and no records (codex specs/data/loading.md §4.3)")
    cands = lay.for_bin(name)
    if not cands:
        raise BinError(f"there's no {VERSION} layout for a file named {name}; the layouts name the .bin each table "
                       "is compiled to, so pass the file under its game name")
    if len(data) < 4:
        raise BinError(f"{name} is {len(data)} bytes, too short for the 4-byte record count")
    count = struct.unpack_from("<I", data)[0]
    body = len(data) - 4
    main = max(cands, key=lambda t: t.load_step)      # a compile-only by-product of the same name is overwritten
    if count and body % count == 0:
        stride = body // count
        fits = [t for t in cands if t.record_size == stride]
        if not fits:
            raise BinError(f"{name} holds {count:,} records of {stride:,} bytes, but {VERSION}'s {main.name} "
                           f"records are {main.record_size:,} bytes: the file is from another version, from a mod "
                           "that changed the game's code, or damaged, and the layouts don't fit it")
        if len(fits) > 1:       # 1.14d has no two tables of one file name and one record size
            raise BinError(f"the layouts give {name} {len(fits)} tables with {stride:,}-byte records "
                           f"({', '.join(t.name for t in fits)}), so which one this is can't be told")
        table = fits[0]
    else:
        table = main
    need = 4 + count * table.record_size
    if len(data) < need:
        raise BinError(f"{name} is cut short: its count says {count:,} records of {table.record_size:,} bytes, "
                       f"which needs {need:,} bytes, and it has {len(data):,}")
    if len(data) > need:
        raise BinError(f"{name} has {len(data) - need:,} bytes more than its count says ({count:,} records of "
                       f"{table.record_size:,} bytes need {need:,}): it isn't a {VERSION} {table.name} table as is")
    size = table.record_size
    return BinTable(table, [data[4 + i * size: 4 + (i + 1) * size] for i in range(count)])


# ----------------------------------------------------------------------
# Fields
# ----------------------------------------------------------------------


def _int(rec: bytes, offset: int, width: int, signed: bool = False) -> int:
    return int.from_bytes(rec[offset: offset + width].ljust(width, b"\0"), "little", signed=signed)


def _text(raw: bytes) -> str:
    return raw.split(b"\0", 1)[0].decode("latin-1")


def code_text(raw: bytes) -> str:
    """A code as the .txt wrote it: its bytes up to the first NUL, without the space padding."""
    return _text(raw).rstrip(" ")


def width(f: Field) -> int:
    for table in (_INTS, _CODES, _NAME_KEYS, _CODE_LINKS, _NAME_LINKS):
        if f.type_id in table:
            return table[f.type_id]
    if f.type_id in _TEXT:
        return f.length + 1
    if f.type_id == _KEY_TEXT:
        return max(f.length, 1)
    if f.type_id == _STRKEY:
        return 2
    return 4


def _callback(f: Field, rec: bytes) -> dict[str, int | list[int]] | None:
    """A callback field's parts for its slot (f.offset), or None when callbacks.md has no footprint for it."""
    known = CALLBACKS.get(f.link)
    if known is None:
        return None
    parts: dict[str, int | list[int]] = {}
    for name, at, size, n in known[1]:
        values = [_int(rec, at(f.offset) + k * size, size) for k in range(n)]
        parts[name] = values if n > 1 else values[0]
    if f.link == "cb(monstats2.composit)":
        parts["choices"] = parts["choices"][: parts["count"]]
    return parts


def value(f: Field, rec: bytes):
    """The field's stored value: an int for numbers, bits, indexes and ids; text for text and codes; for a callback
    field, its slot's parts by name (None if the codex doesn't say what it writes)."""
    if f.type_id == _BIT:
        at = f.offset + (f.length >> 3)
        return rec[at] >> (f.length & 7) & 1 if at < len(rec) else 0
    if f.type_id in _TEXT or f.type_id == _KEY_TEXT:
        return _text(rec[f.offset: f.offset + width(f)])
    if f.type_id in _CODES:
        return code_text(rec[f.offset: f.offset + width(f)])
    if f.is_callback:
        return _callback(f, rec)
    return _int(rec, f.offset, width(f), signed=f.is_param)    # a param is read as signed (field-types.md §8.2)


def is_empty(f: Field, v) -> bool:
    """Nothing stored: 0, empty text, -1 in a link or formula field, the no-string id, a callback that wrote
    nothing."""
    if f.type_id in _CODE_LINKS or f.type_id in _NAME_LINKS or f.is_calc:
        return v == (1 << 8 * width(f)) - 1
    if f.type_id == _STRKEY:
        return v in (0, NO_STRING)
    if isinstance(v, dict):
        if f.link == "cb(monstats2.composit)":
            return not v["count"]
        if f.link == "cb(monstats.skillmode)":
            return not v["mode"] and v["sequence"] in (0, 0xFFFF)
        return not any(v.values())
    return v is None or not v


class Links:
    """Resolves link fields to the linked row's code, reading the linked tables' .bin files through fetch(bin name)
    (None when the file isn't there). Each table is read once."""

    def __init__(self, lay: Layouts, fetch: Callable[[str], bytes | None]):
        self.lay = lay
        self.fetch = fetch
        self._codes: dict[str, list[str] | str] = {}

    def codes(self, target: str) -> list[str] | str:
        """The key codes of a code-keyed table ('itemtypes', or 'items' for weapons + armor + misc), in index
        order, or why they can't be read."""
        if target not in self._codes:
            self._codes[target] = self._read(target)
        return self._codes[target]

    def _read(self, target: str) -> list[str] | str:
        parts = ITEMS if target == "items" else (target,)
        out: list[str] = []
        for part in parts:
            t = self.lay.tables.get(part)
            if t is None:
                return f"no layout for {part}"
            if any(o.load_step > t.load_step for o in self.lay.for_bin(t.bin_name)):
                return (f"its codes are {t.txt_name}'s {t.key_column} column; {t.bin_name} doesn't keep them, "
                        "the game overwrites that file with another table")
            data = self.fetch(t.bin_name)
            if data is None:
                return f"{t.bin_name} isn't beside this file"
            try:
                loaded = load(t.bin_name, data, self.lay)
            except BinError as e:
                return str(e)
            if loaded.table is not t:
                return f"the {t.bin_name} here is {loaded.table.name}'s, not {t.name}'s (overwritten after compiling)"
            key = t.column(t.key_column) if target != "items" else t.column("code")
            if key is None or key.type_id not in _CODES:
                return f"{t.name} isn't keyed by a code"
            out += [value(key, r) for r in loaded.records]
        return out


def _signed(v: int, size: int) -> str:
    """A 2- or 4-byte value in the top half of its range, with what it is read as signed: the layouts don't say."""
    if size > 1 and v >= 1 << (8 * size - 1):
        return f"{v} ({v - (1 << 8 * size)} if signed)"
    return str(v)


def render(f: Field, v, links: Links | None) -> str:
    """The value as a reader wants it: text quoted, links with their target, special values named."""
    if f.is_callback:
        section = CALLBACKS.get(f.link, ("",))[0]
        where = f"slot {f.offset}, written by {f.link or 'a callback'}, see the codex's specs/data/callbacks.md" \
            + (f" {section}" if section else "")
        if v is None:
            return f"({where}; not decoded)"
        parts = ", ".join(f"{k} {', '.join(map(str, x)) or 'none'}" if isinstance(x, list)
                          else f"{k} {x:#06x}" if k == "flags" else f"{k} {x}" for k, x in v.items())
        return f"{parts} ({where})"
    if isinstance(v, str):
        return repr(v)
    if f.is_calc:
        buffer = f.link[5:-1]
        return "none" if is_empty(f, v) else f"formula at byte {v:,} of {buffer}.bin (bytecode not decoded)"
    if f.type_id == _STRKEY:
        return f"string id {v}" + (" (no string)" if v == NO_STRING else "")
    if f.type_id in _NAME_KEYS:
        return f"{v} (a name key)"
    if f.type_id in _CODE_LINKS or f.type_id in _NAME_LINKS:
        if is_empty(f, v):
            return "none (-1)"
        target, _, column = f.link.partition(".")
        if target.startswith("@"):
            return f"{v} (index in the game's {target} list)"
        if f.type_id in _NAME_LINKS:
            return f"{v} (index in {f.link}, a name key)"
        if v == 0 and target in _EMPTY_FIRST:
            return "0 = '' (record 0, empty code)"
        codes = links.codes(target) if links else "not looked up"
        if isinstance(codes, str):
            return f"{v} (index in {f.link}; {codes})"
        if v < len(codes):
            return f"{v} = {codes[v]!r}"
        return f"{v} (index in {f.link}, past its {len(codes):,} rows)"
    if f.is_param or f.type_id not in _INTS:
        return str(v)
    return _signed(v, width(f))
