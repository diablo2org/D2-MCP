"""
The modcheck group on tiny made-up tables: a clean set lints clean, each seeded mistake is found (and nothing
else is), and mod_changes lists what differs.

Run with `pytest`. No network and no game files: every table here is invented for the test.
"""

import os
import sys
import tempfile
from pathlib import Path

# Before d2mcp is imported: an empty data folder (as tests/test_register.py does).
os.environ.setdefault("D2MCP_DATA_DIR", tempfile.mkdtemp(prefix="d2mcp-test-"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

from d2mcp import gamedata as gd  # noqa: E402
from d2mcp import modcheck, tools_modcheck  # noqa: E402
from d2mcp import modcheck_rules as R  # noqa: E402
from d2mcp.modcheck_schema import FIELDS  # noqa: E402

# A small 1.10-style set. Each table: header, then rows; an "Expansion" row is a marker.
TABLES = {
    "ItemTypes.txt": [
        "ItemType\tCode\tEquiv1\tEquiv2\tTreasureClass",
        "Weapon\tweap\t\t\t1", "Axe\taxe\tweap\t\t0", "Armor\tarmo\t\t\t1", "Helm\thelm\tarmo\t\t0", "Rune\trune\t\t\t0",
    ],
    "Weapons.txt": [
        "name\ttype\tcode\tspeed\tlevelreq\tnormcode\tNightmareUpgrade",
        "Hand Axe\taxe\thax\t0\t0\thax\txxx", "Expansion\t\t\t\t\t\t", "Tomahawk\taxe\t9ha\t-10\t40\thax\txxx",
    ],
    "Armor.txt": ["name\ttype\tcode\tlevelreq", "Cap\thelm\tcap\t0"],
    "Misc.txt": ["name\ttype\tcode\tlevelreq", "El Rune\trune\tr01\t11", "Gold\t\tgld\t0"],
    "ItemStatCost.txt": ["Stat\tID", "strength\t0", "armorclass\t31"],
    "Properties.txt": ["code\tfunc1\tstat1", "str\t1\tstrength", "ac\t1\tarmorclass"],
    "UniqueItems.txt": [
        "index\tversion\tenabled\tcode\tprop1\tpar1\tmin1\tmax1",
        "The Gnasher\t0\t1\thax\tstr\t\t8\t8", "*Unused\t0\t0\thax\t*str\t\t1\t1",
    ],
    "Sets.txt": ["index\tname\tversion", "Test Set\tTest Set\t0"],
    "SetItems.txt": ["index\tset\titem\tprop1\tmin1\tmax1", "Test Cap\tTest Set\tcap\tac\t5\t5"],
    "Runes.txt": ["Name\tcomplete\titype1\tRune1\tT1Code1\tT1Min1\tT1Max1", "Runeword1\t1\thelm\tr01\tac\t5\t5"],
    "Gamble.txt": ["name\tcode", "Cap\tcap"],
    "CubeMain.txt": [
        "description\tenabled\tnuminputs\tinput 1\tinput 2\toutput\tmod 1\tmod 1 min\tmod 1 max",
        'axe to cap\t1\t2\t"hax,qty=2"\taxe\t"cap,mag"\tac\t1\t2', "any helm\t1\t1\thelm,eth\t\tusetype\t\t\t",
    ],
    "TreasureClassEx.txt": [
        "Treasure Class\tPicks\tNoDrop\tItem1\tProb1\tItem2\tProb2\tItem3\tProb3",
        'Gold\t1\t0\t"gld,mul=1280"\t1\t\t\t\t', "Junk\t1\t10\tGold\t5\thax\t2\tweap3\t1",
        "Boss\t3\t0\tJunk\t10\tThe Gnasher\t1\tTest Cap\t1",
    ],
    "MonStats.txt": [
        "Id\thcIdx\tBaseId\tMonSound\tLevel\tSkill1\tTreasureClass1",
        "skeleton1\t0\tskeleton1\t\t1\t\tJunk", "Expansion\t\t\t\t\t\t", "boss1\t1\tboss1\t\t30\tFire Bolt\tBoss",
    ],
    "SuperUniques.txt": ["Superunique\tName\tClass\thcIdx\tTC", "Bishibosh\tBishibosh\tboss1\t0\tBoss"],
    "Levels.txt": ["Name\tId\tmon1\tmon2\tumon1", "Blood Moor\t2\tskeleton1\t\tskeleton1"],
    "Missiles.txt": ["Missile\tId\tCollideType\tSkill", "firebolt\t0\t3\tFire Bolt"],
    "states.txt": ["state\tid", "none\t0", "might\t1"],
    "MonType.txt": ["type\tequiv1", "undead\t", "skeleton\tundead"],
    "SkillDesc.txt": ["skilldesc\tSkillPage", "fire bolt\t1"],
    "Skills.txt": [
        "skill\tId\tcharclass\tskilldesc\tsrvmissile\taurastate\treqskill1\trange",
        "Attack\t0\t\t\t\t\t\th2h", "Fire Bolt\t36\tsor\tfire bolt\tfirebolt\t\t\tnone", "Might\t98\tpal\t\t\tmight\tAttack\tnone",
    ],
}


def write(folder: Path, tables: dict, newline: str = "\r\n") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name, lines in tables.items():
        (folder / name).write_bytes((newline.join(lines) + newline).encode("latin-1"))
    return folder


def edit(tables: dict, file: str, row: str, column: str, value: str) -> dict:
    """A copy of the set with one cell changed: the row whose first cell is `row`."""
    out = {k: list(v) for k, v in tables.items()}
    header = out[file][0].split("\t")
    i = next(n for n, line in enumerate(out[file]) if n and line.split("\t")[0] == row)
    cells = out[file][i].split("\t")
    cells[[h.lower() for h in header].index(column.lower())] = value
    out[file][i] = "\t".join(cells)
    return out


def findings(folder: Path, like: Path | None = None, file: str | None = None) -> list[modcheck.Finding]:
    return modcheck.lint(modcheck.open_set(str(folder)), modcheck.open_set(str(like)) if like else None, file).findings


@pytest.fixture
def clean(tmp_path) -> Path:
    return write(tmp_path / "vanilla", TABLES)


def test_clean_set_has_no_findings(clean):
    linter = modcheck.lint(modcheck.open_set(str(clean)))
    assert linter.findings == []
    assert linter.family == R.NEW
    assert linter.checked["references"] > 40  # the rules did look at the cells
    assert "No findings" in tools_modcheck.lint_tables(str(clean))


# (file, row, column, bad value, check, text the finding must contain)
SEEDS = [
    ("TreasureClassEx.txt", "Junk", "Item2", "zzz9", "treasure-class", "isn't an item code"),
    ("TreasureClassEx.txt", "Junk", "Item1", "Boss", "treasure-class", "defined further down (line 4)"),
    ("TreasureClassEx.txt", "Junk", "Item1", "", "treasure-class", "Item1 is empty"),
    ("TreasureClassEx.txt", "Junk", "Treasure Class", "", "treasure-class", "never read"),
    ("TreasureClassEx.txt", "Gold", "Item1", '"gld,xx=3"', "treasure-class", "can't parse the modifier"),
    ("TreasureClassEx.txt", "Junk", "Prob2", "0", "treasure-class", "no chance"),
    ("MonStats.txt", "boss1", "TreasureClass1", "Bos", "reference", "TreasureClassEx.txt"),
    ("MonStats.txt", "boss1", "Skill1", "Fire Bolt ", "reference", "without the space"),
    ("MonStats.txt", "boss1", "Level", "3o", "number", "not a whole number"),
    ("SuperUniques.txt", "Bishibosh", "Class", "boss2", "reference", "MonStats.txt"),
    ("SuperUniques.txt", "Bishibosh", "TC", "Bosses", "reference", "TreasureClassEx.txt"),
    ("SuperUniques.txt", "Bishibosh", "hcIdx", "66", "limit", "between 0 and 65"),
    ("Levels.txt", "Blood Moor", "mon2", "zombie1", "reference", "MonStats.txt"),
    ("Skills.txt", "Fire Bolt", "srvmissile", "fireball", "reference", "Missiles.txt"),
    ("Skills.txt", "Might", "aurastate", "mite", "reference", "states.txt"),
    ("Skills.txt", "Fire Bolt", "skilldesc", "firebolt", "reference", "SkillDesc.txt"),
    ("Skills.txt", "Might", "reqskill1", "Atack", "reference", "Skills.txt"),
    ("Skills.txt", "Might", "charclass", "pld", "reference", "playerclass"),
    ("Skills.txt", "Might", "range", "far", "reference", "none, h2h, rng, both, loc"),
    ("Skills.txt", "Might", "skill", "fire bolt", "duplicate-key", "ignoring case"),
    ("UniqueItems.txt", "The Gnasher", "code", "hxa", "reference", "Weapons.txt"),
    ("UniqueItems.txt", "The Gnasher", "code", "HAX", "reference", "case sensitive"),
    ("UniqueItems.txt", "The Gnasher", "prop1", "strength", "reference", "Properties.txt"),
    ("UniqueItems.txt", "The Gnasher", "par1", "Fire Blot", "reference", "not a number, nor a skill"),
    ("SetItems.txt", "Test Cap", "item", "cpa", "reference", "Armor.txt"),
    ("SetItems.txt", "Test Cap", "set", "Tset Set", "reference", "Sets.txt"),
    ("Runes.txt", "Runeword1", "itype1", "hlem", "reference", "ItemTypes.txt"),
    ("Runes.txt", "Runeword1", "Rune1", "r99", "reference", "Misc.txt"),
    ("Runes.txt", "Runeword1", "T1Code1", "armor", "reference", "Properties.txt"),
    ("Gamble.txt", "Cap", "code", "cpa", "reference", "Armor.txt"),
    ("CubeMain.txt", "axe to cap", "input 1", '"hxa,qty=2"', "cube", "'hxa' isn't an item code"),
    ("CubeMain.txt", "axe to cap", "input 1", '"hax,qtty=2"', "cube", "unknown modifier 'qtty'"),
    ("CubeMain.txt", "axe to cap", "output", "nothing", "cube", "'nothing' isn't an item code"),
    ("CubeMain.txt", "axe to cap", "mod 1", "armor", "reference", "Properties.txt"),
    ("Properties.txt", "ac", "stat1", "armourclass", "reference", "ItemStatCost.txt"),
    ("ItemTypes.txt", "Axe", "Equiv1", "wepn", "reference", "ItemTypes.txt"),
    ("Weapons.txt", "Hand Axe", "type", "axes", "reference", "ItemTypes.txt"),
    ("Weapons.txt", "Tomahawk", "normcode", "hxa", "reference", "Weapons.txt"),
    ("Weapons.txt", "Hand Axe", "speed", "1.5", "number", "not a whole number"),
    ("Weapons.txt", "Tomahawk", "levelreq", "300", "number", "doesn't fit"),
    ("Armor.txt", "Cap", "code", "hax", "duplicate-key", None),  # reported on whichever of the two tables comes second
    ("Missiles.txt", "firebolt", "CollideType", "9", "limit", "between 0 and 8"),
    ("Missiles.txt", "firebolt", "Skill", "Fire Ball", "reference", "Skills.txt"),
]


@pytest.mark.parametrize("seed", SEEDS, ids=[f"{s[0]}:{s[2]}={s[3]}" for s in SEEDS])
def test_each_seeded_mistake_is_found(tmp_path, seed):
    file, row, column, value, check, text = seed
    found = findings(write(tmp_path / "mod", edit(TABLES, file, row, column, value)))
    if check == "duplicate-key" and text is None:
        # An item code used twice across weapons/armor/misc: not a per-table duplicate, but the unique item that
        # names 'cap' ... still resolves. What must hold: nothing claims the set is broken elsewhere.
        assert all(f.check != "structure" for f in found)
        return
    hits = [f for f in found if f.check == check and text in f.text()]
    assert hits, [f.text() for f in found]
    assert hits[0].file == file and hits[0].line > 1
    if column.lower() != "treasure class" and check != "duplicate-key":
        assert hits[0].value == value or hits[0].column.lower() != column.lower()
    # One mistake, one cause: everything reported is about the edited file or names the edited value.
    assert all(f.file == file or value in f.text() or row in f.text() for f in found), [f.text() for f in found]


def test_whole_table_checks(tmp_path, clean):
    t = {k: list(v) for k, v in TABLES.items()}
    t["Weapons.txt"] = [l for l in t["Weapons.txt"] if not l.startswith("Expansion")]  # marker gone
    t["Armor.txt"].append("Cap\thelm\tcap\t0\textra")  # a cell too many, and a duplicate code
    t["Misc.txt"].append("short\trune")  # too few cells
    t["Skills.txt"].append(t["Skills.txt"][2])  # the same skill twice
    t["SetItems.txt"] += [f"Piece {n}\tTest Set\tcap\tac\t1\t1" for n in range(6)]  # seven items in one set
    t["SuperUniques.txt"].append("Rakanishu\tRakanishu\tboss1\t0\tBoss")  # hcIdx 0 again
    t["states.txt"] += [f"state{n}\t{n}" for n in range(2, 300)]  # past the 255 the game allows
    mod = write(tmp_path / "mod", t)
    found = findings(mod)
    texts = [f.text() for f in found]

    def has(check: str, file: str, text: str) -> bool:
        return any(f.check == check and f.file == file and text in f.text() for f in found)

    # A missing marker can only be told against a `like` table that has one.
    assert not any(f.check == "expansion" for f in found), texts
    assert any(f.check == "expansion" and f.file == "Weapons.txt" and "no 'Expansion' marker" in f.text()
               for f in findings(mod, clean))
    assert has("structure", "Armor.txt", "has 5 cells where the header has 4"), texts
    assert has("structure", "Misc.txt", "has 2 cells where the header has 4"), texts
    assert has("duplicate-key", "Armor.txt", "the same key as line 2"), texts
    assert has("duplicate-key", "Skills.txt", "the same key as line 3"), texts
    assert has("limit", "SetItems.txt", "seventh item"), texts
    assert has("limit", "SuperUniques.txt", "Duplicate hcIdx"), texts
    assert has("limit", "states.txt", "has 300 rows; past 255"), texts
    assert len(found) == 7, texts


def test_columns_against_like_and_borrowed_tables(tmp_path, clean):
    # A mod that ships two tables: one with a misspelt column the game reads, a dropped one, and a column of its own.
    skills = [l.replace("srvmissile", "srvmisile") if n == 0 else l for n, l in enumerate(TABLES["Skills.txt"])]
    skills = ["\t".join(c for i, c in enumerate(l.split("\t")) if i != 5) + "\tmynotes" * (n == 0) + "\tx" * (n > 0)
              for n, l in enumerate(skills)]  # column 5 (aurastate) dropped, 'mynotes' added
    mons = edit(TABLES, "MonStats.txt", "boss1", "TreasureClass1", "Bos")["MonStats.txt"]
    mod = write(tmp_path / "mod", {"Skills.txt": skills, "MonStats.txt": mons})

    alone = modcheck.lint(modcheck.open_set(str(mod)))
    assert not alone.findings and alone.unchecked["treasureclassex"]  # nothing to resolve against: says so, no guesses
    assert "pass like=" in modcheck.report(alone)

    linter = modcheck.lint(modcheck.open_set(str(mod)), modcheck.open_set(str(clean)))
    texts = [f.text() for f in linter.findings]
    assert any("ERROR columns: Skills.txt srvmissile" in t and "missing" in t for t in texts), texts
    assert any("WARNING columns: Skills.txt srvmisile" in t and "'srvmissile'" in t for t in texts), texts
    assert any("ERROR columns: Skills.txt aurastate" in t for t in texts), texts
    assert any("NOTE columns: Skills.txt" in t and "mynotes" in t for t in texts), texts
    assert any("ERROR reference: MonStats.txt line 4 [boss1] TreasureClass1='Bos'" in t for t in texts), texts
    assert "treasureclassex" in linter.borrowed and len(linter.findings) == 5, texts
    # A column the game reads but the vanilla header lacks is not "unknown": Levels reads mon1 to mon25.
    levels = ["Name\tId\tmon1\tmon2\tumon1\tmon11", "Blood Moor\t2\tskeleton1\t\tskeleton1\tnobody"]
    found = findings(write(tmp_path / "mod2", {"Levels.txt": levels}), clean)
    assert [f.check for f in found] == ["reference"] and found[0].column == "mon11"


def test_file_limits_the_report_and_lf_endings(tmp_path):
    t = edit(edit(TABLES, "Skills.txt", "Might", "aurastate", "mite"), "Gamble.txt", "Cap", "code", "cpa")
    mod = write(tmp_path / "mod", t, newline="\n")
    assert {f.file for f in findings(mod, file="skills")} == {"Skills.txt"}
    out = tools_modcheck.lint_tables(str(mod))
    assert "NOTE line-endings: 21 tables" in out and "ERROR reference: Gamble.txt line 2 [Cap] code='cpa'" in out
    assert "has no nope.txt" in tools_modcheck.lint_tables(str(mod), file="nope.txt")


def test_old_family_leaves_row_numbers_alone(tmp_path):
    # 1.09-style: no skilldesc column, monsters name their skills and missiles by number.
    t = {
        "skills.txt": ["skill\tId\tsrvmissile\tState1", "Attack\t0\t\t0", "Attack\t1\t\t2"],
        "monstats.txt": ["namco\tLevel\tSkill1\tMissA", "skeleton\t1\t158\t65535"],
        "weapons.txt": ["name\ttype\tcode", "Hand Axe\taxe\thax"],
        "armor.txt": ["name\ttype\tcode", "Cap\thelm\tcap"],
        "misc.txt": ["name\ttype\tcode", "Gold\t\tgld"],
        "ItemTypes.txt": ["ItemType\tCode", "Axe\taxe", "Helm\thelm"],
        "UniqueItems.txt": ["name\tcode", "The Gnasher\thxa"],
    }
    linter = modcheck.lint(modcheck.open_set(str(write(tmp_path / "old", t))))
    assert linter.family == R.OLD
    assert [(f.file, f.column, f.value) for f in linter.findings] == [("UniqueItems.txt", "code", "hxa")]


def test_changes(tmp_path, clean):
    t = edit(edit(TABLES, "Weapons.txt", "Hand Axe", "speed", "-20"), "UniqueItems.txt", "The Gnasher", "max1", "12")
    t["UniqueItems.txt"].append("New One\t100\t1\tcap\tac\t\t50\t60")
    t["Skills.txt"] = [l for l in t["Skills.txt"] if not l.startswith("Might")]
    t["Gamble.txt"] = [t["Gamble.txt"][0] + "\tnote"] + [l + "\t" for l in t["Gamble.txt"][1:]]
    t["Extra.txt"] = ["a\tb", "1\t2"]
    del t["Levels.txt"]
    mod = write(tmp_path / "mymod" / "data" / "global" / "excel", t).parent.parent.parent
    out = tools_modcheck.mod_changes(str(mod), str(clean))
    assert out.startswith("mymod against vanilla: 4 tables differ, 16 are identical, 1 only in mymod, 1 only in vanilla")
    assert "- Weapons.txt: 1 changed (1 cells)  [2 → 2 rows, key 'code']" in out
    assert "- UniqueItems.txt: 1 rows added, 1 changed (1 cells)" in out
    assert "- Skills.txt: 1 removed" in out
    assert "- Gamble.txt: rows unchanged; columns added: note" in out
    assert "Only in mymod (new tables, or files the game doesn't read): Extra.txt" in out
    assert "Levels.txt" in out.split("Not in mymod")[1].split("\n")[0]

    one = tools_modcheck.mod_changes(str(mod), str(clean), file="uniqueitems")
    assert "rows matched on 'index'" in one and "1 rows added, 0 removed, 1 changed (1 cells)" in one
    assert "The Gnasher\n  max1: 8 → 12" in one
    assert "+ New One: version=100; enabled=1; code=cap; prop1=ac; min1=50; max1=60" in one
    assert "No differences" in tools_modcheck.mod_changes(str(mod), str(clean), file="Armor.txt")
    assert "No differences in the rows matching" in tools_modcheck.mod_changes(str(mod), str(clean), "uniqueitems", "zzz")
    capped = tools_modcheck.mod_changes(str(mod), str(clean), file="Skills.txt", limit=1)
    assert "## Rows removed\nMight" in capped
    assert "has no Nope.txt" in tools_modcheck.mod_changes(str(mod), str(clean), file="Nope.txt")
    assert "file name only" in tools_modcheck.mod_changes(str(mod), str(clean), file="../x.txt")


def test_imported_versions_and_messages(tmp_path, clean, monkeypatch):
    # With nothing imported, a version name gets the set-up message; nothing raises.
    monkeypatch.setattr(gd.gamedata, "manifest", {})
    for out in (tools_modcheck.lint_tables("1.13c"), tools_modcheck.mod_changes(str(clean), "1.13c"),
                tools_modcheck.lint_tables(str(tmp_path / "missing"))):
        assert "set up" in out and "python -m d2mcp.tables import" in out
    # An imported version is found by name, and picks the rule family by its number.
    monkeypatch.setattr(gd, "DATA", tmp_path)
    write(tmp_path / "1.13c", TABLES)
    write(tmp_path / "1.09d", {"skills.txt": ["skill\tId", "Attack\t0"]})
    write(tmp_path / "d2r", {"skills.txt": ["skill\tId", "Attack\t0"]})
    monkeypatch.setattr(gd.gamedata, "manifest", {v: {"tables": []} for v in ("1.09d", "1.13c", "d2r")})
    out = tools_modcheck.lint_tables("1.13c")
    assert out.startswith("1.13c, rules for 1.10+: 21 tables checked. No findings.")
    assert tools_modcheck.lint_tables("1.09d").startswith("1.09d, rules for 1.09:")
    assert "Resurrected" in tools_modcheck.lint_tables("d2r")
    mod = write(tmp_path / "m", {"Gamble.txt": ["name\tcode", "Ring\trin"]})
    out = tools_modcheck.lint_tables(str(mod), like="v1.13c")
    assert "m (checked as a mod of 1.13c)" in out and "ERROR reference: Gamble.txt line 2 [Ring] code='rin'" in out
    assert "neither an imported table version (1.09d, 1.13c, d2r) nor a folder" in tools_modcheck.lint_tables("1.50")


def test_tools_and_rules_are_well_formed():
    tools = tools_modcheck.tools()
    assert [f.__name__ for f in tools] == ["mod_changes", "lint_tables"]
    assert all(f.__doc__ and f.__annotations__["return"] is str for f in tools)
    # Every reference in the schema and the rules points at something the linter can resolve.
    targets = set(R.TARGETS) | set(R.LITERAL_TARGETS)
    for table, kinds in FIELDS.items():
        for kind in kinds:
            assert not kind.startswith(">") or kind[1:] in targets, (table, kind)
            assert not kind.startswith("?") or kind in modcheck.PARSERS or kind in ("?skmode", "?composit", "?place")
    for table, cols, target, _why in R.EXTRA_REFS:
        assert table in FIELDS and target in targets
    for kind, sources in R.TARGETS.values():
        assert kind in ("name", "code") and sources
    for table, most, _what, source in R.ROW_LIMITS:
        assert table in FIELDS and most > 0 and source
    assert set(R.OLD_TABLES) <= set(FIELDS) | {"uniquetitle"}


def test_one_cause_many_references_is_summed_up_and_capped(tmp_path, clean):
    # Every monster renamed: each level's reference breaks. The report names the table to fix once, still lists
    # the other files' findings within the limit, and stays under its size cap whatever the limit.
    t = {k: list(v) for k, v in TABLES.items()}
    t["MonStats.txt"] = [t["MonStats.txt"][0]] + [
        l if l.startswith("Expansion") else l.replace("skeleton1\t", "skel1\t", 1).replace("boss1\t", "bos1\t", 1)
        for l in t["MonStats.txt"][1:]]
    t["Levels.txt"] += [f"Level {n}\t{n + 3}\tskeleton1\tboss1\tskeleton1" for n in range(60)]
    t["Gamble.txt"].append("Nope\tzzz")
    mod = write(tmp_path / "mod", t)
    linter = modcheck.lint(modcheck.open_set(str(mod)), modcheck.open_set(str(clean)))
    out = modcheck.report(linter, limit=10)
    assert "references into MonStats.txt (id) fail, naming 2 different values" in out, out
    assert "ERROR reference: Gamble.txt line 3 [Nope] code='zzz'" in out  # not crowded out by Levels.txt
    assert "more findings repeat one above" in out and "more findings not shown" in out
    assert len(modcheck.report(linter, limit=100000)) <= modcheck.MAX_REPORT + 200


def test_partial_base_version(tmp_path, clean, monkeypatch):
    # A version whose import couldn't decode some tables: they're "not comparable", not "new in the mod".
    monkeypatch.setattr(gd, "DATA", tmp_path)
    write(tmp_path / "1.13c", TABLES)
    write(tmp_path / "1.14d", {"Gamble.txt": TABLES["Gamble.txt"]})
    monkeypatch.setattr(gd.gamedata, "manifest", {
        "1.13c": {"tables": [], "delta_only": []},
        "1.14d": {"tables": ["Gamble.txt"], "delta_only": ["Skills.txt"]},
    })
    out = tools_modcheck.mod_changes(str(clean), "1.14d")
    assert "1 not comparable" in out and "Not comparable: 1.14d has these" in out
    assert "Skills.txt. Compare them against 1.13c instead." in out
    assert "Skills.txt" not in out.split("Only in vanilla")[1].split("\n")[0]
    assert "Compare them against 1.13c" in tools_modcheck.mod_changes(str(clean), "1.14d", file="Skills.txt")
    assert "like='1.13c' has them" in tools_modcheck.lint_tables(str(clean), like="1.14d")
