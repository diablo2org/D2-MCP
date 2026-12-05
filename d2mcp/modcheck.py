"""
Check a mod's data tables (the .txt files of data/global/excel): what they change from a vanilla version
(changes, table_changes) and what in them is broken (lint).

A set of tables is either a version imported into gamedata.py or a folder of .txt files on disk. The lint
rules are data: the column layout in modcheck_schema.py and the rule tables in modcheck_rules.py. The few
cells with a parser of their own in the game (treasure class picks, cube inputs and outputs, property
parameters) are checked by the functions in PARSERS here.

Used by the tools in tools_modcheck.py.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from . import gamedata as gd
from . import modcheck_rules as R
from . import table_diff
from .modcheck_schema import FIELDS

MARKER = "Expansion"  # the reader drops a line whose first cell is exactly this (case matters)
NAME_CHARS = 31  # Fog keeps the first 31 characters of a name it links by (a 32-byte buffer)
_INT = re.compile(r"-?\d+")


# ----------------------------------------------------------------------
# Table sets
# ----------------------------------------------------------------------


@dataclass
class Row:
    line: int  # line number in the file, the header being line 1
    cells: list[str]


@dataclass
class Tbl:
    name: str  # the file name as written
    columns: list[str]
    rows: list[Row]  # data rows, without 'Expansion' markers
    markers: list[int]  # line numbers of the 'Expansion' marker rows
    blank_lines: list[int]
    lf_only: bool
    col: dict[str, int] = field(default_factory=dict)  # lower-case column name -> index of its first occurrence

    def __post_init__(self):
        for i, c in enumerate(self.columns):
            self.col.setdefault(c.strip().lower(), i)

    def cell(self, row: Row, column: str) -> str:
        i = self.col.get(column)
        return row.cells[i] if i is not None and i < len(row.cells) else ""

    def label(self, row: Row) -> str:
        return next((c.strip() for c in row.cells if c.strip()), "")[:40]

    def as_table(self) -> gd.Table:
        """For table_diff, which works on gamedata's tables."""
        rows = [r.cells for r in self.rows]
        return gd.Table(self.name, self.columns, rows)


def read_table(path: Path) -> Tbl:
    data = path.read_bytes().decode("latin-1")
    lines = data.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    lf_only = bool(lines) and "\r\n" not in data
    lines = [l[:-1] if l.endswith("\r") else l for l in lines]
    columns = lines[0].split("\t") if lines else []
    rows, markers, blank = [], [], []
    for n, line in enumerate(lines[1:], start=2):
        cells = line.split("\t")
        if cells[0] == MARKER:
            markers.append(n)
        elif not line:
            blank.append(n)
        else:
            rows.append(Row(n, cells))
    return Tbl(path.name, columns, rows, markers, blank, lf_only)


def stem(file: str) -> str:
    return file.strip().lower().removesuffix(".txt")


@dataclass
class TableSet:
    label: str
    folder: Path
    files: dict[str, Path]  # lower-case stem -> file
    is_version: bool
    _cache: dict[str, Tbl] = field(default_factory=dict)

    def has(self, table: str) -> bool:
        return table in self.files

    def get(self, table: str) -> Tbl | None:
        if table not in self.files:
            return None
        if table not in self._cache:
            self._cache[table] = read_table(self.files[table])
        return self._cache[table]

    def name(self, table: str) -> str:
        return self.files[table].name


def _subfolder(p: Path, parts: tuple[str, ...]) -> Path | None:
    """p/parts[0]/parts[1]..., whatever the capitals on disk."""
    for part in parts:
        p = next((d for d in p.iterdir() if d.is_dir() and d.name.lower() == part), None)
        if p is None:
            return None
    return p


def open_set(spec: str) -> TableSet:
    """A table set from a version imported into gamedata, or from a folder of .txt files (the folder itself, or one
    holding data/global/excel). Raises ValueError with a message for the user when it's neither."""
    spec = (spec or "").strip()
    if not spec:
        raise ValueError("Give a table version or a folder of .txt tables.")
    version = spec.lstrip("v")
    folder = None
    is_version = False
    if version in gd.gamedata.manifest:
        live = gd.LIVE_VERSIONS.get(version)
        folder = live["repo"] / live["excel"] if live else gd.DATA / version
        is_version = True
        spec = version
    else:
        p = Path(spec).expanduser()
        if p.is_dir():
            folder = p
            if not any(f.suffix.lower() == ".txt" for f in p.iterdir() if f.is_file()):
                folder = _subfolder(p, ("data", "global", "excel")) or _subfolder(p, ("global", "excel")) or p
    if folder is None or not folder.is_dir():
        have = ", ".join(gd.gamedata.versions) or "none imported yet"
        raise ValueError(
            f"'{spec}' is neither an imported table version ({have}) nor a folder of .txt tables. Import a version "
            "from your own game files with `python -m d2mcp.tables import <version> <folder|zip|mpq>`, or give the "
            "path of the folder that holds the mod's .txt files (its data/global/excel)."
        )
    files = {}
    for f in sorted(folder.iterdir()):
        if f.is_file() and f.suffix.lower() == ".txt" and f.name.lower() != gd.NOTES:
            files.setdefault(stem(f.name), f)
    if not files:
        raise ValueError(f"No .txt tables in {folder}.")
    label = spec
    if not is_version:
        # A folder is called by its name, or for .../data/global/excel by the name of the folder above those.
        named = folder.resolve()
        while named.name.lower() in ("excel", "global", "data") and named.parent != named:
            named = named.parent
        label = named.name or folder.name or str(folder)
    return TableSet(label, folder, files, is_version)


# ----------------------------------------------------------------------
# Changes from a base version
# ----------------------------------------------------------------------


