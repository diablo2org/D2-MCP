"""
Diablo II string tables (.tbl: string.tbl, expansionstring.tbl, patchstring.tbl) and Diablo II: Resurrected's JSON
string files: read, look up as the game does, and convert .tbl to JSON and back.

The .tbl layout, all little-endian:

    header (21 bytes)   u16 crc, u16 string count, u32 hash table size, u8 version, u32 offset of the string data,
                        u32 most slots a lookup may try, u32 file size
    index (2 x count)   for string number i, the hash table slot that holds it
    hash table (17 x)   u8 used, u16 string number, u32 hash of the key, u32 key offset, u32 text offset,
                        u16 text length including its closing 0
    string data         key, 0, text, 0 for each string, in string-number order

The crc is CRC-16/CCITT (polynomial 0x1021, start 0xFFFF) over the string data; the game refuses a table whose crc
is wrong. A key is found by hashing it, then trying slots one after another from there (wrapping), up to the limit
in the header; keys compare by exact bytes. A table built here places strings in number order, as Blizzard's own
files turn out to be laid out, so a table parsed and rebuilt with the same hash size and limit is the same file.

Text is UTF-8 (colour codes are the character U+00FF followed by 'c' and a colour character).
"""

from __future__ import annotations

import binascii
import json
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

HEADER = struct.Struct("<HHIBIII")
NODE = struct.Struct("<BHIIIH")
MAX_STRINGS = 0xFFFF

# The game's numbering: a string's number is its place in its file plus the file's base.
BASES = {"string": 0, "patchstring": 10000, "expansionstring": 20000}
# Where the game looks for a key, first match wins.
KEY_ORDER = ("patchstring", "expansionstring", "string")
JSON_FORMAT = "d2-string-table"


class TblError(ValueError):
    """A string table that can't be read or written; the message is fit to show."""


def key_hash(key: bytes) -> int:
    """The hash before it's reduced to a slot. Bytes count as signed, as in the game."""
    h = 0
    for c in key:
        h = ((h << 4) + (c - 256 if c > 127 else c)) & 0xFFFFFFFF
        top = h & 0xF0000000
        if top:
            h = (h & 0x0FFFFFFF) ^ (top >> 24)
    return h


def crc16(data: bytes) -> int:
    return binascii.crc_hqx(data, 0xFFFF)


def next_prime_after(n: int) -> int:
    n += 1
    while n < 4 or any(n % d == 0 for d in range(2, int(n ** 0.5) + 1)):
        if n in (2, 3):
            break
        n += 1
    return n


@dataclass
class StringTable:
    entries: list[tuple[bytes, bytes]]            # (key, text) by string number
    version: int = 1
    hash_size: int = 0
    max_tries: int = 0
    crc: int = 0
    crc_ok: bool = True
    notes: list[str] = field(default_factory=list)
    _slots: list[int] | None = None               # hash table: string number or -1

    def slots(self) -> list[int]:
        if self._slots is None:
            self._slots, _tries = _place(self.entries, self.hash_size or next_prime_after(len(self.entries)))
        return self._slots

    def find(self, key: bytes) -> int | None:
        """The number of the string the game finds for this key in this table, or None."""
        slots = self.slots()
        size = len(slots)
        if not size:
            return None
        at = key_hash(key) % size
        for _ in range(min(self.max_tries or size, size)):
            n = slots[at]
            if n >= 0 and self.entries[n][0] == key:
                return n
            at = (at + 1) % size
        return None


def _place(entries, hash_size: int) -> tuple[list[int], int]:
    """Put the strings in the hash table in number order; returns the table and the most slots any key needed."""
    if hash_size < len(entries):
        raise TblError(f"hash table of {hash_size} can't hold {len(entries)} strings")
    slots = [-1] * hash_size
    most = 0
    for n, (key, _text) in enumerate(entries):
        at = key_hash(key) % hash_size
        tries = 1
        while slots[at] != -1:
            at = (at + 1) % hash_size
            tries += 1
        slots[at] = n
        most = max(most, tries)
    return slots, most


