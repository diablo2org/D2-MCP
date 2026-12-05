"""
Follow one function across Diablo II versions.

An index of cheap, version-stable fingerprints is BUILT from your own Ghidra output (the DECOMP_DIR folder the
decomp tools read: <version>/<binary>.c, every function headed '/* ==== <addr> <name> ==== */') and kept in
<data dir>/internals/index.sqlite. Nothing in it ships with the package.

    python -m d2mcp.internals build [--decomp DIR] [--bins DIR] [--versions 1.09d,1.10,1.13c,1.14d]
    python -m d2mcp.internals names [--d2moo DIR] [--redivivus DIR]
    python -m d2mcp.internals status

Per function it records: its export ordinal(s) and export name (from the '/* 0x<rva>  <ordinal>  <name> */' comment
Ghidra puts at the top of an exported function), the strings it references, its distinctive constants, the
functions it calls (in order), the imports it calls (ordinals and API names), its length in lines, and a hash of
its decompiled code with addresses, labels and local names taken out (the same code recompiled at another
address hashes the same).
--bins is optional: a folder of the game's own binaries laid out the same way (<version>/<binary>). With it,
strings Ghidra shows as 32-character labels (s_...) are read in full from the binary, exports the dump has no
comment for are added from the PE export table, and the import table says which DLL an imported ordinal is from.

`names` joins names from source clones in the data folder (run by `build` too): D2MOO's address comments and
.def files (1.10f, with some 1.00/1.11/1.13c/1.14d addresses) and Redivivus's .cpp.map files (1.14d).

Matching (internals_match.py) is deliberately timid: see its docstring.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import struct
import sys
import time
from pathlib import Path

from . import config, decomp

INDEX_DIR = config.DATA_DIR / "internals"
INDEX_FILE = INDEX_DIR / "index.sqlite"
SCHEMA_VERSION = 5

NOT_BUILT = ("The function index isn't built. Build it from your own Ghidra output with "
             "`python -m d2mcp.internals build` (with DECOMP_DIR set, or --decomp DIR). See docs/internals.md.")

# The versions the source clones use, as the dump folders name them.
VERSION_ALIASES = {"1.10f": "1.10", "1.10": "1.10f"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS bin (version TEXT, binary TEXT, functions INTEGER, exports INTEGER, full_strings INTEGER,
    lo INTEGER, hi INTEGER, PRIMARY KEY (version, binary));
CREATE TABLE IF NOT EXISTS fn (version TEXT, binary TEXT, addr INTEGER, name TEXT, table_only INTEGER,
    ordinal INTEGER, export_name TEXT, lines INTEGER, strs TEXT, consts TEXT, imports TEXT, callees TEXT, shape TEXT,
    PRIMARY KEY (version, binary, addr));
CREATE TABLE IF NOT EXISTS imp (version TEXT, binary TEXT, ordinal INTEGER, dll TEXT);
CREATE INDEX IF NOT EXISTS imp_key ON imp (version, binary, ordinal);
CREATE TABLE IF NOT EXISTS exp (version TEXT, binary TEXT, ordinal INTEGER, addr INTEGER, name TEXT,
    PRIMARY KEY (version, binary, ordinal));
CREATE TABLE IF NOT EXISTS names (version TEXT, module TEXT, addr INTEGER, ordinal INTEGER, name TEXT, source TEXT);
CREATE INDEX IF NOT EXISTS names_name ON names (name COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS names_addr ON names (version, addr);
CREATE INDEX IF NOT EXISTS names_ord ON names (version, module, ordinal);
CREATE TABLE IF NOT EXISTS map (from_v TEXT, to_v TEXT, from_bin TEXT, from_addr INTEGER, to_bin TEXT,
    to_addr INTEGER, confidence TEXT, evidence TEXT, PRIMARY KEY (from_v, to_v, from_bin, from_addr));
CREATE TABLE IF NOT EXISTS mapped (from_v TEXT, to_v TEXT, note TEXT, PRIMARY KEY (from_v, to_v));
"""


def module_of(binary: str) -> str:
    """'D2Common.dll' -> 'd2common': how binaries and source modules are compared."""
    return binary.lower().rsplit(".", 1)[0] if "." in binary else binary.lower()