@dataclass
class Compared:
    key: str
    added: list[tuple[str, list[str]]]  # (key, filled cells as 'col=value')
    removed: list[str]
    changed: list[tuple[str, list[str]]]  # (key, cells as 'col: old → new')
    added_cols: list[str]
    removed_cols: list[str]
    key_moved: bool
    old_rows: int
    new_rows: int

    @property
    def same(self) -> bool:
        return not (self.added or self.removed or self.changed or self.added_cols or self.removed_cols)


def compare(old: gd.Table, new: gd.Table, key_column: str | None = None) -> Compared:
    """Rows of new against old, matched on the table's key column the way table_diff does (not by position)."""
    old_rows, new_rows = table_diff._real_rows(old), table_diff._real_rows(new)
    ko = table_diff.pick_key(old, old_rows, key_column)
    kn = table_diff.pick_key(new, new_rows, key_column)
    ocols, ncols = table_diff._columns(old), table_diff._columns(new)
    key_moved = ocols[ko].lower() != ncols[kn].lower()
    if key_moved and not key_column:
        # Match on the base's key when the mod still has that column: a mod's edits can make another column
        # look more unique than the real key.
        low = [c.lower() for c in ncols]
        if ocols[ko].lower() in low:
            kn, key_moved = low.index(ocols[ko].lower()), False
    olow = {c.lower(): i for i, c in enumerate(ocols)}
    nlow = {c.lower(): i for i, c in enumerate(ncols)}
    common = [c for c in ncols if c.lower() in olow]
    a, b = table_diff._keyed(old_rows, ko), table_diff._keyed(new_rows, kn)
    a_low = {k.lower(): k for k in a}
    b_low = {k.lower(): k for k in b}

    def get(row: list[str], i: int) -> str:
        return row[i] if i < len(row) else ""

    added = [
        (k, [f"{c}={table_diff._cell(get(r, i))}" for i, c in enumerate(ncols) if get(r, i).strip() and i != kn])
        for k, r in b.items() if k.lower() not in a_low
    ]
    removed = [k for k in a if k.lower() not in b_low]
    changed = []
    for k, nrow in b.items():
        okey = a_low.get(k.lower())
        if okey is None:
            continue
        orow = a[okey]
        cells = []
        for c in common:
            x, y = get(orow, olow[c.lower()]).strip(), get(nrow, nlow[c.lower()]).strip()
            if x != y and {x, y} != {"", "0"}:  # the game reads a blank cell as 0
                cells.append(f"{c}: {table_diff._cell(x)} → {table_diff._cell(y)}")
        if cells:
            changed.append((k, cells))
    return Compared(
        ncols[kn] if ncols else "", added, removed, changed,
        [c for c in ncols if c.lower() not in olow], [c for c in ocols if c.lower() not in nlow],
        key_moved, len(old_rows), len(new_rows),
    )


def undecoded(s: TableSet) -> set[str]:
    """For an imported version, the tables it changed in a patch delta that the import couldn't decode: the
    version has them, but there's no copy here to compare with."""
    if not s.is_version:
        return set()
    return {stem(n) for n in gd.gamedata.manifest.get(s.label, {}).get("delta_only", [])}


def full_version_before(version: str) -> str | None:
    """The latest imported Legacy version before this one whose tables are all decoded, to compare with instead."""
    lod = [v for v in gd.gamedata.manifest if v not in gd.D2R_VERSIONS]

    def num(v: str) -> tuple:
        return tuple(int(x) if x.isdigit() else x for x in re.findall(r"\d+|[a-z]+", v.lower()))

    try:
        before = [v for v in lod if num(v) < num(version) and not gd.gamedata.manifest[v].get("delta_only")]
        return max(before, key=num) if before else None
    except TypeError:  # versions named in ways that don't compare
        return None


def partial_hint(s: TableSet, tables: list[str]) -> str:
    alt = full_version_before(s.label)
    return (f"{s.label} has these, but its import couldn't decode them (they shipped as patch deltas), so there's no "
            f"copy to compare with: {_some(tables, 40)}." + (f" Compare them against {alt} instead." if alt else ""))


def changes(mod: TableSet, base: TableSet) -> str:
    """One line per table that differs, and which tables only one side has."""
    differ, same, only_mod, failed, not_decoded = [], [], [], [], []
    gap = undecoded(base)
    for t in sorted(mod.files):
        if not base.has(t):
            (not_decoded if t in gap else only_mod).append(mod.name(t))
            continue
        try:
            c = compare(base.get(t).as_table(), mod.get(t).as_table())
        except Exception as e:  # a table too mangled to compare shouldn't hide the rest
            failed.append(f"{mod.name(t)} ({e})")
            continue
        if c.same:
            same.append(mod.name(t))
            continue
        parts = [f"{len(c.added)} rows added" if c.added else "", f"{len(c.removed)} removed" if c.removed else "",
                 f"{len(c.changed)} changed" if c.changed else ""]
        cells = sum(len(x) for _, x in c.changed)
        line = f"- {mod.name(t)}: " + (", ".join(p for p in parts if p) or "rows unchanged")
        if c.changed:
            line += f" ({cells} cells)"
        if c.added_cols:
            line += f"; columns added: {_some(c.added_cols, 8)}"
        if c.removed_cols:
            line += f"; columns removed: {_some(c.removed_cols, 8)}"
        line += f"  [{c.old_rows} → {c.new_rows} rows, key '{c.key}']"
        if c.key_moved:
            line += " [key column differs from the base's: rows may not line up]"
        differ.append(line)
    only_base = [base.name(t) for t in sorted(base.files) if not mod.has(t)]
    out = [
        f"{mod.label} against {base.label}: {len(differ)} tables differ, {len(same)} are identical, "
        f"{len(only_mod)} only in {mod.label}, {len(only_base)} only in {base.label}"
        + (f", {len(not_decoded)} not comparable" if not_decoded else "") + ". Rows are matched by each "
        "table's key column, not by position; a blank cell and 0 count as the same."
    ]
    if differ:
        out += ["", "Tables that differ:"] + differ
    if not_decoded:
        out += ["", "Not comparable: " + partial_hint(base, not_decoded)]
    if only_mod:
        out += ["", f"Only in {mod.label} (new tables, or files the game doesn't read): {', '.join(only_mod)}"]
    if only_base:
        out += ["", f"Not in {mod.label} (the game falls back to its own copy, unless {mod.label} is a partial "
                    f"set): {', '.join(only_base)}"]
    if same:
        out += ["", f"Identical: {', '.join(same)}"]
    if failed:
        out += ["", f"Couldn't compare: {'; '.join(failed)}"]
    if differ:
        out += ["", "Pass file='<table>' for the changed rows of one table, cell by cell."]
    text = "\n".join(out)
    if len(text) > table_diff.MAX_CHARS:
        text = text[: text.rfind("\n", 0, table_diff.MAX_CHARS)] + "\n\n[Truncated: pass file='<table>' for one table.]"
    return text


