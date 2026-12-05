"""
The "dropcalc" tool group: exact drop chances, monster stats, affix chances and the chance to hit, computed from
whichever table set is loaded in gamedata (a vanilla patch or a mod). tools() returns the tool functions for register().

The logic is in dropcalc.py (treasure classes and the quality roll), dropcalc_monster.py, dropcalc_affix.py and
dropcalc_hit.py (the chance-to-hit formula, which takes a monster's level and defence from dropcalc_monster.py).
"""

from typing import Callable

from . import dropcalc as dc
from . import dropcalc_affix as da
from . import dropcalc_data as dd
from . import dropcalc_hit as dh
from . import dropcalc_monster as dm
from .gamedata import gamedata

MAX_CHARS = 6000
QUALITY_ALIASES = {
    "unique": "unique", "uniques": "unique", "set": "set", "sets": "set", "rare": "rare", "rares": "rare",
    "magic": "magic", "superior": "superior", "normal": "normal", "low": "low", "lowquality": "low",
    "inferior": "low", "cracked": "low",
}


def _pct(p: float) -> str:
    if p <= 0:
        return "0%"
    return f"{p * 100:.4g}%"


def _odds(p: float) -> str:
    if p <= 0:
        return "never"
    n = 1 / p
    return f"1 in {n:,.1f}" if n < 100 else f"1 in {n:,.0f}"


def _both(p: float) -> str:
    return f"{_pct(p)} ({_odds(p)})"


def _version_note(t: dd.Tables, files: tuple[str, ...]) -> str:
    """The version's caveat when a table used here didn't come from the vendor's own files."""
    m = gamedata.manifest.get(t.version, {})
    filled = {n.lower() for n in m.get("filled", [])}
    used = [f for f in files if f.lower() + ".txt" in filled]
    return f"\n[{t.version}: {m['note']}]" if used and m.get("note") else ""


def _cut(text: str) -> str:
    return text if len(text) <= MAX_CHARS else text[: MAX_CHARS - 40].rstrip() + "\n[cut: lower limit to see less]"


def _quality(quality: str | None) -> str | None:
    if quality is None or not quality.strip():
        return None
    q = QUALITY_ALIASES.get(dd.norm(quality))
    if q is None:
        raise dd.CalcError(f"quality is one of {', '.join(dc.QUALITIES)}.")
    return q


def _item_label(d: dc.DropTables, target: dc.Target) -> str:
    base = d.items[target.base]
    if target.kind == "unique":
        u = d.uniques[target.index]
        return f"{u.name} (unique {base.name}, level {u.level})"
    if target.kind == "set":
        x = d.set_items[target.index]
        return f"{x.name} (set {base.name}, {x.set_name}, level {x.level})"
    return f"{base.name} [{base.code}]" + (f", {target.quality}" if target.quality else "")