def connect(create: bool = False) -> sqlite3.Connection | None:
    """The index, or None when it hasn't been built (or was built by an older layout)."""
    if not INDEX_FILE.is_file():
        if not create:
            return None
        INDEX_DIR.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(INDEX_FILE)
    if create:
        row = None
        try:
            row = db.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
        except sqlite3.Error:
            pass
        if row and row[0] != str(SCHEMA_VERSION):
            for t in ("meta", "bin", "fn", "exp", "imp", "names", "map", "mapped"):
                db.execute(f"DROP TABLE IF EXISTS {t}")
        db.executescript(_SCHEMA)
        db.execute("INSERT OR REPLACE INTO meta VALUES ('schema', ?)", (str(SCHEMA_VERSION),))
        return db
    try:
        row = db.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
        if not row or row[0] != str(SCHEMA_VERSION) or not db.execute("SELECT 1 FROM bin LIMIT 1").fetchone():
            db.close()
            return None
    except sqlite3.Error:
        db.close()
        return None
    return db


# ----------------------------------------------------------------------
# PE files: export table and strings (documented PE/COFF format, 32-bit images)
# ----------------------------------------------------------------------


class PE:
    def __init__(self, data: bytes) -> None:
        self.data = data
        if data[:2] != b"MZ":
            raise ValueError("not a PE file")
        pe = struct.unpack_from("<I", data, 0x3C)[0]
        if data[pe : pe + 4] != b"PE\0\0":
            raise ValueError("not a PE file")
        nsect, = struct.unpack_from("<H", data, pe + 6)
        opt_size, = struct.unpack_from("<H", data, pe + 20)
        opt = pe + 24
        if struct.unpack_from("<H", data, opt)[0] != 0x10B:
            raise ValueError("not a 32-bit PE image")
        self.base, = struct.unpack_from("<I", data, opt + 28)
        self.export_rva, self.export_size = struct.unpack_from("<II", data, opt + 96)
        self.sections = []
        at = opt + opt_size
        for i in range(nsect):
            vsize, va, rsize, raw = struct.unpack_from("<IIII", data, at + i * 40 + 8)
            self.sections.append((va, max(vsize, rsize), raw, rsize))

    def offset(self, rva: int) -> int | None:
        for va, size, raw, rsize in self.sections:
            if va <= rva < va + size:
                off = rva - va
                return raw + off if off < rsize else None
        return None

    def exports(self) -> dict[int, tuple[int, str | None]]:
        """address -> (ordinal, name or None) for exports that aren't forwarders."""
        off = self.offset(self.export_rva) if self.export_rva else None
        if off is None:
            return {}
        d = self.data
        base, nfunc, nname, funcs, names, ords = struct.unpack_from("<IIIIII", d, off + 16)
        f_off, n_off, o_off = self.offset(funcs), self.offset(names), self.offset(ords)
        if f_off is None:
            return {}
        named = {}
        if n_off is not None and o_off is not None:
            for i in range(nname):
                s = self.offset(struct.unpack_from("<I", d, n_off + i * 4)[0])
                idx, = struct.unpack_from("<H", d, o_off + i * 2)
                if s is not None:
                    named[idx] = d[s : d.index(b"\0", s)].decode("latin-1")
        out: dict[int, tuple[int, str | None]] = {}
        for i in range(nfunc):
            rva, = struct.unpack_from("<I", d, f_off + i * 4)
            if not rva or self.export_rva <= rva < self.export_rva + self.export_size:
                continue  # unused slot, or a forwarder string
            out.setdefault(self.base + rva, (base + i, named.get(i)))
        return out

    def imports(self) -> list[tuple[str, int]]:
        """(dll name, ordinal) for every import by ordinal."""
        opt = struct.unpack_from("<I", self.data, 0x3C)[0] + 24
        rva, = struct.unpack_from("<I", self.data, opt + 104)
        off = self.offset(rva) if rva else None
        out: list[tuple[str, int]] = []
        d = self.data
        while off is not None and off + 20 <= len(d):
            lookup, _, _, name, first = struct.unpack_from("<IIIII", d, off)
            if not name and not first:
                break
            n_off, t_off = self.offset(name), self.offset(lookup or first)
            if n_off is not None and t_off is not None:
                dll = d[n_off : d.index(b"\0", n_off)].decode("latin-1")
                while t_off + 4 <= len(d):
                    v, = struct.unpack_from("<I", d, t_off)
                    if not v:
                        break
                    if v & 0x80000000:
                        out.append((dll, v & 0xFFFF))
                    t_off += 4
            off += 20
        return out

    def string(self, addr: int, wide: bool = False, limit: int = 400) -> str | None:
        off = self.offset(addr - self.base) if addr >= self.base else None
        if off is None:
            return None
        d = self.data
        if wide:
            end = off
            while end + 1 < len(d) and end - off < limit * 2 and (d[end] or d[end + 1]):
                end += 2
            return d[off:end].decode("utf-16-le", "replace")
        end = d.find(b"\0", off, off + limit)
        return d[off : end if end != -1 else off + limit].decode("latin-1")


