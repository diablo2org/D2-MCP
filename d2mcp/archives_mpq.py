"""
MPQ archives as Diablo II uses them (format version 1, 32-byte header): a reader and a small writer.

Reading covers the hash and block tables, name lookup with locales, the `(listfile)`, files stored whole or in
sectors, imploded files (PKWARE DCL), multi-compressed files (zlib, bzip2, PKWARE, Huffman, ADPCM mono and stereo:
see archives_codecs), encrypted files and those whose key is adjusted by position and size, single-unit files, and
sector checksums (skipped, not verified). A file whose name isn't known can still be read by its block number: if
it's encrypted, the key is recovered from its sector table when it has one.

Not covered: format versions 2 and up (extended tables, 64-bit offsets, HET/BET, as in later Blizzard games), LZMA
and sparse compression, patch files, signatures (not verified).

Writing makes a new archive from names and bytes: stored, zlib, bzip2 or imploded, optionally encrypted, with a
`(listfile)`. It can't modify an archive in place.

Written from the published descriptions of the format (crypt table, string hash, table and file encryption). Two
pieces follow StormLib (https://github.com/ladislav-zezula/StormLib, Copyright (c) 1999-2013 Ladislav Zezula, MIT
licence; the full notice is in archives_codecs.py): recovering an unnamed file's key from its sector table, and
the sector-table checks.
"""

from __future__ import annotations

import fnmatch
import os
import struct
from dataclasses import dataclass
from pathlib import Path

from . import archives_codecs as codecs
from .archives_codecs import CodecError

FLAG_IMPLODE = 0x00000100
FLAG_COMPRESS = 0x00000200
FLAG_ENCRYPTED = 0x00010000
FLAG_FIX_KEY = 0x00020000
FLAG_PATCH_FILE = 0x00100000
FLAG_SINGLE_UNIT = 0x01000000
FLAG_DELETE_MARKER = 0x02000000
FLAG_SECTOR_CRC = 0x04000000
FLAG_EXISTS = 0x80000000

LISTFILE = "(listfile)"
SPECIAL = (LISTFILE, "(attributes)", "(signature)")
_EMPTY, _DELETED = 0xFFFFFFFF, 0xFFFFFFFE
_M32 = 0xFFFFFFFF


class MpqError(ValueError):
    """An archive or member that can't be read; the message is fit to show."""


def _crypt_table() -> list[int]:
    seed = 0x00100001
    table = [0] * 0x500
    for i in range(0x100):
        for j in range(i, i + 0x500, 0x100):
            seed = (seed * 125 + 3) % 0x2AAAAB
            high = (seed & 0xFFFF) << 16
            seed = (seed * 125 + 3) % 0x2AAAAB
            table[j] = high | (seed & 0xFFFF)
    return table


_CRYPT = _crypt_table()
HASH_OFFSET, HASH_A, HASH_B, HASH_KEY = 0, 1, 2, 3


def hash_name(name: str, kind: int) -> int:
    """The format's string hash: case-insensitive for ASCII letters only, / and \\ alike. Names are bytes in the
    system code page; here Latin-1."""
    a, b = 0x7FED7FED, 0xEEEEEEEE
    base = kind << 8
    for ch in name.replace("/", "\\").encode("latin-1", "replace").upper():
        a = (_CRYPT[base + ch] ^ (a + b)) & _M32
        b = (ch + a + b + (b << 5) + 3) & _M32
    return a


def decrypt(data: bytes, key: int) -> bytes:
    n = len(data) // 4
    out = []
    seed = 0xEEEEEEEE
    crypt = _CRYPT
    for v in struct.unpack_from(f"<{n}I", data):
        seed = (seed + crypt[0x400 + (key & 0xFF)]) & _M32
        d = v ^ ((key + seed) & _M32)
        key = (((~key << 21) + 0x11111111) | (key >> 11)) & _M32
        seed = (d + seed + (seed << 5) + 3) & _M32
        out.append(d)
    return struct.pack(f"<{n}I", *out) + data[n * 4:]