def _some(items: list[str], n: int) -> str:
    return ", ".join(items[:n]) + (f" and {len(items) - n} more" if len(items) > n else "")


def table_changes(mod: TableSet, base: TableSet, file: str, limit: int = 40, filter: str | None = None,
                  key_column: str | None = None) -> str:
    """The rows of one table that the mod adds, removes or changes, capped at limit rows per kind."""
    t = stem(file)
    if not mod.has(t):
        return f"{mod.label} has no {file}. Its tables: {_some([mod.name(x) for x in sorted(mod.files)], 60)}."
    if not base.has(t) and t in undecoded(base):
        return partial_hint(base, [mod.name(t)])
    if not base.has(t):
        return f"{base.label} has no {mod.name(t)}, so the whole table is the mod's own ({len(mod.get(t).rows)} rows)."
    c = compare(base.get(t).as_table(), mod.get(t).as_table(), key_column)
    f = (filter or "").strip().lower()
    keep = (lambda k: f in k.lower()) if f else (lambda k: True)
    added = [x for x in c.added if keep(x[0])]
    removed = [k for k in c.removed if keep(k)]
    changed = [x for x in c.changed if keep(x[0])]
    out = [
        f"{mod.name(t)}: {base.label} → {mod.label}, rows matched on '{c.key}'"
        + (f", keys containing '{filter}'" if f else "")
        + f". {base.label}: {c.old_rows} rows, {mod.label}: {c.new_rows} rows.",
        f"{len(added)} rows added, {len(removed)} removed, {len(changed)} changed "
        f"({sum(len(x) for _, x in changed)} cells); {len(c.added_cols)} columns added, {len(c.removed_cols)} removed. "
        "A blank cell and 0 count as the same.",
    ]
    if c.key_moved:
        out.append("[The key column differs between the two, so rows may not line up; pass key_column to match on "
                   "one column both have.]")
    if c.added_cols:
        out.append(f"Columns added: {', '.join(c.added_cols)}")
    if c.removed_cols:
        out.append(f"Columns removed: {', '.join(c.removed_cols)}")
    more = "narrow it with filter (a piece of the row key) or raise limit"
    if changed:
        out.append("\n## Changed rows (column: old → new)")
        for k, cells in changed[:limit]:
            out.append(f"{k}\n  " + "\n  ".join(cells[:30]) + (f"\n  ... and {len(cells) - 30} more cells" if len(cells) > 30 else ""))
        if len(changed) > limit:
            out.append(f"[{len(changed) - limit} more changed rows: {more}]")
    if added:
        out.append("\n## Rows added")
        out += [f"+ {k}: {'; '.join(cells[:12])}" + (" ..." if len(cells) > 12 else "") for k, cells in added[:limit]]
        if len(added) > limit:
            out.append(f"[{len(added) - limit} more added rows: {more}]")
    if removed:
        out.append("\n## Rows removed")
        out.append(_some(removed, max(limit, 1) * 4))
    if not (added or removed or changed or c.added_cols or c.removed_cols):
        out.append("\nNo differences" + (" in the rows matching the filter." if f else "."))
    text = "\n".join(out)
    if len(text) > table_diff.MAX_CHARS:
        text = text[: text.rfind("\n", 0, table_diff.MAX_CHARS)] + (
            "\n\n[Truncated at about 40 KB: narrow it with filter (a piece of the row key) or a smaller limit.]")
    return text


# ----------------------------------------------------------------------
# Lint
# ----------------------------------------------------------------------

SEVERITIES = ("error", "warning", "note")


@dataclass
class Finding:
    severity: str  # error: the game can't use the value as written; warning: probably unintended; note: FYI
    check: str
    file: str
    line: int  # 0 for a finding about the whole file
    row: str
    column: str
    value: str
    why: str
    target: str = ""  # for a reference: the table set it should name a row of

    def text(self) -> str:
        where = self.file + (f" line {self.line}" if self.line else "")
        if self.row:
            where += f" [{self.row}]"
        cell = f" {self.column}='{self.value}'" if self.column and self.value != "" else (f" {self.column}" if self.column else "")
        return f"{self.severity.upper()} {self.check}: {where}{cell}: {self.why}"


def _kinds(table: str) -> dict[str, str]:
    """column -> kind, for one table of the schema."""
    return {c: kind for kind, cols in FIELDS.get(table, {}).items() for c in cols.split("|")}


def loaded(fam: str, table: str) -> bool:
    """Whether the game of that family reads the table with the reader these rules describe."""
    return table in FIELDS and (fam == R.NEW or table in R.OLD_TABLES)


def family(mod: TableSet, like: TableSet | None) -> str:
    """Which layout the set follows: by the `like` version's name when there is one, else by its tables."""
    for s in (like, mod):
        if s is not None and s.is_version:
            m = re.match(r"1\.(\d+)", s.label)
            if m:
                return R.OLD if int(m.group(1)) < 10 else R.NEW
    for s in (mod, like):
        if s is None:
            continue
        if any(s.has(t) for t in R.NEW_ONLY_TABLES):
            return R.NEW
        skills = s.get("skills")
        if skills is not None:
            return R.NEW if "skilldesc" in skills.col else R.OLD
    return R.NEW