# ----------------------------------------------------------------------
# Fingerprints of one decompiled function
# ----------------------------------------------------------------------

_CHAR_LIT = re.compile(r"L?'(?:\\.|[^'\\\n])+'")
_QUOTED = re.compile(r'(L?)"((?:[^"\\\n]|\\.)*)"')
_LABEL = re.compile(r"\b([su])_(\w+?)_([0-9a-f]{8})\b")
_NUM = re.compile(r"(?<![\w.])(0x[0-9a-fA-F]+|\d{4,})(?![\w.])")
_ASSERT_LINE = re.compile(r'(?:\b[su]_\w+|")\s*,\s*(?:0x[0-9a-fA-F]+|\d+)\s*[,)]')
_CALL = re.compile(r"(?<![\w.>])([A-Za-z_][\w:@?$]*)\s*\(")
_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_EXPORT_COMMENT = re.compile(r"/\*\s*((?:0x[0-9a-f]+[ \t]+\d+[ \t]*\S*\s*)+)\*/")
_EXPORT_ENTRY = re.compile(r"0x[0-9a-f]+[ \t]+(\d+)[ \t]*(\S*)")
_FUN = re.compile(r"\b(?:thunk_)?FUN_([0-9a-f]{8})\b")
_ESC = {"n": "\n", "t": "\t", "r": "\r", "0": "\0", "\\": "\\", '"': '"', "'": "'", "a": "\a", "b": "\b", "f": "\f", "v": "\v"}
_ESC_RE = re.compile(r"\\(x[0-9a-fA-F]{1,2}|.)")
_NOT_CALLS = frozenset(
    "if while for switch return sizeof do else case goto defined CONCAT11 CONCAT12 CONCAT13 CONCAT14 CONCAT21 CONCAT22 "
    "CONCAT23 CONCAT24 CONCAT31 CONCAT32 CONCAT34 CONCAT41 CONCAT42 CONCAT43 CONCAT44 CONCAT71 CONCAT62 CONCAT53 "
    "CARRY1 CARRY2 CARRY4 SCARRY1 SCARRY2 SCARRY4 SBORROW1 SBORROW2 SBORROW4 ZEXT14 ZEXT24 ZEXT48 ZEXT416 SEXT14 SEXT24 "
    "SEXT48 SEXT416 ABS ROUND POPCOUNT LZCOUNT NAN swi halt_baddata".split()
)
_PCODE = re.compile(r"(?:SUB|CONCAT|ZEXT|SEXT|CARRY|SCARRY|SBORROW)\d+$|^(?:code|func_0x[0-9a-f]+|UNRECOVERED_JUMPTABLE)$")
MIN_STRING = 4
MIN_CONST = 0x400
LABEL_CHARS = decomp.LABEL_CHARS


_SHAPE = [
    (re.compile(r'L?"(?:[^"\\\n]|\\.)*"|\b[su]_\w+_[0-9a-f]{8}\b'), "S"),
    (re.compile(r"\b(?:thunk_)?FUN_[0-9a-f]{8}\b"), "F"),
    (re.compile(r"\bOrdinal_\d+\b"), "O"),
    (re.compile(r"\b(?:switchD_[0-9a-f]+::)?[A-Za-z_]+_[0-9a-f]{8}\b"), "X"),
    (re.compile(r"\blocal_[0-9a-f]+\b|\b[a-z]+Stack_[0-9a-f]+\b|\bin_stack_[0-9a-f]+\b"), "l"),
    (re.compile(r"\b([a-z]+Var)\d+\b"), r"\1"),
    (re.compile(r"\bS\s*,\s*(?:0x[0-9a-fA-F]+|\d+)"), "S,N"),
    (re.compile(r"\s+"), " "),
]
_HEX8 = re.compile(r"\b0x([0-9a-f]{6,8})\b")


def shape(code: str, lo: int, hi: int) -> str:
    """A hash of the code with everything that moves when a binary is rebuilt taken out: addresses, Ghidra's
    labels and auto names, local names, import ordinals, the text of strings and assert line numbers."""
    for pat, to in _SHAPE[:1]:
        code = pat.sub(to, code)
    code = _HEX8.sub(lambda m: "A" if lo <= int(m[1], 16) < hi else m[0], code)
    for pat, to in _SHAPE[1:]:
        code = pat.sub(to, code)
    return hashlib.sha1(code.strip().encode("latin-1", "replace")).hexdigest()[:16]