def encrypt(data: bytes, key: int) -> bytes:
    n = len(data) // 4
    out = []
    seed = 0xEEEEEEEE
    crypt = _CRYPT
    for d in struct.unpack_from(f"<{n}I", data):
        seed = (seed + crypt[0x400 + (key & 0xFF)]) & _M32
        out.append(d ^ ((key + seed) & _M32))
        key = (((~key << 21) + 0x11111111) | (key >> 11)) & _M32
        seed = (d + seed + (seed << 5) + 3) & _M32
    return struct.pack(f"<{n}I", *out) + data[n * 4:]


def file_key(name: str, offset: int, size: int, flags: int) -> int:
    """The key a file is encrypted with: the hash of its name without folders, adjusted if the flag says so."""
    key = hash_name(name.replace("/", "\\").rsplit("\\", 1)[-1], HASH_KEY)
    if flags & FLAG_FIX_KEY:
        key = ((key + offset) ^ size) & _M32
    return key


def _key_from_sector_table(first_two: bytes, expect_first: int, packed_size: int) -> int | None:
    """Recover (file key - 1) from the encrypted start of a sector table, whose first entry is known: the size of
    the table itself."""
    if len(first_two) < 8:
        return None
    e0, _e1 = struct.unpack("<II", first_two[:8])
    target = e0 ^ expect_first             # = key + seed, where seed = 0xEEEEEEEE + crypt[0x400 + low byte of key]
    for low in range(0x100):
        key = (target - 0xEEEEEEEE - _CRYPT[0x400 + low]) & _M32
        if key & 0xFF != low:
            continue
        d0, d1 = struct.unpack("<II", decrypt(first_two[:8], key))
        if d0 == expect_first and d0 <= d1 <= packed_size:
            return key
    return None


@dataclass
class Member:
    block: int
    offset: int
    packed_size: int
    size: int
    flags: int
    locale: int = 0
    name: str | None = None

    @property
    def label(self) -> str:
        return self.name or unnamed(self.block)

    @property
    def storage(self) -> str:
        f = self.flags
        parts = []
        if f & FLAG_IMPLODE:
            parts.append("imploded")
        if f & FLAG_COMPRESS:
            parts.append("compressed")
        if not f & (FLAG_IMPLODE | FLAG_COMPRESS):
            parts.append("stored")
        if f & FLAG_ENCRYPTED:
            parts.append("encrypted+keyfix" if f & FLAG_FIX_KEY else "encrypted")
        if f & FLAG_SINGLE_UNIT:
            parts.append("single-unit")
        if f & FLAG_SECTOR_CRC:
            parts.append("sector-crc")
        if f & FLAG_DELETE_MARKER:
            parts.append("delete-marker")
        if f & FLAG_PATCH_FILE:
            parts.append("patch-file")
        return " ".join(parts)


def unnamed(block: int) -> str:
    return f"File{block:08d}.xxx"


def _block_of_unnamed(name: str) -> int | None:
    low = name.lower()
    if len(low) == 16 and low.startswith("file") and low.endswith(".xxx") and low[4:12].isdigit():
        return int(low[4:12])
    return None


def norm(name: str) -> str:
    return name.replace("/", "\\").strip().lower()


def parse_listfile(data: bytes) -> list[str]:
    names = []
    for line in data.decode("latin-1").replace(";", "\n").splitlines():
        line = line.strip()
        if line:
            names.append(line)
    return names