def norm_name(v: str) -> str:
    return v.lower()[:NAME_CHARS]


def norm_code(v: str) -> str:
    return v[:4].rstrip(" ")


class Linter:
    def __init__(self, mod: TableSet, like: TableSet | None = None, only: str | None = None):
        self.mod, self.like = mod, like
        self.only = stem(only) if only else None
        self.family = family(mod, like)
        self.findings: list[Finding] = []
        self.unchecked: Counter[str] = Counter()  # target table that wasn't available -> rules skipped
        self.borrowed: set[str] = set()  # tables read from `like` because the mod doesn't ship them
        self.checked: Counter[str] = Counter()  # cells looked at, by kind of check
        self._keys: dict[str, dict[str, int] | None] = {}

    # -- tables -------------------------------------------------------

    def table(self, t: str) -> Tbl | None:
        """A table as the game would see it: the mod's, else the `like` version's."""
        if self.mod.has(t):
            return self.mod.get(t)
        if self.like is not None and self.like.has(t):
            self.borrowed.add(t)
            return self.like.get(t)
        return None

    def own(self) -> list[str]:
        return [t for t in sorted(self.mod.files) if self.only in (None, t)]

    def add(self, severity: str, check: str, t: Tbl, row: Row | None, column: str, value: str, why: str,
            target: str = "") -> None:
        col = t.columns[t.col[column]].strip() if column in t.col else column
        self.findings.append(Finding(severity, check, t.name, row.line if row else 0, t.label(row) if row else "",
                                     col, value, why, target))

    # -- what references can point at --------------------------------

    def keys(self, target: str) -> dict[str, int] | None:
        """The keys of a target, normalised -> line where first defined (0 for built-in ones). None when one of
        its tables isn't available, so nothing can be said about references to it."""
        if target in self._keys:
            return self._keys[target]
        out: dict[str, int] | None
        if target in R.LITERAL_TARGETS:
            out = {v: 0 for v in R.LITERAL_TARGETS[target]}
        elif target not in R.TARGETS:
            out = None
        else:
            kind, sources = R.TARGETS[target]
            norm = norm_name if kind == "name" else norm_code
            out = {}
            for table, column in sources:
                t = self.table(table)
                if t is None and target in R.BUILTIN_KEYS:
                    out.update({k: 0 for k in R.BUILTIN_KEYS[target]})
                    continue
                if t is not None:
                    column = next((c for c in column.split("|") if c in t.col), column)
                if t is None or column not in t.col:
                    out = None
                    break
                for r in t.rows:
                    v = t.cell(r, column)
                    if v.strip():
                        out.setdefault(norm(v), r.line)
            if out is not None and target == "treasureclassex":
                auto = self._auto_treasure_classes()
                if auto is None:
                    out = None
                else:
                    for k in auto:
                        out.setdefault(k, 0)
        self._keys[target] = out
        return out

    def _auto_treasure_classes(self) -> set[str] | None:
        """The treasure classes the game makes itself: for every item type with TreasureClass set, '<code><level>'
        for levels 3, 6 ... 96 (D2MOO MonsterTbls.cpp DATATBLS_CreateItemTypeTreasureClasses)."""
        t = self.table("itemtypes")
        if t is None or "code" not in t.col:
            return None
        if "treasureclass" not in t.col:
            return set()
        return {
            norm_name(f"{t.cell(r, 'code').strip()}{level}")
            for r in t.rows if t.cell(r, "treasureclass").strip() not in ("", "0")
            for level in range(3, 97, 3)
        }

    def resolves(self, target: str, value: str) -> bool | None:
        """Whether value names a row of target; None when the target can't be read."""
        keys = self.keys(target)
        if keys is None:
            return None
        kind = "code" if target in R.LITERAL_TARGETS else R.TARGETS[target][0]
        return (norm_name(value) if kind == "name" else norm_code(value)) in keys

    def target_file(self, target: str) -> str:
        if target in R.LITERAL_TARGETS:
            return "one of " + ", ".join(R.LITERAL_TARGETS[target])
        names = []
        for table, column in R.TARGETS[target][1]:
            t = self.table(table)
            if t is not None:
                column = next((c for c in column.split("|") if c in t.col), column)
            names.append(f"{t.name} ({column})" if t else f"{table} ({', '.join(R.BUILTIN_KEYS.get(target, ()))})")
        return " / ".join(names)

    # -- the checks ---------------------------------------------------

    def run(self) -> None:
        for name in self.own():
            t = self.mod.get(name)
            if not loaded(self.family, name):
                continue
            self.structure(name, t)
            if self.like is not None:
                self.columns(name, t)
            self.expansion(name, t)
            kinds = _kinds(name)
            self.duplicates(name, t, kinds)
            self.cells(name, t, kinds)
            self.limits(name, t)
        for name, check in WHOLE_TABLE.items():
            if name in self.own() and loaded(self.family, name):
                check(self, self.mod.get(name))
        lf = [self.mod.name(t) for t in self.own() if loaded(self.family, t) and self.mod.get(t).lf_only]
        if len(lf) == 1:
            self.findings.append(Finding(
                "note", "line-endings", lf[0], 0, "", "", "",
                "ends its lines with LF only. The game's reader ends a row at CR LF, so it loads only once "
                "converted to CR LF; fine if your build or git checkout does that."))
        elif lf:
            self.findings.append(Finding(
                "note", "line-endings", f"{len(lf)} tables", 0, "", "", "",
                "end their lines with LF only (" + _some(lf, 5) + "). The game's reader ends a row at CR LF, so "
                "these load only once converted to CR LF; fine if your build or git checkout does that."))

    def structure(self, name: str, t: Tbl) -> None:
        width = len(t.columns)
        if not width or not any(c.strip() for c in t.columns):
            self.add("error", "structure", t, None, "", "", "the file has no header row")
            return
        # Fog reads exactly as many cells per row as the header has and asserts the row ends there.
        bad = [r for r in t.rows if len(r.cells) != width]
        for r in bad[:20]:
            self.add("error", "structure", t, r, "", "",
                     f"has {len(r.cells)} cells where the header has {width}: every row must have the header's "
                     "number of tab-separated cells")
        if len(bad) > 20:
            self.add("error", "structure", t, None, "", "", f"{len(bad) - 20} more rows with the wrong number of cells")
        for n in t.blank_lines[:5]:
            self.findings.append(Finding("error", "structure", t.name, n, "", "", "",
                                         "an empty line inside the table: it has one cell where the header has "
                                         f"{width}"))
        read = _kinds(name)
        seen: dict[str, int] = {}
        for i, c in enumerate(t.columns):
            k = c.strip().lower()
            if k in seen and k in read and (name, k) not in R.VANILLA_REPEATED_COLUMNS:
                self.add("warning", "structure", t, None, k, "",
                         f"the header has this column twice (columns {seen[k] + 1} and {i + 1}): the game reads one of them")
            seen.setdefault(k, i)

    def columns(self, name: str, t: Tbl) -> None:
        """The header against the `like` version's. What the game reads is decided by the schema, not by the
        vanilla header (which has its own misspellings: 'HratliMagicLvl' for the 'HraltiMagicLvl' the game looks
        for), so a column the game reads is never reported as unknown."""
        base = self.like.get(name) if self.like.has(name) else None
        if base is None:
            return
        read = _kinds(name)
        comment = lambda c: c.startswith("*") or not c  # noqa: E731
        missing = [c.strip() for c in base.columns if c.strip().lower() not in t.col and not comment(c.strip())]
        extra = [c.strip() for c in t.columns if c.strip().lower() not in base.col and not comment(c.strip())
                 and c.strip().lower() not in read]
        unread = []
        for c in dict.fromkeys(missing):
            if c.lower() in read:
                self.add("error", "columns", t, None, c, "",
                         f"{self.like.label}'s {base.name} has this column and the game reads it, but it's missing "
                         "here: every row gets 0 or blank for it")
            elif not _closest(c, [x.strip() for x in t.columns if x.strip().lower() in read]):
                unread.append(c)
        unknown = []
        for c in dict.fromkeys(extra):
            close = _closest(c, [x for x in missing if x.lower() in read])
            if close:
                self.add("warning", "columns", t, None, c, "",
                         f"not a column the game reads; {self.like.label}'s {base.name} has '{close}', which is "
                         "missing here. The game finds columns by name, so a misspelt one isn't read")
            else:
                unknown.append(c)
        if unknown:
            self.add("note", "columns", t, None, "", "",
                     f"{len(unknown)} columns that {self.like.label}'s {base.name} doesn't have and the 1.10 game "
                     f"code doesn't read (an unpatched game ignores them): {_some(unknown, 12)}")
        if unread:
            self.add("note", "columns", t, None, "", "",
                     f"lacks {len(unread)} columns of {self.like.label}'s {base.name} that aren't in the 1.10 "
                     f"layout (comments, or columns a later patch added): {_some(unread, 12)}")

    def expansion(self, name: str, t: Tbl) -> None:
        # Only against a `like` table that has the marker: without one there's no telling whether a table is a
        # trimmed or rebuilt one (a mod's own, or a test fixture) that never had the classic/expansion split.
        expected = self.like is not None and self.like.has(name) and bool(self.like.get(name).markers)
        if expected and not t.markers:
            self.add("note", "expansion", t, None, "", "",
                     "has no 'Expansion' marker row, which the vanilla table has between the classic and the "
                     "expansion rows. The game's reader skips that row, so nothing breaks at load, but row numbers "
                     "in guides and editors that count it will be off by one")
        if len(t.markers) > 1:
            self.findings.append(Finding("warning", "expansion", t.name, t.markers[1], "", "", "",
                                         f"a second 'Expansion' marker row (the first is on line {t.markers[0]})"))

    def duplicates(self, name: str, t: Tbl, kinds: dict[str, str]) -> None:
        if self.family == R.OLD and name in R.OLD_NAMES_MAY_REPEAT:
            return
        for column, kind in kinds.items():
            if kind not in ("key", "keycode") or column not in t.col:
                continue
            norm = norm_name if kind == "key" else norm_code
            seen: dict[str, Row] = {}
            for r in t.rows:
                v = t.cell(r, column)
                if not v.strip():
                    continue
                k = norm(v)
                if k in seen:
                    if (name, k.lower()) in R.VANILLA_DUPLICATES or (name, "*") in R.VANILLA_DUPLICATES:
                        continue
                    first = seen[k]
                    same = "the same key as" if t.cell(first, column) == v else (
                        "the same key (names are compared ignoring case, on their first 31 characters) as"
                        if kind == "key" else "the same key (codes are cut to 4 characters) as")
                    self.add("error", "duplicate-key", t, r, column, v,
                             f"{same} line {first.line}: other tables that name it reach only the first row")
                else:
                    seen[k] = r

    def cells(self, name: str, t: Tbl, kinds: dict[str, str]) -> None:
        refs = {c: k[1:] for c, k in kinds.items() if k.startswith(">")}
        for table, cols, target, _why in R.EXTRA_REFS:
            if table == name:
                refs.update({c: target for c in cols.split("|")})
        skip = {**R.SKIP_REFS, **(R.SKIP_REFS_OLD if self.family == R.OLD else {})}
        ranges = {c: (lo, hi, src) for table, c, lo, hi, src in R.VALUE_RANGES if table == name}
        old = self.family == R.OLD
        for column, kind in kinds.items():
            if column not in t.col:
                continue
            i = t.col[column]
            target = refs.get(column)
            if target and (name, column) in skip:
                target = None
            if target:
                if self.keys(target) is None:
                    self.unchecked[target] += 1
                    target = None
            placeholders = R.PLACEHOLDERS.get(column, ())
            parser = PARSERS.get(kind) if kind.startswith("?") else None
            number = kind in R.NUMBER_RANGES
            width = None if old else R.NUMBER_RANGES.get(kind)
            length = int(kind[1:]) if re.fullmatch(r"s\d+", kind) else 0
            if not (target or parser or number or length):
                continue
            for r in t.rows:
                v = r.cells[i] if i < len(r.cells) else ""
                if not v.strip():
                    continue
                self.checked["references" if target else "parsed cells" if parser else "numbers" if number else "texts"] += 1
                if target:
                    if v.startswith(R.COMMENT_PREFIX) or (old and _INT.fullmatch(v.strip())):
                        continue
                    if not self.resolves(target, v) and v.strip().lower() not in placeholders \
                            and (name, column, v.strip().lower()) not in R.VANILLA_ODDITIES:
                        hint = ""
                        if v != v.strip() and self.resolves(target, v.strip()):
                            hint = " (it would match without the space around it)"
                        elif R.TARGETS.get(target, ("",))[0] == "code" and norm_code(v).lower() in {
                                k.lower() for k in self.keys(target)}:
                            hint = " (codes are case sensitive; one exists with other capitals)"
                        self.add("error", "reference", t, r, column, v,
                                 f"no such row in {self.target_file(target)}{hint}", self.target_file(target))
                elif parser:
                    parser(self, t, r, column, v)
                elif number:
                    if not _INT.fullmatch(v):
                        if (name, column, v.strip().lower()) in R.VANILLA_ODDITIES:
                            continue
                        self.add("error", "number", t, r, column, v,
                                 "not a whole number: the game's reader takes every character as a digit, so this "
                                 "becomes a meaningless value")
                    else:
                        n = int(v)
                        lo, hi = width or (n, n)
                        if column in ranges and not ranges[column][0] <= n <= ranges[column][1]:
                            self.add("error", "limit", t, r, column, v,
                                     f"must be between {ranges[column][0]} and {ranges[column][1]}")
                        elif not lo <= n <= hi:
                            if (name, column, v.strip().lower()) in R.VANILLA_ODDITIES:
                                continue
                            self.add("warning", "number", t, r, column, v,
                                     f"doesn't fit the column, which holds {lo} to {hi}: the game keeps only the low "
                                     + ("bit" if kind == "bit" else f"{kind[1]} byte" + ("s" if kind != "n1" else "")))
                elif length and len(v) > length:
                    if (name, column, v.strip().lower()) in R.VANILLA_ODDITIES:
                        continue
                    self.add("warning", "length", t, r, column, v,
                             f"{len(v)} characters, but the game keeps only the first {length}")

    def limits(self, name: str, t: Tbl) -> None:
        for table, most, what, _src in R.ROW_LIMITS:
            if table == name and len(t.rows) > most:
                self.add("error", "limit", t, None, "", "", f"has {len(t.rows)} rows; past {most}, {what}")