def label_form(s: str) -> str:
    """A string roughly as Ghidra labels it: its first 32 characters, anything but letters and digits as '_'."""
    return re.sub(r"[^A-Za-z0-9]", "_", s)[:LABEL_CHARS]


LABEL_KEY_CHARS = 24


def label_key(s: str, is_label: bool = False) -> str:
    """What a full string and Ghidra's label for it have in common (Ghidra drops some whitespace, so runs of
    punctuation are folded): for comparing a dump that has full strings with one that has only labels."""
    if not is_label:
        s = re.sub(r"[^A-Za-z0-9]", "_", s[: LABEL_CHARS * 2])
    return re.sub(r"_+", "_", s).strip("_")[:LABEL_KEY_CHARS].lower()


def _unescape(s: str) -> str:
    def rep(m: re.Match) -> str:
        e = m[1]
        return chr(int(e[1:], 16)) if e[0] == "x" and len(e) > 1 else _ESC.get(e, e)
    return _ESC_RE.sub(rep, s)


def fingerprint(body: str, own_addr: int, pe: PE | None, lo: int, hi: int) -> dict:
    """strs: strings referenced (full text, or '\\0' + Ghidra's label when only the label is known);
    consts: distinctive constants; callees: addresses of the binary's own functions it refers to, in order;
    imports: other names it calls (import ordinals, API names)."""
    body = _CHAR_LIT.sub("0", body)
    strs: list[str] = []
    seen = set()

    def add(s: str) -> None:
        if s not in seen:
            seen.add(s)
            strs.append(s)

    for m in _QUOTED.finditer(body):
        s = _unescape(m[2])
        if len(s) >= MIN_STRING:
            add(s)
    for m in _LABEL.finditer(body):
        full = pe.string(int(m[3], 16), wide=m[1] == "u") if pe else None
        if full is not None and label_key(full)[:16] == label_key(m[2], True)[:16]:
            if len(full) >= MIN_STRING:
                add(full)
        elif len(m[2]) >= MIN_STRING:
            add("\0" + m[2][:LABEL_CHARS])
    # Constants, but not the line number that follows a file name in an assert, and not addresses in the image.
    consts = set()
    for line in body.split("\n"):
        if _ASSERT_LINE.search(line):
            line = _ASSERT_LINE.sub(" ", line)
        if '"' in line:
            line = _QUOTED.sub(" ", line)
        for m in _NUM.finditer(line):
            n = int(m[1], 0)
            if MIN_CONST <= n < 0xFFFF0000 and not (lo <= n < hi):
                consts.add(n)
    callees: list[int] = []
    cseen = {own_addr}
    for m in _FUN.finditer(body):
        a = int(m[1], 16)
        if a not in cseen:
            cseen.add(a)
            callees.append(a)
    imports = set()
    for m in _CALL.finditer(body):
        n = m[1]
        if n in _NOT_CALLS or _PCODE.search(n) or n.startswith(("FUN_", "thunk_FUN_", "param_", "local_", "DAT_", "PTR_")):
            continue
        if re.fullmatch(r"[a-z]{1,3}Var\d+|[a-z]+Stack_\w+|in_\w+|unaff_\w+|extraout_\w+|[a-z]{1,2}[A-Z]?\d+", n):
            continue
        imports.add(n)
    return {"strs": strs, "consts": sorted(consts), "callees": callees, "imports": sorted(imports)}


def index_binary(text: str, pe: PE | None) -> tuple[list[tuple], dict]:
    """Rows for the fn table (without version and binary), and the bin row's facts."""
    heads = list(decomp.HEADER_RE.finditer(text))
    addrs = [int(m[1], 16) for m in heads]
    exports = pe.exports() if pe else {}
    lo = hi = 0
    if addrs:
        lo = (pe.base if pe else min(addrs) & ~0xFFFF)
        hi = max(max(addrs) + 0x10000, lo + (max(v + s for v, s, _, _ in pe.sections) if pe else 0))
        if not pe:
            hi = max(addrs) + 0x400000  # data follows code; a guess that only decides which constants are addresses
    rows, labels_only, exp = [], 0, {}
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        body = text[m.end() : end]
        # Drop the signature (up to the first '{' at the start of a line), which repeats the function's own name.
        brace = body.find("\n{")
        code = body[brace:] if brace != -1 else body
        ords: list[tuple[int, str | None]] = []
        for c in _EXPORT_COMMENT.finditer(code):
            ords += [(int(o), n or None) for o, n in _EXPORT_ENTRY.findall(c[1])]
        code = _COMMENT.sub(" ", code)
        fp = fingerprint(code, addrs[i], pe, lo, hi)
        sh = shape(_CHAR_LIT.sub("0", code), lo, hi)
        own = m[2]
        fp["imports"] = [n for n in fp["imports"] if n != own]
        labels_only += sum(1 for s in fp["strs"] if s.startswith("\0"))
        if addrs[i] in exports and exports[addrs[i]][0] not in [o for o, _ in ords]:
            ords.append(exports[addrs[i]])
        for o, n in ords:
            exp.setdefault(o, (addrs[i], n))
        ordinal = min((o for o, _ in ords), default=None)
        ename = next((n for _, n in ords if n), None)
        rows.append((addrs[i], own, 1 if m[3] else 0, ordinal, ename, code.count("\n"),
                     json.dumps(fp["strs"]), json.dumps(fp["consts"]), json.dumps(fp["imports"]), json.dumps(fp["callees"]), sh))
    return rows, {"functions": len(rows), "exports": len(exp), "exp": [(o, a, n) for o, (a, n) in sorted(exp.items())],
                  "imp": sorted(set((o, d.lower()) for d, o in pe.imports())) if pe else [],
                  "full_strings": 0 if labels_only else 1, "lo": lo, "hi": hi}