def _drop_chances(source: str, difficulty: str, players: int, party: int, mf: int, item: str | None,
                  quality: str | None, version: str | None, quest: bool, limit: int, monster_type: str,
                  area: str | None, mlvl: int | None) -> str:
    t = dd.open_tables(version)
    d = dc.DropTables(t)
    diff = dd.difficulty_index(difficulty)
    players = max(1, min(int(players), 8))
    party = max(1, min(int(party), players))
    mf = int(mf)
    limit = max(1, min(int(limit), 50))
    q = _quality(quality)
    notes: list[str] = []

    text = source.strip()
    spawn = None
    as_tc = text.lower().startswith("tc:")
    if not as_tc:
        spawn = dd.resolve_spawn(t, text, monster_type, diff, area)
    if spawn is not None:
        index, tc_from, more = dc.monster_tc(d, spawn, quest)
        notes += spawn.notes + more
        level: int | None = spawn.level
        cow = spawn.monster.index == dc.HELL_BOVINE
        where = f", in {spawn.area.label()} (area level {spawn.area.level(diff)})" if spawn.area else ""
        head = f"{spawn.title}{where}, level {spawn.level}"
        if d.find_tc(text) and dd.norm(text) != dd.norm(spawn.monster.id):
            notes.append(f"'{text}' is also a treasure class name: source='tc:{text}' reads that class directly")
    else:
        name = text[3:].strip() if as_tc else text
        index = d.find_tc(name)
        if not index:
            close = dd.suggest_sources(t, name)
            tcs = [tc.name for tc in d.tcs[d.first_table_tc:] if dd.norm(name) and dd.norm(name) in dd.norm(tc.name)][:8]
            raise dd.CalcError(
                f"'{source}' is not a monster (MonStats Id or name), super unique or treasure class in {t.version}."
                + (f" Monsters / super uniques: {', '.join(close)}." if close else "")
                + (f" Treasure classes: {', '.join(tcs)}." if tcs else ""))
        level = int(mlvl) if mlvl else None
        cow = False
        tc_from = f"{d.tcs[index].name} [given]"
        head = f"treasure class {d.tcs[index].name}" + (f", item level {level}" if level else ", no monster level")
        notes.append("a treasure class given directly is read as it is: no upgrade by monster level"
                     + ("" if level else "; without mlvl only base-item chances can be worked out, not qualities"))
        if not as_tc:
            close = dd.suggest_sources(t, name)
            if close:
                notes.append(f"read as the treasure class named '{name}', whatever the difficulty; for a monster "
                             f"give one of: {', '.join(close)}")
        if quest or area or dd.norm(monster_type) != "normal":
            notes.append("quest, area and monster_type only apply to a monster source")

    tc = d.tcs[index]
    calc = dc.DropCalc(d, diff, level, mf, players, party, cow)
    out = [f"Drop chances per kill, {t.label()} tables, 1.10+ rules, expansion game.",
           f"Source: {head}; {dd.DIFFICULTIES[diff].title()}, players {players}, party {party} in the area "
           f"(NoDrop exponent {calc.count}), {mf}% magic find."]
    if not index or tc.total <= 0:
        out.append(f"Treasure class: {tc_from}: nothing drops.")
        return "\n".join(out) + ("\nNotes: " + "; ".join(notes) if notes else "")
    nd = calc.nodrop(tc)
    counts = calc.drop_counts(index)
    mean = sum(i * p for i, p in enumerate(counts))
    out.append(
        f"Treasure class: {tc.name} (from {tc_from}): picks {tc.picks}, NoDrop {tc.nodrop}"
        + (f" -> {nd} at this player count" if nd != tc.nodrop else "")
        + (f" ({nd / (nd + tc.total) * 100:.1f}% of a pick)" if tc.picks > 0 and nd else "")
        + f", unique/set/rare/magic modifiers {'/'.join(str(m) for m in tc.mods)}; "
          f"{mean:.2f} items per kill on average, nothing {counts[0] * 100:.1f}% of kills, at most {dc.MAX_DROPS} items.")
    if tc.skipped:
        notes.append(f"entries of {tc.name} the game can't link and drops: {', '.join(tc.skipped)}")

    if item and item.strip():
        kind, i = d.find_item(item)
        code = d.items[i].code if kind == "base" else (d.uniques[i] if kind == "unique" else d.set_items[i]).code
        base = d.by_code[code].index
        base_item = d.items[base]
        if q in ("unique", "set") and kind == "base":
            pass
        elif q and kind != "base" and q != kind:
            notes.append(f"quality '{q}' ignored: {item} is a {kind} item")
        target = dc.Target(kind, i, base, q if kind == "base" else None)
        out.append(f"Item: {_item_label(d, target)}; base level {base_item.level}.")
        if base not in d.reach(index):
            out.append(f"{base_item.name} [{code}] is not in {tc.name} or the classes it nests: it can't drop here.")
        else:
            out.append(f"  {base_item.name} of any quality: {_both(calc.chance(index, dc.Target('base', base, base)))}")
            if level is None:
                if kind != "base" or q:
                    out.append("  qualities: not worked out (no monster level; give mlvl).")
            else:
                shown = [q] if (q and kind == "base") else ([kind] if kind != "base" else ["unique", "set", "rare", "magic"])
                for name in shown:
                    p = calc.chance(index, dc.Target("base", base, base, name))
                    if p > 0 or name == q or name == kind:
                        out.append(f"  as a {name} item: {_both(p)}")
                wanted = (["unique"] if kind == "unique" or q == "unique" else []) + (["set"] if kind == "set" or q == "set" else [])
                if kind == "base" and not q:
                    wanted = ["unique", "set"]
                for name in wanted:
                    pool = d.uniques_of.get(code, []) if name == "unique" else d.sets_of.get(code, [])
                    for x in pool:
                        if kind == name and x.index != i:
                            continue
                        p = calc.chance(index, dc.Target(name, x.index, base))
                        why = ""
                        if p <= 0:
                            if x.level > level:
                                why = f" (its level {x.level} is above the item level {level})"
                            elif name == "unique" and not getattr(x, "enabled", True):
                                why = " (not enabled in UniqueItems)"
                            elif name == "set" and getattr(x, "set_index", -1) == dc.COW_KING_SET and not cow:
                                why = " (set 29 only drops from a hell bovine)"
                        out.append(f"  {x.name} ({name}, level {x.level}): {_both(p)}{why}")
    else:
        what = {None: "base items of any quality", "unique": "unique items", "set": "set items"}.get(q, f"base items dropping as {q}")
        if q and level is None:
            raise dd.CalcError("Qualities need the monster's level: give a monster as the source, or mlvl with a treasure class.")
        rows = calc.ranked(index, q, limit)
        out.append(f"Most likely {what} (chance of at least one per kill), top {len(rows)}:")
        for target, p in rows:
            out.append(f"  {_item_label(d, target)}: {_both(p)}")
        if not rows:
            out.append("  none")

    if calc.ladder_only:
        notes.append("counted as droppable although ladder-only in UniqueItems (they drop only in ladder games): "
                     + ", ".join(sorted(calc.ladder_only)[:8]))
    notes.append("exact, not simulated; assumes the unique hasn't already dropped in this game (a second one becomes "
                 "a rare), and ignores rare/magic rolls that fail for lack of affixes; per-entry modifiers in a "
                 "treasure class row ('cu=', 'cs='...) are not applied, as in an expansion game")
    return _cut("\n".join(out) + "\nNotes: " + "; ".join(notes) + _version_note(t, ("TreasureClassEx", "UniqueItems", "ItemRatio", "MonStats")))


