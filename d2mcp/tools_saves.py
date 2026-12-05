"""
The saves group: inspect_save reads a character save (.d2s) at a path on the machine the server runs on and says
what's in it. It never writes. The reading is in saves.py; this module turns it into text. A host that shouldn't
read local files leaves the group out.

No `from __future__ import annotations` here: the tools' annotations must be real objects.
"""

import datetime
import inspect
import logging
from pathlib import Path
from typing import Callable

from . import saves as sv

log = logging.getLogger(__name__)

MAX_CHARS = 12_000
ITEMS_SHOWN = 60
DIFFICULTIES = ("Normal", "Nightmare", "Hell")


def _doc(f):
    """The docstring as it reads on a module-level function (continuation lines indented four spaces)."""
    lines = inspect.cleandoc(f.__doc__).split("\n")
    f.__doc__ = "\n".join([lines[0], *(("    " + line) if line else "" for line in lines[1:])])
    return f


def _read(path: str) -> tuple[Path, bytes]:
    if not isinstance(path, str) or not path.strip():
        raise sv.SaveError("no path given")
    p = Path(path.strip()).expanduser()
    if not p.is_file():
        raise sv.SaveError(f"there's no file at {p}")
    if p.stat().st_size > sv.MAX_FILE:
        raise sv.SaveError(f"{p} is {p.stat().st_size:,} bytes: far bigger than any save")
    return p, p.read_bytes()


def _date(t: int) -> str:
    try:
        return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (OverflowError, OSError, ValueError):
        return str(t)


def _last_town(s: sv.Save) -> str:
    here = [(i, b) for i, b in enumerate(s.town) if b & 0x80]
    if not here:
        return ""
    i, b = here[0]
    return f"last played in {DIFFICULTIES[i]}, Act {(b & 0x7F) + 1}"


def _progress(s: sv.Save) -> str:
    p = s.acts_completed
    per = 5 if s.expansion else 4
    done = [d for i, d in enumerate(DIFFICULTIES) if p >= per * (i + 1)]
    line = f"{p} acts completed" + (f" ({', '.join(done)} finished)" if done else "")
    town = _last_town(s)
    return line + (f"; {town}" if town else "")


def _merc(s: sv.Save, t: "sv.SaveTables | None") -> str:
    m = s.merc
    if m is None:
        return "none"
    kind = f"hireling Id {m['id']}"
    sheet = t.t.sheet("hireling") if t is not None else None
    if sheet is not None:
        row = next((r for r in sheet.rows if sheet.num(r, "Id", -1) == m["id"]), None)
        if row is not None:
            bits = [sheet.get(row, c) for c in ("Hireling", "SubType") if sheet.get(row, c)]
            diff = sheet.num(row, "Difficulty")
            kind += f" ({', '.join(bits)}{f', difficulty {diff}' if diff else ''})"
    return (f"{kind}, experience {m['experience']:,}, name index {m['name_index']}, "
            f"{'dead' if m['dead'] else 'alive'}")


def _stat_value(st: sv.Stat) -> str:
    if st.id in sv.FIXED_POINT:
        whole = st.value / 256
        return f"{whole:g}" if st.value % 256 == 0 else f"{whole:.2f} (stored {st.value})"
    return f"{st.value:,}"


def _stats(s: sv.Save) -> str:
    if s.stats is None:
        return ""
    parts = [f"{st.name}{f'[{st.param}]' if st.param is not None else ''} {_stat_value(st)}" for st in s.stats]
    return "Stats: " + ("; ".join(parts) or "none") + (f" [{s.stats_note}]" if s.stats_note else "")


def _skills(s: sv.Save, t: "sv.SaveTables | None") -> str:
    if s.skills is None:
        return ""
    named = t is not None and any(name for _, _, name in s.skills)
    spent = [(lvl, sid, name) for lvl, sid, name in s.skills if lvl]
    head = f"Skills ({len(s.skills)} class skills"
    if not named:
        head += ", ids assume vanilla skills.txt; give tables for names" if s.cls < 7 else ", no tables for names"
    head += "): "
    if not spent:
        return head + "no points in any."
    return head + ", ".join(f"{name or f'skill {sid}'} {lvl}" for lvl, sid, name in spent)


