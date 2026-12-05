"""
The chance to hit (dropcalc group's hit_chance): the formula with the game's integer truncation, its clamp and its
odd inputs, the smallest attack rating that reaches a chance, and a monster as one side, on the same made-up table set
test_dropcalc.py uses (no game files). Every expected number is worked out by hand in the test.
"""

import os
import random
import sys
import tempfile
from pathlib import Path

import pytest

# Before d2mcp is imported (as test_register does): an empty data folder, never the working directory's.
os.environ["D2MCP_DATA_DIR"] = tempfile.mkdtemp(prefix="d2mcp-test-")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from d2mcp import dropcalc_data as dd  # noqa: E402
from d2mcp import dropcalc_hit as dh  # noqa: E402
from d2mcp import gamedata as gd  # noqa: E402
from d2mcp.tools_dropcalc import tools  # noqa: E402
from _fixtures import TABLES, V, write_manifest, write_tables  # noqa: E402

# MonLvl for this test: defence and attack rating of a level n monster are 100 n in every difficulty (ladder columns).
MONLVL = [
    ["Level", "L-HP", "L-HP(N)", "L-HP(H)", "L-AC", "L-AC(N)", "L-AC(H)", "L-TH", "L-TH(N)", "L-TH(H)", "L-XP", "L-DM"],
    *[[str(n), "10", "10", "10", str(100 * n), str(100 * n), str(100 * n), str(100 * n), str(100 * n), str(100 * n), "1", "1"]
      for n in range(0, 40)],
]
# zombie: A1TH 100% of that, in the three difficulties; its AC is 100%, level 5 (normal), 30 (nightmare), 60 (hell).
MONSTATS = [
    ["Id", "NameStr", "Align", "noRatio", "boss", "Level", "Level(N)", "Level(H)", "TreasureClass1", "minHP", "maxHP",
     "AC", "AC(N)", "AC(H)", "Exp", "A1MinD", "A1MaxD", "A1TH", "A1MinD(N)", "A1MaxD(N)", "A1TH(N)", "A1MinD(H)",
     "A1MaxD(H)", "A1TH(H)"],
    ["zombie", "Zombie", "0", "0", "0", "5", "30", "60", "Mon A", "200", "300", "100", "100", "100", "100", "50", "100",
     "100", "50", "100", "100", "50", "100", "100"],
]


# MonUMod rows 10 and 11 hold a champion's attack rating and damage bonus (percent); DifficultyLevels scales them.
MONUMOD = [["uniquemod", "constants"], *[[f"mod{n}", {10: "50", 11: "100"}.get(n, "0")] for n in range(12)]]
DIFFICULTYLEVELS = [["Name", "ChampionDamageBonus"], ["Normal", "200"], ["Nightmare", "200"], ["Hell", "200"]]


@pytest.fixture()
def tables(tmp_path, monkeypatch):
    data = dict(TABLES, monlvl=MONLVL, monstats=MONSTATS, monumod=MONUMOD, difficultylevels=DIFFICULTYLEVELS)
    write_tables(tmp_path / V, data)
    old = dict(data, monstats=[["Class", "namco", "Level", "Level(N)", "Level(H)", "AC", "AC(N)", "AC(H)", "A1ToHit", "A1ToHit(N)", "A1ToHit(H)"],
                               ["zombie", "Zombie", "5", "30", "60", "100", "400", "900", "50", "300", "700"]])
    del old["monlvl"]
    write_tables(tmp_path / "old", old)
    write_manifest(tmp_path, {V: data, "old": old})
    monkeypatch.setattr(gd, "DATA", tmp_path)
    gd.gamedata.load()
    yield dd.open_tables(V)
    monkeypatch.undo()
    gd.gamedata.load()


def _chance(ar, defence, alvl, dlvl, pct=0):
    return dh.chance_to_hit(ar, defence, alvl, dlvl, pct).chance


# -- the formula -----------------------------------------------------------------------------


def test_worked_examples():
    h = dh.chance_to_hit(300, 100, 10, 8)               # factor 100 x 300 / 400 = 75; 2 x 75 x 10 / 18 = 83.3 -> 83
    assert (h.factor, h.raw, h.chance, h.clamped) == (75, 83, 83, False)
    h = dh.chance_to_hit(1000, 700, 50, 51)             # 100000 / 1700 = 58; 2 x 58 x 50 / 101 = 57.4 -> 57
    assert (h.factor, h.raw) == (58, 57)


