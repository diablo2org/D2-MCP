"""
The dropcalc group on a tiny made-up table set (no game files): treasure classes, NoDrop by players, negative picks,
the limit of 6 items, the Nightmare/Hell upgrade by monster level, the quality roll with magic find, unique level
checks, affix odds and monster stats. Every expected number is worked out by hand in the test.
"""

import json
import os
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

import pytest

# Before d2mcp is imported (as test_register does): an empty data folder, never the working directory's.
os.environ["D2MCP_DATA_DIR"] = tempfile.mkdtemp(prefix="d2mcp-test-")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from d2mcp import dropcalc as dc  # noqa: E402
from d2mcp import dropcalc_affix as da  # noqa: E402
from d2mcp import dropcalc_data as dd  # noqa: E402
from d2mcp import dropcalc_monster as dm  # noqa: E402
from d2mcp import gamedata as gd  # noqa: E402
from d2mcp.tools_dropcalc import tools  # noqa: E402

V = "9.99"

TABLES = {
    "ItemTypes": [
        ["Code", "Equiv1", "Equiv2", "Magic", "Rare", "Normal", "TreasureClass", "Rarity", "Class"],
        ["armo", "", "", "0", "0", "0", "1", "0", ""],
        ["helm", "armo", "", "0", "1", "0", "0", "3", ""],
        ["misc", "", "", "0", "0", "0", "0", "0", ""],
        ["ring", "misc", "", "1", "1", "0", "0", "1", ""],
        ["gold", "misc", "", "0", "0", "1", "0", "0", ""],
    ],
    "armor": [
        ["name", "code", "type", "type2", "level", "quest", "unique", "spawnable", "ubercode", "ultracode",
         "magic lvl", "gemsockets", "hasinv"],
        ["Cap", "cap", "helm", "", "1", "0", "0", "1", "xap", "uap", "0", "2", "1"],
        ["Helm", "hlm", "helm", "", "4", "0", "0", "1", "xlm", "ulm", "0", "2", "1"],
        ["Skull Cap", "skp", "helm", "", "5", "0", "0", "1", "xkp", "ukp", "0", "2", "1"],
    ],
    "weapons": [["name", "code", "type", "type2", "level", "quest", "unique", "spawnable"]],
    "misc": [
        ["name", "code", "type", "type2", "level", "quest", "unique", "spawnable", "magic lvl"],
        ["Gold", "gld", "gold", "", "0", "0", "0", "1", "0"],
        ["Ring", "rin", "ring", "", "1", "0", "0", "1", "0"],
    ],
    "UniqueItems": [
        ["index", "version", "enabled", "ladder", "rarity", "lvl", "code"],
        ["Biggin's Bonnet", "0", "1", "", "1", "3", "cap"],
        ["Tarnhelm", "0", "1", "", "1", "15", "skp"],
    ],
    "SetItems": [["index", "set", "item", "rarity", "lvl"], ["Test Visor", "Test Set", "hlm", "1", "1"]],
    "Sets": [["index"], ["Test Set"]],
    "itemratio": [
        ["Function", "Version", "Uber", "Class Specific", "Unique", "UniqueDivisor", "UniqueMin", "Rare",
         "RareDivisor", "RareMin", "Set", "SetDivisor", "SetMin", "Magic", "MagicDivisor", "MagicMin", "HiQuality",
         "HiQualityDivisor", "Normal", "NormalDivisor"],
        ["Ratio", "1", "0", "0", "400", "1", "6400", "100", "2", "3200", "160", "2", "5600", "34", "3", "192", "12",
         "8", "2", "2"],
    ],
    "TreasureClassEx": [
        ["Treasure Class", "group", "level", "Picks", "Unique", "Set", "Rare", "Magic", "NoDrop",
         "Item1", "Prob1", "Item2", "Prob2", "Item3", "Prob3"],
        ["Helms", "", "", "1", "", "", "", "", "", "armo3", "2", "armo6", "1", "", ""],
        ["Boss", "", "", "2", "512", "", "", "", "1", "gld", "1", "Helms", "2", "", ""],
        ["Neg", "", "", "-3", "", "", "", "", "", "gld", "2", "cap", "1", "", ""],
        ["Many", "", "", "8", "", "", "", "", "", "gld", "5", "cap", "1", "", ""],
        ["Mon A", "1", "10", "1", "", "", "", "", "", "gld", "1", "", "", "", ""],
        ["Mon B", "1", "20", "1", "", "", "", "", "", "cap", "1", "", "", "", ""],
        ["Quest", "", "", "1", "", "", "", "", "", "rin", "1", "", "", "", ""],
    ],
    "monstats": [
        ["Id", "NameStr", "Align", "noRatio", "boss", "Level", "Level(N)", "Level(H)", "TreasureClass1",
         "TreasureClass1(N)", "TreasureClass1(H)", "TreasureClass4", "TCQuestId", "minHP", "maxHP", "AC", "Exp",
         "A1MinD", "A1MaxD", "A1TH", "ResFi"],
        ["zombie", "Zombie", "0", "0", "0", "5", "30", "60", "Mon A", "Mon A", "Mon A", "", "", "200", "300", "100",
         "100", "50", "100", "100", "100"],
        ["bossy", "Bossy", "0", "0", "1", "10", "10", "10", "Boss", "Boss", "Boss", "Quest", "1", "100", "100", "100",
         "100", "", "", "", "0"],
    ],
    "SuperUniques": [["Superunique", "Name", "Class", "TC", "TC(N)", "TC(H)"],
                     ["The Big One", "The Big One", "bossy", "Boss", "Boss", "Boss"]],
    "Levels": [
        ["Name", "Id", "LevelName", "MonLvl1Ex", "MonLvl2Ex", "MonLvl3Ex", "mon1", "nmon1"],
        ["Graveyard", "1", "The Graveyard", "5", "25", "25", "zombie", "zombie"],
        ["Crypt", "2", "The Crypt", "4", "12", "12", "zombie", "zombie"],
    ],
    "monlvl": [
        ["Level", "HP", "L-HP", "HP(N)", "L-HP(N)", "HP(H)", "L-HP(H)", "AC", "L-AC", "XP", "L-XP", "DM", "L-DM",
         "TH", "L-TH"],
        *[[str(n), "", str(10 * n), "", str(20 * n), "", str(30 * n), "", str(n), "", str(n), "", str(n), "", str(n)]
          for n in range(0, 40)],
    ],
    "MagicPrefix": [
        ["Name", "spawnable", "rare", "level", "maxlevel", "levelreq", "classspecific", "group", "frequency",
         "mod1code", "mod1min", "mod1max", "itype1", "etype1"],
        ["Pre One", "1", "1", "1", "", "1", "", "1", "1", "str", "1", "2", "ring", ""],
        ["Pre Two", "1", "0", "1", "", "1", "", "2", "3", "dex", "1", "2", "misc", ""],
        ["Too High", "1", "1", "50", "", "40", "", "3", "5", "str", "9", "9", "ring", ""],
        ["Not Rings", "1", "1", "1", "", "1", "", "4", "5", "str", "9", "9", "misc", "ring"],
    ],
    "MagicSuffix": [
        ["Name", "spawnable", "rare", "level", "maxlevel", "levelreq", "classspecific", "group", "frequency",
         "mod1code", "mod1min", "mod1max", "itype1", "etype1"],
        ["of One", "1", "1", "1", "", "1", "", "1", "2", "res-fire", "5", "10", "ring", ""],
        ["of Three", "1", "1", "1", "", "1", "", "3", "2", "res-cold", "5", "10", "ring", ""],
    ],
}