def parse_tbl(data: bytes) -> StringTable:
    if len(data) < HEADER.size:
        raise TblError("too short to be a string table")
    crc, count, hash_size, version, start, max_tries, end = HEADER.unpack_from(data)
    nodes_at = HEADER.size + 2 * count
    if hash_size > 1 << 24 or nodes_at + NODE.size * hash_size > len(data) or not start <= end <= len(data) \
            or start < nodes_at + NODE.size * hash_size:
        raise TblError("not a string table (the header doesn't fit the file)")
    index = struct.unpack_from(f"<{count}H", data, HEADER.size)
    table = StringTable([], version, hash_size, max_tries, crc)
    table.crc_ok = crc16(data[start:end]) == crc
    if not table.crc_ok:
        table.notes.append("the crc in the header doesn't match the string data")
    if end != len(data):
        table.notes.append(f"the header says {end} bytes, the file has {len(data)}")
    slots = [-1] * hash_size
    for n, slot in enumerate(index):
        if slot >= hash_size:
            raise TblError(f"string {n} points at slot {slot}, outside the hash table")
        used, _number, _hash, key_at, text_at, text_len = NODE.unpack_from(data, nodes_at + NODE.size * slot)
        if not used:
            table.notes.append(f"string {n} points at an unused slot")
        if not (key_at < len(data) and text_at + text_len <= len(data)):
            raise TblError(f"string {n} lies outside the file")
        key_end = data.find(b"\0", key_at)
        key = data[key_at:key_end if key_end >= 0 else len(data)]
        text = data[text_at:text_at + text_len]
        text = text[:text.find(b"\0")] if b"\0" in text else text
        table.entries.append((key, text))
        slots[slot] = n
    table._slots = slots
    return table


def build_tbl(entries, hash_size: int | None = None, max_tries: int | None = None, version: int = 1) -> bytes:
    """A .tbl file for (key, text) pairs in string-number order. hash_size: default the next prime above the
    count. max_tries: raised to what the placement needs if given too low; default exactly that."""
    entries = list(entries)
    count = len(entries)
    if count > MAX_STRINGS:
        raise TblError(f"{count} strings: a table holds at most {MAX_STRINGS}")
    for n, (key, text) in enumerate(entries):
        if b"\0" in key or b"\0" in text:
            raise TblError(f"string {n} has a 0 byte in its key or text")
        if len(text) + 1 > 0xFFFF:
            raise TblError(f"string {n} is longer than 65,534 bytes")
    if hash_size is None or hash_size < count:
        hash_size = next_prime_after(count)
    slots, needed = _place(entries, hash_size)
    max_tries = max(max_tries or 0, needed)
    start = HEADER.size + 2 * count + NODE.size * hash_size
    strings = bytearray()
    where = []
    for key, text in entries:
        key_at = start + len(strings)
        strings += key + b"\0"
        where.append((key_at, start + len(strings), len(text) + 1))
        strings += text + b"\0"
    slot_of = [0] * count
    nodes = bytearray(NODE.size * hash_size)
    for slot, n in enumerate(slots):
        if n < 0:
            continue
        slot_of[n] = slot
        key_at, text_at, text_len = where[n]
        NODE.pack_into(nodes, NODE.size * slot, 1, n, key_hash(entries[n][0]) % hash_size, key_at, text_at, text_len)
    header = HEADER.pack(crc16(bytes(strings)), count, hash_size, version, start, max_tries, start + len(strings))
    return header + struct.pack(f"<{count}H", *slot_of) + bytes(nodes) + bytes(strings)


# ----------------------------------------------------------------------
# JSON
# ----------------------------------------------------------------------


def _text_field(entry: dict, name: str, raw: bytes) -> None:
    try:
        entry[name] = raw.decode("utf-8")
    except UnicodeDecodeError:
        entry[name + "_hex"] = raw.hex()