def test_each_step_truncates():
    # AR 1, defence 2: 100 / 3 = 33 (not 33.3), then 2 x 33 x 3 / 4 = 49.5 -> 49; unrounded it would be 50.
    h = dh.chance_to_hit(1, 2, 3, 1)
    assert (h.factor, h.raw, h.chance) == (33, 49, 49)
    # The levels are a ratio of the factor, not of the AR: 2 x 99 x 10 / 40 = 49.5 -> 49, so 50% needs defence 0.
    assert _chance(10 ** 6, 100, 10, 30) == 49
    assert _chance(1, 0, 10, 30) == 50


def test_clamp_edges():
    assert dh.chance_to_hit(50, 1000, 1, 30).raw == 0                # factor 4; 2 x 4 x 1 / 31 = 0
    assert _chance(50, 1000, 1, 30) == 5                             # floor
    h = dh.chance_to_hit(200, -50, 20, 20)                           # toHit 250, defence 0: factor 100, chance 100
    assert (h.to_hit, h.defence, h.factor, h.raw, h.chance, h.clamped) == (250, 0, 100, 100, 95, True)
    assert _chance(10 ** 6, 100, 100, 1) == 95                       # high levels over low
    # Just inside the clamp: factor 50 at equal levels is 50%; chance 5 and 95 themselves are not "clamped".
    assert dh.chance_to_hit(95, 5, 7, 7).raw == 95 and not dh.chance_to_hit(95, 5, 7, 7).clamped
    assert dh.chance_to_hit(5, 95, 7, 7).raw == 5


def test_zero_and_negative_inputs():
    h = dh.chance_to_hit(0, 0, 20, 20)                              # nothing on either side: factor 100
    assert (h.factor, h.chance) == (100, 95)
    h = dh.chance_to_hit(-10, 40, 20, 20)                           # toHit -10 moves into defence: 50 against 0
    assert (h.to_hit, h.defence, h.factor, h.chance) == (0, 50, 0, 5)
    h = dh.chance_to_hit(-10, -40, 20, 20)                          # defence -40 adds to toHit first: 30 against 0
    assert (h.to_hit, h.defence, h.factor) == (30, 0, 100)
    h = dh.chance_to_hit(0, -5, 20, 20)
    assert (h.to_hit, h.factor) == (5, 100)
    assert _chance(100, 0, 20, 0) == 95                              # a defender of level 0 is allowed
    with pytest.raises(dd.CalcError, match="divides by zero"):
        dh.chance_to_hit(100, 100, 0, 0)
    with pytest.raises(dd.CalcError, match="level"):
        dh.chance_to_hit(100, 100, -1, 5)
    with pytest.raises(dd.CalcError, match="out of range"):
        dh.chance_to_hit(10 ** 10, 100, 5, 5)