def _write(folder: Path, tables: dict) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, rows in tables.items():
        (folder / f"{name}.txt").write_text("\n".join("\t".join(r) for r in rows) + "\n", encoding="latin-1")


@pytest.fixture()
def tables(tmp_path, monkeypatch):
    """Point gamedata at a folder holding the made-up version V, and a 1.09-style version without groups."""
    _write(tmp_path / V, TABLES)
    old = {k: v for k, v in TABLES.items()}
    old["monstats"] = [["Class", "namco", "Level", "Level(N)", "Level(H)"], ["zombie", "Zombie", "5", "30", "60"]]
    old["TreasureClassEx"] = [["Treasure Class", "Picks", "NoDrop", "Item1", "Prob1"], ["Boss", "1", "", "gld", "1"]]
    _write(tmp_path / "old", old)
    manifest = {v: {"source": "test", "tables": [f"{n}.txt" for n in t], "missing": [], "delta_only": []}
                for v, t in ((V, TABLES), ("old", old))}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(gd, "DATA", tmp_path)
    gd.gamedata.load()
    yield dd.open_tables(V)
    monkeypatch.undo()
    gd.gamedata.load()


def _calc(t, level=10, **kw):
    return dc.DropCalc(dc.DropTables(t), 2, level, **kw)


def _base(d, code, quality=None):
    i = d.by_code[code].index
    return dc.Target("base", i, i, quality)