def _monster_stats(monster: str, difficulty: str, players: int, area: str | None, version: str | None, ladder: bool) -> str:
    t = dd.open_tables(version)
    calc = dm.MonsterCalc(t, ladder)
    diff = dd.difficulty_index(difficulty)
    players = max(1, min(int(players), 8))
    want = dd.norm(monster)
    mons = dd.monsters(t)
    m = next((x for x in mons if dd.norm(x.id) == want), None) if want else None
    su = None
    if m is None:
        su = dd.find_super_unique(t, monster)
        if su is not None:
            cls = su.sheet.get(su.row, "Class")
            m = next((x for x in mons if dd.norm(x.id) == dd.norm(cls)), None)
            if m is None:
                raise dd.CalcError(f"Super unique {su.key} has Class '{cls}', which isn't in MonStats.")
        else:
            m = dd.find_monster(t, monster)
    if m is None:
        close = dd.suggest_sources(t, monster)
        raise dd.CalcError(f"No monster or super unique called '{monster}' in {t.version}'s MonStats / SuperUniques."
                           + (f" Close: {', '.join(close)}." if close else ""))
    text = calc.report(m, su, diff, players, area)
    return _cut(f"Monster stats, {t.label()} tables, {calc.rules} rules{', expansion game' if calc.rules == '1.10+' else ''}.\n"
                + text + _version_note(t, ("MonStats", "MonLvl", "Levels", "MonUMod")))


def _item_affixes(item: str, ilvl: int, quality: str, version: str | None, limit: int) -> str:
    t = dd.open_tables(version)
    calc = da.AffixCalc(t)
    q = dd.norm(quality or "magic")
    if q not in ("magic", "rare"):
        raise dd.CalcError("quality is 'magic' or 'rare'.")
    kind, i = calc.d.find_item(item)
    if kind != "base":
        raise dd.CalcError(f"{item} is a {kind} item: give the base item (its code or name), since unique and set items have fixed properties.")
    base = calc.d.items[i]
    ilvl = max(1, min(int(ilvl), 99))
    limit = max(1, min(int(limit), 200))
    r = calc.magic(base, ilvl) if q == "magic" else calc.rare(base, ilvl)
    out = [f"Affixes for a {q} {base.name} [{base.code}], {t.label()} tables, 1.10+ rules: item level {ilvl}, base level "
           f"{base.level}, magic lvl {r['magic_lvl']} -> affix level {r['alvl']}."]
    if q == "magic":
        out.append("A magic item has a prefix half the time, and a suffix always without one and half the time with "
                   "one. Chance = that this affix is on a dropped magic item.")
    else:
        out.append("Rare items take 3 to 6 of these in turn, no two of one group; the figure is each affix's share of "
                   "a single pick from the full pool, not its chance to be on the item.")
    for label, rows in (("Prefixes", r["prefixes"]), ("Suffixes", r["suffixes"])):
        total = sum(a.weight for a, _ in rows)
        out.append(f"{label}: {len(rows)} possible, total weight {total}" + (f"; top {limit} by chance:" if len(rows) > limit else ":"))
        for a, p in sorted(rows, key=lambda x: -x[1])[:limit]:
            out.append(f"  {a.name}: {_pct(p)}  (level {a.level}{f'-{a.max_level}' if a.max_level else ''}, group {a.group}, "
                       f"weight {a.weight}, req {a.level_req}; {a.mods})")
    out.append("Notes: staff-mod skills, automagic (class-item bonuses) and sockets from the item itself are separate "
               "rolls, not listed. A sockets affix is only counted on bases that take sockets.")
    return _cut("\n".join(out) + _version_note(t, ("MagicPrefix", "MagicSuffix", "ItemTypes")))


