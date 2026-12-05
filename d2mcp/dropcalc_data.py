"""
What the drop and monster calculators (dropcalc.py, dropcalc_monster.py, dropcalc_affix.py) share: reading one
version's tables by column name, telling which rule set a table set follows, and finding a monster, super unique,
area or item by name.

Everything is read through gamedata, so it works on any table set loaded there: a vanilla patch or a mod.

Rule sets, told apart by the tables themselves (a mod keeps the layout of the patch it's built on):
- "1.10+": TreasureClassEx has group/level columns, MonStats has noRatio, and MonLvl exists. The rules were read
  from D2MOO (1.10f) and the quality roll checked against the 1.13c D2Game.dll.
- "1.09": flat per-difficulty MonStats columns, no MonLvl, no treasure class groups.
- Resurrected's tables are refused by the drop calculator: its code wasn't read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .gamedata import D2R_VERSIONS, DEFAULT_VERSION, gamedata

NO_GAME_DATA = ("The game data tables aren't set up: none have been imported. Import them from your own game files "
                "with `python -m d2mcp.tables import <version> <folder, zip or mpq>` (see the README).")

DIFFICULTIES = ("normal", "nightmare", "hell")
DIFF_SUFFIX = ("", "(N)", "(H)")
MONSTER_TYPES = ("normal", "champion", "unique", "minion")


class CalcError(Exception):
    """A message for the caller: bad input, missing tables, or a version whose rules aren't supported."""


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def to_int(text: str, default: int = 0) -> int:
    text = (text or "").strip()
    if not text:
        return default
    try:
        return int(text)
    except ValueError:
        try:
            return int(float(text))
        except ValueError:
            return default


def cdiv(a: int, b: int) -> int:
    """Integer division as C does it (towards zero); 0 when dividing by 0, where the game would have crashed."""
    if b == 0:
        return 0
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


class Sheet:
    """One table, read by column name (case-insensitive; the first column of a name wins, as in the game)."""

    def __init__(self, name: str, columns: list[str], rows: list[list[str]]):
        self.name = name
        self.columns = columns
        self.cols: dict[str, int] = {}
        for i, c in enumerate(columns):
            self.cols.setdefault(c.strip().lower(), i)
        # The game's table compiler skips the separator lines whose first cell is "Expansion".
        self.rows = [r for r in rows if r and r[0].strip().lower() != "expansion"]

    def has(self, col: str) -> bool:
        return col.lower() in self.cols

    def get(self, row: list[str], col: str, default: str = "") -> str:
        i = self.cols.get(col.lower())
        return row[i].strip() if i is not None and i < len(row) else default

    def num(self, row: list[str], col: str, default: int = 0) -> int:
        return to_int(self.get(row, col), default)


class Tables:
    """One version's tables."""

    def __init__(self, version: str):
        self.version = version
        self._sheets: dict[str, Sheet | None] = {}

    def sheet(self, file: str) -> Sheet | None:
        key = file.lower()
        if key not in self._sheets:
            t = gamedata.table(self.version, file)
            self._sheets[key] = Sheet(t.name, t.columns, t.rows) if t is not None else None
        return self._sheets[key]

    def need(self, file: str) -> Sheet:
        s = self.sheet(file)
        if s is None:
            raise CalcError(gamedata.missing_note(self.version, file + ".txt") + " This calculator needs it.")
        return s

    @property
    def is_d2r(self) -> bool:
        return self.version in D2R_VERSIONS

    @property
    def rules(self) -> str:
        """'1.10+' or '1.09', from the tables' layout."""
        mon = self.need("monstats")
        return "1.10+" if mon.has("noRatio") and mon.has("Id") else "1.09"

    def label(self) -> str:
        m = gamedata.manifest.get(self.version, {})
        kind = "a mod's live tables" if m.get("live") else ""
        return f"{self.version}{f' ({kind})' if kind else ''}"


def open_tables(version: str | None) -> Tables:
    if not gamedata.manifest:
        raise CalcError(NO_GAME_DATA)
    v = (version or DEFAULT_VERSION).strip().lstrip("v")
    if v not in gamedata.manifest:
        raise CalcError(f"No data for version '{version or DEFAULT_VERSION}'. Versions: {', '.join(gamedata.versions)}. "
                        "Import yours with `python -m d2mcp.tables import <version> <folder, zip or mpq>`.")
    return Tables(v)


def difficulty_index(difficulty: str) -> int:
    d = norm(difficulty or "hell")
    if d in ("0", "norm", "normal"):
        return 0
    if d in ("1", "nm", "night", "nightmare"):
        return 1
    if d in ("2", "h", "hell"):
        return 2
    raise CalcError("difficulty is 'normal', 'nightmare' or 'hell'.")


