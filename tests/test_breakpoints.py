"""
The breakpoints group on a tiny made-up animdata.d2 and made-up tables: the parser, the frame arithmetic, the
breakpoint tables and the tools' answers, including with no data set up.

Run with `pytest`. No network and no game files: every record and table here is invented for the test, and the
expected numbers are worked out by hand from the formulas in breakpoints.py.
"""

import json
import os
import struct
import sys
import tempfile
from pathlib import Path

# Before d2mcp is imported: an empty data folder (as tests/test_register.py does).
os.environ.setdefault("D2MCP_DATA_DIR", tempfile.mkdtemp(prefix="d2mcp-test-"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

from d2mcp import breakpoints as bp  # noqa: E402
from d2mcp import gamedata as gd  # noqa: E402
from d2mcp import tools_breakpoints  # noqa: E402

VERSION = "test"

# name: (frames per direction, speed, {frame: flag})
RECORDS = {
    "SOSCHTH": (14, 256, {}),
    "SOSC1HS": (14, 256, {}),
    "PAGHHTH": (5, 256, {}),
    "PAGHSTF": (5, 192, {}),
    "PABLHTH": (3, 256, {}),
    "PAA11HS": (15, 256, {7: 1}),
    "PAA21HS": (15, 256, {7: 1}),
    "BAA11HS": (16, 256, {8: 1}),
    "BAA1HTH": (12, 256, {6: 1}),
    "SKGHHTH": (6, 256, {}),
}

TABLES = {
    "weapons.txt": [
        "name\tcode\twclass\t2handedwclass\t2handed\t1or2handed\tspeed",
        "Short Sword\tssd\t1hs\t1hs\t0\t0\t0",
        "Fast Sword\tfsd\t1hs\t1hs\t0\t0\t-30",
        "Big Sword\tbsd\t1hs\t2hs\t1\t1\t10",
    ],
    "skills.txt": [
        "skill\tcharclass\tanim\tseqnum\tseqtrans\tsrvdofunc\tuseattackrate\tparam2\tcalc1",
        "Attack\t\tA1\t0\t\t1\t1\t\t",
        "Zeal\tpal\tA1\t0\t\t13\t1\t100\t5",
        "Holy Shield\tpal\tS1\t0\t\t0\t0\t\t",
        "Whirlwind\tbar\tA1\t0\t\t76\t1\t\t",
        "Spark\tsor\tSC\t0\t\t0\t0\t\t",
    ],
    "states.txt": ["state\tgfxtype\tgfxclass"],
    "monstats.txt": ["Id\thcIdx\tcode\tMonStatsEx", "skeleton\t0\tSK\tskeleton"],
    "monstats2.txt": ["Id\tBaseW\tmDT\tmNU\tmGH\tmA1", "skeleton\thth\t1\t1\t1\t1"],
    "hireling.txt": ["Hireling\tAct\tClass"],
}


def animdata_blob(records: dict) -> bytes:
    buckets: list[list[bytes]] = [[] for _ in range(256)]
    for name, (frames, speed, flags) in records.items():
        rec = name.encode().ljust(8, b"\0") + struct.pack("<II", frames, speed)
        rec += bytes(flags.get(i, 0) for i in range(144))
        buckets[sum(name.encode()) % 256].append(rec)
    return b"".join(struct.pack("<I", len(b)) + b"".join(b) for b in buckets)


@pytest.fixture()
def game(tmp_path, monkeypatch):
    """A data folder with the test animdata imported and the test tables listed in a manifest."""
    tables = tmp_path / "gamedata" / VERSION
    tables.mkdir(parents=True)
    for name, lines in TABLES.items():
        (tables / name).write_text("\n".join(lines) + "\n")
    (tmp_path / "gamedata" / "manifest.json").write_text(json.dumps(
        {VERSION: {"source": "test", "tables": sorted(TABLES), "missing": [], "delta_only": []}}))
    monkeypatch.setattr(gd, "DATA", tmp_path / "gamedata")
    monkeypatch.setattr(bp, "DATA", tmp_path / "animdata")
    monkeypatch.setattr(gd, "gamedata", gd.GameData())
    monkeypatch.setattr(bp, "gamedata", gd.gamedata)
    bp._cache.clear()
    src = tmp_path / "animdata.d2"
    src.write_bytes(animdata_blob(RECORDS))
    assert bp.import_animdata(VERSION, src) == len(RECORDS)
    g = bp.open_game(VERSION)
    assert isinstance(g, bp.Game)
    yield g
    bp._cache.clear()


# ---------------------------------------------------------------- parsing and arithmetic


def test_parse_animdata():
    parsed = bp.parse_animdata(animdata_blob(RECORDS))
    assert parsed["PAA11HS"] == [15, 256, [[7, 1]]]
    assert parsed["PAGHSTF"][:2] == [5, 192]
    with pytest.raises(ValueError):
        bp.parse_animdata(b"\x01\x00")
    with pytest.raises(ValueError):
        bp.parse_animdata(struct.pack("<I", 5) + b"\0" * 100)


def test_arithmetic():
    assert bp.effective(0) == 0 and bp.effective(20) == 17 and bp.effective(200) == 75
    assert bp.cast_rate(1000) == 175
    assert bp.recovery_rate(0) == 50
    assert bp.block_rate(0, holy_shield=True) == 100
    assert bp.attack_rate(0, 0, -30) == 130
    assert bp.attack_rate(0, 0, 0, sequence=True) == 70
    assert bp.attack_rate(0, -200, 0) == bp.RATE_MIN
    # 14 frames at full speed: 14 * 256 / 256 = 14 ticks, ending one early.
    assert bp.plain_length(14, 256) == 13
    assert bp.sequence_length(19, 256) == 19
    assert bp._div(-7, 2) == -3
    with pytest.raises(bp.Unsupported):
        bp.plain_length(10, 0)


def test_rollback_hits_by_hand():
    # Rate 130% of 256 = 332 a tick. Action frame 7 is 1792/332 -> 6 ticks; a full rewind (100%) restarts at 0
    # each time, so every hit takes 6, and the last swing runs from tick 24 to the end: ceil(3840 / 332) - 1 = 11.
    ticks, total = bp.rollback_hits(15, 332, 7, 0, 100, 5)
    assert ticks == [6, 12, 18, 24, 30] and total == 35
    assert bp._intervals(ticks, total) == "6/6/6/6/11"


def test_breakpoint_table():
    assert bp.breakpoint_table(lambda v: 10 - v // 5, 12) == [(0, 10), (5, 9), (10, 8)]


# ---------------------------------------------------------------- tables from the made-up game


def test_cast_and_recovery_tables(game):
    (sorc,) = bp.stat_breakpoints(game, "fcr", "sorceress")
    assert sorc["frames"] == 14
    # Worked by hand: rate 100 + 120x/(120+x), speed rate*256/100, ceil(14*256/speed) - 1.
    assert sorc["table"] == [(0, 13), (9, 12), (20, 11), (37, 10), (63, 9), (105, 8), (200, 7)]

    groups = bp.stat_breakpoints(game, "fhr", "paladin")
    by_frames = {g["speed"]: g["table"] for g in groups}
    assert by_frames[256][:3] == [(0, 9), (7, 8), (15, 7)]
    assert by_frames[192][0] == (0, 13)

    labels = [g["label"] for g in bp.stat_breakpoints(game, "fbr", "paladin")]
    assert any("Holy Shield" in label for label in labels)


def test_monster_recovery(game):
    (sk,) = bp.stat_breakpoints(game, "fhr", "skeleton")
    assert sk["label"].startswith("skeleton")
    with pytest.raises(bp.Unsupported):
        bp.stat_breakpoints(game, "fcr", "skeleton")  # no SC mode
    with pytest.raises(bp.Unsupported):
        bp.stat_breakpoints(game, "fhr", "nobody")


def test_attack_and_zeal(game):
    r = bp.attack(game, "paladin", "Short Sword", "attack")
    assert r["frames"] == "14" and r["hits"] == 1  # ceil(15*256/256) - 1
    z = bp.attack(game, "paladin", "Fast Sword", "zeal")
    assert z["frames"] == "6/6/6/6/11" and z["hits"] == 5  # the hand-worked rollback above (rate 130)
    assert z["breakpoints"][0] == (0, "6/6/6/6/11")
    with pytest.raises(bp.Unsupported):
        bp.attack(game, "paladin", "No Such Thing", "zeal")


def test_whirlwind_uses_item_class_and_weapon_ias(game):
    # Big Sword: two-handed (2hs) when held alone, but Whirlwind looks up the item's own 1hs animation:
    # 16 frames, step 256 * (100 - 10 + wias) / 100, length (16 << 8) / step.
    r = bp.attack(game, "barbarian", "Big Sword", "whirlwind")
    assert "2HS" in r["setup"]
    assert r["varies"] == "weapon_ias"
    assert r["frames"] == "8"  # length 4096 // 230 = 17 -> under 18 -> 8 ticks
    assert r["breakpoints"] == [(0, "8"), (18, "6"), (44, "4")]
    # Gear IAS off the weapon changes nothing.
    assert bp.attack(game, "barbarian", "Big Sword", "whirlwind", ias=80)["frames"] == "8"


# ---------------------------------------------------------------- the tools


def test_tools_answer(game):
    frame_breakpoints, attack_speed = tools_breakpoints.tools()
    text = frame_breakpoints("fcr", "sorceress", version=VERSION)
    assert VERSION in text and "0%:13  9%:12  20%:11" in text
    assert "fcr" in frame_breakpoints("speed", "sorceress", version=VERSION)
    assert "unknown character" in frame_breakpoints("fhr", "nobody", version=VERSION)
    text = attack_speed("paladin", "Fast Sword", "zeal", version=VERSION)
    assert "6/6/6/6/11" in text and VERSION in text
    assert "isn't set up for nope" in attack_speed("paladin", version="nope")
    # Only one version set up: it's used without being named.
    assert VERSION in frame_breakpoints("fhr", "paladin")


def test_tools_without_data(tmp_path, monkeypatch):
    monkeypatch.setattr(bp, "DATA", tmp_path / "animdata")
    bp._cache.clear()
    frame_breakpoints, attack_speed = tools_breakpoints.tools()
    assert "isn't set up" in frame_breakpoints("fcr", "sorceress")
    assert "isn't set up" in attack_speed("barbarian", "Big Sword", "whirlwind")
    assert all(f.__doc__ and f.__name__ in ("frame_breakpoints", "attack_speed") for f in tools_breakpoints.tools())