def _find_bin(bins: Path | None, version: str, binary: str) -> Path | None:
    if not bins:
        return None
    folder = bins / version
    if not folder.is_dir():
        return None
    for p in folder.iterdir():
        if p.name.lower() == binary.lower() and p.is_file():
            return p
    return None


def build(decomp_dir: Path, bins: Path | None = None, versions: list[str] | None = None, log=print) -> dict:
    """Index every <version>/<binary>.c under decomp_dir (or only the versions named). Returns counts and seconds."""
    t0 = time.time()
    have = sorted((p.name for p in decomp_dir.iterdir() if p.is_dir() and decomp.VERSION_RE.fullmatch(p.name)), key=decomp._version_key)
    todo = [v for v in have if not versions or v in versions]
    missing = [v for v in (versions or []) if v not in have]
    if missing:
        raise ValueError(f"No folder for version(s) {', '.join(missing)} in {decomp_dir}. Found: {', '.join(have) or 'none'}.")
    db = connect(create=True)
    total = 0
    for v in todo:
        tv = time.time()
        db.execute("DELETE FROM fn WHERE version=?", (v,))
        db.execute("DELETE FROM bin WHERE version=?", (v,))
        db.execute("DELETE FROM exp WHERE version=?", (v,))
        db.execute("DELETE FROM imp WHERE version=?", (v,))
        db.execute("DELETE FROM map WHERE from_v=? OR to_v=?", (v, v))
        db.execute("DELETE FROM mapped WHERE from_v=? OR to_v=?", (v, v))
        n = nexp = 0
        for f in sorted(p for p in (decomp_dir / v).glob("*.c") if p.is_file()):
            binary = f.name.removesuffix(".c")
            pe = None
            path = _find_bin(bins, v, binary)
            if path:
                try:
                    pe = PE(path.read_bytes())
                except (ValueError, struct.error, OSError) as e:
                    log(f"  {v} {binary}: can't read the binary ({e}); indexed without exports")
            rows, facts = index_binary(f.read_text(encoding="latin-1"), pe)
            db.executemany("INSERT OR REPLACE INTO fn VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", [(v, binary) + r for r in rows])
            db.executemany("INSERT INTO imp VALUES (?,?,?,?)", [(v, binary) + e for e in facts["imp"]])
            db.executemany("INSERT OR REPLACE INTO exp VALUES (?,?,?,?,?)", [(v, binary) + e for e in facts["exp"]])
            db.execute("INSERT OR REPLACE INTO bin VALUES (?,?,?,?,?,?,?)",
                       (v, binary, facts["functions"], facts["exports"], facts["full_strings"], facts["lo"], facts["hi"]))
            n += facts["functions"]
            nexp += facts["exports"]
        db.commit()
        total += n
        log(f"{v}: {n} functions, {nexp} export ordinals, {time.time() - tv:.1f} s")
    db.execute("INSERT OR REPLACE INTO meta VALUES ('built', ?)", (time.strftime("%Y-%m-%d"),))
    db.commit()
    db.close()
    return {"versions": todo, "functions": total, "seconds": time.time() - t0}


# ----------------------------------------------------------------------
# Names from source clones
# ----------------------------------------------------------------------