class MpqArchive:
    """One archive, open for reading. Use as a context manager, or call close()."""

    def __init__(self, path: str | os.PathLike):
        self.path = Path(path)
        self.f = open(self.path, "rb")
        try:
            self._read_tables()
        except Exception:
            self.f.close()
            raise
        self.listfile_source: str | None = None
        self._named = False

    def __enter__(self) -> "MpqArchive":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        self.f.close()

    # ------------------------------------------------------------------ tables

    def _read_tables(self) -> None:
        f = self.f
        total = f.seek(0, 2)
        base = 0
        while True:
            if base + 32 > total:
                raise MpqError("not an MPQ archive: no MPQ header found")
            f.seek(base)
            head = f.read(32)
            if head[:4] == b"MPQ\x1a":
                break
            if head[:4] == b"MPQ\x1b":
                raise MpqError("an MPQ with a user-data header (a later game's archive); only the Diablo II format "
                               "is read")
            base += 512
        header_size, archive_size, version, shift, hash_pos, block_pos, hash_count, block_count = \
            struct.unpack_from("<IIHHIIII", head, 4)
        if version != 0:
            raise MpqError(f"MPQ format version {version + 1}: only version 1 (the Diablo II era format) is read")
        if shift > 16 or hash_count > 1 << 24 or block_count > 1 << 24:
            raise MpqError("MPQ header has implausible values")
        self.base, self.file_size = base, total
        self.header_size, self.archive_size, self.format_version = header_size, archive_size, version + 1
        self.sector_size = 512 << shift
        self.hash_count, self.block_count = hash_count, block_count
        f.seek(base + hash_pos)
        raw = f.read(hash_count * 16)
        if len(raw) < hash_count * 16:
            raise MpqError("MPQ hash table runs past the end of the file")
        raw = decrypt(raw, hash_name("(hash table)", HASH_KEY))
        self.hashes = [struct.unpack_from("<IIHHI", raw, i * 16) for i in range(hash_count)]
        f.seek(base + block_pos)
        raw = f.read(block_count * 16)
        if len(raw) < block_count * 16:
            raise MpqError("MPQ block table runs past the end of the file")
        raw = decrypt(raw, hash_name("(block table)", HASH_KEY))
        self.blocks = [struct.unpack_from("<IIII", raw, i * 16) for i in range(block_count)]
        # Every file the hash table points at, in hash table order (one block may be listed under several locales).
        self.members: list[Member] = []
        self._by_slot: dict[int, Member] = {}
        for slot, (_a, _b, locale, _platform, block) in enumerate(self.hashes):
            if block in (_EMPTY, _DELETED) or block >= block_count:
                continue
            offset, packed, size, flags = self.blocks[block]
            if not flags & FLAG_EXISTS:
                continue
            m = Member(block, offset, packed, size, flags, locale)
            self.members.append(m)
            self._by_slot[slot] = m

    # ------------------------------------------------------------------ names

    def _slots(self, name: str) -> list[int]:
        n = self.hash_count
        if not n:
            return []
        a, b = hash_name(name, HASH_A), hash_name(name, HASH_B)
        i = hash_name(name, HASH_OFFSET) % n
        found = []
        for _ in range(n):
            ha, hb, _locale, _platform, block = self.hashes[i]
            if block == _EMPTY:
                break
            if ha == a and hb == b and block != _DELETED:
                found.append(i)
            i = (i + 1) % n
        return found

    def find(self, name: str, locale: int | None = None) -> Member | None:
        """The member with this name: the neutral-locale one unless another locale is asked for. A name like
        File00000012.xxx (as unnamed members are listed) finds block 12."""
        best = None
        for slot in self._slots(name):
            m = self._by_slot.get(slot)
            if m is None:
                continue
            if m.name is None:
                m.name = name.replace("/", "\\")
            if (locale is None and m.locale == 0) or m.locale == locale:
                return m
            best = best or m
        if best is None or locale is not None:
            block = _block_of_unnamed(name.strip())
            if block is not None:
                for m in self.members:
                    if m.block == block:
                        return m
            if locale is not None:
                return None
        return best

    def apply_names(self, names) -> int:
        """Try names against the hash table; returns how many members got a name by it."""
        hits = 0
        for name in names:
            for slot in self._slots(name):
                m = self._by_slot.get(slot)
                if m is not None and m.name is None:
                    m.name = name.replace("/", "\\")
                    hits += 1
        return hits

    def load_names(self, external: str | os.PathLike | None = None) -> None:
        """Name the members from the archive's own (listfile), then from an external list of names if given."""
        if not self._named:
            self._named = True
            self.apply_names(SPECIAL)
            m = self.find(LISTFILE)
            if m is not None:
                try:
                    self.apply_names(parse_listfile(self.read(m)))
                    self.listfile_source = "the archive's (listfile)"
                except (MpqError, CodecError):
                    self.listfile_source = None
        if external:
            names = parse_listfile(Path(external).read_bytes())
            self.apply_names(names)
            self.listfile_source = (f"{self.listfile_source} and {Path(external).name}" if self.listfile_source
                                    else Path(external).name)

    def match(self, pattern: str | None) -> list[Member]:
        """Named members matching a pattern (shell wildcards, or a plain piece of the name), then, with no pattern,
        the unnamed ones. Case is ignored, / and \\ are alike."""
        out = []
        if pattern:
            p = norm(pattern)
            wild = any(ch in p for ch in "*?[")
            for m in self.members:
                name = (m.name or unnamed(m.block)).lower()
                if fnmatch.fnmatchcase(name, p) if wild else p in name:
                    out.append(m)
        else:
            out = list(self.members)
        out.sort(key=lambda m: (m.name is None, (m.name or "").lower(), m.block))
        return out

    # ------------------------------------------------------------------ reading

    def _raw(self, offset: int, n: int) -> bytes:
        self.f.seek(self.base + offset)
        data = self.f.read(n)
        if len(data) < n:
            raise MpqError("member data runs past the end of the archive")
        return data

    def read(self, member: Member | str, max_bytes: int | None = None) -> bytes:
        """The member's bytes, unpacked. max_bytes: stop after the sector that reaches it (the result may be longer)."""
        if isinstance(member, str):
            found = self.find(member)
            if found is None:
                raise MpqError(f"no member named {member}")
            member = found
        m = member
        if m.flags & FLAG_PATCH_FILE:
            raise MpqError("patch files (incremental patches of later games) aren't supported")
        if m.flags & FLAG_DELETE_MARKER or m.size == 0:
            return b""
        compressed = bool(m.flags & (FLAG_IMPLODE | FLAG_COMPRESS))
        key = None
        if m.flags & FLAG_ENCRYPTED:
            if m.name and _block_of_unnamed(m.name) is None:
                key = file_key(m.name, m.offset, m.size, m.flags)

        def unpack(chunk: bytes, want: int) -> bytes:
            if not compressed or len(chunk) >= want:
                return chunk[:want]
            if m.flags & FLAG_COMPRESS:
                data = codecs.decompress(chunk, want)
            else:
                data = codecs.explode(chunk)
            if len(data) != want:
                raise MpqError(f"a sector unpacked to {len(data)} bytes, expected {want}")
            return data

        if m.flags & FLAG_SINGLE_UNIT:
            chunk = self._raw(m.offset, m.packed_size)
            if m.flags & FLAG_ENCRYPTED:
                if key is None:
                    raise MpqError("encrypted and its name isn't known, so it can't be decrypted")
                chunk = decrypt(chunk, key)
            return unpack(chunk, m.size)

        sector = self.sector_size
        count = (m.size + sector - 1) // sector
        if not compressed:
            if m.flags & FLAG_ENCRYPTED and key is None:
                raise MpqError("encrypted and its name isn't known, so it can't be decrypted")
            out = bytearray()
            for i in range(count):
                want = min(sector, m.size - i * sector)
                chunk = self._raw(m.offset + i * sector, want)
                out += decrypt(chunk, (key + i) & _M32) if key is not None else chunk
                if max_bytes is not None and len(out) >= max_bytes:
                    break
            return bytes(out)

        entries = count + 1 + (1 if m.flags & FLAG_SECTOR_CRC else 0)
        table = self._raw(m.offset, min(entries * 4, m.packed_size) if m.packed_size >= (count + 1) * 4 else entries * 4)
        if m.flags & FLAG_ENCRYPTED:
            if key is None:
                for first in (entries * 4, (count + 1) * 4, (count + 2) * 4):
                    found = _key_from_sector_table(table, first, m.packed_size)
                    if found is not None:
                        key = (found + 1) & _M32
                        break
                if key is None:
                    raise MpqError("encrypted and its name isn't known, and the key couldn't be recovered")
            table = decrypt(table, (key - 1) & _M32)
        offsets = struct.unpack_from(f"<{count + 1}I", table)
        if offsets[0] not in ((count + 1) * 4, (count + 2) * 4) or any(a > b for a, b in zip(offsets, offsets[1:])) \
                or offsets[-1] > max(m.packed_size, offsets[0]):
            raise MpqError("the sector table is not valid" + (" (wrong name for an encrypted member?)"
                                                              if m.flags & FLAG_ENCRYPTED else ""))
        out = bytearray()
        for i in range(count):
            want = min(sector, m.size - i * sector)
            chunk = self._raw(m.offset + offsets[i], offsets[i + 1] - offsets[i])
            if key is not None:
                chunk = decrypt(chunk, (key + i) & _M32)
            out += unpack(chunk, want)
            if max_bytes is not None and len(out) >= max_bytes:
                break
        return bytes(out)

    def sector_methods(self, m: Member) -> dict[str, int]:
        """How each sector of a member is packed, counted by method, without unpacking: 'stored', 'imploded', or
        the multi-compression methods such as 'zlib' or 'huffman+adpcm-mono'. Empty if it can't be told."""
        if m.size == 0 or m.flags & (FLAG_DELETE_MARKER | FLAG_PATCH_FILE):
            return {}
        if not m.flags & (FLAG_IMPLODE | FLAG_COMPRESS):
            return {"stored": (m.size + self.sector_size - 1) // self.sector_size}
        key = None
        if m.flags & FLAG_ENCRYPTED:
            if not m.name:
                return {}
            key = file_key(m.name, m.offset, m.size, m.flags)
        counts: dict[str, int] = {}

        def note(chunk_len: int, want: int, first: bytes, k: int | None) -> None:
            if chunk_len >= want:
                method = "stored"
            elif m.flags & FLAG_IMPLODE and not m.flags & FLAG_COMPRESS:
                method = "imploded"
            else:
                if k is not None:
                    first = decrypt(first, k)
                method = codecs.mask_names(first[0])
            counts[method] = counts.get(method, 0) + 1

        if m.flags & FLAG_SINGLE_UNIT:
            note(m.packed_size, m.size, self._raw(m.offset, min(4, m.packed_size)), key)
            return counts
        sector = self.sector_size
        count = (m.size + sector - 1) // sector
        table = self._raw(m.offset, (count + 1) * 4)
        if key is not None:
            table = decrypt(table, (key - 1) & _M32)
        offsets = struct.unpack(f"<{count + 1}I", table)
        if any(a > b for a, b in zip(offsets, offsets[1:])) or offsets[-1] > m.packed_size:
            return {}
        for i in range(count):
            n = offsets[i + 1] - offsets[i]
            note(n, min(sector, m.size - i * sector), self._raw(m.offset + offsets[i], min(4, n)) if n else b"\0",
                 None if key is None else (key + i) & _M32)
        return counts


# ----------------------------------------------------------------------
# Writing
# ----------------------------------------------------------------------

COMPRESSIONS = {"store": 0, "zlib": codecs.MASK_ZLIB, "bzip2": codecs.MASK_BZIP2, "pkware": codecs.MASK_PKWARE,
                "implode": -1}


def write_mpq(path: str | os.PathLike, files: dict[str, bytes], compression: str = "zlib", encrypt_files: bool = False,
              sector_shift: int = 3, listfile: bool = True, single_unit: bool = False) -> None:
    """Write a new version 1 archive holding `files` (member name -> bytes).

    compression: 'zlib', 'bzip2' or 'pkware' (multi-compressed sectors), 'implode' (the older whole-file PKWARE
    flag), or 'store'. encrypt_files: encrypt every member with its name's key, adjusted by position and size.
    A `(listfile)` naming every member is added unless listfile is False. Sectors that don't shrink are stored."""
    if compression not in COMPRESSIONS:
        raise MpqError(f"unknown compression '{compression}': one of {', '.join(COMPRESSIONS)}")
    mask = COMPRESSIONS[compression]
    files = {name.replace("/", "\\").strip("\\"): data for name, data in files.items()}
    seen: dict[str, str] = {}
    for name in files:
        if not name or name.lower() in seen:
            raise MpqError(f"member name is empty or used twice (names ignore case): {name!r}")
        seen[name.lower()] = name
        try:
            name.encode("latin-1")
        except UnicodeEncodeError:
            raise MpqError(f"member name has characters outside Latin-1: {name!r}") from None
    if listfile and LISTFILE not in seen:
        files[LISTFILE] = "".join(n + "\r\n" for n in files).encode("latin-1")
    sector = 512 << sector_shift
    hash_count = 16
    while hash_count < len(files) * 4 // 3 + 1:
        hash_count *= 2
    body = bytearray()
    blocks = []
    offset = 32
    for name, data in files.items():
        flags = FLAG_EXISTS
        if not data:
            blocks.append((offset, 0, 0, flags))
            continue
        if mask:
            flags |= FLAG_IMPLODE if mask == -1 else FLAG_COMPRESS
        if encrypt_files:
            flags |= FLAG_ENCRYPTED | FLAG_FIX_KEY
        if single_unit:
            flags |= FLAG_SINGLE_UNIT
        key = file_key(name, offset, len(data), flags) if encrypt_files else None

        def pack(chunk: bytes) -> bytes:
            if not mask:
                return chunk
            packed = codecs.implode(chunk) if mask == -1 else codecs.compress(chunk, mask)
            return packed if len(packed) < len(chunk) else chunk

        if single_unit:
            stored = pack(data)
            if key is not None:
                stored = encrypt(stored, key)
        elif not mask:
            parts = [data[i:i + sector] for i in range(0, len(data), sector)]
            stored = b"".join(encrypt(p, (key + i) & _M32) if key is not None else p for i, p in enumerate(parts))
        else:
            parts = [pack(data[i:i + sector]) for i in range(0, len(data), sector)]
            table = [(len(parts) + 1) * 4]
            for p in parts:
                table.append(table[-1] + len(p))
            head = struct.pack(f"<{len(table)}I", *table)
            if key is not None:
                head = encrypt(head, (key - 1) & _M32)
                parts = [encrypt(p, (key + i) & _M32) for i, p in enumerate(parts)]
            stored = head + b"".join(parts)
        blocks.append((offset, len(stored), len(data), flags))
        body += stored
        offset += len(stored)
    hashes = [(_M32, _M32, 0xFFFF, 0xFFFF, _EMPTY)] * hash_count
    for block, name in enumerate(files):
        i = hash_name(name, HASH_OFFSET) % hash_count
        while hashes[i][4] != _EMPTY:
            i = (i + 1) % hash_count
        hashes[i] = (hash_name(name, HASH_A), hash_name(name, HASH_B), 0, 0, block)
    hash_table = encrypt(b"".join(struct.pack("<IIHHI", *h) for h in hashes), hash_name("(hash table)", HASH_KEY))
    block_table = encrypt(b"".join(struct.pack("<IIII", *b) for b in blocks), hash_name("(block table)", HASH_KEY))
    hash_pos = offset
    block_pos = hash_pos + len(hash_table)
    total = block_pos + len(block_table)
    if total > 0xFFFFFFFF:
        raise MpqError("too big for a version 1 archive (4 GiB)")
    header = b"MPQ\x1a" + struct.pack("<IIHHIIII", 32, total, 0, sector_shift, hash_pos, block_pos, hash_count,
                                      len(blocks))
    with open(path, "wb") as f:
        f.write(header)
        f.write(body)
        f.write(hash_table)
        f.write(block_table)