def _item_line(it: sv.Item) -> str:
    bits = [sv.location(it)]
    if it.ear:
        bits.append(f"ear of {it.ear}")
    if it.compact:
        bits.append("simple")
    else:
        bits.append(f"{sv.QUALITIES.get(it.quality, f'quality {it.quality}')}, ilvl {it.level}")
    if it.unique:
        bits.append(it.unique)
    if it.flags & sv.F_ETHEREAL:
        bits.append("ethereal")
    if it.compact is False and not it.flags & sv.F_IDENTIFIED:
        bits.append("unidentified")
    if it.sockets is not None:
        bits.append(f"{it.sockets} sockets, {len(it.children)} filled")
    if it.runeword is not None:
        bits.append(f"runeword (id field {it.runeword})")
    if it.personalized:
        bits.append(f"personalized by {it.personalized}")
    if it.quantity is not None:
        bits.append(f"quantity {it.quantity}")
    if it.gold is not None:
        bits.append(f"{it.gold:,} gold")
    if it.defense is not None:
        bits.append(f"defense {it.defense}")
    if it.durability is not None and it.durability[1]:
        bits.append(f"durability {it.durability[0]}/{it.durability[1]}")
    nprops = sum(len(p) for _, p in it.props)
    if nprops:
        bits.append(f"{nprops} propert{'y' if nprops == 1 else 'ies'}")
    return f"{it.name or '?'} [{it.code}]: " + "; ".join(bits)


def _props(it: sv.Item, indent: str) -> list[str]:
    out = []
    for label, stats in it.props:
        if not stats:
            continue
        text = ", ".join(f"{st.name}{f'[{st.param}]' if st.param is not None else ''}={st.value}" for st in stats)
        out.append(f"{indent}{label + ': ' if label else ''}{text}")
    if it.detail:
        out.append(f"{indent}({'; '.join(it.detail)})")
    return out


def _items(s: sv.Save, t: "sv.SaveTables | None", detail: bool, start: int) -> list[str]:
    out = []
    if s.family == "d2r":
        lst = s.lists[0] if s.lists else None
        if lst is not None and lst.count is not None:
            out.append(f"Items: the player list holds {lst.count} item{'s' if lst.count != 1 else ''} (not counting "
                       "socketed ones). This reader doesn't decode Resurrected's item records, so the items "
                       "themselves, the corpse and the mercenary's items aren't listed.")
        elif lst is not None:
            out.append(f"Items: {lst.error}.")
        return out
    if t is None or not t.has_items:
        lst = s.lists[0] if s.lists else None
        count = f"the player list holds {lst.count} items" if lst and lst.count is not None else "not read"
        out.append(f"Items: {count}. To list them, give a table set with itemstatcost, weapons, armor, misc and "
                   "itemtypes (version).")
        return out
    n = 0
    shown = 0
    for lst in s.lists + ([s.golem] if s.golem else []):
        kids = sum(len(i.children) for i in lst.items)
        out.append(f"{lst.label[:1].upper() + lst.label[1:]} items: {lst.count}" + (f" (+{kids} socketed)" if kids else "")
                   + (":" if lst.items else ""))
        for it in lst.items:
            n += 1
            if n <= start or shown >= ITEMS_SHOWN:
                continue
            shown += 1
            out.append(f"  {n}. {_item_line(it)}")
            if detail:
                out += _props(it, "      ")
            for c in it.children:
                out.append(f"      socketed: {_item_line(c)}")
                if detail:
                    out += _props(c, "        ")
        if lst.error:
            out.append(f"  Stopped: {lst.error}.")
    if n > start + shown:
        out.append(f"[{n - start - shown} more items: item_start={start + shown} for the next ones]")
    return out