# -- treasure classes ------------------------------------------------------


def test_item_type_classes(tables):
    d = dc.DropTables(tables)
    armo3 = d.tcs[d.find_tc("armo3")]
    armo6 = d.tcs[d.find_tc("armo6")]
    assert [(d.items[e.ref].code, e.prob) for e in armo3.entries] == [("cap", 3)]
    assert sorted((d.items[e.ref].code, e.prob) for e in armo6.entries) == [("hlm", 3), ("skp", 3)]
    assert d.find_tc("misc3") == 0          # misc has TreasureClass 0: no item-type classes


def test_picks_and_nodrop(tables):
    calc = _calc(tables)
    boss = calc.d.find_tc("Boss")
    # One pick: 2/4 to Helms (gld 1, Helms 2, NoDrop 1), then 2/3 to armo3, which only holds the cap: 1/3.
    assert calc.chance(boss, _base(calc.d, "cap")) == pytest.approx(1 - (2 / 3) ** 2)
    # 3 players, 1 in the party: exponent (3-1)//2+1 = 2; NoDrop = int(3 / (1 - 1/16) * 1/16) = 0.
    calc3 = _calc(tables, players=3)
    assert calc3.count == 2 and calc3.nodrop(calc3.d.tcs[boss]) == 0
    assert calc3.chance(boss, _base(calc3.d, "cap")) == pytest.approx(1 - (1 - Fraction(4, 9)) ** 2)
    # The chance anything drops: 1 - (1/4)^2.
    assert calc.chance(boss, None) == pytest.approx(1 - 1 / 16)


def test_negative_picks_and_item_limit(tables):
    calc = _calc(tables)
    neg = calc.d.find_tc("Neg")
    assert calc.chance(neg, _base(calc.d, "cap")) == pytest.approx(1.0)      # picks 1-2 gold, pick 3 the cap
    assert calc.drop_counts(neg)[3] == pytest.approx(1.0)
    many = calc.d.find_tc("Many")
    # 8 picks with no NoDrop, but only 6 items drop: the last two picks never count.
    assert calc.chance(many, _base(calc.d, "cap")) == pytest.approx(1 - (5 / 6) ** 6)
    assert calc.drop_counts(many)[6] == pytest.approx(1.0)