def _closest(name: str, candidates: list[str]) -> str | None:
    import difflib

    hit = difflib.get_close_matches(name.lower(), [c.lower() for c in candidates], n=1, cutoff=0.8)
    return next((c for c in candidates if c.lower() == hit[0]), None) if hit else None


# ----------------------------------------------------------------------
# Cells with their own parser
# ----------------------------------------------------------------------


def _unquote(v: str) -> str:
    """The game skips a leading quote and ends the text at the next one (spreadsheets quote cells with commas)."""
    if v.startswith('"'):
        v = v[1:]
    return v.split('"', 1)[0]


def _first(lint: Linter, value: str, targets: tuple[str, ...]) -> bool | None:
    """Whether value resolves in any of the targets; None when it doesn't and one of them couldn't be read."""
    unknown = False
    for target in targets:
        if R.TARGETS[target][0] == "code" and len(value) > 4:
            continue
        hit = lint.resolves(target, value)
        if hit:
            return True
        # A table that's there without the key column (1.09's SetItems has no `index`) has no names to offer.
        if hit is None and any(lint.table(table) is None for table, _ in R.TARGETS[target][1]):
            unknown = True
    return None if unknown else False


def _param(lint: Linter, t: Tbl, r: Row, column: str, v: str) -> None:
    """A property's parameter: a number, or the name of a skill, monster type or state (D2MOO ItemsTbls.cpp
    DATATBLS_ItemParamLinker: 'Failed to parse' and 0 otherwise)."""
    if v[0] == "-" or v[0].isdigit():
        return
    if _first(lint, v, ("skills", "montype", "states")) is False \
            and (stem(t.name), column, v.strip().lower()) not in R.VANILLA_ODDITIES:
        lint.add("error", "reference", t, r, column, v,
                 "not a number, nor a skill, monster type or state by name: the game reads it as 0")