# ----------------------------------------------------------------------
# Monsters, super uniques, areas
# ----------------------------------------------------------------------


@dataclass
class Monster:
    """A MonStats row. `index` is its row number, which is the class id the game uses."""
    index: int
    id: str
    name: str
    row: list[str]
    sheet: Sheet

    def get(self, col: str) -> str:
        return self.sheet.get(self.row, col)

    def num(self, col: str, default: int = 0) -> int:
        return self.sheet.num(self.row, col, default)

    def flag(self, col: str) -> bool:
        return self.num(col) != 0


@dataclass
class SuperUnique:
    index: int
    key: str
    name: str
    row: list[str]
    sheet: Sheet


def monsters(t: Tables) -> list[Monster]:
    s = t.need("monstats")
    if t.rules == "1.10+":
        return [Monster(i, s.get(r, "Id"), s.get(r, "NameStr") or s.get(r, "Id"), r, s) for i, r in enumerate(s.rows)]
    # 1.09 and earlier: "Class" is the row's name and "namco" its string key.
    return [Monster(i, s.get(r, "Class"), s.get(r, "namco") or s.get(r, "Class"), r, s) for i, r in enumerate(s.rows)]


def super_uniques(t: Tables) -> list[SuperUnique]:
    s = t.sheet("superuniques")
    if s is None:
        return []
    key = "Superunique" if s.has("Superunique") else "Name"
    return [SuperUnique(i, s.get(r, key), s.get(r, "Name") or s.get(r, key), r, s) for i, r in enumerate(s.rows)]


def _pick(candidates: list, keys, want: str):
    """Exact (normalised) match on any key, in order; None when nothing matches."""
    for c in candidates:
        if any(norm(k) == want for k in keys(c) if k):
            return c
    return None


def find_monster(t: Tables, name: str) -> Monster | None:
    mons = monsters(t)
    want = norm(name)
    if not want:
        return None
    if name.strip().isdigit():
        i = int(name.strip())
        return mons[i] if i < len(mons) else None
    return _pick(mons, lambda m: (m.id,), want) or _pick(mons, lambda m: (m.name,), want)


def find_super_unique(t: Tables, name: str) -> SuperUnique | None:
    """A super unique by key or name; a leading 'The' may be left out ('Countess' finds 'The Countess')."""
    want = norm(name)
    if not want:
        return None
    sus = super_uniques(t)
    return _pick(sus, lambda s: (s.key, s.name), want) or _pick(sus, lambda s: (s.key, s.name), "the" + want)


def suggest_sources(t: Tables, name: str, limit: int = 8) -> list[str]:
    want = norm(name)
    out: list[str] = []
    if not want:
        return out
    for m in monsters(t):
        if want in norm(m.id) or want in norm(m.name):
            out.append(m.id if m.name == m.id else f"{m.id} ({m.name})")
    for s in super_uniques(t):
        if want in norm(s.key) or want in norm(s.name):
            out.append(s.key)
    return out[:limit]


@dataclass
class Area:
    index: int
    name: str
    title: str
    row: list[str]
    sheet: Sheet

    def level(self, difficulty: int) -> int:
        """The area's monster level in an expansion game: DATATBLS_GetMonsterLevelInArea (D2MOO, LevelsTbls.cpp)."""
        return self.sheet.num(self.row, f"MonLvl{difficulty + 1}Ex")

    def label(self) -> str:
        return self.title if self.title and self.title != self.name else self.name


def areas(t: Tables) -> list[Area]:
    s = t.need("levels")
    out = []
    for i, r in enumerate(s.rows):
        out.append(Area(s.num(r, "Id", i), s.get(r, "Name"), s.get(r, "LevelName"), r, s))
    return out


def find_area(t: Tables, name: str) -> Area:
    all_areas = areas(t)
    text = str(name).strip()
    if text.isdigit():
        hit = next((a for a in all_areas if a.index == int(text)), None)
        if hit:
            return hit
    want = norm(text)
    hit = _pick(all_areas, lambda a: (a.name, a.title), want)
    if hit:
        return hit
    close = [a for a in all_areas if want and (want in norm(a.name) or want in norm(a.title))]
    if len(close) == 1:
        return close[0]
    hint = f" Close: {', '.join(a.label() + f' (id {a.index})' for a in close[:10])}." if close else ""
    raise CalcError(f"No area called '{name}' in Levels.txt (give its Name, LevelName or Id).{hint}")


def areas_with(t: Tables, monster_id: str) -> list[Area]:
    """Areas whose Levels.txt monster lists (mon, nmon, umon) name the monster."""
    want = monster_id.lower()
    out = []
    for a in areas(t):
        cols = [f"{p}{i}" for p in ("mon", "nmon", "umon") for i in range(1, 11)]
        if any(a.sheet.get(a.row, c).lower() == want for c in cols):
            out.append(a)
    return out