# D2MOO: '//D2Common.0x6FDA5260 (#10916)', '//1.13c: D2Common.0x6FD5DA40', ' * 1.10: D2Lang.0x6FC145F2 OR D2Common.0x6FDC4152',
# '//1.14d: 0x00650EA0' (1.14's single executable).
_MOO_REF = re.compile(r"(?:\b([A-Za-z0-9]+)\.)?0x([0-9A-Fa-f]{8})\b(?:\s*\(#(\d+)\))?")
_MOO_VER = re.compile(r"^\W*(1\.\d\d[a-z]?)\s*:")
_MOO_COMMENT = re.compile(r"^\s*(?://|/?\*)")
_MOO_DEF = re.compile(r"^(?:[\w:<>*&\s]+?[\s*&])??((?:\w+::)*~?\w+)\s*\([^;]*$")
_DEF_LINE = re.compile(r"^\s*(\w+)(?:\s*=\s*\w+)?\s+@\s*(\d+)")
_KEYWORDS = frozenset("if while for switch return sizeof else do case static_assert defined".split())
MOO_HOME = "1.10f"


def parse_d2moo(root: Path) -> list[tuple]:
    """(version, module, addr or None, ordinal or None, name, 'D2MOO') from the address comments above function
    definitions and from the 1.10f .def files."""
    out: list[tuple] = []
    src = root / "source"
    if not src.is_dir():
        return out
    for f in sorted(src.rglob("*.cpp")):
        module = f.relative_to(src).parts[0].lower()
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").split("\n")
        except OSError:
            continue
        pending: list[tuple] = []
        for line in lines:
            if _MOO_COMMENT.match(line):
                vm = _MOO_VER.match(line)
                ver = vm[1] if vm else MOO_HOME
                if ver == "1.10":
                    ver = MOO_HOME
                refs = _MOO_REF.findall(line)
                if refs and (vm or re.match(r"^\s*(?://|\*)\s*(?:Inline OR\s+)?[A-Za-z0-9]+\.0x", line)):
                    for mod, addr, ordinal in refs:
                        if not mod and not ver.startswith("1.14"):
                            continue
                        pending.append((ver, (mod or "game").lower(), int(addr, 16), int(ordinal) if ordinal else None))
                continue
            s = line.strip()
            if not s:
                continue
            if pending:
                m = _MOO_DEF.match(s)
                if m and m[1].split("::")[-1] not in _KEYWORDS and not s.startswith(("#", "}", "return")):
                    out += [(v, mod, a, o, m[1], "D2MOO") for v, mod, a, o in pending]
                if not s.startswith(("template", "[[", "__declspec", "D2FUNC", "extern", "static", "inline")) or m:
                    pending = []
    for f in sorted(src.glob("*/definitions/*.1.10f.def")):
        module = f.name.split(".")[0].lower()
        for line in f.read_text(encoding="utf-8", errors="replace").split("\n"):
            m = _DEF_LINE.match(line)
            if m and m[1] not in ("LIBRARY", "EXPORTS"):
                out.append((MOO_HOME, module, None, int(m[2]), m[1], "D2MOO .def"))
    return out


