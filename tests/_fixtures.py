"""
The made-up table set the dropcalc and hit tests share (no game files): treasure classes, items, uniques, monsters,
areas, monster levels and affixes, small enough that every expected number is worked out by hand in the tests.

Plain data and helpers only: this module imports nothing from d2mcp, so a test sets its data folder first.
"""

import json
from pathlib import Path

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


def write_tables(folder: Path, tables: dict) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, rows in tables.items():
        (folder / f"{name}.txt").write_text("\n".join("\t".join(r) for r in rows) + "\n", encoding="latin-1")


def write_manifest(folder: Path, versions: dict) -> None:
    """A manifest.json naming each version (a {version: tables} map) as an imported, complete set."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "manifest.json").write_text(json.dumps(
        {v: {"source": "test", "tables": [f"{n}.txt" for n in t], "missing": [], "delta_only": []}
         for v, t in versions.items()}))