CUBE_IN_MODS = ("qty", "low", "nor", "hiq", "mag", "set", "rar", "uni", "crf", "tmp", "nos", "sock", "noe", "eth",
                "upg", "bas", "exc", "eli", "nru")
CUBE_OUT_MODS = ("qty", "pre", "suf", "low", "nor", "hiq", "mag", "set", "rar", "uni", "crf", "tmp", "eth", "sock",
                 "mod", "uns", "rem", "reg", "exc", "eli", "rep", "rch")
CUBE_OUT_WORDS = ("cow portal", "pandemonium portal", "pandemonium finale portal")


def _cube(lint: Linter, t: Tbl, r: Row, column: str, v: str, out: bool) -> None:
    """A cube recipe's input or output (D2MOO HoradricCube.cpp DATATBLS_CubeMainInputParser / OutputParser): an
    item code, item type, unique or set item name, or a keyword, then modifiers after commas."""
    text = _unquote(v)
    if not text:
        return
    head, *mods = text.split(",")
    oddity = (stem(t.name), column, v.strip().lower()) in R.VANILLA_ODDITIES
    known = head.lower() in CUBE_OUT_WORDS or head in ("usetype", "useitem") if out else head.lower() == "any"
    if not known and not oddity:
        hit = _first(lint, head, ("items", "itemtypes", "uniqueitems", "setitems"))
        if hit is False:
            lint.add("error", "cube", t, r, column, v,
                     f"'{head}' isn't an item code, an item type, a unique or set item"
                     + (", usetype, useitem or a portal" if out else " or 'any'"))
    allowed = CUBE_OUT_MODS if out else CUBE_IN_MODS
    for m in mods:
        word = m.split("=", 1)[0]
        if word not in allowed and not oddity:
            lint.add("error", "cube", t, r, column, v,
                     f"unknown modifier '{word}'" + ("" if out else ": the game stops reading the cell's modifiers there")
                     + f". Known: {', '.join(allowed)}")
            break