def _bytes_field(entry: dict, name: str, n: int) -> bytes:
    if name + "_hex" in entry:
        try:
            return bytes.fromhex(entry[name + "_hex"])
        except (ValueError, TypeError):
            raise TblError(f"entry {n}: {name}_hex isn't hex") from None
    value = entry.get(name)
    if not isinstance(value, str):
        raise TblError(f"entry {n}: '{name}' must be a string")
    return value.encode("utf-8")


def table_to_json(table: StringTable) -> str:
    """One entry per line, in string-number order. Text that isn't UTF-8 is kept as text_hex."""
    lines = []
    for key, text in table.entries:
        entry: dict = {}
        _text_field(entry, "key", key)
        _text_field(entry, "text", text)
        lines.append("  " + json.dumps(entry, ensure_ascii=False))
    head = {"format": JSON_FORMAT, "version": table.version, "hash_size": table.hash_size,
            "max_tries": table.max_tries}
    return ("{\n" + "".join(f" {json.dumps(k)}: {json.dumps(v)},\n" for k, v in head.items())
            + ' "entries": [\n' + ",\n".join(lines) + "\n ]\n}\n")


def json_to_table(text: str) -> StringTable:
    """From table_to_json's layout, or a bare list of {"key", "text"} entries. hash_size and max_tries are optional."""
    try:
        doc = json.loads(text)
    except ValueError as e:
        raise TblError(f"not valid JSON: {e}") from None
    if isinstance(doc, list):
        doc = {"entries": doc}
    if not isinstance(doc, dict) or not isinstance(doc.get("entries"), list):
        raise TblError('expected {"entries": [{"key": ..., "text": ...}, ...]}')
    entries = []
    for n, entry in enumerate(doc["entries"]):
        if not isinstance(entry, dict):
            raise TblError(f"entry {n} isn't an object")
        entries.append((_bytes_field(entry, "key", n), _bytes_field(entry, "text", n)))

    def number(name: str, default: int) -> int:
        value = doc.get(name, default)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise TblError(f"'{name}' must be a whole number")
        return value

    return StringTable(entries, number("version", 1), number("hash_size", 0), number("max_tries", 0))


def table_to_tbl(table: StringTable) -> bytes:
    return build_tbl(table.entries, table.hash_size or None, table.max_tries or None, table.version)


# ----------------------------------------------------------------------
# Diablo II: Resurrected
# ----------------------------------------------------------------------

D2R_DEFAULT_LANGUAGE = "enUS"
# The language fields of an entry, in the order the game's files give them.
D2R_LANGUAGES = ("enUS", "zhTW", "deDE", "esES", "frFR", "itIT", "koKR", "plPL", "esMX", "jaJP", "ptBR", "ruRU", "zhCN")


def parse_d2r_strings(data: bytes) -> list[dict]:
    """A Resurrected strings file: a list of {"id", "Key", "enUS", "deDE", ...}. Returns the entries that have a Key."""
    try:
        text = data.decode("utf-8-sig")
        try:
            doc = json.loads(text)
        except ValueError:
            # Some of the game's own files end their list with a comma, which the game accepts.
            doc = json.loads(re.sub(r",(\s*[\]}])", r"\1", text))
    except (ValueError, UnicodeDecodeError) as e:
        raise TblError(f"not valid JSON: {e}") from None
    if not isinstance(doc, list):
        raise TblError("not a Resurrected strings file (expected a list of entries)")
    return [e for e in doc if isinstance(e, dict) and isinstance(e.get("Key"), str)]


def is_table_json(path: Path) -> bool:
    """Whether a .json file is this module's export of a .tbl (rather than a Resurrected strings file)."""
    with open(path, "rb") as f:
        return f.read(64).lstrip(b"\xef\xbb\xbf \r\n\t").startswith(b"{")