def test_upgrade_by_monster_level_and_area(tables):
    d = dc.DropTables(tables)
    # Hell, in the Graveyard (level 25): Mon A (group 1, level 10) moves on to Mon B (level 20 <= 25).
    s = dd.resolve_spawn(tables, "zombie", "normal", 2, "Graveyard")
    assert s.level == 25
    index, _, notes = dc.monster_tc(d, s, False)
    assert d.tcs[index].name == "Mon B" and any("upgraded" in n for n in notes)
    # In the Crypt (12) it stays Mon A; a champion there is level 14 and drops from TreasureClass2, empty here.
    s = dd.resolve_spawn(tables, "zombie", "normal", 2, "The Crypt")
    assert s.level == 12 and d.tcs[dc.monster_tc(d, s, False)[0]].name == "Mon A"
    s = dd.resolve_spawn(tables, "zombie", "champion", 2, "The Crypt")
    assert s.level == 14 and dc.monster_tc(d, s, False)[0] == 0
    # Two areas with different levels: the tool asks which.
    with pytest.raises(dd.CalcError, match="give area="):
        dd.resolve_spawn(tables, "zombie", "normal", 2, None)
    # Normal difficulty uses MonStats Level; a boss keeps its own level and class in Hell.
    assert dd.resolve_spawn(tables, "zombie", "normal", 0, None).level == 5
    s = dd.resolve_spawn(tables, "bossy", "normal", 2, None)
    assert s.level == 10 and d.tcs[dc.monster_tc(d, s, False)[0]].name == "Boss"
    # The quest drop (TreasureClass4 of the difficulty, here Normal's only) while TCQuestId's quest is open.
    s = dd.resolve_spawn(tables, "bossy", "normal", 0, None)
    assert d.tcs[dc.monster_tc(d, s, True)[0]].name == "Quest"
    assert d.tcs[dc.monster_tc(d, s, False)[0]].name == "Boss"


def test_super_unique(tables):
    s = dd.resolve_spawn(tables, "Big One", "normal", 2, None)      # a leading 'The' may be left out
    assert s.super_unique.key == "The Big One" and s.kind == "unique" and s.level == 13


# -- quality ---------------------------------------------------------------


def test_effective_mf():
    assert dc.effective_mf(0, 250) == 100
    assert dc.effective_mf(10, 250) == 110
    assert dc.effective_mf(100, 250) == 250 * 100 // 350 + 100
    assert dc.effective_mf(100, 0) == 200


def test_unique_roll(tables):
    calc = _calc(tables)                    # monster level 10
    d = calc.d
    boss = d.find_tc("Boss")
    per_pick = Fraction(1, 3)
    # Cap level 1: (400 - 9/1) * 128 = 50048, cut by the class's 512/1024 to 25024; unique when below 128.
    p = per_pick * Fraction(128, 25024)
    biggin = dc.Target("unique", 0, d.by_code["cap"].index)
    assert calc.chance(boss, biggin) == pytest.approx(float(1 - (1 - p) ** 2))
    assert calc.chance(boss, _base(d, "cap", "unique")) == pytest.approx(float(1 - (1 - p) ** 2))
    # 100% magic find: 12800 * 391 // 171 = 29267, minus 29267 * 512 // 1024.
    v = 12800 * 391 // (250 * 100 // 350 + 100)
    v -= v * 512 // 1024
    calc_mf = _calc(tables, mf=100)
    p = per_pick * Fraction(128, v)
    assert calc_mf.chance(boss, biggin) == pytest.approx(float(1 - (1 - p) ** 2))


def test_unique_level_check(tables):
    calc = _calc(tables)                    # monster level 10, Tarnhelm level 15
    d = calc.d
    skp = d.by_code["skp"].index
    assert calc.chance(d.find_tc("Boss"), dc.Target("unique", 1, skp)) == 0.0
    final, uniques, _ = calc.outcome(skp, "item", -1, (512, 0, 0, 0))
    assert final["unique"] == 0.0 and not uniques
    # Without a qualifying unique, a unique roll becomes a rare: rare holds that share too.
    assert final["rare"] > calc.rolled(d.items[skp], (512, 0, 0, 0))["rare"]
    assert sum(final.values()) == pytest.approx(1.0)


def test_set_roll(tables):
    calc = _calc(tables)
    d = calc.d
    hlm = d.by_code["hlm"].index
    final, _, sets = calc.outcome(hlm, "item", -1, (0, 0, 0, 0))
    # Set: (160 - 6/2) * 128 = 20096, the first roll after unique.
    p_unique = 128 / ((400 - 6) * 128)
    assert sets[0] == pytest.approx((1 - p_unique) * 128 / 20096)
    assert final["set"] == pytest.approx(sets[0])


# -- refusals and tools ------------------------------------------------------


def test_refuses_old_layout(tables):
    with pytest.raises(dd.CalcError, match="1.09"):
        dc.DropTables(dd.open_tables("old"))


