"""
The "modcheck" tool group: point it at a mod's data tables and learn what the mod changes from vanilla
(mod_changes) and what in it is broken (lint_tables). The work is in modcheck.py.

Both tools read tables from a folder the caller names as well as from the versions imported into the data
folder, so they belong on a local server; a hosted deployment can leave this group out.

    from d2mcp import tools_modcheck
    for f in tools_modcheck.tools():
        mcp.add_tool(f)

This module doesn't use `from __future__ import annotations`: the tools' annotations must be real objects.
"""

from typing import Callable

from . import modcheck
from .gamedata import D2R_VERSIONS, gamedata

NOT_SET_UP = (
    "No table versions are set up: none have been imported. Import the vanilla tables of the version the mod is "
    "built on from your own game files with `python -m d2mcp.tables import <version> <folder|zip|mpq>` (see the "
    "README), then restart the server."
)


def _open(spec: str, what: str) -> modcheck.TableSet:
    try:
        return modcheck.open_set(spec)
    except ValueError as e:
        if not gamedata.manifest:
            raise ValueError(f"{what}: {e}\n{NOT_SET_UP}") from None
        raise ValueError(f"{what}: {e}") from None


def mod_changes(mod: str, base: str, file: str | None = None, filter: str | None = None, limit: int = 40) -> str:
    """What a mod's data tables change from a vanilla version. mod: the mod's tables, either a folder on this
    machine holding its .txt files (the mod's data/global/excel, or a folder containing it) or a table version
    imported into the data folder. base: the vanilla version to compare against, e.g. '1.13c' (a folder works too).
    Without file: one line per table that differs (rows added, removed and changed, columns added and removed),
    then the tables only one side has and the identical ones. With file (e.g. 'Skills.txt'): that table's changed
    rows cell by cell (column: old → new), then its added and removed rows. Rows are matched by the table's key
    column (code, name, index, skill, Id...), never by position, and a blank cell equals 0. filter keeps only rows
    whose key contains that text; limit is the most rows listed per kind (default 40, up to 500). The result is
    capped at about 40 KB. Vanilla 1.12a, 1.13d and 1.14d are partial sets here: the tables their import couldn't
    decode are listed as not comparable, with the full version to compare them against instead (1.13c or 1.11b).
    Says which sets it compared; when the tables aren't set up it says how to import them."""
    try:
        m, b = _open(mod, "mod"), _open(base, "base")
        if file:
            if "/" in file or "\\" in file or ".." in file:
                return "Give a table's file name only, e.g. 'Skills.txt'."
            return modcheck.table_changes(m, b, file, max(1, min(int(limit), 500)), filter)
        return modcheck.changes(m, b)
    except ValueError as e:
        return str(e)
    except Exception as e:  # a tool never raises to the caller
        return f"Couldn't compare the tables: {type(e).__name__}: {e}"


def lint_tables(mod: str, like: str | None = None, file: str | None = None, limit: int = 150) -> str:
    """Find what is broken in a set of Diablo II data tables (Legacy 1.09 to 1.14d; not Resurrected). mod: a folder
    on this machine holding the .txt files (a mod's data/global/excel, or a folder containing it) or a table version
    imported into the data folder. like: the vanilla version the mod is built on, e.g. '1.13c'; give it whenever you
    can, because it picks the rule set (1.09 or 1.10+), stands in for tables the mod doesn't ship so references into
    them can be checked, and turns on the column and 'Expansion' row comparisons. file limits the report to one
    table (references are still resolved against the whole set). limit is the most findings listed (default 150,
    up to 2000), shared across files so one table's flood can't hide the rest; repeats of one finding are counted,
    not listed, and when many references into one table fail they are summed up in a line naming that table.
    Counts per check and per file are always complete. The result is capped at about 40 KB.
    Each finding gives severity, check, file, line number (the header is line 1), the row's name, the column, the
    bad value and why. Checks: reference (a cell names a row that doesn't exist: treasure classes, monsters,
    missiles, states, skills and skill descriptions, sounds, overlays, item codes, item types, properties, stats,
    sets...), treasure-class (picks that name nothing or a class defined further down, picks after an empty slot,
    rows after a nameless row), cube (inputs, outputs and their modifiers), duplicate-key, structure (rows with the
    wrong number of cells, repeated columns), number (text in a number column, values too big for it), length,
    limit (row counts and value ranges the game enforces), columns (against `like`: missing, unknown or misspelt
    columns), expansion (missing 'Expansion' marker rows) and line-endings. Errors are values the game can't use as
    written; warnings are probably unintended; notes are for information.
    It reads the tables the way the 1.10 game code loads them; it doesn't run the game, check formulas, string keys
    (.tbl), animation or map files, or judge balance. Oddities in Blizzard's own tables are not reported. No
    findings means none of these checks failed, not that the mod works."""
    try:
        m = _open(mod, "mod")
        base = _open(like, "like") if like else None
        d2r = [s.label for s in (m, base) if s is not None and s.is_version and s.label in D2R_VERSIONS]
        if d2r:
            return (f"{', '.join(d2r)} is a Resurrected table set: these rules describe Legacy Diablo II (1.09 to "
                    "1.14d) and would misreport Resurrected's tables. mod_changes still works on them.")
        if file and ("/" in file or "\\" in file or ".." in file):
            return "Give a table's file name only, e.g. 'Skills.txt'."
        if file and not m.has(modcheck.stem(file)):
            return f"{m.label} has no {file}. Its tables: {', '.join(m.name(t) for t in sorted(m.files))}."
        return modcheck.report(modcheck.lint(m, base, file), max(1, min(int(limit), 2000)))
    except ValueError as e:
        return str(e)
    except Exception as e:  # a tool never raises to the caller
        return f"Couldn't check the tables: {type(e).__name__}: {e}"


def tools() -> list[Callable]:
    """The group's tools, in the order to register them."""
    return [mod_changes, lint_tables]
