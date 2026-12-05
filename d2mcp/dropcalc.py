"""
Exact drop chances from a table set's treasure classes, for the 1.10+ rule set (see dropcalc_data.py).

The rules follow the game's code as reconstructed in D2MOO (1.10f); each step names the function it mirrors:

- DATATBLS_CreateItemTypeTreasureClasses (D2Common MonsterTbls.cpp): the item-type classes ("armo3" ... "weap87"),
  one per item type with TreasureClass=1 and per level step of 3, holding the spawnable non-quest items of that type
  whose level is in (step-3, step], each weighted by its own type's Rarity.
- DATATBLS_LoadTreasureClassExTxt / DATATBLS_ParseTreasureClassItem: an entry is an item code, else an earlier
  treasure class, else a unique's index, else a set item's index; entries that are none of these are dropped.
- MONSTERMODE_DropTreasure (D2Game MonsterMode.cpp): which MonStats/SuperUniques column gives the class.
- ITEMS_DropTreasureClassById + DATATBLS_GetTreasureClassExRecordFromIdAndLevel: the Nightmare/Hell upgrade along a
  class's group by monster level.
- D2GAME_DropTC_6FC51360 (D2Game Items.cpp): picks, negative picks, NoDrop by player count, nested classes, the
  quality roll with magic find, the limit of 6 items. The quality roll was also read in the 1.13c D2Game.dll
  (function at 0x6FC2FC40): same formula.
- ITEMMODE_AssignItemQualityAndProperties (D2Game ItemMode.cpp) and ITEMS_RollSetItem (ItemsMagic.cpp): which
  unique or set item a unique/set roll becomes, and what a failed roll turns into.

The chance of "at least one per kill" is computed exactly, not simulated: a treasure class is a 7x7 transfer matrix
over the number of items already dropped (0..6, where 6 ends the drop), holding the probability that the wanted
item hasn't dropped yet.

Not modelled (the tools say so): a unique that already dropped in the same game can't drop again (it becomes a
rare); classic (non-expansion) games; rare/magic rolls that fail for lack of affixes; an item that finds no room
on the ground.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .dropcalc_data import CalcError, Sheet, Spawn, Tables, cdiv, norm

MAX_DROPS = 6          # D2GAME_DropTC: nMaxItems = 6
SIZE = MAX_DROPS + 1
TYPE_TC_LEVELS = range(3, 97, 3)
COW_KING_SET = 29      # ITEMS_RollSetItem: set 29 only from a monster of class MONSTER_HELLBOVINE
HELL_BOVINE = 391
QUALITIES = ("unique", "set", "rare", "magic", "superior", "normal", "low")


@dataclass
class Item:
    index: int
    code: str
    name: str
    type: str
    type2: str
    level: int
    quest: bool
    unique_flag: bool
    spawnable: bool
    uber: bool = False
    class_specific: bool = False


@dataclass
class ItemType:
    code: str
    equiv: tuple[str, ...]
    magic: bool
    rare: bool
    normal: bool
    treasure_class: bool
    rarity: int
    cls: str


@dataclass
class Unique:
    index: int
    name: str
    code: str
    level: int
    rarity: int
    enabled: bool
    ladder: bool


@dataclass
class SetItem:
    index: int
    name: str
    code: str
    level: int
    rarity: int
    set_index: int
    set_name: str


@dataclass
class Entry:
    kind: str        # item, tc, unique, set
    ref: int         # item index, or treasure class index
    prob: int
    forced: int = -1  # the unique / set item index for unique and set entries


@dataclass
class TC:
    index: int
    name: str
    group: int = 0
    level: int = 0
    picks: int = 1
    nodrop: int = 0
    mods: tuple[int, int, int, int] = (0, 0, 0, 0)   # unique, set, rare, magic
    entries: list[Entry] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return sum(e.prob for e in self.entries)


class DropTables:
    """The item, quality and treasure class tables of one version, linked the way the game links them."""

    def __init__(self, t: Tables):
        if t.is_d2r:
            raise CalcError(f"Drop chances are not supported for {t.version}: Resurrected's drop code wasn't read, "
                            "and it differs from Legacy (terror zones, its own tables). Use a Legacy version.")
        tcx = t.need("treasureclassex")
        if t.rules != "1.10+" or not tcx.has("group"):
            raise CalcError(
                f"Drop chances are not supported for {t.version}: its tables follow the 1.09 or earlier layout (no "
                "treasure class groups, no MonLvl), and that version's drop code differs from 1.10+ (the quality roll "
                "has no magic-find diminishing returns, item-type classes and levels work differently). Only 1.10 "
                "and later rules are implemented.")
        self.t = t
        self._load_types(t.need("itemtypes"))
        self._load_items(t)
        self._load_uniques(t.need("uniqueitems"))
        self._load_sets(t)
        self._load_ratios(t.need("itemratio"))
        self._load_tcs(tcx)
        self._reach: dict[int, frozenset[int]] = {}

    # -- item types ------------------------------------------------------

    def _load_types(self, s: Sheet) -> None:
        self.types: dict[str, ItemType] = {}
        self.type_order: list[str] = []
        for r in s.rows:
            code = s.get(r, "Code")
            if not code or code in self.types:
                continue
            self.types[code] = ItemType(
                code, tuple(e for e in (s.get(r, "Equiv1"), s.get(r, "Equiv2")) if e), s.num(r, "Magic") != 0,
                s.num(r, "Rare") != 0, s.num(r, "Normal") != 0, s.num(r, "TreasureClass") != 0,
                s.num(r, "Rarity"), s.get(r, "Class"))
            self.type_order.append(code)
        self._kinds: dict[str, frozenset[str]] = {}

    def kinds(self, code: str) -> frozenset[str]:
        """An item type with everything it counts as through Equiv1/Equiv2."""
        if code not in self._kinds:
            seen: set[str] = set()
            todo = [code]
            while todo:
                c = todo.pop()
                if c in seen or c not in self.types:
                    continue
                seen.add(c)
                todo.extend(self.types[c].equiv)
            self._kinds[code] = frozenset(seen)
        return self._kinds[code]

    def is_a(self, item: Item, type_code: str) -> bool:
        return type_code in self.kinds(item.type) or (bool(item.type2) and type_code in self.kinds(item.type2))

    # -- items -----------------------------------------------------------

    def _load_items(self, t: Tables) -> None:
        self.items: list[Item] = []
        self.by_code: dict[str, Item] = {}
        raw = []
        for file in ("weapons", "armor", "misc"):
            s = t.need(file)
            for r in s.rows:
                code = s.get(r, "code")
                if not code or code in self.by_code:
                    continue
                item = Item(len(self.items), code, s.get(r, "name") or code, s.get(r, "type"), s.get(r, "type2"),
                            s.num(r, "level"), s.num(r, "quest") != 0, s.num(r, "unique") != 0,
                            s.num(r, "spawnable") != 0)
                self.items.append(item)
                self.by_code[code] = item
                raw.append((item, s.get(r, "ubercode"), s.get(r, "ultracode")))
        for item, uber, ultra in raw:
            # ITEMS_GetQuestFromItemId (D2Common Items.cpp; misnamed): what ItemRatio's Uber column is matched against.
            item.uber = ((self.is_a(item, "armo") or self.is_a(item, "weap")) and item.code in (uber, ultra)
                         and item.type != "tpot" and not item.quest)
            # ITEMS_IsClassValidByItemId: ItemRatio's "Class Specific" is for item types with a Class.
            item.class_specific = bool(self.types[item.type].cls) if item.type in self.types else False

    # -- uniques and sets --------------------------------------------------

    def _load_uniques(self, s: Sheet) -> None:
        self.uniques = [
            Unique(i, s.get(r, "index"), s.get(r, "code"), s.num(r, "lvl"), s.num(r, "rarity"),
                   s.num(r, "enabled") != 0, s.num(r, "ladder") != 0)
            for i, r in enumerate(s.rows)
        ]
        self.uniques_of: dict[str, list[Unique]] = {}
        for u in self.uniques:
            self.uniques_of.setdefault(u.code, []).append(u)

    def _load_sets(self, t: Tables) -> None:
        sets = t.sheet("sets")
        set_index = {sets.get(r, "index"): i for i, r in enumerate(sets.rows)} if sets else {}
        s = t.need("setitems")
        self.set_items = [
            SetItem(i, s.get(r, "index"), s.get(r, "item"), s.num(r, "lvl"), s.num(r, "rarity"),
                    set_index.get(s.get(r, "set"), -1), s.get(r, "set"))
            for i, r in enumerate(s.rows)
        ]
        self.sets_of: dict[str, list[SetItem]] = {}
        for x in self.set_items:
            self.sets_of.setdefault(x.code, []).append(x)

    def _load_ratios(self, s: Sheet) -> None:
        self.ratios = [
            {c: s.num(r, c) for c in (
                "Version", "Uber", "Class Specific", "Unique", "UniqueDivisor", "UniqueMin", "Rare", "RareDivisor",
                "RareMin", "Set", "SetDivisor", "SetMin", "Magic", "MagicDivisor", "MagicMin", "HiQuality",
                "HiQualityDivisor", "Normal", "NormalDivisor")}
            for r in s.rows if s.get(r, "Unique")
        ]

    def ratio(self, item: Item) -> dict[str, int]:
        """DATATBLS_GetItemRatioTxtRecord (D2Common ItemsTbls.cpp) for an expansion item: the last row with the
        highest Version among those matching the item's Uber and Class Specific."""
        best = None
        for r in self.ratios:
            if bool(r["Uber"]) == item.uber and bool(r["Class Specific"]) == item.class_specific:
                if best is None or r["Version"] >= best["Version"]:
                    best = r
        if best is None:
            raise CalcError(f"ItemRatio.txt has no row for {item.code} (Uber={int(item.uber)}, Class Specific={int(item.class_specific)}).")
        return best

    # -- treasure classes --------------------------------------------------

    def _load_tcs(self, s: Sheet) -> None:
        self.tcs: list[TC] = [TC(0, "")]          # index 0 is the empty class: "no treasure class"
        self.tc_index: dict[str, int] = {}
        # DATATBLS_CreateItemTypeTreasureClasses
        for code in self.type_order:
            ty = self.types[code]
            if not ty.treasure_class:
                continue
            for step in TYPE_TC_LEVELS:
                tc = TC(len(self.tcs), f"{code}{step}", level=step - 3)
                for item in self.items:
                    if (not item.quest and item.spawnable and self.is_a(item, code)
                            and (code == "tpot" or not self.is_a(item, "tpot")) and step - 3 < item.level <= step
                            and item.type in self.types):
                        tc.entries.append(Entry("item", item.index, max(self.types[item.type].rarity, 1)))
                self.tcs.append(tc)
                self.tc_index.setdefault(tc.name, tc.index)
        self.first_table_tc = len(self.tcs)
        unique_index = {u.name: u.index for u in reversed(self.uniques) if u.name}
        set_index = {x.name: x.index for x in reversed(self.set_items) if x.name}
        for r in s.rows:
            name = s.get(r, "Treasure Class")
            if not name:
                break                               # the loader stops at the first row without a name
            tc = TC(len(self.tcs), name, s.num(r, "group"), s.num(r, "level"), s.num(r, "Picks") or 1,
                    s.num(r, "NoDrop"),
                    tuple(s.num(r, c) & 0xFFFF for c in ("Unique", "Set", "Rare", "Magic")))  # type: ignore[arg-type]
            for n in range(1, 11):
                text = s.get(r, f"Item{n}")
                if not text:
                    break                           # and at the first empty item of a row
                prob = s.num(r, f"Prob{n}")
                if prob <= 0:
                    tc.skipped.append(f"{text} (prob 0)")
                    continue
                what = text.replace('"', "").split(",")[0]
                if len(what) <= 4 and what in self.by_code:
                    tc.entries.append(Entry("item", self.by_code[what].index, prob))
                elif self.tc_index.get(what, 0) > 0:
                    tc.entries.append(Entry("tc", self.tc_index[what], prob))
                elif unique_index.get(what, 0) > 0 and self.uniques[unique_index[what]].code in self.by_code:
                    u = self.uniques[unique_index[what]]
                    tc.entries.append(Entry("unique", self.by_code[u.code].index, prob, u.index))
                elif what in set_index and self.set_items[set_index[what]].code in self.by_code:
                    x = self.set_items[set_index[what]]
                    tc.entries.append(Entry("set", self.by_code[x.code].index, prob, x.index))
                else:
                    tc.skipped.append(what)
            self.tcs.append(tc)
            # A class can only name classes above it: the name is linked after its own row is read.
            self.tc_index.setdefault(name, tc.index)
        self.tc_lower = {}
        for name, i in self.tc_index.items():
            self.tc_lower.setdefault(name.lower(), i)

    def find_tc(self, name: str) -> int:
        """A treasure class by name; 0 (nothing) when the name is empty or unknown, as the game's linker gives."""
        name = name.strip()
        return self.tc_index.get(name) or self.tc_lower.get(name.lower(), 0)

    def upgrade(self, index: int, level: int) -> int:
        """DATATBLS_GetTreasureClassExRecordFromIdAndLevel: move down the rows that follow in the same group while
        their level is at most the monster's."""
        if index <= 0 or index >= len(self.tcs):
            return 0
        tc = self.tcs[index]
        if level > 0 and tc.group:
            while tc.index + 1 < len(self.tcs):
                nxt = self.tcs[tc.index + 1]
                if nxt.group != tc.group or nxt.level > level:
                    break
                tc = nxt
        return tc.index

    def reach(self, index: int) -> frozenset[int]:
        """The base items a treasure class can drop, through its nested classes."""
        if index not in self._reach:
            out: set[int] = set()
            for e in self.tcs[index].entries:
                if e.kind == "tc":
                    out |= self.reach(e.ref)
                else:
                    out.add(e.ref)
            self._reach[index] = frozenset(out)
        return self._reach[index]

    # -- names -------------------------------------------------------------

    def find_item(self, name: str) -> tuple[str, int]:
        """('base', item index), ('unique', index) or ('set', index) for an item code or name."""
        text = name.strip()
        if text in self.by_code:
            return "base", self.by_code[text].index
        want = norm(text)
        pools = (("unique", [(u.name, u.index) for u in self.uniques if u.code in self.by_code]),
                 ("set", [(x.name, x.index) for x in self.set_items if x.code in self.by_code]),
                 ("base", [(i.name, i.index) for i in self.items]))
        if want:
            for test in (lambda n: n == want, lambda n: n.startswith(want), lambda n: want in n):
                hits = [(kind, i, n) for kind, pool in pools for n, i in pool if n and test(norm(n))]
                if hits and len({norm(h[2]) for h in hits}) == 1:
                    return hits[0][0], hits[0][1]      # one name (uniques before set items before bases)
                if hits:
                    names = ", ".join(sorted({h[2] for h in hits})[:12])
                    raise CalcError(f"'{name}' matches several items: {names}. Give one, or a base item's code.")
        raise CalcError(f"No item called '{name}' in this version's weapons, armor, misc, UniqueItems or SetItems "
                        "(use its code, or its name as the tables spell it).")