def _treasure_classes(lint: Linter, t: Tbl) -> None:
    """Treasure classes are read top to bottom (D2MOO MonsterTbls.cpp DATATBLS_LoadTreasureClassExTxt and
    DATATBLS_ParseTreasureClassItem): reading stops at the first row without a name; a row's picks stop at its
    first empty item; each pick is an item code, a treasure class already read (or the row itself, or one the
    game makes from an item type), a unique item or a set item, then modifiers after commas."""
    name_col = "treasure class"
    if name_col not in t.col:
        return
    auto = lint._auto_treasure_classes()
    defined: dict[str, int] = {k: 0 for k in auto or ()}
    all_rows = {}
    for r in t.rows:
        if t.cell(r, name_col).strip():
            all_rows.setdefault(norm_name(t.cell(r, name_col)), r.line)
    stopped = None
    for r in t.rows:
        name = t.cell(r, name_col)
        if stopped is not None:
            continue
        if not name:
            stopped = r
            after = [x for x in t.rows if x.line > r.line and t.cell(x, name_col)]
            if after:
                lint.add("error", "treasure-class", t, after[0], name_col, t.cell(after[0], name_col),
                         f"this and the {len(after) - 1} treasure classes after it are never read: the game stops "
                         f"reading at the first row without a name (line {r.line})")
            continue
        defined.setdefault(norm_name(name), r.line)
        gap = None
        for n in range(1, 11):
            item, prob = t.cell(r, f"item{n}"), t.cell(r, f"prob{n}").strip()
            if not item:
                gap = gap or n
                continue
            if gap:
                lint.add("error", "treasure-class", t, r, f"item{n}", item,
                         f"never read: Item{gap} is empty and the game stops at the first empty item")
                continue
            if (stem(t.name), f"item{n}", item.strip().lower()) in R.VANILLA_ODDITIES:
                continue
            if not _INT.fullmatch(prob or "0") or int(prob or 0) <= 0:
                lint.add("warning", "treasure-class", t, r, f"prob{n}", prob,
                         f"Item{n} '{item}' has no chance, so the game skips it ('Found a treasure class item with 0 chance')")
                continue
            head, *mods = _unquote(item).split(",")
            if not head:
                continue
            ok: bool | None = norm_name(head) in defined
            if not ok:
                ok = _first(lint, head, ("items", "uniqueitems", "setitems"))
                if ok is False and auto is None:
                    ok = None  # can't tell item-type classes from typos without ItemTypes.txt
            if ok is False:
                later = all_rows.get(norm_name(head))
                lint.add("error", "treasure-class", t, r, f"item{n}", item,
                         (f"'{head}' is defined further down (line {later}): the game reads treasure classes top to "
                          "bottom, so a class can only pick from ones above it" if later else
                          f"'{head}' isn't an item code, a treasure class, a unique item or a set item") + ": the pick is dropped")
            for m in mods:
                word, eq, val = m.partition("=")
                if not eq or not val or not word.startswith(("mul", "cu", "cs", "cr", "cm", "ce", "cg", "ma", "mg")):
                    lint.add("error", "treasure-class", t, r, f"item{n}", item,
                             f"can't parse the modifier '{m}' (known: mul=, cu=, cs=, cr=, cm=, ce=, cg=, ma=, mg=)")
                    break


def _set_sizes(lint: Linter, t: Tbl) -> None:
    """D2MOO ItemsTbls.cpp DATATBLS_LoadSetItemsTxt: a set takes six items, the rest are dropped with
    'Error: too many items in set'."""
    if "set" not in t.col:
        return
    count: Counter[str] = Counter()
    for r in t.rows:
        s = t.cell(r, "set")
        if not s.strip():
            continue
        count[norm_name(s)] += 1
        if count[norm_name(s)] == R.MAX_SET_ITEMS + 1:
            lint.add("error", "limit", t, r, "set", s,
                     f"the set's seventh item: a set holds {R.MAX_SET_ITEMS}, and the game leaves the rest out of it")


def _super_uniques(lint: Linter, t: Tbl) -> None:
    """D2MOO MonsterTbls.cpp DATATBLS_LoadSuperUniquesTxt: hcIdx must be unique ('Duplicate hcIdx')."""
    if "hcidx" not in t.col:
        return
    seen: dict[str, Row] = {}
    for r in t.rows:
        v = t.cell(r, "hcidx").strip()
        if not _INT.fullmatch(v):
            continue
        if v in seen and ("superuniques", "hcidx", v) not in R.VANILLA_ODDITIES:
            lint.add("warning", "limit", t, r, "hcidx", v,
                     f"the same hcIdx as line {seen[v].line}: the game wants each one once ('Duplicate hcIdx')")
        seen.setdefault(v, r)


PARSERS = {
    "?param": _param,
    "?cubein": lambda lint, t, r, column, v: _cube(lint, t, r, column, v, False),
    "?cubeout": lambda lint, t, r, column, v: _cube(lint, t, r, column, v, True),
}