def _report(p: Path, s: sv.Save, t: "sv.SaveTables | None", tables_line: str, detail: bool, start: int) -> str:
    fam = s.layout.label if s.layout else ("Resurrected" if s.family == "d2r" else "Legacy")
    out = [f"{p.name}: {fam} character save, version {s.version}, {s.size:,} bytes; {tables_line}."]
    ck = (f"Checksum: matches ({s.stored_checksum:#010x})." if s.checksum_ok else
          f"Checksum: WRONG: stored {s.stored_checksum:#010x}, the file's bytes give {s.computed_checksum:#010x}; "
          "the game refuses a save whose checksum doesn't match (edited without fixing it, or damaged).")
    size = ("" if s.size_field == s.size else
            f" Size field says {s.size_field:,} bytes but the file has {s.size:,}; the game refuses it.")
    out.append(ck + size)
    if s.extended:
        out.append("This save is in D2RLoader's extended format (bytes 6-7 read 'RD'): wider stat, skill and item "
                   "ids whose widths aren't documented, so nothing past the header is read.")
        return "\n".join(out)
    if s.layout is None:
        out.append(f"This reader has no layout for version {s.version} (it reads 96 and 105): only the signature, "
                   "size and checksum are read.")
        return "\n".join(out)
    cls = sv.CLASSES[s.cls] if s.cls < len(sv.CLASSES) else f"class {s.cls}"
    if s.family == "d2r":
        # Only two bits of this word are documented for version 105: 0x4 hardcore, 0x8 has died.
        flags = [f"flags word {s.status:#010x}"]
        flags += [what for bit, what in ((0x04, "hardcore"), (0x08, "has died")) if s.status & bit]
        dates = [f"{what} {_date(t)}" for what, t in (("created", s.created), ("last played", s.saved)) if t]
        out.append(f"Character: {s.name or '(no name)'}, level {s.level} {cls}; {', '.join(flags)}."
                   + (f" {'; '.join(dates).capitalize()}." if dates else ""))
        town = _last_town(s)
        if town:
            out.append(f"Progress: {town} (acts completed aren't decoded for this version).")
        out.append(f"Mercenary: {_merc(s, t)}.")
        for line in (_stats(s), _skills(s, t)):
            if line:
                out.append(line)
        out += _items(s, t, detail, start)
        if s.warnings:
            out.append("Problems: " + "; ".join(s.warnings) + ".")
        return "\n".join(out)
    flags = ["expansion" if s.expansion else "classic"]
    if s.status & 0x04:
        flags.append("hardcore")
    if s.status & 0x08:
        flags.append("has died (the dead flag; for a hardcore character it means dead)")
    if s.status & 0x40:
        flags.append("ladder")
    dates = [f"{what} {_date(t)}" for what, t in (("created", s.created), ("last saved", s.saved)) if t]
    out.append(f"Character: {s.name or '(no name)'}, level {s.level} {cls}; {', '.join(flags)}."
               + (f" {'; '.join(dates).capitalize()}." if dates else ""))
    if s.status & 1:
        out.append("This is a new character's file, written at creation: only the header exists until the first "
                   "game saves it.")
        return "\n".join(out)
    out.append(f"Progress: {_progress(s)}.")
    out.append(f"Mercenary: {_merc(s, t)}.")
    for line in (_stats(s), _skills(s, t)):
        if line:
            out.append(line)
    out += _items(s, t, detail, start)
    if s.family == "legacy" and s.end is not None and s.end != s.size:
        s.warnings.append(f"the last section ends at byte {s.end:#x} but the file has {s.size:#x} bytes")
    if s.warnings:
        out.append("Problems: " + "; ".join(s.warnings) + ".")
    text = "\n".join(out)
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS].rsplit("\n", 1)[0] + "\n[cut short: use item_start to page, or item_detail=False]"
    return text


def tools() -> list[Callable]:
    @_doc
    def inspect_save(path: str, version: str | None = None, item_detail: bool = False, item_start: int = 0) -> str:
        """What a Diablo II character save (.d2s) on this machine holds, read without changing it: the header
        (version, size, whether the checksum matches), name, class, level, hardcore/expansion/ladder/died flags,
        acts completed and where the character last was, the mercenary, the stats section (strength, life,
        experience, gold...), points in each class skill, and the items: where each is, simple or full, quality,
        item level, ethereal, sockets and what fills them, runeword, personalized, quantity, durability.
        path: the .d2s file. version: the table set to read it with (a version imported with
        `python -m d2mcp.tables`, e.g. '1.13c', a mod's name, or 'd2r'); left out, the default Legacy set (or 'd2r'
        for a Resurrected save) is used when loaded. A mod's save needs the mod's own tables: its itemstatcost.txt
        sets the stat widths. item_detail: list each item's properties (stat name=value), its affix ids and set or
        unique row. item_start: skip this many items (the reply lists up to 60 at a time).
        Reads Legacy version 96 saves (the layout 1.14d writes) completely. Resurrected version 105 saves: header
        (with the flags word raw), stats and skills, and the item count only; this reader doesn't decode their item
        records. Other versions, and D2RLoader's extended format: the signature, size and checksum only.
        Affix ids and the runeword field are given as stored, not as names."""
        try:
            p, data = _read(path)
            s = sv.read_header(data)
            t, tables_line = sv.find_tables(version, s.family)
            s = sv.read_save(data, t)
            return _report(p, s, t, tables_line, bool(item_detail), max(0, int(item_start)))
        except sv.SaveError as e:
            return f"Couldn't read that save: {e}."
        except OSError as e:
            return f"Couldn't read that save: {e}"
        except Exception as e:  # a tool's last line of defence
            log.exception("inspect_save")
            return f"Couldn't read that save: {type(e).__name__}: {e}"

    return [inspect_save]