def test_no_data(monkeypatch, tmp_path):
    monkeypatch.setattr(gd, "DATA", tmp_path)
    gd.gamedata.load()
    t = {f.__name__: f for f in tools()}
    for name, args in (("drop_chances", ("baal",)), ("monster_stats", ("baal",)), ("item_affixes", ("rin", 50))):
        assert "set up" in t[name](*args), name


def test_tools(tables):
    t = {f.__name__: f for f in tools()}
    assert list(t) == ["drop_chances", "monster_stats", "item_affixes", "hit_chance"]
    assert all(f.__doc__ for f in t.values())
    out = t["drop_chances"]("zombie", "hell", area="Graveyard", item="cap", version=V)
    assert V in out and "Mon B" in out and "100%" in out
    out = t["drop_chances"]("bossy", item="Biggin's Bonnet", version=V)
    assert "Biggin's Bonnet" in out and "1 in" in out
    out = t["drop_chances"]("tc:Many", item="cap", version=V)
    assert "Cap of any quality" in out
    assert "not a monster" in t["drop_chances"]("nobody", version=V)
    assert "difficulty" in t["drop_chances"]("zombie", difficulty="ultra", version=V)
    assert "No data for version" in t["drop_chances"]("zombie", version="0.01")
    assert "not supported" in t["drop_chances"]("zombie", version="old")
    assert isinstance(t["monster_stats"]("zombie", "normal", version=V), str)
    assert "Pre One" in t["item_affixes"]("rin", 10, version=V)


# -- affixes and monster stats ---------------------------------------------------


def test_affix_level():
    assert da.affix_level(85, 72, 0) == 2 * 85 - 99      # ilvl >= 99 - qlvl/2
    assert da.affix_level(40, 20, 0) == 30
    assert da.affix_level(10, 1, 3) == 13               # magic lvl adds
    assert da.affix_level(1, 30, 0) == 15               # the item level is at least the base's


def test_magic_affixes(tables):
    calc = da.AffixCalc(tables)
    r = calc.magic(calc.d.items[calc.d.by_code["rin"].index], 10)
    pre = {a.name: p for a, p in r["prefixes"]}
    suf = {a.name: p for a, p in r["suffixes"]}
    assert set(pre) == {"Pre One", "Pre Two"}           # "Too High" is level 50, "Not Rings" excludes rings
    # Prefix half the time; the roll is over total+1 = 5, the extra point going to the last affix.
    assert pre["Pre One"] == pytest.approx(0.5 * 1 / 5)
    assert pre["Pre Two"] == pytest.approx(0.5 * 4 / 5)
    # Suffix: always without a prefix (weights 2+2 over 5, extra to the last); with Pre One (group 1) only
    # "of Three" is left (2 over 3, plus the extra point: 1), half the time; with Pre Two both, half the time.
    one = 0.5 * 2 / 5 + 0 + 0.4 * 0.5 * 2 / 5
    three = 0.5 * 3 / 5 + 0.1 * 0.5 * 1.0 + 0.4 * 0.5 * 3 / 5
    assert suf["of One"] == pytest.approx(one)
    assert suf["of Three"] == pytest.approx(three)
    rare = calc.rare(calc.d.items[calc.d.by_code["rin"].index], 10)
    assert {a.name for a, _ in rare["prefixes"]} == {"Pre One"}


def test_monster_stats(tables):
    calc = dm.MonsterCalc(tables)
    m = dd.find_monster(tables, "zombie")
    s = dd.spawn(tables, m, "normal", None, 0, None)    # level 5, L-HP 50: life 200% and 300% of it
    r = calc.kind(s, 1)
    assert r["life"] == (100, 150) and r["defence"] == 5 and r["exp"] == 5
    assert r["attacks"] == [("attack 1", 2, 5, 5)]
    assert calc.kind(s, 3)["life"] == (200, 300)        # +50% per extra player
    assert dm.MonsterCalc(tables, ladder=False).kind(s, 1)["life"] == (0, 0)   # the plain columns are empty here
