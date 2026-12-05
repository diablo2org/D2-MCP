"""
The internals tools: follow one function of Blizzard's binaries across game versions, from a fingerprint index the
user builds from their own Ghidra output (internals.py) and a cautious matcher (internals_match.py).

    from d2mcp import tools_internals
    for f in tools_internals.tools():
        mcp.add_tool(f)

They read only the index under the data folder; nothing is fetched. Without the index they say how to build it.
Like the rest of the package's tools, this module avoids `from __future__ import annotations` so the tools'
annotations stay real objects.
"""

import inspect
import json
import sqlite3
from typing import Callable

from . import internals, internals_match

MAX_FOUND = 5          # functions a name or address may resolve to before we ask for binary=
MAX_STRINGS = 6
MAX_CONSTS = 8
EVIDENCE_CHARS = 300
OUTPUT_CHARS = 6000

CAUTION = ("Matching is deliberately cautious: exact = same export ordinal where ordinals are verified stable; "
           "strong = unique strings/constants or identical normalised code; weak = call-structure only, check it. "
           "No match means not enough evidence, not that the function was removed.")


def _doc(f):
    lines = inspect.cleandoc(f.__doc__).split("\n")
    f.__doc__ = "\n".join([lines[0], *(("    " + line) if line else "" for line in lines[1:])])
    return f


def _cap(text: str) -> str:
    if len(text) <= OUTPUT_CHARS:
        return text
    return text[: OUTPUT_CHARS].rsplit("\n", 1)[0] + "\n[Truncated.]"


def _label(db: sqlite3.Connection, version: str, binary: str, addr: int) -> str:
    """'D2Common.dll FUN_6fd5da40 @6fd5da40 (export #10916) = D2Common_GetUnitStat (D2MOO)'."""
    row = internals.fn_row(db, version, binary, addr)
    name = row[2] if row else "?"
    ords = internals.ordinals_of(db, version, binary, addr)
    s = f"{binary} {name} @{addr:08x}"
    if ords:
        s += " (export " + ", ".join(f"#{o}" for o in ords[:3]) + (" ..." if len(ords) > 3 else "") + ")"
    if row and row[3]:
        s += " (table-only)"
    names = internals.known_names(db, version, binary, addr)
    if names:
        s += " = " + "; ".join(names[:3])
    return s


def _open():
    db = internals.connect()
    if db is None:
        return None, internals.NOT_BUILT
    return db, ""


def _found(db, function, version, binary):
    """(version, [(binary, addr)], note) or raises ValueError with a message for the caller."""
    v = internals.resolve_version(db, version)
    found, note = internals.locate(db, function, v, binary)
    if not found:
        homes = internals.name_homes(db, function)
        hint = ""
        if homes:
            hint = " The source clones know that name in: " + ", ".join(
                sorted({f"{h[0]} {h[1]}" for h in homes})[:8]) + ". Ask for it in one of those versions."
        raise ValueError((note or f"Nothing called '{function}' in {v}.") + hint +
                         " Give an address, '#<ordinal>' with binary=, or a name from decomp_search.")
    return v, found, note


