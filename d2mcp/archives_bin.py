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
- Integers, bits, text and codes are shown as stored.
- A link to a table keyed by a code (item types, items, body locations...) is shown with that code, read from the
  linked table's .bin beside the file (or in the same MPQ folder). A link to a table keyed by a name (skills,
  monsters, states...) is shown as its index: a .bin keeps only the index, the name is in the .txt.
- String ids (strkey) are shown as numbers; read_strings looks them up.
- Formula fields hold an offset into the matching *code.bin buffer; the bytecode isn't decoded. Fields written by a
  table-specific callback (monstats2's composite columns, cubemain's inputs and outputs...) are shown as raw bytes.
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
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        missing = [c for c in need if c not in (reader.fieldnames or [])]
        if missing:
            raise BinError(f"{path.name} in the codex clone has no {', '.join(missing)} column; update the clone")
        return [{k: (v or "").strip() for k, v in r.items() if k} for r in reader]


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
        if not r["bin_name"] or not r["record_size"].isdigit():
            continue          # a loader with no file of its own
        try:
            step = float(r["load_step"])
        except ValueError:
            step = 0.0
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
            raise BinError(f"fields.tsv in the codex clone has a row that isn't readable: {r}") from None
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
        table = max(fits, key=lambda t: t.load_step)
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


def value(f: Field, rec: bytes) -> int | str | bytes:
    """The field's stored value: an int for numbers, bits, indexes and ids, text for text and codes, raw bytes for
    a callback field."""
    if f.type_id == _BIT:
        return rec[f.offset + (f.length >> 3)] >> (f.length & 7) & 1 if f.offset + (f.length >> 3) < len(rec) else 0
    if f.type_id in _TEXT or f.type_id == _KEY_TEXT:
        return _text(rec[f.offset: f.offset + width(f)])
    if f.type_id in _CODES:
        return code_text(rec[f.offset: f.offset + width(f)])
    if f.type_id in _CALLBACKS and not (f.is_calc or f.is_param):
        return rec[f.offset: f.offset + 4]
    return _int(rec, f.offset, width(f), signed=f.type.startswith("i") or f.is_param)


def is_empty(f: Field, v: int | str | bytes) -> bool:
    """Nothing stored: 0, empty text, or -1 in a link or formula field."""
    if f.type_id in _CODE_LINKS or f.type_id in _NAME_LINKS or f.is_calc:
        return v == (1 << 8 * width(f)) - 1
    return not v if not isinstance(v, bytes) else not any(v)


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


def render(f: Field, v: int | str | bytes, links: Links | None) -> str:
    """The value as a reader wants it: text quoted, links with their target, special values named."""
    if isinstance(v, bytes):
        return f"raw {v.hex(' ')} (written by {f.link or 'a callback'}; not decoded)"
    if isinstance(v, str):
        return repr(v)
    if f.is_calc:
        buffer = f.link[5:-1]
        return "none" if is_empty(f, v) else f"formula at byte {v:,} of {buffer}.bin (bytecode not decoded)"
    if f.type_id == _STRKEY:
        return f"string id {v}"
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
        codes = links.codes(target) if links else "not looked up"
        if isinstance(codes, str):
            return f"{v} (index in {f.link}; {codes})"
        if v < len(codes):
            return f"{v} = {codes[v]!r}"
        return f"{v} (index in {f.link}, past its {len(codes):,} rows)"
    if f.type_id in _INTS and not f.type.startswith("i") and width(f) > 1 and v == (1 << 8 * width(f)) - 1:
        return f"{v} (-1)"
    return str(v)