# Checks over a whole table, by table.
WHOLE_TABLE = {
    "treasureclassex": _treasure_classes,
    "setitems": _set_sizes,
    "superuniques": _super_uniques,
}


# ----------------------------------------------------------------------
# The report
# ----------------------------------------------------------------------


def lint(mod: TableSet, like: TableSet | None = None, file: str | None = None) -> Linter:
    linter = Linter(mod, like, file)
    linter.run()
    order = {s: i for i, s in enumerate(SEVERITIES)}
    linter.findings.sort(key=lambda f: (order[f.severity], f.file.lower(), f.line))
    return linter


def report(linter: Linter, limit: int = 150, severity: str | None = None) -> str:
    mod, like = linter.mod, linter.like
    findings = [f for f in linter.findings if severity is None or SEVERITIES.index(f.severity) <= SEVERITIES.index(severity)]
    checked = linter.own()
    ruled = [t for t in checked if loaded(linter.family, t)]
    by_sev = Counter(f.severity for f in findings)
    head = (
        f"{mod.label}" + (f" (checked as a mod of {like.label})" if like else "")
        + f", rules for {linter.family}: {len(ruled)} tables checked. "
        + (", ".join(f"{by_sev[s]} {s}s" for s in SEVERITIES if by_sev[s]) or "No findings") + "."
    )
    out = [head]
    if linter.checked:
        out.append("Looked at: " + ", ".join(f"{n} {k}" for k, n in linter.checked.most_common()) + ".")
    if findings:
        by_check = Counter((f.severity, f.check) for f in findings)
        out.append("By check: " + ", ".join(f"{c} {n} ({s})" for (s, c), n in sorted(
            by_check.items(), key=lambda x: (SEVERITIES.index(x[0][0]), -x[1]))))
        by_file = Counter(f.file for f in findings if f.severity != "note")
        if len(by_file) > 1:
            out.append("By file (errors and warnings): " + ", ".join(f"{f} {n}" for f, n in by_file.most_common(12))
                       + (f" and {len(by_file) - 12} more files" if len(by_file) > 12 else ""))
        # One cause (rows renamed or dropped in the table pointed at) shows up as many broken references: say so
        # once, so the table to fix first isn't lost under its consequences.
        into = Counter(f.target for f in findings if f.check == "reference" and f.target)
        for target, n in into.most_common():
            if n < MASS_REFERENCES:
                break
            values = Counter(f.value.strip() for f in findings if f.target == target)
            files = Counter(f.file for f in findings if f.target == target)
            out.append(f"{n} references into {target} fail, naming {len(values)} different values (most: "
                       + ", ".join(f"'{v}' {c}x" for v, c in values.most_common(5)) + f"), from "
                       + _some([f for f, _ in files.most_common()], 6) + ". So many usually means rows of that "
                       "table were renamed or removed, or its key column is misspelt: check it first.")
        out.append("")
        out += _listing(findings, limit)
    notes = []
    if linter.borrowed:
        notes.append(f"References into tables the mod doesn't ship were checked against {like.label}'s: "
                     + _some(sorted(like.name(t) for t in linter.borrowed), 12) + ".")
    if linter.unchecked:
        notes.append("Not checked, because the table they point at isn't in the set"
                     + ("" if like else " (pass like='<vanilla version>' to fill in from it)") + ": references to "
                     + ", ".join(f"{t} ({n} columns)" for t, n in sorted(linter.unchecked.items())) + ".")
    unruled = [mod.name(t) for t in checked if t not in ruled]
    if unruled:
        notes.append(f"Not checked (the {linter.family} game doesn't read these as tables, or there are no rules "
                     "for them): " + _some(unruled, 15) + ".")
    if like is not None:
        gap = sorted(like.name(t) if like.has(t) else mod.name(t) for t in undecoded(like) if t in ruled)
        if gap:
            alt = full_version_before(like.label)
            notes.append(f"{like.label}'s import has no decoded copy of {_some(gap, 12)}, so their columns weren't "
                         "compared" + (f" (like='{alt}' has them)" if alt else "") + ".")
    if notes:
        out += [""] + notes
    text = "\n".join(out)
    if len(text) > MAX_REPORT:
        text = text[: text.rfind("\n", 0, MAX_REPORT)] + (
            "\n\n[Truncated at about 40 KB: pass file='<table>' for one table, or a smaller limit.]")
    return text


MASS_REFERENCES = 25  # broken references into one table from here on get a line of their own
MAX_REPORT = 40_000
REPEATS = 3  # findings shown per group of identical ones (same check, file, column, value and reason)


def _listing(findings: list[Finding], limit: int) -> list[str]:
    """Up to limit findings, in order. Findings that repeat one already listed are counted, not listed, and when
    there are more than fit, every file gets its share before any file gets more, so one table's flood can't hide
    the others."""
    groups: Counter = Counter()
    candidates = []
    for i, f in enumerate(findings):
        g = (f.check, f.file, f.column.rstrip("0123456789").lower(), f.value.lower(), f.why)
        groups[g] += 1
        if groups[g] <= REPEATS:
            candidates.append(i)
    folded = len(findings) - len(candidates)
    if len(candidates) > limit:
        by_file: dict[str, list[int]] = {}
        for i in candidates:
            by_file.setdefault(findings[i].file, []).append(i)
        picked: list[int] = []
        queues = list(by_file.values())
        while len(picked) < limit:
            share = max(1, (limit - len(picked)) // len(queues))
            for q in queues:
                picked += q[:share]
                del q[:share]
            queues = [q for q in queues if q]
        candidates = sorted(picked[:limit])
    out = [findings[i].text() for i in candidates]
    rest = len(findings) - len(candidates) - folded
    if folded:
        out.append(f"[{folded} more findings repeat one above (same file, column, value and reason) and are left out.]")
    if rest > 0:
        out.append(f"[{rest} more findings not shown: pass file='<table>' for one table, or raise limit.]")
    return out
