"""
Which magic prefixes and suffixes an item can roll at an item level, and how likely each is, for the 1.10+ rule set.

Functions as named in D2MOO (1.10f), D2Game ItemsMagic.cpp and Items.cpp:
- ITEMS_ComputeCraftedMagicAffixLevel: the affix level from the item level, the base's level and its magic lvl.
- ITEMS_RollMagicAffixesNew: an affix qualifies when it is spawnable, its level <= affix level (and >= nothing:
  maxlevel caps it from above), its frequency isn't 0, the item's type is in itype1-7 and not in etype1-5
  (ITEMMODS_CanItemHaveMagicAffix, D2Common ItemMods.cpp), its class matches a class-specific item, and no affix of
  its group is on the item yet. Weight: frequency, or level x frequency when the base has a magic lvl
  (ComputeAffixFrequency). The roll is over total+1, the extra point going to the last affix (MagicItemRollAffix).
- ITEMS_AssignDropMagicAffixes: a magic item rolls a prefix half the time; without one a suffix is forced, with one a
  suffix comes half the time. So: prefix only 25%, both 25%, suffix only 50% (when both pools have affixes).

Rare items draw from the same pools (affixes with rare=1) but pick up to six in turn, each pick changing what the
next can be; only the pool and weights are listed for them, not a chance per item.
"""

from __future__ import annotations

from dataclasses import dataclass

from .dropcalc import DropTables, Item
from .dropcalc_data import CalcError, Sheet, Tables

MAX_LEVEL = 99
SOCKET_STAT = "item_numsockets"


def affix_level(ilvl: int, qlvl: int, magic_lvl: int) -> int:
    """ITEMS_ComputeCraftedMagicAffixLevel."""
    ilvl = max(ilvl, qlvl)
    if magic_lvl:
        alvl = ilvl + magic_lvl
    else:
        half = qlvl // 2
        alvl = 2 * ilvl - MAX_LEVEL if ilvl >= MAX_LEVEL - half else ilvl - half
    return max(1, min(alvl, MAX_LEVEL))


@dataclass
class Affix:
    name: str
    level: int
    max_level: int
    group: int
    weight: int
    rare: bool
    mods: str
    level_req: int


class AffixCalc:
    def __init__(self, t: Tables):
        if t.is_d2r or t.rules != "1.10+":
            raise CalcError(f"Affix chances are not supported for {t.version}: only the 1.10 and later Legacy rules "
                            "are implemented (1.09 and earlier roll affixes differently, and Resurrected's code wasn't read).")
        self.t = t
        self.d = DropTables(t)
        self.prefixes = t.need("magicprefix")
        self.suffixes = t.need("magicsuffix")
        props = t.sheet("properties")
        self.socket_props = {props.get(r, "code") for r in props.rows if props.get(r, "stat1") == SOCKET_STAT} if props else {"sock"}
        self._base: dict[str, tuple[int, bool]] = {}
        for file in ("weapons", "armor", "misc"):
            s = t.need(file)
            for r in s.rows:
                code = s.get(r, "code")
                if code and code not in self._base:
                    self._base[code] = (s.num(r, "magic lvl"), s.num(r, "gemsockets") > 0 and s.num(r, "hasinv") != 0)

    def pool(self, sheet: Sheet, item: Item, alvl: int, magic_lvl: int, socketable: bool, rare: bool) -> list[Affix]:
        cls = self.d.types[item.type].cls if item.type in self.d.types else ""
        out = []
        for r in sheet.rows:
            name = sheet.get(r, "Name")
            if not name or not sheet.num(r, "spawnable"):
                continue
            level, cap, freq = sheet.num(r, "level"), sheet.num(r, "maxlevel"), sheet.num(r, "frequency")
            if level > alvl or (cap and alvl > cap) or freq == 0:
                continue
            if rare and not sheet.num(r, "rare"):
                continue
            if sheet.get(r, "mod1code") in self.socket_props and not socketable:
                continue            # a sockets affix needs a base that takes sockets
            if any(self.d.is_a(item, e) for e in (sheet.get(r, f"etype{i}") for i in range(1, 6)) if e):
                continue
            if not any(self.d.is_a(item, i) for i in (sheet.get(r, f"itype{n}") for n in range(1, 8)) if i):
                continue
            affix_cls = sheet.get(r, "classspecific")
            if affix_cls and cls and affix_cls != cls:
                continue
            mods = ", ".join(
                f"{sheet.get(r, f'mod{n}code')} {sheet.get(r, f'mod{n}min')}-{sheet.get(r, f'mod{n}max')}"
                + (f" ({sheet.get(r, f'mod{n}param')})" if sheet.get(r, f"mod{n}param") else "")
                for n in (1, 2, 3) if sheet.get(r, f"mod{n}code"))
            out.append(Affix(name, level, cap, sheet.num(r, "group"), level * freq if magic_lvl else freq,
                             sheet.num(r, "rare") != 0, mods, sheet.num(r, "levelreq")))
        return out

    @staticmethod
    def roll(pool: list[Affix]) -> list[float]:
        """Each affix's chance when one is rolled from the pool (MagicItemRollAffix)."""
        total = sum(a.weight for a in pool)
        if not pool:
            return []
        out = [a.weight / (total + 1) for a in pool]
        out[-1] += 1 / (total + 1)
        return out

    def magic(self, item: Item, ilvl: int) -> dict:
        magic_lvl, socketable = self._base.get(item.code, (0, False))
        alvl = affix_level(ilvl, item.level, magic_lvl)
        pre = self.pool(self.prefixes, item, alvl, magic_lvl, socketable, False)
        suf = self.pool(self.suffixes, item, alvl, magic_lvl, socketable, False)
        p_pre = self.roll(pre)
        has_prefix = 0.5 if pre else 0.0
        prefix_chance = [has_prefix * p for p in p_pre]
        # Suffix: forced without a prefix; with prefix i, half the time and never from i's group.
        suffix_chance = [0.0] * len(suf)
        if suf:
            for j, p in enumerate(self.roll(suf)):
                suffix_chance[j] += (1.0 - has_prefix) * p
            by_group: dict[int, float] = {}
            for a, p in zip(pre, prefix_chance):
                by_group[a.group] = by_group.get(a.group, 0.0) + p
            for group, p_group in by_group.items():
                left = [(j, a) for j, a in enumerate(suf) if a.group != group]
                for (j, _), p in zip(left, self.roll([a for _, a in left])):
                    suffix_chance[j] += p_group * 0.5 * p
        return {"alvl": alvl, "magic_lvl": magic_lvl, "prefixes": list(zip(pre, prefix_chance)),
                "suffixes": list(zip(suf, suffix_chance))}

    def rare(self, item: Item, ilvl: int) -> dict:
        magic_lvl, socketable = self._base.get(item.code, (0, False))
        alvl = affix_level(ilvl, item.level, magic_lvl)
        pre = self.pool(self.prefixes, item, alvl, magic_lvl, socketable, True)
        suf = self.pool(self.suffixes, item, alvl, magic_lvl, socketable, True)
        return {"alvl": alvl, "magic_lvl": magic_lvl, "prefixes": list(zip(pre, self.roll(pre))),
                "suffixes": list(zip(suf, self.roll(suf)))}