def tools() -> list[Callable]:
    @_doc
    def function_across_versions(function: str, version: str, binary: str | None = None,
                                 to_versions: list[str] | None = None) -> str:
        """Find one function of Blizzard's binaries in other game versions: give it in one version, get its
        counterpart's address in each other indexed version, with a confidence and the evidence.
        function: an address ('6fd5da40' or '0x6fd5da40'; an address inside a function means that function), an
        export ordinal as '#10916' (needs binary=), Ghidra's name for it (e.g. 'FUN_6fd5da40'), or a name from the
        D2MOO (1.10f) or Redivivus (1.14d) source clones (e.g. 'STATLIST_GetUnitStatUnsigned').
        version: the version it's given in, e.g. '1.10', '1.13c', '1.14d'. binary: optional, e.g. 'D2Common.dll' or
        'D2Common'; 1.14b and 1.14d have every DLL merged into Game.exe. to_versions: which versions to look in
        (default all indexed ones).
        Confidence: exact (same export ordinal, only where the DLL's ordinals are checked stable between the two
        versions), strong (strings or constants found in only this function in each version, or identical code
        once addresses are taken out), weak (call structure only: verify before relying on it). Many functions get
        no match: the matcher refuses to guess. Needs the index built from your own Ghidra output
        (`python -m d2mcp.internals build`); the first lookup between two versions takes a few seconds."""
        db, msg = _open()
        if db is None:
            return msg
        try:
            v, found, note = _found(db, function, version, binary)
            if len(found) > MAX_FOUND:
                return (f"'{function}' matches {len(found)} functions in {v}; pass binary=. First ones: " +
                        ", ".join(f"{b} @{a:08x}" for b, a in found[:MAX_FOUND]))
            have = internals.versions(db)
            targets = [internals.resolve_version(db, t) for t in to_versions] if to_versions else [x for x in have if x != v]
            targets = [t for t in targets if t != v]
            if not targets:
                return f"Only {v} is indexed: build the index for more versions. Indexed: {', '.join(have)}."
            out = []
            if note:
                out.append(note)
            for b, a in found:
                out.append(f"{v} {_label(db, v, b, a)}")
                for t in targets:
                    internals_match.ensure(db, v, t)
                    hit = internals_match.lookup(db, v, t, b, a)
                    if hit:
                        tb, ta, conf, ev = hit
                        ev = ev if len(ev) <= EVIDENCE_CHARS else ev[: EVIDENCE_CHARS - 3] + "..."
                        out.append(f"  {t}: {_label(db, t, tb, ta)}  [{conf}] {ev}")
                    else:
                        out.append(f"  {t}: no counterpart found with enough evidence")
            out.append(CAUTION)
            return _cap("\n".join(out))
        except ValueError as e:
            return str(e)
        except sqlite3.Error as e:
            return f"The function index couldn't be read ({e}). Rebuild it with `python -m d2mcp.internals build`."
        finally:
            db.close()

    @_doc
    def function_fingerprint(function: str, version: str, binary: str | None = None) -> str:
        """What the function index recorded for one function of one version: its names (Ghidra's, its export
        ordinals, names from the D2MOO and Redivivus source clones), length, the strings it uses, its distinctive
        constants, and how many functions and imports it calls. Useful to see why a function_across_versions match
        was made, or to pick a string to search for with decomp_search when it wasn't.
        function, version and binary as for function_across_versions. Strings shown as label: are only known from
        Ghidra's 32-character labels. Up to 6 strings and 8 constants."""
        db, msg = _open()
        if db is None:
            return msg
        try:
            v, found, note = _found(db, function, version, binary)
            out = [note] if note else []
            for b, a in found[:MAX_FOUND]:
                row = internals.fn_row(db, v, b, a)
                strs, consts, imports, callees = (json.loads(x) for x in row[7:11])
                out.append(f"{v} {_label(db, v, b, a)}")
                out.append(f"  {row[6]} lines ({internals.size_class(row[6])}), calls {len(callees)} of the binary's own "
                           f"functions and {len(imports)} other names")
                if strs:
                    shown = [("label:" + s[1:]) if s.startswith("\0") else json.dumps(s[:80]) for s in strs[:MAX_STRINGS]]
                    out.append(f"  strings ({len(strs)}): " + ", ".join(shown))
                if consts:
                    out.append(f"  constants ({len(consts)}): " + ", ".join(f"0x{c:x}" for c in consts[:MAX_CONSTS]))
                if imports:
                    out.append("  calls by name: " + ", ".join(imports[:10]) + (" ..." if len(imports) > 10 else ""))
            if len(found) > MAX_FOUND:
                out.append(f"[{len(found) - MAX_FOUND} more functions match: pass binary=.]")
            return _cap("\n".join(out))
        except ValueError as e:
            return str(e)
        except sqlite3.Error as e:
            return f"The function index couldn't be read ({e}). Rebuild it with `python -m d2mcp.internals build`."
        finally:
            db.close()

    @_doc
    def function_index_status() -> str:
        """Which game versions the cross-version function index covers: functions, binaries and export ordinals per
        version, whether strings are known in full, and how many names were joined from the source clones. Says how
        to build the index when it isn't built."""
        try:
            return internals.status()
        except sqlite3.Error as e:
            return f"The function index couldn't be read ({e}). Rebuild it with `python -m d2mcp.internals build`."

    return [function_across_versions, function_fingerprint, function_index_status]