@dataclass
class Spawn:
    """A monster as it stands in a game: which row, which kind, and its level."""
    monster: Monster
    kind: str                 # normal, champion, unique, minion
    super_unique: SuperUnique | None
    difficulty: int
    level: int                # the level it has in the game (with the champion/unique bonus)
    base_level: int           # before that bonus: what its life, defence and experience are scaled from
    area: Area | None
    notes: list[str]

    @property
    def title(self) -> str:
        if self.super_unique:
            return f"{self.super_unique.key} (super unique, {self.monster.id})"
        return f"{self.monster.id}{f' ({self.monster.name})' if self.monster.name != self.monster.id else ''}, {self.kind}"

    @property
    def scales(self) -> bool:
        """Whether Nightmare/Hell take the level from the area: not for noRatio or boss rows."""
        return not self.monster.flag("noRatio") and not self.monster.flag("boss")


LEVEL_BONUS = {"normal": 0, "champion": 2, "unique": 3, "minion": 3}


def spawn(t: Tables, monster: Monster, kind: str, su: SuperUnique | None, difficulty: int, area: str | None) -> Spawn:
    """The monster's level, as MONSTER_InitializeStatsAndSkills (D2MOO, D2Game Monster.cpp) sets it in an expansion
    game: MonStats Level/Level(N)/Level(H), except in Nightmare and Hell for rows that are neither noRatio nor boss,
    which take the area's level (Levels.txt MonLvl2Ex/MonLvl3Ex). Unique monsters, super uniques and their minions
    then get +3 (MONSTERUNIQUE_UMod4_LevelBonus); champions get that +3 and -1 (MONSTERUNIQUE_UMod16_Champion)."""
    notes: list[str] = []
    where: Area | None = find_area(t, area) if area else None
    base = monster.num("Level" + DIFF_SUFFIX[difficulty])
    by_area = t.rules == "1.10+" and difficulty > 0 and not monster.flag("noRatio") and not monster.flag("boss")
    if by_area:
        if where is None:
            found = areas_with(t, monster.id) if su is None else []
            levels = {a.level(difficulty) for a in found}
            if len(levels) == 1:
                where = found[0]
                if len(found) > 1:
                    notes.append(f"area not given: every area listing it has level {levels.pop()} ({', '.join(a.label() for a in found[:6])})")
                else:
                    notes.append(f"area not given: used {where.label()}, the only area listing it")
            else:
                options = ", ".join(f"{a.label()} ({a.level(difficulty)})" for a in found[:14])
                raise CalcError(
                    f"In {DIFFICULTIES[difficulty].title()} {su.key if su else monster.id} takes its level from the area it's in "
                    f"(MonStats Level{DIFF_SUFFIX[difficulty]} {base} is not used): give area=<Levels.txt Name, LevelName or Id>."
                    + (f" Areas listing it, with their level: {options}." if options else
                       " Super uniques aren't tied to an area in the tables." if su else ""))
        base = where.level(difficulty)
        if base <= 0:
            raise CalcError(f"{where.label()} has no MonLvl{difficulty + 1}Ex in Levels.txt.")
    elif where is not None:
        notes.append("area ignored: " + ("Normal difficulty uses MonStats Level" if difficulty == 0 else "a boss/noRatio row keeps its MonStats level"))
        where = None
    if su is not None:
        kind = "unique"
    return Spawn(monster, kind, su, difficulty, max(base + LEVEL_BONUS[kind], 1), base, where, notes)


def resolve_spawn(t: Tables, source: str, monster_type: str, difficulty: int, area: str | None) -> Spawn | None:
    """A monster (MonStats id or name) or super unique as a Spawn; None when the name is neither."""
    kind = norm(monster_type or "normal")
    kind = {"boss": "unique", "superunique": "unique", "champ": "champion"}.get(kind, kind)
    if kind not in MONSTER_TYPES:
        raise CalcError(f"monster_type is one of {', '.join(MONSTER_TYPES)}.")
    mons = monsters(t)
    want = norm(source)
    monster = _pick(mons, lambda m: (m.id,), want) if want else None
    if monster is None:
        su = find_super_unique(t, source)
        if su is not None:
            cls = su.sheet.get(su.row, "Class")
            monster = _pick(mons, lambda m: (m.id,), norm(cls))
            if monster is None:
                raise CalcError(f"Super unique {su.key} has Class '{cls}', which isn't in MonStats.")
            return spawn(t, monster, "unique", su, difficulty, area)
        monster = find_monster(t, source)
    if monster is None:
        return None
    return spawn(t, monster, kind, None, difficulty, area)