# ----------------------------------------------------------------------
# The calculation
# ----------------------------------------------------------------------


def effective_mf(mf: int, factor: int) -> int:
    """The divisor the quality roll uses for magic find: mf+100 up to 110, then diminishing returns
    (factor 250 for unique, 500 for set, 600 for rare; magic takes mf+100 as is). D2GAME_DropTC_6FC51360."""
    d = mf + 100
    if factor and d > 110:
        return cdiv(factor * (d - 100), d - 100 + factor) + 100
    return d


def _identity() -> list[list[float]]:
    return [[1.0 if i == j else 0.0 for j in range(SIZE)] for i in range(SIZE)]


def _mul(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
    # Both are upper triangular: an item count never goes down.
    out = [[0.0] * SIZE for _ in range(SIZE)]
    for i in range(SIZE):
        ai = a[i]
        oi = out[i]
        for k in range(i, SIZE):
            x = ai[k]
            if x:
                bk = b[k]
                for j in range(k, SIZE):
                    oi[j] += x * bk[j]
    return out


def _power(m: list[list[float]], n: int) -> list[list[float]]:
    out = _identity()
    while n > 0:
        if n & 1:
            out = _mul(out, m)
        n >>= 1
        if n:
            m = _mul(m, m)
    return out


@dataclass
class Target:
    """What counts as "the item": a base item (optionally of one quality), a unique or a set item."""
    kind: str             # base, unique, set
    index: int            # item index, unique index or set item index
    base: int             # the base item's index
    quality: str | None = None


class DropCalc:
    """Drop chances of one treasure class for one monster level, difficulty, magic find and player count."""

    def __init__(self, tables: DropTables, difficulty: int, level: int | None, mf: int = 0, players: int = 1,
                 party: int = 1, hell_bovine: bool = False):
        self.d = tables
        self.difficulty = difficulty
        self.level = level           # the monster's level: the quality roll's level and the item level
        self.mf = mf
        # D2GAME_DropTC_6FC51360: (players in game - party members in the level) / 2 + party members.
        party = max(1, min(party, 8, max(players, 1)))
        self.count = (max(players, 1) - party) // 2 + party
        self.hell_bovine = hell_bovine
        self._quality: dict[tuple[int, str, int, tuple], tuple[dict[str, float], dict[int, float], dict[int, float]]] = {}
        self._neutral: dict[int, list[list[float]]] = {}
        self._expect: dict[tuple[int, tuple], dict[tuple[int, str, int, tuple], float]] = {}
        self.ladder_only: set[str] = set()

    # -- NoDrop ------------------------------------------------------------

    def nodrop(self, tc: TC) -> int:
        """NoDrop for the player count: with ratio = NoDrop / (NoDrop + sum of probs), the new NoDrop is
        sum * ratio^n / (1 - ratio^n), cut to an integer (D2GAME_DropTC_6FC51360)."""
        nd = tc.nodrop
        total = tc.total
        if nd and self.count > 1:
            base = nd / (total + nd)
            ratio = base
            for _ in range(min(self.count, 4096) - 1):
                ratio *= base
            inverse = 1.0 - ratio
            nd = 0 if inverse == 0.0 else int(total / inverse * (1.0 - inverse))
        return max(nd, 0)

    # -- quality -----------------------------------------------------------

    def _roll(self, base: int, minimum: int | None, mod: int) -> float:
        """One quality roll: the chance value is cut by the class's modifier (out of 1024), and the item gets the
        quality when a random number below that value is under 128."""
        if minimum is not None:
            base = max(base, minimum)
        chance = base - cdiv(base * mod, 1024)
        return 1.0 if chance <= 128 else 128.0 / chance

    def rolled(self, item: Item, mods: tuple) -> dict[str, float]:
        """The quality D2GAME_DropTC_6FC51360 rolls for an item entry, before it is checked against UniqueItems and
        SetItems."""
        ty = self.d.types.get(item.type)
        if ty is None:
            return {"normal": 1.0}
        if ty.normal:
            return {"normal": 1.0}
        if item.unique_flag or (ty.magic and item.quest):
            return {"unique": 1.0}
        if self.level is None:
            raise CalcError("The quality roll needs the monster's level: give a monster as the source, or mlvl with a treasure class.")
        r = self.d.ratio(item)
        diff = self.level - item.level
        mf = self.mf
        out = dict.fromkeys(QUALITIES, 0.0)
        left = 1.0
        if mf == 0 or mf > -100:
            def value(q: str, factor: int) -> int:
                v = r[q] - cdiv(diff, r[q + "Divisor"])
                if mf != 0:
                    div = effective_mf(mf, factor)
                    if div:
                        return cdiv(12800 * v, div)
                return v * 128

            u, s, ra, m = mods
            p = self._roll(value("Unique", 250), r["UniqueMin"], u)
            out["unique"] = p
            left -= p
            p = self._roll(value("Set", 500), r["SetMin"], s)
            out["set"] = left * p
            left -= left * p
            if ty.rare:
                p = self._roll(value("Rare", 600), r["RareMin"], ra)
                out["rare"] = left * p
                left -= left * p
            if ty.magic:
                out["magic"] = left
                return out
            p = self._roll(value("Magic", 0), r["MagicMin"], m)
            out["magic"] = left * p
            left -= left * p
        p = self._roll((r["HiQuality"] - cdiv(diff, r["HiQualityDivisor"])) * 128, None, 0)
        out["superior"] = left * p
        left -= left * p
        p = self._roll((r["Normal"] - cdiv(diff, r["NormalDivisor"])) * 128, None, 0)
        out["normal"] = left * p
        out["low"] = left - left * p
        return out

    def outcome(self, item_index: int, kind: str, forced: int, mods: tuple):
        """What one drop of an entry becomes: (chance of each quality, of each unique, of each set item).

        A unique roll becomes one of the base's enabled uniques whose level is at most the item level, by rarity
        (the class's own unique if the entry names one and it qualifies); with none, a rare with triple durability.
        A set roll likewise among the base's set items, else a magic item (ITEMMODE_AssignItemQualityAndProperties,
        ITEMS_RollSetItem)."""
        key = (item_index, kind, forced, mods)
        if key in self._quality:
            return self._quality[key]
        item = self.d.items[item_index]
        if kind == "unique":
            rolled = {"unique": 1.0}
        elif kind == "set":
            rolled = {"set": 1.0}
        else:
            rolled = self.rolled(item, mods)
        ty = self.d.types.get(item.type)
        final = dict.fromkeys(QUALITIES, 0.0)
        uniques: dict[int, float] = {}
        sets: dict[int, float] = {}
        for q, p in rolled.items():
            if p <= 0:
                continue
            if q == "unique":
                if self.level is None:
                    raise CalcError("Which unique drops depends on the item level: give a monster as the source, or mlvl with a treasure class.")
                ok = [u for u in self.d.uniques_of.get(item.code, []) if u.enabled and u.level <= self.level]
                self.ladder_only.update(u.name for u in ok if u.ladder)
                if ok:
                    final["unique"] += p
                    if kind == "unique" and any(u.index == forced for u in ok):
                        uniques[forced] = uniques.get(forced, 0.0) + p
                    else:
                        weight = sum(max(u.rarity, 1) for u in ok)
                        for u in ok:
                            uniques[u.index] = uniques.get(u.index, 0.0) + p * max(u.rarity, 1) / weight
                elif item.unique_flag:
                    final["unique"] += p
                else:
                    final["rare" if ty is not None and ty.rare else "magic"] += p
            elif q == "set":
                if self.level is None:
                    raise CalcError("Which set item drops depends on the item level: give a monster as the source, or mlvl with a treasure class.")
                ok2 = [x for x in self.d.sets_of.get(item.code, [])
                       if x.level <= self.level and (x.set_index != COW_KING_SET or self.hell_bovine)]
                if kind == "set" and any(x.index == forced for x in ok2):
                    final["set"] += p
                    sets[forced] = sets.get(forced, 0.0) + p
                elif ok2:
                    final["set"] += p
                    weight = sum(x.rarity or 1 for x in ok2)
                    for x in ok2:
                        sets[x.index] = sets.get(x.index, 0.0) + p * (x.rarity or 1) / weight
                else:
                    final["magic"] += p
            else:
                final[q] += p
        self._quality[key] = (final, uniques, sets)
        return self._quality[key]

    def _hit(self, e: Entry, mods: tuple, target: Target | None) -> float:
        """The chance that one drop of this entry is the target."""
        if target is None or e.ref != target.base:
            return 0.0
        if target.kind == "base" and target.quality is None:
            return 1.0
        final, uniques, sets = self.outcome(e.ref, e.kind, e.forced, mods)
        if target.kind == "base":
            return final[target.quality or ""]
        return (uniques if target.kind == "unique" else sets).get(target.index, 0.0)

    # -- the drop ------------------------------------------------------------

    @staticmethod
    def _merge(parent: tuple, tc: TC) -> tuple:
        """A nested class keeps the larger of its own and the calling class's quality modifiers."""
        return tuple(c if (not p or c > p) else p for p, c in zip(parent, tc.mods))

    def matrix(self, index: int, mods: tuple, target: Target | None, memo: dict, depth: int = 0) -> list[list[float]]:
        """The class's transfer matrix: m[a][b] is the chance to go from a items dropped to b items dropped without
        the target dropping. Row 6 stays put: the drop has ended."""
        tc = self.d.tcs[index]
        if target is not None and target.base not in self.d.reach(index):
            target = None
        if target is None:
            if index in self._neutral:
                return self._neutral[index]
        elif (index, mods) in memo:
            return memo[(index, mods)]
        if depth > 64:
            raise CalcError(f"Treasure class {tc.name} nests more than 64 deep.")
        total = tc.total
        if total <= 0:
            out = _identity()
        else:
            def one(e: Entry) -> list[list[float]]:
                if e.kind == "tc":
                    sub = self.d.tcs[e.ref]
                    return self.matrix(e.ref, self._merge(mods, sub), target, memo, depth + 1)
                keep = 1.0 - self._hit(e, mods, target)
                m = [[0.0] * SIZE for _ in range(SIZE)]
                for c in range(MAX_DROPS):
                    m[c][c + 1] = keep
                m[MAX_DROPS][MAX_DROPS] = 1.0
                return m

            if tc.picks < 0:
                # Negative picks: no roll and no NoDrop; pick k takes the entry whose cumulative range holds k.
                out = _identity()
                done = 0
                for e in tc.entries:
                    n = min(e.prob, -tc.picks - done)
                    if n <= 0:
                        break
                    out = _mul(out, _power(one(e), n))
                    done += n
            else:
                nd = self.nodrop(tc)
                whole = total + nd
                pick = [[0.0] * SIZE for _ in range(SIZE)]
                for c in range(MAX_DROPS):
                    pick[c][c] = nd / whole
                for e in tc.entries:
                    m = one(e)
                    w = e.prob / whole
                    for a in range(MAX_DROPS):
                        ma = m[a]
                        pa = pick[a]
                        for b in range(a, SIZE):
                            if ma[b]:
                                pa[b] += w * ma[b]
                pick[MAX_DROPS] = [0.0] * MAX_DROPS + [1.0]
                out = _power(pick, max(tc.picks, 1))
        if target is None:
            self._neutral[index] = out
        else:
            memo[(index, mods)] = out
        return out

    def chance(self, index: int, target: Target | None) -> float:
        """The chance that at least one target drops from one kill (target None: that anything drops)."""
        tc = self.d.tcs[index]
        if target is None:
            return 1.0 - self.matrix(index, tc.mods, None, {})[0][0]
        return max(0.0, 1.0 - sum(self.matrix(index, tc.mods, target, {})[0]))

    def drop_counts(self, index: int) -> list[float]:
        """The chance of 0, 1, ... 6 items from one kill."""
        return list(self.matrix(index, self.d.tcs[index].mods, None, {})[0])

    def expected(self, index: int, mods: tuple | None = None, depth: int = 0) -> dict[tuple[int, str, int, tuple], float]:
        """The mean number of drops of each (item, entry kind, forced index, modifiers) per kill, ignoring the limit
        of 6: used to rank candidates before their exact chances are worked out."""
        tc = self.d.tcs[index]
        mods = tc.mods if mods is None else mods
        key = (index, mods)
        if key in self._expect:
            return self._expect[key]
        out: dict[tuple[int, str, int, tuple], float] = {}
        total = tc.total
        if total > 0 and depth <= 64:
            if tc.picks < 0:
                weights = []
                done = 0
                for e in tc.entries:
                    n = max(min(e.prob, -tc.picks - done), 0)
                    weights.append(float(n))
                    done += n
            else:
                whole = total + self.nodrop(tc)
                weights = [max(tc.picks, 1) * e.prob / whole for e in tc.entries]
            for e, w in zip(tc.entries, weights):
                if w <= 0:
                    continue
                if e.kind == "tc":
                    for k, v in self.expected(e.ref, self._merge(mods, self.d.tcs[e.ref]), depth + 1).items():
                        out[k] = out.get(k, 0.0) + w * v
                else:
                    k = (e.ref, e.kind, e.forced, mods)
                    out[k] = out.get(k, 0.0) + w
        self._expect[key] = out
        return out

    def ranked(self, index: int, quality: str | None, limit: int) -> list[tuple[Target, float]]:
        """The most likely drops with their exact chances: base items (any quality, or of one quality), or the
        unique / set items themselves when quality is 'unique' or 'set'."""
        score: dict[tuple[str, int, int], float] = {}
        for (item, kind, forced, mods), n in self.expected(index).items():
            if quality is None:
                k = ("base", item, item)
                score[k] = score.get(k, 0.0) + n
                continue
            final, uniques, sets = self.outcome(item, kind, forced, mods)
            if quality in ("unique", "set"):
                for i, p in (uniques if quality == "unique" else sets).items():
                    k = (quality, i, item)
                    score[k] = score.get(k, 0.0) + n * p
            elif final[quality] > 0:
                k = ("base", item, item)
                score[k] = score.get(k, 0.0) + n * final[quality]
        best = sorted(score.items(), key=lambda kv: -kv[1])[: max(limit * 3, limit + 20)]
        out = []
        for (kind, i, base), _ in best:
            target = Target(kind, i, base, quality if kind == "base" else None)
            out.append((target, self.chance(index, target)))
        out.sort(key=lambda x: -x[1])
        return out[:limit]


# ----------------------------------------------------------------------
# Which treasure class a monster drops from
# ----------------------------------------------------------------------


def monster_tc(d: DropTables, s: Spawn, quest: bool) -> tuple[int, str, list[str]]:
    """The treasure class a kill drops from, as MONSTERMODE_DropTreasure and ITEMS_DropTreasureClassById choose it:
    the super unique's TC column, else MonStats TreasureClass2 for a champion, 3 for a unique, 1 otherwise (minions
    included); TreasureClass4 instead while the monster's quest (TCQuestId) isn't done; then, in Nightmare and Hell
    for monsters that are neither noRatio nor boss, the upgrade along the class's group by the monster's level.
    Returns (class index, the name before the upgrade, notes)."""
    notes: list[str] = []
    suffix = ("", "(N)", "(H)")[s.difficulty]
    if s.super_unique is not None:
        name = s.super_unique.sheet.get(s.super_unique.row, "TC" + suffix)
        column = f"SuperUniques TC{suffix}"
    else:
        n = {"champion": 2, "unique": 3}.get(s.kind, 1)
        name = s.monster.get(f"TreasureClass{n}{suffix}")
        column = f"MonStats TreasureClass{n}{suffix}"
    quest_tc = s.monster.get(f"TreasureClass4{suffix}")
    if quest:
        if s.monster.num("TCQuestId") and quest_tc:
            name, column = quest_tc, f"MonStats TreasureClass4{suffix} (quest drop)"
        else:
            notes.append("quest ignored: this monster has no quest treasure class (TCQuestId / TreasureClass4)")
    elif s.monster.num("TCQuestId") and quest_tc:
        notes.append(f"first kill with the quest open drops from {quest_tc} instead (quest=true)")
    index = d.find_tc(name)
    if name and not index:
        notes.append(f"{column} names '{name}', which isn't a treasure class: nothing drops")
    if index and s.difficulty > 0 and s.scales:
        up = d.upgrade(index, s.level)
        if up != index:
            notes.append(f"{name} upgraded to {d.tcs[up].name} (group {d.tcs[up].group}, class level {d.tcs[up].level} <= monster level {s.level})")
        index = up
    return index, f"{name or '(none)'} [{column}]", notes