def test_attack_rating_percent_and_wrap():
    # 1000 + 1000 x 50 / 100 = 1500; 150000 / 2000 = 75; 2 x 75 x 10 / 20 = 75.
    assert dh.chance_to_hit(1000, 500, 10, 10, 50).to_hit == 1500
    assert _chance(1000, 500, 10, 10, 50) == 75
    assert dh.percent_of(7, 50) == 3 and dh.percent_of(-7, 50) == -3     # truncates towards zero
    assert dh.percent_of(0x200000, 50) == 50 * (0x200000 // 100)         # past 0x100000 it divides first: 1048550, not 1048576
    assert dh.percent_of(0x200000 + 99, 50) == (0x200000 + 99) // 100 * 50
    h = dh.chance_to_hit(30_000_000, 100, 10, 10)                        # 100 x 3e7 wraps past 2^31
    assert h.wrapped
    assert not dh.chance_to_hit(21_474_836, 100, 10, 10).wrapped
    assert dh.s32(2 ** 31) == -(2 ** 31) and dh.s32(-1) == -1


# -- the inverse -----------------------------------------------------------------------------


def test_attack_rating_needed_is_the_minimum():
    # Equal levels: chance = factor. 100 AR / (AR + 1000) >= 95 first holds at AR = 19000 (exactly 95.0);
    # at 18999 it is 1899900 / 19999 = 94.99 -> 94.
    r = dh.attack_rating_needed(1000, 100, 100, 95)
    assert (r.value, r.chance) == (19000, 95)
    assert _chance(18999, 1000, 100, 100) == 94
    # Unequal levels (alvl 90, dlvl 25, defence 2500): 2 x f x 90 / 115 >= 95 needs f = 61 (f = 60 gives 93),
    # and f = 61 first holds at AR 3911 (3910 gives 60: 391000 / 6410).
    r = dh.attack_rating_needed(2500, 90, 25, 95)
    assert (r.value, r.chance) == (3911, 95)
    assert _chance(3910, 2500, 90, 25) == 93 and _chance(3911, 2500, 90, 25) == 95
    # A middling target, then a brute-force check of minimality over a range of inputs.
    for defence, alvl, dlvl, target in ((0, 10, 10, 95), (120, 30, 60, 40), (777, 5, 90, 10), (-30, 12, 12, 90), (5000, 99, 99, 60)):
        need = dh.attack_rating_needed(defence, alvl, dlvl, target).value
        assert need is not None
        assert _chance(need, defence, alvl, dlvl) >= target
        assert need == 0 or _chance(need - 1, defence, alvl, dlvl) < target


def test_attack_rating_needed_edges():
    assert dh.attack_rating_needed(0, 10, 10, 95).value == 0            # no defence: 0 AR is factor 100
    assert dh.attack_rating_needed(500, 10, 10, 3).value == 0           # under the floor: anything
    r = dh.attack_rating_needed(100, 10, 30, 50)                        # needs factor 100 against defence 100: never
    assert r.value is None and r.chance == 49 and r.limit == 21_474_836
    assert dh.attack_rating_needed(100, 10, 30, 60).value is None       # the levels cap it
    # With an AR bonus the base rating needed is smaller: 100% more means half the rating, within rounding.
    plain = dh.attack_rating_needed(1000, 100, 100, 95).value
    assert dh.attack_rating_needed(1000, 100, 100, 95, 100).value == (plain + 1) // 2
    with pytest.raises(dd.CalcError, match="below -100"):
        dh.attack_rating_needed(1000, 100, 100, 95, -150)


def test_defence_needed_is_the_minimum():
    # Equal levels, AR 1000: chance = factor, and 100000 / (1000 + d) truncates to 20 while it is under 21,
    # that is while 1000 + d > 4761.9: defence 3762 (3761 gives 100000 / 4761 = 21.003 -> 21).
    r = dh.defence_needed(1000, 100, 100, 20)
    need = r.value
    assert r.chance <= 20 and need is not None
    assert _chance(1000, need, 100, 100) <= 20
    assert need == 0 or _chance(1000, need - 1, 100, 100) > 20
    assert need == 3762
    assert dh.defence_needed(1000, 100, 100, 99).value == 0              # defence 0 is enough
    assert dh.defence_needed(1000, 100, 100, 5).value is not None        # the 5% floor is reachable at a large defence
    assert dh.defence_needed(1000, 100, 100, 4).value is None            # the floor is 5


def test_percent_step_flags():
    # The percent step: 32-bit product, and divide-first above 0x100000. Both are reproduced and flagged.
    h = dh.chance_to_hit(1_000_000, 5000, 50, 50, 5000)     # 5000 x 1,000,000 = 5e9 wraps
    assert h.wrapped and not h.exact
    h = dh.chance_to_hit(2_000_000, 5000, 50, 50, 50)       # above 0x100000: 50 x (2,000,000 / 100), not 2,000,000 x 50 / 100
    assert h.shortcut and not h.wrapped and h.to_hit == 2_000_000 + 50 * 20_000
    h = dh.chance_to_hit(2_000_000, 5000, 50, 50)           # no percent: nothing to flag, whatever the rating
    assert h.exact
    h = dh.chance_to_hit(100_000, 5000, 50, 50, 70_000)     # a percent above 0x10000 divides first as well
    assert h.shortcut
    assert dh.chance_to_hit(1000, 500, 10, 10, 50).exact


def test_search_range_is_bounded_with_a_percent():
    # A rating past 1,048,576 with a percent bonus leaves the range where the chance is guaranteed to rise with it, so the
    # search stops at 1,048,576 and says nothing is reached, rather than answering from the divide-first rounding.
    r = dh.attack_rating_needed(2224, 32, 49, 77, -97)
    assert r.value is None and r.limit == 0x100000
    assert dh.attack_rating_needed(2224, 32, 49, 77).value is not None          # no percent: searched up to 21 million
    f = {f.__name__: f for f in tools()}["hit_chance"]
    out = f(None, 2224, 32, 49, target=77, attack_rating_percent=-97)
    assert "no attack rating up to 1,048,576" in out and "divide-first" in out
    with pytest.raises(dd.CalcError, match="plain 32-bit"):
        dh.attack_rating_needed(2224, 32, 49, 77, 70_000)                       # divide-first even at rating 0
    with pytest.raises(dd.CalcError, match="too large"):
        dh.defence_needed(2_000_000, 32, 49, 50, 50)


def test_inverse_is_minimal_in_the_searched_range():
    rng = random.Random(1409)
    checked = 0
    for _ in range(400):
        defence = rng.choice([rng.randint(-300, 6000), rng.randint(0, 40)])
        alvl, dlvl = rng.randint(1, 99), rng.randint(0, 99) or 1
        pct = rng.choice([0, 0, rng.randint(-100, 400)])
        target = rng.randint(5, 95)
        r = dh.attack_rating_needed(defence, alvl, dlvl, target, pct)
        if r.value is None:
            # Not reached in the range: the best in it really is under the target.
            assert _chance(r.limit, defence, alvl, dlvl, pct) < target
            continue
        assert _chance(r.value, defence, alvl, dlvl, pct) >= target
        # Every smaller rating misses (a scan where it's affordable, else the rating just below and a sample).
        below = range(r.value) if r.value <= 4000 else [r.value - 1, *rng.sample(range(r.value), 300)]
        assert all(_chance(ar, defence, alvl, dlvl, pct) < target for ar in below), (defence, alvl, dlvl, pct, target)
        checked += 1
    assert checked > 200
    # And the defence search, the same way.
    for _ in range(100):
        ar, alvl, dlvl = rng.randint(0, 5000), rng.randint(1, 99), rng.randint(1, 99)
        pct, target = rng.choice([0, rng.randint(-100, 300)]), rng.randint(5, 95)
        r = dh.defence_needed(ar, alvl, dlvl, target, pct)
        if r.value is None:
            continue
        assert _chance(ar, r.value, alvl, dlvl, pct) <= target
        assert r.value == 0 or _chance(ar, r.value - 1, alvl, dlvl, pct) > target
        below = range(r.value) if r.value <= 3000 else rng.sample(range(r.value), 300)
        assert all(_chance(ar, d, alvl, dlvl, pct) > target for d in below)


# -- a monster as one side -----------------------------------------------------------------------


def test_player_attacks_monster(tables):
    # Normal zombie: level 5, defence 100% of MonLvl AC 500, so 500. AR 600, player level 8:
    # factor 60000 / 1100 = 54; chance 2 x 54 x 8 / 13 = 66.
    t = {f.__name__: f for f in tools()}
    out = t["hit_chance"](600, attacker_level=8, monster="zombie", difficulty="normal", version=V)
    assert "Chance to hit: 66%" in out and "defence 500" in out and V in out and "level 5" in out
    # Hell takes the area's level: Graveyard is 25, defence 2500; AR 100000 at level 90: factor 97, 2 x 97 x 90 / 115 = 151 -> 95.
    out = t["hit_chance"](100000, attacker_level=90, monster="zombie", difficulty="hell", area="Graveyard", version=V)
    assert "Chance to hit: 95%" in out and "held to 95%" in out and "defence 2,500" in out
    out = t["hit_chance"](attacker_level=90, monster="zombie", difficulty="hell", area="Graveyard", version=V, target=95)
    assert "smallest attack rating is 3,911" in out and "3,910, gives 93%" in out
    # The defence and level you give replace the monster's.
    out = t["hit_chance"](600, defense=500, attacker_level=8, defender_level=5, monster="zombie", difficulty="normal", version=V)
    assert "Chance to hit: 66%" in out and "replace the monster's" in out
    # Super uniques and names go the same way as monster_stats; an unknown one says so.
    assert "No monster or super unique called 'nobody'" in t["hit_chance"](600, attacker_level=8, monster="nobody", version=V)


def test_monster_attacks_player(tables):
    # Normal zombie: level 5, attack rating 100% of MonLvl TH 500 = 500. Player: defence 1500, level 8.
    # factor 50000 / 2000 = 25; chance 2 x 25 x 5 / 13 = 19.
    t = {f.__name__: f for f in tools()}
    out = t["hit_chance"](defense=1500, defender_level=8, monster="zombie", difficulty="normal", direction="monster_vs_player", version=V)
    assert "attack 1:" in out and "attack rating 500" in out and "Chance to hit: 19%" in out
    out = t["hit_chance"](defense=1500, defender_level=8, monster="zombie", difficulty="normal", direction="monster_vs_player",
                          target=10, version=V)
    assert "Defence needed to hold it to 10% or less" in out
    r = dh.defence_needed(500, 5, 8, 10)
    assert f"{r.value:,}" in out and r.chance <= 10
    # An explicit attack rating replaces the monster's attacks.
    out = t["hit_chance"](1000, defense=1500, defender_level=8, monster="zombie", difficulty="normal",
                          direction="monster_vs_player", version=V)
    assert "given:" in out and "attack rating 1,000" in out
    assert "player's defense" in t["hit_chance"](monster="zombie", difficulty="normal", direction="monster_vs_player", version=V)


def test_champion_attack_rating_bonus(tables):
    # A champion is +2 levels (7) and gets MonUMod row 10's 50% x DifficultyLevels' 200 / 100 = +100% attack rating.
    # Attack rating 100% of MonLvl TH 700 = 700, +100% = 1400. Player: defence 1500, level 8:
    # factor 140000 / 2900 = 48; chance 2 x 48 x 7 / 15 = 44. Without the bonus: 70000 / 2200 = 31; 2 x 31 x 7 / 15 = 28.
    f = {f.__name__: f for f in tools()}["hit_chance"]
    out = f(defense=1500, defender_level=8, monster="zombie", difficulty="normal", monster_type="champion",
            direction="monster_vs_player", version=V)
    assert "attack rating 700 + 100% = 1,400" in out and "Chance to hit: 44%" in out and "+100%" in out
    out = f(defense=1500, defender_level=8, monster="zombie", difficulty="normal", direction="monster_vs_player", version=V)
    assert "Chance to hit: 19%" in out and "+100%" not in out
    out = f(700, defense=1500, defender_level=8, monster="zombie", difficulty="normal", monster_type="champion",
            direction="monster_vs_player", version=V)          # a rating you give is used as it is, with your own percent
    assert "Chance to hit: 28%" in out
    assert dh.foe(tables, "zombie", "champion", 0, 1, None, True).tohit_percent == 100


def test_1_09_tables_use_their_own_values(tables):
    # 1.09-style MonStats: Level(H) 60, AC(H) 900, A1ToHit(H) 700, no scaling. Player AR 9000 at level 60: factor
    # 900000 / 9900 = 90; 2 x 90 x 60 / 120 = 90. The monster hits back: 700 vs defence 3000, levels 60 and 60: 70000 / 3700 = 18.
    f = {f.__name__: f for f in tools()}["hit_chance"]
    out = f(9000, attacker_level=60, monster="zombie", version="old")
    assert "Chance to hit: 90%" in out and "defence 900" in out and "1.09-style" in out
    out = f(defense=3000, defender_level=60, monster="zombie", version="old", direction="monster_vs_player")
    assert "attack rating 700" in out and "Chance to hit: 18%" in out
    assert "monster_type='normal'" in f(9000, attacker_level=60, monster="zombie", version="old", monster_type="champion")


# -- the tool ------------------------------------------------------------------------------------


def test_tool_by_numbers_without_data(monkeypatch, tmp_path):
    monkeypatch.setattr(gd, "DATA", tmp_path)
    gd.gamedata.load()
    f = {f.__name__: f for f in tools()}["hit_chance"]
    out = f(300, 100, 10, 8)
    assert "Chance to hit: 83%" in out and "factor 100 x 300 / (300 + 100) = 75%" in out
    out = f(200, -50, 20, 20)
    assert "held to 95% by the 5-95% clamp" in out
    assert "set up" in f(300, attacker_level=10, monster="zombie")


def test_tool_messages():
    f = {f.__name__: f for f in tools()}["hit_chance"]
    assert "attacker_level" in f(300, 100, None, 8)
    assert "defender_level" in f(300, 100, 10, None)
    assert "attack_rating" in f(None, 100, 10, 8)
    assert "direction" in f(300, 100, 10, 8, direction="sideways")
    assert "never goes above 95" in f(None, 100, 10, 8, target=96)
    assert "whole percent" in f(None, 100, 10, 8, target=94.5)
    assert "divides by zero" in f(300, 100, 0, 0)
    out = f(None, 1000, 100, 100, target=95)
    assert "smallest attack rating is 19,000" in out and "18,999, gives 94%" in out
    out = f(None, 100, 10, 30, target=60)
    assert "no attack rating up to 21,474,836 reaches it" in out and "at most 49%" in out
    assert "floor" in f(None, 100, 10, 8, target=5)
    out = f(1000, 1000, 100, 100, target=95, attack_rating_percent=100)
    assert "after your 100% bonus" in out and "attack rating 1,000 + 100% = 2,000" in out