def _hit_chance(attack_rating, defense, attacker_level, defender_level, monster, difficulty, players, area, version,
                target, direction, monster_type, ladder, attack_rating_percent) -> str:
    return _cut(dh.report(attack_rating, defense, attacker_level, defender_level, monster, difficulty, players, area,
                          version, target, direction, monster_type, ladder, int(attack_rating_percent or 0)))


def tools() -> list[Callable]:
    def drop_chances(source: str, difficulty: str = "hell", players: int = 1, party: int = 1, mf: int = 0,
                     item: str | None = None, quality: str | None = None, version: str | None = None,
                     quest: bool = False, limit: int = 15, monster_type: str = "normal", area: str | None = None,
                     mlvl: int | None = None) -> str:
        """Exact drop chances per kill, worked out from a version's own tables (any vanilla patch or mod loaded in the
        game data), not simulated. Follows the game's code: the monster's treasure class by type, its upgrade by
        monster level in Nightmare/Hell (group/level columns), NoDrop by players, picks and negative picks, nested
        and item-type classes (armo/weap...), the ItemRatio quality roll with magic find's diminishing returns and
        the class's quality modifiers, unique/set level checks, and the limit of 6 items.
        source: a monster (MonStats Id such as 'mephisto', 'fallen1', or its name), a super unique ('Pindleskin'),
        or a treasure class ('tc:Act 5 (H) Equip B'). difficulty: normal, nightmare, hell. players: 1-8 in the game;
        party: how many of them are in the killer's party in that area (NoDrop uses (players - party) / 2 + party).
        mf: the killer's magic find percent. item: a base item code or name, or a unique / set item name, to get
        that item's chance and '1 in N'; quality (unique, set, rare, magic, superior, normal, low) with a base item
        gives it at that quality and lists the base's uniques or set items. Without item: the most likely drops
        (limit, at most 50), of any quality or of the given quality. monster_type: normal, champion, unique, minion
        (super uniques are always unique). area: the Levels.txt Name, LevelName or Id the monster is in; needed in
        Nightmare/Hell for monsters that take the area's level, and the tool asks for it when it can't tell.
        quest: the first-kill quest drop (TreasureClass4). mlvl: the monster level to assume for a 'tc:' source.
        version: a game data version, default the server's default; the answer names it.
        Limits: 1.10 and later Legacy rules only, expansion game; 1.09 and earlier and Resurrected are refused.
        Names are the tables' own (no string tables): use codes or the names in weapons/armor/misc/UniqueItems.
        Chests and other objects aren't sources, only their classes by name. State the version and the notes."""
        try:
            return _drop_chances(source, difficulty, players, party, mf, item, quality, version, quest, limit,
                                 monster_type, area, mlvl)
        except dd.CalcError as e:
            return str(e)
        except Exception as e:  # a malformed table should read as a message, not a crash
            return f"Couldn't work out the drop chances: {type(e).__name__}: {e}"

    def monster_stats(monster: str, difficulty: str = "hell", players: int = 1, area: str | None = None,
                      version: str | None = None, ladder: bool = True) -> str:
        """A monster's level, life range, defence, damage and attack rating per attack, experience, resistances and
        immunities, as that version of the game works them out from its tables (a vanilla patch or a mod), for a
        normal monster, champion, unique and minion where they differ. 1.10 and later: MonStats percentages scaled
        by MonLvl for the monster's level, which in Nightmare/Hell is the area's level (give area: Levels.txt Name,
        LevelName or Id; the tool asks when it can't tell) unless the row is a boss or noRatio; life and experience
        +50% per extra player, damage and attack rating +1/16 per extra player in Nightmare/Hell; champion +2
        levels, unique and minion +3, life by MonUMod's constants. 1.09 and earlier: the flat per-difficulty
        MonStats values only (player scaling and champion/unique bonuses aren't supported there).
        monster: a MonStats Id ('baalcrab', 'fallen1') or name, or a super unique ('Pindleskin'). difficulty:
        normal, nightmare, hell. players: 1-8. ladder: true (default) uses MonLvl's L- columns, which ladder realm
        games and single player / TCP/IP games use; false the plain columns of non-ladder realm games.
        Limits: Legacy only (Resurrected refused), expansion game; unique monsters' random modifiers and auras are
        not included; experience is before the level penalty and party split. State the version."""
        try:
            return _monster_stats(monster, difficulty, players, area, version, ladder)
        except dd.CalcError as e:
            return str(e)
        except Exception as e:
            return f"Couldn't work out the monster's stats: {type(e).__name__}: {e}"

    def item_affixes(item: str, ilvl: int, quality: str = "magic", version: str | None = None, limit: int = 40) -> str:
        """Which prefixes and suffixes a base item can roll at an item level, from a version's MagicPrefix and
        MagicSuffix tables (a vanilla patch or a mod), with the affix level (from item level, the base's level and
        its magic lvl) and each affix's group and weight. quality 'magic': each affix's exact chance to be on a
        dropped magic item. quality 'rare': the pool rares draw from (rare=1 affixes) with each affix's share of
        one pick; a rare takes 3-6 in turn, so that is not a per-item chance. item: a base item's code or name
        ('rin', 'Monarch'). ilvl: 1-99, the item level (a monster drop's is the monster's level). limit: affixes
        listed per side, most likely first. Limits: 1.10 and later Legacy rules only; staff mods, automagic and
        sockets are separate rolls and not listed. State the version."""
        try:
            return _item_affixes(item, ilvl, quality, version, limit)
        except dd.CalcError as e:
            return str(e)
        except Exception as e:
            return f"Couldn't work out the affixes: {type(e).__name__}: {e}"

    def hit_chance(attack_rating: int | None = None, defense: int | None = None, attacker_level: int | None = None,
                   defender_level: int | None = None, monster: str | None = None, difficulty: str = "hell",
                   players: int = 1, area: str | None = None, version: str | None = None, target: int | None = None,
                   direction: str = "player_vs_monster", monster_type: str = "normal", ladder: bool = True,
                   attack_rating_percent: int = 0) -> str:
        """The chance an attack hits, before block, dodge or avoid: 200% x AR / (AR + defence) x attacker level /
        (attacker level + defender level), worked in the game's own integer order (each step truncates, in 32 bits)
        and held to 5-95%. Read for this: the 1.10f source (D2MOO) and the 1.14d executable, which agree; 1.13c is
        assumed the same. 1.09 and earlier use the published formula, with the rounding not checked; Resurrected's
        code wasn't read. Two ways to use it:
        By numbers: attack_rating, defense, attacker_level and defender_level; the answer shows each step.
        Against a monster: monster (a MonStats Id or name, or a super unique), with difficulty, players, area,
        monster_type (normal, champion, unique, minion) and ladder as monster_stats takes them, gives its level and
        defence from the version's tables (version: default the server's). Then give attack_rating and
        attacker_level (your character level); defense or defender_level override the monster's.
        target: a whole percent. For player_vs_monster the answer is the smallest attack rating that reaches it
        (found by search on the exact integer formula, and the true minimum in the range searched: ratings up to
        about 21 million, or 1,048,576 with an attack_rating_percent, past which the game's arithmetic wraps or
        rounds differently; attack_rating may be left out), or says that nothing in that range reaches it. For monster_vs_player (direction) it is the smallest defence
        that keeps the monster's chance at or below target.
        direction: 'player_vs_monster' (default), or 'monster_vs_player': give the player's defense and
        defender_level (their character level); the monster's attack ratings come from its attacks as monster_stats
        lists them (a champion's attack rating bonus included), unless attack_rating is given.
        attack_rating_percent: percent added to the rating first, as the game does (0 if the figure already
        includes it).
        Not applied (change the defence or rating you give instead): auras and curses on the target; the
        defender's armorclass_vs_hth / armorclass_vs_missile bonus on top of its sheet defence; 'ignore target
        defense' (zeroes a monster's defence, but not a unique, super unique, boss or hireling's) and 'target
        defense -x%' (x% off, halved against players, bosses, super uniques and hirelings, in full against other
        monsters); unique monsters' modifiers. A monster's tables are only needed with
        monster; plain numbers work without any. State the version and the notes."""
        try:
            return _hit_chance(attack_rating, defense, attacker_level, defender_level, monster, difficulty, players,
                               area, version, target, direction, monster_type, ladder, attack_rating_percent)
        except dd.CalcError as e:
            return str(e)
        except Exception as e:
            return f"Couldn't work out the chance to hit: {type(e).__name__}: {e}"

    return [drop_chances, monster_stats, item_affixes, hit_chance]