def parse_redivivus(root: Path) -> list[tuple]:
    """(version, module, addr, None, name, 'Redivivus') from the .cpp.map files (JSON: functions[].name/.address)."""
    out: list[tuple] = []
    src = root / "Source"
    if not src.is_dir():
        return out
    for f in sorted(src.rglob("*.map")):
        try:
            data = json.loads(f.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            continue
        module = f.relative_to(src).parts[0].lower()
        for fn in data.get("functions", []) if isinstance(data, dict) else []:
            try:
                out.append(("1.14d", module, int(str(fn["address"]), 16), None, str(fn["name"]), "Redivivus"))
            except (KeyError, ValueError, TypeError):
                continue
    return out


def load_names(d2moo: Path | None = None, redivivus: Path | None = None, log=print) -> int:
    db = connect(create=True)
    rows = []
    for label, path, parse in (("D2MOO", d2moo or config.DATA_DIR / "d2moo_repo", parse_d2moo),
                               ("Redivivus", redivivus or config.DATA_DIR / "redivivus_repo", parse_redivivus)):
        if path.is_dir():
            got = parse(path)
            log(f"names: {len(got)} from {label}")
            rows += got
        else:
            log(f"names: no {label} clone at {path} (skipped)")
    db.execute("DELETE FROM names")
    db.executemany("INSERT INTO names VALUES (?,?,?,?,?,?)", rows)
    db.commit()
    db.close()
    return len(rows)


# ----------------------------------------------------------------------
# Lookups
# ----------------------------------------------------------------------


def versions(db: sqlite3.Connection) -> list[str]:
    return sorted((r[0] for r in db.execute("SELECT DISTINCT version FROM bin")), key=decomp._version_key)


def resolve_version(db: sqlite3.Connection, version: str) -> str:
    v = (version or "").strip().lstrip("vV")
    have = versions(db)
    if v in have:
        return v
    if VERSION_ALIASES.get(v) in have:
        return VERSION_ALIASES[v]
    raise ValueError(f"Version '{version}' isn't in the function index. Indexed: {', '.join(have)}.")


def resolve_binary(db: sqlite3.Connection, version: str, binary: str) -> str:
    have = [r[0] for r in db.execute("SELECT binary FROM bin WHERE version=? ORDER BY binary", (version,))]
    want = (binary or "").strip().lower().removesuffix(".c")
    for b in have:
        if want in (b.lower(), module_of(b)):
            return b
    merged = " (1.14b and later merged the DLLs into Game.exe)" if decomp._version_key(version) >= (1, 14, "") else ""
    raise ValueError(f"No binary '{binary}' indexed for {version}{merged}. Binaries: {', '.join(have)}.")


def name_versions(version: str) -> tuple[str, ...]:
    """The spellings of a version the names table may use."""
    return (version, VERSION_ALIASES[version]) if version in VERSION_ALIASES else (version,)


def ordinals_of(db: sqlite3.Connection, version: str, binary: str, addr: int) -> list[int]:
    return [r[0] for r in db.execute("SELECT ordinal FROM exp WHERE version=? AND binary=? AND addr=? ORDER BY ordinal", (version, binary, addr))]


def known_names(db: sqlite3.Connection, version: str, binary: str, addr: int) -> list[str]:
    """'Name (source)' for a function, joined by address and, in a DLL, by export ordinal."""
    vs = name_versions(version)
    q = ",".join("?" * len(vs))
    mod = module_of(binary)
    found: dict[str, list[str]] = {}
    for name, source, module in db.execute(f"SELECT name, source, module FROM names WHERE version IN ({q}) AND addr=?", (*vs, addr)):
        if module == mod or mod == "game" or module == "game":
            found.setdefault(name, []).append(source)
    for ordinal in ordinals_of(db, version, binary, addr):
        for name, source in db.execute(f"SELECT name, source FROM names WHERE version IN ({q}) AND module=? AND ordinal=? AND addr IS NULL", (*vs, mod, ordinal)):
            found.setdefault(name, []).append(source)
    return [f"{n} ({', '.join(dict.fromkeys(s))})" for n, s in found.items()]


def fn_row(db: sqlite3.Connection, version: str, binary: str, addr: int):
    return db.execute("SELECT binary, addr, name, table_only, ordinal, export_name, lines, strs, consts, imports, callees "
                      "FROM fn WHERE version=? AND binary=? AND addr=?", (version, binary, addr)).fetchone()


def size_class(lines: int) -> str:
    return "tiny" if lines < 8 else "small" if lines < 30 else "medium" if lines < 120 else "large"


def locate(db: sqlite3.Connection, what: str, version: str, binary: str | None) -> tuple[list[tuple[str, int]], str]:
    """Functions in `version` that `what` names: [(binary, address)], and a note for the reader. `what` is an
    address, '#<ordinal>' (with binary), a name from the source clones, or the dump's own name for it."""
    w = (what or "").strip()
    if not w:
        raise ValueError("Give a function name, an address, or '#<ordinal>' with a binary.")
    b = resolve_binary(db, version, binary) if binary else None
    bsql, bargs = (" AND binary=?", (b,)) if b else ("", ())
    m = re.fullmatch(r"(?:ordinal[ _]?|#)(\d+)", w, re.I)
    if m:
        if not b:
            raise ValueError("An export ordinal needs binary= (every DLL numbers its own exports).")
        rows = db.execute("SELECT binary, addr FROM exp WHERE version=? AND binary=? AND ordinal=?", (version, b, int(m[1]))).fetchall()
        if not rows:
            n, = db.execute("SELECT exports FROM bin WHERE version=? AND binary=?", (version, b)).fetchone()
            why = "the dump shows no export ordinals for it" if not n else "no exported function has that ordinal"
            return [], f"No export #{m[1]} in {version} {b}: {why}."
        return rows, ""
    h = w.lower().removeprefix("0x")
    if re.fullmatch(r"[0-9a-f]{5,8}", h) and not re.fullmatch(r"[a-z]+", h):
        a = int(h, 16)
        rows = db.execute(f"SELECT binary, addr FROM fn WHERE version=? AND addr=?{bsql}", (version, a, *bargs)).fetchall()
        if rows:
            return rows, ""
        rows = []
        for bn, lo, hi in db.execute(f"SELECT binary, lo, hi FROM bin WHERE version=?{bsql}", (version, *bargs)):
            if lo <= a < hi:
                r = db.execute("SELECT binary, addr FROM fn WHERE version=? AND binary=? AND addr<=? ORDER BY addr DESC LIMIT 1", (version, bn, a)).fetchone()
                if r:
                    rows.append(r)
        if rows:
            return rows, f"0x{a:08x} isn't the start of a function; the function that starts before it is shown."
        return [], f"No function at 0x{a:08x} in {version}{' ' + b if b else ''}."
    # A name: from the source clones for this version, then the dump's own names.
    vs = name_versions(version)
    q = ",".join("?" * len(vs))
    rows, seen = [], set()
    for mod, addr, ordinal in db.execute(f"SELECT module, addr, ordinal FROM names WHERE name=? COLLATE NOCASE AND version IN ({q})", (w, *vs)):
        if addr is not None:
            got = db.execute(f"SELECT binary, addr FROM fn WHERE version=? AND addr=?{bsql}", (version, addr, *bargs)).fetchall()
            got = [r for r in got if module_of(r[0]) in (mod, "game") or mod == "game"]
        else:
            got = [r for r in db.execute(f"SELECT binary, addr FROM exp WHERE version=? AND ordinal=?{bsql}", (version, ordinal, *bargs)) if module_of(r[0]) == mod]
        for r in got:
            if r not in seen:
                seen.add(r)
                rows.append(r)
    if rows:
        return rows, ""
    rows = db.execute(f"SELECT binary, addr FROM fn WHERE version=? AND (name=? COLLATE NOCASE OR export_name=?){bsql} LIMIT 20", (version, w, w, *bargs)).fetchall()
    return rows, ""


def name_homes(db: sqlite3.Connection, name: str) -> list[tuple[str, str, int | None, int | None]]:
    """Every (version, module, addr, ordinal) the source clones record for a name."""
    return db.execute("SELECT DISTINCT version, module, addr, ordinal FROM names WHERE name=? COLLATE NOCASE", (name.strip(),)).fetchall()


def status() -> str:
    db = connect()
    if db is None:
        return NOT_BUILT
    out = [f"Function index: {INDEX_FILE.stat().st_size / 1e6:.1f} MB"]
    for v in versions(db):
        n, e, b, full = db.execute("SELECT SUM(functions), SUM(exports), COUNT(*), MIN(full_strings) FROM bin WHERE version=?", (v,)).fetchone()
        out.append(f"{v}: {n} functions in {b} binaries, {e} export ordinals, strings {'in full' if full else 'partly as 32-character labels'}")
    for src, n in db.execute("SELECT source, COUNT(*) FROM names GROUP BY source"):
        out.append(f"names: {n} from {src}")
    db.close()
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="python -m d2mcp.internals", description="Build the cross-version function index from your own Ghidra output.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="index the decompile dumps, then join names from the source clones")
    b.add_argument("--decomp", help="folder of Ghidra output, one subfolder per version (default: DECOMP_DIR)")
    b.add_argument("--bins", help="optional folder of the game's binaries, <version>/<binary>: full strings instead of 32-character labels (default: D2MCP_BINS_DIR)")
    b.add_argument("--versions", help="comma-separated versions to (re)index; default all")
    n = sub.add_parser("names", help="re-read names from the source clones")
    for p in (b, n):
        p.add_argument("--d2moo", help="a D2MOO clone (default: <data dir>/d2moo_repo)")
        p.add_argument("--redivivus", help="a Redivivus clone (default: <data dir>/redivivus_repo)")
    sub.add_parser("status", help="what is indexed")
    a = ap.parse_args(argv)
    if a.cmd == "status":
        print(status())
        return 0
    if a.cmd == "build":
        d = Path(a.decomp).expanduser() if a.decomp else decomp.DECOMP_DIR
        if d is None or not d.is_dir():
            print("Set DECOMP_DIR or pass --decomp: a folder of Ghidra output, one subfolder per game version.", file=sys.stderr)
            return 2
        bins = a.bins or os.environ.get("D2MCP_BINS_DIR", "").strip()
        try:
            r = build(d, Path(bins).expanduser() if bins else None, [v.strip() for v in a.versions.split(",")] if a.versions else None)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
        print(f"Indexed {r['functions']} functions of {len(r['versions'])} versions in {r['seconds']:.0f} s.")
    load_names(Path(a.d2moo).expanduser() if a.d2moo else None, Path(a.redivivus).expanduser() if a.redivivus else None)
    print(f"{INDEX_FILE}: {INDEX_FILE.stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
