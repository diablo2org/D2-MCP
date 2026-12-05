"""
Frame and breakpoint calculators (cast, hit recovery, block, attack speed) computed from the game's own data:
the animation table data/global/animdata.d2 plus the .txt tables (weapons, skills, states, monstats, monstats2,
monseq) of the same version, so they work for any patch or mod whose files you have.

Nothing ships with the package. Import the animation table from your own game:

    python -m d2mcp.breakpoints import 1.13c /path/to/animdata.d2
    python -m d2mcp.breakpoints import 1.13c /path/to/d2exp.mpq      # or any MPQ that holds data\\global\\animdata.d2

which writes a compact copy to <data dir>/animdata/<version>.json. The .txt tables come from gamedata.py
(`python -m d2mcp.tables import <version> ...`) under the same version name.

Where the rules come from (function names are D2MOO's, the 1.10f reconstruction; nothing here is copied from it
except the small constant tables marked below, D2MOO being MIT licensed):

- animdata.d2: 256 hash buckets (sum of the upper-cased name's bytes, mod 256), each a count and 160-byte records
  of name[8], frames per direction, animation speed (256 = one frame per tick), 144 frame flags
  (DATATBLS_LoadAnimDataD2, DATATBLS_GetAnimDataRecord). The name is class token + mode token + weapon class.
- An animation advances `speed` 256ths of a frame every game tick (25 a second) and ends on the tick where
  position + speed >= frames * 256 (UNITS_IsAtEndOfFrameCycle), which gives the usual
  ceil(256 * (frames - start) / speed) - 1; a sequence counts its length down instead (UNITS_StopSequence), which
  gives ceil(256 * frames / speed).
- speed = animdata speed * rate / 100 (UNITS_UpdateAnimRateAndVelocity), with the item stat first put through
  120 * x / (120 + x):
    cast        rate = min(100 + eFCR, 175)                 (UNITS_UpdateCastAnimRateAndVelocity)
    hit recovery rate = 50 + eFHR                            (UNITS_UpdateGetHitAnimRateAndVelocity)
    block       rate = 50 + eFBR, or 100 + eFBR with Holy Shield (UNITS_UpdateBlockAnimRateAndVelocity)
    attack      rate = clamp(100 + skill speed - weapon speed + eIAS, 15, 175), 30 less for a player's
                sequence (UNITS_UpdateAttackAnimRateAndVelocity)
- Action frames and the multi-hit skills are timed the way the server schedules them
  (SUNIT_ScheduleAnimationEvents, SUNIT_RewindAnimationByPercentage, SKILLS_SrvDo013_Fend_Zeal_Fury, Strafe's and
  Dragon Talon's handlers), Whirlwind by its own weapon-speed steps (SKILLS_SrvDo076_Whirlwind,
  ITEMS_GetWeaponAttackSpeed), shape-shifted attacks with the base speed of D2Common_11043.
"""

from __future__ import annotations

import json
import logging
import re
import struct
import sys
from pathlib import Path

from .config import DATA_DIR
from .gamedata import DEFAULT_VERSION, gamedata
from .mpq import MPQ

log = logging.getLogger(__name__)

DATA = DATA_DIR / "animdata"
ANIMDATA_PATH = "data\\global\\animdata.d2"
TICKS_PER_SECOND = 25
RATE_MIN, RATE_MAX = 15, 175

# The seven classes in the game's order, with the token their animations are named by.
CLASSES = ("amazon", "sorceress", "necromancer", "paladin", "barbarian", "druid", "assassin")
TOKENS = {"amazon": "AM", "sorceress": "SO", "necromancer": "NE", "paladin": "PA", "barbarian": "BA", "druid": "DZ",
          "assassin": "AI"}
# skills.txt charclass codes.
CLASS_CODES = {"ama": "amazon", "sor": "sorceress", "nec": "necromancer", "pal": "paladin", "bar": "barbarian",
               "dru": "druid", "ass": "assassin"}
# Animation modes by engine index (PlrMode.txt and MonMode.txt list the same tokens).
PLR_MODES = ("DT", "NU", "WL", "RN", "GH", "TN", "TW", "A1", "A2", "BL", "SC", "TH", "KK", "S1", "S2", "S3", "S4",
             "DD", "SQ", "KB")
MON_MODES = ("DT", "NU", "WL", "GH", "A1", "A2", "BL", "SC", "S1", "S2", "S3", "S4", "DD", "KB", "SQ", "RN")
# Player mode index -> monster mode index for a shape-shifted player (D2Common_11014_ConvertShapeShiftedMode's
# table), and what a missing mode falls back to there.
PLR_TO_MON = (0, 1, 2, 15, 3, 1, 2, 4, 5, 6, 7, 4, 11, 8, 9, 10, 11, 12, 14, 13)
MON_FALLBACK = {"A2": "A1", "SC": "A1", "BL": "GH", "S2": "S1", "S3": "S1", "S4": "S1", "RN": "WL"}
# Modes whose speed follows the attack rate always, and those that do only for skills flagged UseAttackRate
# (gaPlayerModesAnimModulators / gaMonModesAnimModulatorsExpansion).
ATTACK_MODES = ("A1", "A2", "TH", "KK")
SKILL_MODES = ("S1", "S2", "S3", "S4")
MON_ATTACK_MODES = ("A1", "A2")

WEAPON_CLASSES = {
    "HTH": "unarmed", "BOW": "bow", "1HS": "one-handed swing", "1HT": "one-handed thrust", "STF": "staff/two-handed swing",
    "2HS": "two-handed sword", "2HT": "spear/two-handed thrust", "XBW": "crossbow", "1JS": "two weapons (thrust, swing)",
    "1JT": "two weapons (thrust, thrust)", "1SS": "two weapons (swing, swing)", "1ST": "two weapons (swing, thrust)",
    "HT1": "one claw", "HT2": "two claws",
}
# The frame an Amazon's or Sorceress's normal attack animation starts on, by the weapon's class (the table in
# UNITS_GetFrameBonus; every other class and weapon class starts on frame 0).
START_FRAME = {"amazon": {"HTH": 1, "1HS": 2, "1HT": 2, "STF": 2, "2HS": 2, "2HT": 2},
               "sorceress": {"HTH": 1, "1HS": 2, "1HT": 2, "STF": 2, "2HS": 2, "2HT": 2}}

# Players' skill sequences are built into the game rather than read from a table. Transcribed from D2MOO
# (MIT), D2Common SequenceTbls.cpp: for each sequence number (skills.txt seqnum) and weapon class, the length in
# frames and the frames that carry an attack event. Only the sequences the attack-speed tool uses.
_ALL = tuple(WEAPON_CLASSES)
PLAYER_SEQUENCES: dict[int, dict[str, tuple[int, tuple[int, ...]]]] = {
    1: {"HTH": (13, (8,)), "1HT": (18, (3, 9, 15)), "2HT": (21, (3, 10, 17))},              # Jab
    8: {"HTH": (13, (8,)), "1HT": (21, (13,)), "2HT": (24, (15,))},                          # Impale
    11: {w: (17, (4, 9)) for w in _ALL},                                                     # Double Swing, Frenzy
    12: {w: (19, (7,)) for w in _ALL},                                                       # Lightning
    15: {w: (12, (5, 9)) for w in _ALL},                                                     # Double Throw
    16: {"HTH": (12, (6,)), "HT1": (12, (6,)), "HT2": (16, (6, 10))},                        # Dragon Claw, Fists of Fire
}

# skills.txt srvdofunc numbers the multi-hit rules are tied to (a mod that reuses the function gets the rule).
DO_STRAFE, DO_FEND_ZEAL_FURY, DO_DRAGON_TALON, DO_WHIRLWIND = 12, 13, 42, 76
# Whirlwind: ticks between hits by the weapon's own attack length (SKILLS_SrvDo076_Whirlwind).
WHIRLWIND_STEPS = ((12, 4), (15, 6), (18, 8), (20, 10), (23, 12), (26, 14))
WHIRLWIND_SLOWEST = 16
UNARMED_WEREFORM_LENGTH = 19  # D2Common_11043 with no weapon

# Names for the mercenaries, by the act that hires them; the monster is looked up in hireling.txt (Act -> Class).
MERCENARIES = {
    1: ("rogue", "roguescout", "act1", "act1merc", "act1mercenary", "a1merc", "roguemerc"),
    2: ("townguard", "guard", "desertmercenary", "act2", "act2merc", "act2mercenary", "a2merc"),
    3: ("ironwolf", "easternsorceror", "easternsorcerer", "act3", "act3merc", "act3mercenary", "a3merc"),
    5: ("barbarianmerc", "barbarianmercenary", "act5", "act5merc", "act5mercenary", "a5merc"),
}
FORM_ALIASES = {"werewolf": "wolf", "werebear": "bear", "wolfform": "wolf", "bearform": "bear"}


class Unsupported(Exception):
    """A setup the calculator can't answer; the message says why."""


# ----------------------------------------------------------------------
# animdata.d2
# ----------------------------------------------------------------------


def parse_animdata(blob: bytes) -> dict[str, list]:
    """animdata.d2 as {NAME: [frames per direction, speed, [[frame, flag], ...]]}."""
    out: dict[str, list] = {}
    pos = 0
    for _ in range(256):
        if pos + 4 > len(blob):
            raise ValueError("not an animdata.d2 file (it ends inside the hash table)")
        (count,) = struct.unpack_from("<I", blob, pos)
        pos += 4
        if count > 100_000 or pos + count * 160 > len(blob):
            raise ValueError("not an animdata.d2 file (a bucket runs past the end)")
        for _ in range(count):
            name = blob[pos:pos + 8].split(b"\0")[0].decode("latin-1").upper()
            frames, speed = struct.unpack_from("<II", blob, pos + 8)
            flags = [[i, f] for i, f in enumerate(blob[pos + 16:pos + 160]) if f]
            out[name] = [frames, speed, flags]
            pos += 160
    if not out:
        raise ValueError("not an animdata.d2 file (no records)")
    return out


def import_animdata(version: str, source: Path) -> int:
    """Read animdata.d2 (the file itself, or an MPQ holding it) and store it for a version. Returns the record count."""
    source = Path(source).expanduser()
    blob = source.read_bytes()
    if source.suffix.lower() == ".mpq" or blob[:4] == b"MPQ\x1a":
        inner = MPQ(blob).read(ANIMDATA_PATH)
        if inner is None:
            raise ValueError(f"{source.name} has no {ANIMDATA_PATH} (in LoD it is in d2exp.mpq, in classic d2data.mpq).")
        blob = inner
    records = parse_animdata(blob)
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / f"{version}.json").write_text(json.dumps(
        {"version": version, "source": f"imported from {source.name}", "records": records}, separators=(",", ":")))
    _cache.pop(version, None)
    return len(records)


_cache: dict[str, dict[str, list]] = {}


def animdata_versions() -> list[str]:
    return sorted(p.stem for p in DATA.glob("*.json")) if DATA.is_dir() else []


def load_animdata(version: str) -> dict[str, list] | None:
    if version not in _cache:
        path = DATA / f"{version}.json"
        if not path.exists():
            return None
        _cache[version] = json.loads(path.read_text())["records"]
    return _cache[version]


# ----------------------------------------------------------------------
# The game's arithmetic
# ----------------------------------------------------------------------


def _div(a: int, b: int) -> int:
    """Integer division that rounds toward zero, as the game's does."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def _ceil(a: int, b: int) -> int:
    return -(-a // b)


def effective(value: int, base: int = 120) -> int:
    """An item speed stat after diminishing returns: 120 * x / (120 + x)."""
    if not value or value + base == 0:
        return 0
    return _div(base * value, value + base)


def cast_rate(fcr: int) -> int:
    return min(100 + effective(fcr), RATE_MAX)


def recovery_rate(fhr: int) -> int:
    return 50 + effective(fhr)


def block_rate(fbr: int, holy_shield: bool = False) -> int:
    return (100 if holy_shield else 50) + effective(fbr)


def attack_rate(ias: int, skill_ias: int, weapon_speed: int, sequence: bool = False) -> int:
    rate = effective(ias) + 100 + skill_ias - weapon_speed
    if sequence:
        rate -= 30
    return max(RATE_MIN, min(rate, RATE_MAX))


def anim_speed(base: int, rate: int) -> int:
    return max(0, min(_div(rate * base, 100), 0x7FFF))


def plain_length(frames: int, speed: int, start: int = 0) -> int:
    """Ticks an ordinary animation takes: it ends on the tick where position + speed reaches the end."""
    if speed <= 0:
        raise Unsupported("the animation speed works out to 0")
    return max(1, _ceil((frames - start) * 256, speed) - 1)


def sequence_length(frames: int, speed: int) -> int:
    """Ticks a sequence takes: its length is counted down by speed each tick."""
    if speed <= 0:
        raise Unsupported("the animation speed works out to 0")
    return max(1, _ceil(frames * 256, speed))


def _reach(position: int, frame: int, speed: int) -> int:
    """Ticks until an animation at `position` (256ths) has passed onto `frame`: the tick its event is set for."""
    return max(1, _ceil(frame * 256 - position, speed))


def rollback_hits(frames: int, speed: int, action: int, start: int, rollback: int, hits: int) -> tuple[list[int], int]:
    """A multi-hit attack that rewinds its animation after each hit but the last (Zeal, Fury, Fend, Strafe, Dragon
    Talon). Returns the tick of each hit and the tick the whole attack is over.

    The server sets the hit for the tick the animation passes the action frame; on a hit with more to come it
    keeps (100 - rollback)% of the ticks since the animation's start as the new frame and schedules again from
    there (SUNIT_RewindAnimationByPercentage)."""
    if speed <= 0:
        raise Unsupported("the animation speed works out to 0")
    end_point = frames * 256
    now, begun, position = 0, 0, start * 256
    ticks: list[int] = []
    scheduled_at, scheduled_from = 0, position
    for n in range(hits):
        wait = _reach(position, action, speed)
        if position + wait * speed >= end_point:
            break  # the animation ends before it gets to the action frame
        now += wait
        ticks.append(now)
        if n == hits - 1:
            break
        kept = _div((100 - rollback) * (now - begun), 100)
        if kept - 1 > action:
            break  # rewound to past the action frame: no further hit
        begun = now - kept
        position = kept * 256
        scheduled_at, scheduled_from = now, position
    if not ticks:
        raise Unsupported("the animation ends before its action frame at this speed")
    end = scheduled_at + max(1, _ceil(end_point - scheduled_from, speed) - 1)
    return ticks, max(end, ticks[-1])


def sequence_hits(frames: int, events: tuple[int, ...], speed: int) -> tuple[list[int], int]:
    """The tick of each attack event of a sequence, and its length."""
    return [_reach(0, e, speed) for e in events], sequence_length(frames, speed)


def weapon_attack_length(frames: int, speed: int, weapon_speed: int, weapon_ias: int) -> int:
    """ITEMS_GetWeaponAttackSpeed: the length of the character's normal attack counting only the weapon's own
    speed and the IAS on the weapon, no diminishing returns."""
    step = _div(speed * (100 - weapon_speed + weapon_ias), 100)
    if step <= 0:
        return 0
    return _div(frames << 8, step)


def whirlwind_step(length: int) -> int:
    for below, ticks in WHIRLWIND_STEPS:
        if length < below:
            return ticks
    return WHIRLWIND_SLOWEST


def breakpoint_table(frames_at, limit: int, start: int = 0) -> list[tuple[int, object]]:
    """[(value, result)] for each value from start to limit where frames_at(value) changes."""
    out: list[tuple[int, object]] = []
    last: object = object()
    for v in range(start, limit + 1):
        try:
            cur = frames_at(v)
        except Unsupported:
            break
        if cur != last:
            out.append((v, cur))
            last = cur
    return out


# ----------------------------------------------------------------------
# Game data for one version
# ----------------------------------------------------------------------


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _int(s: str | None, default: int = 0) -> int:
    try:
        return int((s or "").strip())
    except ValueError:
        return default


class Game:
    """One version's animation records and tables."""

    def __init__(self, version: str, anim: dict[str, list]):
        self.version = version
        self.anim = anim
        self._rows: dict[str, list[dict[str, str]]] = {}

    def rows(self, table: str) -> list[dict[str, str]]:
        if table not in self._rows:
            t = gamedata.table(self.version, table) if self.version in gamedata.manifest else None
            if t is None:
                raise Unsupported(f"{table}.txt isn't imported for {self.version} (python -m d2mcp.tables import "
                                  f"{self.version} <your tables>)")
            cols = [c.strip().lower() for c in t.columns]
            self._rows[table] = [dict(zip(cols, (c.strip() for c in r))) for r in t.rows]
        return self._rows[table]

    def record(self, token: str, mode: str, wclass: str) -> tuple[int, int, list] | None:
        r = self.anim.get(f"{token}{mode}{wclass}".upper())
        return (r[0], r[1], r[2]) if r else None

    def weapon_classes(self, token: str, mode: str) -> list[str]:
        prefix = f"{token}{mode}".upper()
        found = [n[len(prefix):] for n in self.anim if n.startswith(prefix) and len(n) > len(prefix)]
        return sorted(found, key=lambda w: (list(WEAPON_CLASSES).index(w) if w in WEAPON_CLASSES else 99, w))

    # -- who ---------------------------------------------------------

    def monster(self, name: str) -> dict[str, str] | None:
        """A monstats.txt row by Id, or a mercenary by name (through hireling.txt's Act and Class)."""
        want = _norm(name)
        mons = self.rows("monstats")
        act = next((a for a, aliases in MERCENARIES.items() if want in aliases), None)
        if act is not None:
            hire = next((h for h in self.rows("hireling") if _int(h.get("act"), -1) == act and h.get("class")), None)
            if hire is None:
                return None
            idx = _int(hire.get("class"), -1)
            return next((m for m in mons if m.get("hcidx") and _int(m.get("hcidx"), -2) == idx), None)
        return next((r for r in mons if r.get("id") and _norm(r["id"]) == want), None)

    def monster_modes(self, mon: dict[str, str]) -> tuple[str, set[str]]:
        """A monster's base weapon class and the modes it has (monstats2)."""
        key = _norm(mon.get("monstatsex") or mon.get("id", ""))
        ex = next((r for r in self.rows("monstats2") if _norm(r.get("id", "")) == key), None)
        if ex is None:
            return "HTH", set(MON_MODES)
        return (ex.get("basew") or "hth").upper(), {m for m in MON_MODES if _int(ex.get("m" + m.lower()))}

    def form(self, name: str) -> dict[str, str] | None:
        """The monster a shape-shift state turns the player into (states.txt gfxtype 1, gfxclass)."""
        want = FORM_ALIASES.get(_norm(name), _norm(name))
        for st in self.rows("states"):
            if _norm(st.get("state", "")) == want and _int(st.get("gfxtype")) == 1:
                idx = _int(st.get("gfxclass"), -1)
                mons = self.rows("monstats")
                by_idx = next((m for m in mons if m.get("hcidx") and _int(m.get("hcidx"), -2) == idx), None)
                return by_idx or (mons[idx] if 0 <= idx < len(mons) else None)
        return None

    def forms(self) -> list[str]:
        return [s["state"] for s in self.rows("states") if _int(s.get("gfxtype")) == 1 and s.get("state")]

    def form_mode(self, mon: dict[str, str], player_mode: str) -> str:
        """The monster mode a shape-shifted player's mode becomes (D2Common_11014_ConvertShapeShiftedMode)."""
        _, has = self.monster_modes(mon)
        mode = MON_MODES[PLR_TO_MON[PLR_MODES.index(player_mode)]]
        while mode not in has and mode != "NU":
            mode = MON_FALLBACK.get(mode, "NU")
        return mode

    # -- what --------------------------------------------------------

    def weapon(self, name: str) -> dict[str, str] | None:
        want = _norm(name)
        rows = [r for r in self.rows("weapons") if r.get("code")]
        return (next((r for r in rows if _norm(r.get("name", "")) == want), None)
                or next((r for r in rows if r["code"].lower() == name.strip().lower()), None))

    def skill(self, name: str) -> dict[str, str] | None:
        want = _norm(name)
        return next((r for r in self.rows("skills") if _norm(r.get("skill", "")) == want), None)


def open_game(version: str | None) -> Game | str:
    """The Game for a version, or the message saying what to set up."""
    have = animdata_versions()
    if not have:
        return ("The animation data isn't set up: import animdata.d2 from your own game with `python -m "
                "d2mcp.breakpoints import <version> <animdata.d2 or an MPQ holding it>` (in LoD it is in d2exp.mpq), "
                "and the .txt tables of the same version with `python -m d2mcp.tables import`.")
    if not version:
        version = DEFAULT_VERSION if DEFAULT_VERSION in have else have[0] if len(have) == 1 else None
        if not version:
            return f"Say which version: the animation data is set up for {', '.join(have)}."
    anim = load_animdata(version)
    if anim is None:
        return (f"The animation data isn't set up for {version} (it is for {', '.join(have)}). Import it with "
                f"`python -m d2mcp.breakpoints import {version} <animdata.d2 or an MPQ holding it>`.")
    if not gamedata.manifest:
        gamedata.load()
    return Game(version, anim)


# ----------------------------------------------------------------------
# Cast, hit recovery and block tables
# ----------------------------------------------------------------------

KINDS = {
    "fcr": ("SC", "faster cast rate", "cast"),
    "fhr": ("GH", "faster hit recovery", "hit recovery"),
    "fbr": ("BL", "faster block rate", "block"),
}


def _who(game: Game, character: str, form: str) -> tuple[str, str, dict[str, str] | None, str]:
    """(label, token, monster row or None for a human player, class name or '')."""
    cls = _norm(character)
    cls = next((c for c in CLASSES if c == cls or c.startswith(cls) and len(cls) >= 3), "")
    human = _norm(form) in ("", "human", "none")
    if cls and human:
        return cls.capitalize(), TOKENS[cls], None, cls
    if cls:
        mon = game.form(form)
        if mon is None:
            raise Unsupported(f"unknown form '{form}': the shape-shift states in {game.version} are "
                              f"{', '.join(game.forms()) or 'none'} (werewolf and werebear are wolf and bear)")
        return f"{cls.capitalize()} as {mon.get('id')}", (mon.get("code") or "").upper(), mon, cls
    mon = game.monster(character)
    if mon is None:
        raise Unsupported(f"unknown character '{character}': one of {', '.join(CLASSES)}, a mercenary (rogue, town "
                          "guard, iron wolf, barbarian mercenary) or a monstats.txt Id")
    return f"{mon.get('id')} (monster)", (mon.get("code") or "").upper(), mon, ""


def _table_for(kind: str, frames: int, speed: int, limit: int, holy_shield: bool = False, sequence: bool = False):
    def at(v: int) -> int:
        if kind == "fcr":
            s = anim_speed(256 if sequence else speed, cast_rate(v))
            return sequence_length(frames, s) if sequence else plain_length(frames, s)
        if kind == "fhr":
            return plain_length(frames, anim_speed(speed, recovery_rate(v)))
        return plain_length(frames, max(1, anim_speed(speed, block_rate(v, holy_shield))))
    return breakpoint_table(at, limit)


def stat_breakpoints(game: Game, kind: str, character: str, form: str = "human", limit: int = 400) -> list[dict]:
    """The breakpoint tables of one kind for a character: a list of {label, frames, speed, table} where table is
    [(stat value, frames)], one entry per group of weapon classes that share a table."""
    mode = KINDS[kind][0]
    label, token, mon, cls = _who(game, character, form)
    out: list[dict] = []
    if mon is not None:
        wclass, has = game.monster_modes(mon)
        if cls:
            mmode = game.form_mode(mon, mode)
            if mmode != mode:
                raise Unsupported(f"{label} has no {KINDS[kind][2]} animation of its own (the game falls back to "
                                  f"mode {mmode}), so there is no {kind.upper()} table for it")
        elif mode not in has:
            raise Unsupported(f"{label} has no {KINDS[kind][2]} animation (monstats2 m{mode})")
        rec = game.record(token, mode, wclass) or game.record(token, mode, "HTH")
        if rec is None:
            raise Unsupported(f"no animation record {token}{mode}{wclass} in this animdata")
        out.append({"label": label, "frames": rec[0], "speed": rec[1], "table": _table_for(kind, rec[0], rec[1], limit)})
        return out
    groups: dict[tuple, list[str]] = {}
    for w in game.weapon_classes(token, mode):
        rec = game.record(token, mode, w)
        groups.setdefault((rec[0], rec[1]), []).append(w)
    if not groups:
        raise Unsupported(f"no {token}{mode} animation records in this animdata")
    for (frames, speed), ws in groups.items():
        out.append({"label": f"{label}, {_wclass_label(ws)}", "frames": frames, "speed": speed,
                    "table": _table_for(kind, frames, speed, limit)})
    if kind == "fbr" and cls and cls == _holy_shield_class(game):
        for (frames, speed), ws in groups.items():
            out.append({"label": f"{label} with Holy Shield, {_wclass_label(ws)}", "frames": frames, "speed": speed,
                        "table": _table_for(kind, frames, speed, limit, holy_shield=True)})
    if kind == "fcr" and cls:
        # Skills cast as a sequence that follows the cast rate (skills.txt anim SQ with seqtrans SC), e.g. Lightning.
        seqs: dict[int, list[str]] = {}
        for sk in game.rows("skills"):
            if (CLASS_CODES.get(sk.get("charclass", "")) == cls and sk.get("anim", "").upper() == "SQ"
                    and sk.get("seqtrans", "").upper() == "SC"):
                seqs.setdefault(_int(sk.get("seqnum")), []).append(sk.get("skill", "?"))
        for num, names in seqs.items():
            lengths = {v[0] for v in PLAYER_SEQUENCES.get(num, {}).values()}
            if len(lengths) != 1:
                out.append({"label": f"{label}, {', '.join(names)}", "note": f"not supported yet (sequence {num})"})
                continue
            frames = lengths.pop()
            out.append({"label": f"{label}, {', '.join(names)} (a sequence)", "frames": frames, "speed": 256,
                        "table": _table_for(kind, frames, 256, limit, sequence=True)})
    return out


def _holy_shield_class(game: Game) -> str:
    sk = game.skill("Holy Shield")
    return CLASS_CODES.get(sk.get("charclass", ""), "") if sk else "paladin"


def _wclass_label(ws: list[str]) -> str:
    if len(ws) > 6:
        return f"{len(ws)} weapon classes ({' '.join(ws)})"
    return ", ".join(f"{WEAPON_CLASSES.get(w, w)} [{w}]" for w in ws)


# ----------------------------------------------------------------------
# Attack speed
# ----------------------------------------------------------------------


def _weapon_setup(game: Game, cls: str, weapon: str, weapon2: str, one_handed: bool) -> dict:
    """Weapon class and speeds for what a player holds."""
    none = ("", "none", "unarmed", "fists", "hth")
    w1 = None if _norm(weapon) in none else game.weapon(weapon)
    if w1 is None and _norm(weapon) not in none:
        raise Unsupported(f"unknown weapon '{weapon}': use a weapons.txt name or code (search_game_data finds them)")
    w2 = None if _norm(weapon2) in none else game.weapon(weapon2)
    if w2 is None and _norm(weapon2) not in none:
        raise Unsupported(f"unknown second weapon '{weapon2}'")
    if w1 is None:
        if w2 is not None:
            raise Unsupported("give the main weapon as `weapon` and the other hand's as `weapon2`")
        return {"wclass": "HTH", "item_class": "HTH", "speed": 0, "speed1": 0, "name": "unarmed", "dual": False}

    def held_class(w: dict[str, str], alone: bool) -> str:
        two = _int(w.get("2handed"))
        either = _int(w.get("1or2handed"))
        if two and not (either and cls == "barbarian" and (one_handed or not alone)):
            return (w.get("2handedwclass") or w.get("wclass") or "hth").upper()
        return (w.get("wclass") or "hth").upper()

    c1 = held_class(w1, w2 is None)
    s1 = _int(w1.get("speed"))
    out = {"wclass": c1, "item_class": (w1.get("wclass") or "hth").upper(), "speed": s1, "speed1": s1,
           "name": w1.get("name", "?"), "dual": False}
    if w2 is None:
        return out
    if cls not in ("barbarian", "assassin"):
        raise Unsupported(f"a {cls} can't hold two weapons")
    c2 = held_class(w2, False)
    if cls == "assassin":
        out["wclass"] = "HT2"
    else:
        # COMPOSIT_GetWeaponClassCode: the pair's class from the main and the other weapon's swing or thrust.
        out["wclass"] = {("1HS", "1HS"): "1SS", ("1HS", "1HT"): "1JS", ("1HT", "1HT"): "1JT", ("1HT", "1HS"): "1ST"}.get(
            (c1, c2), "1SS")
    s2 = _int(w2.get("speed"))
    # UNITS_UpdateAttackAnimRateAndVelocity: with two weapons the rate takes the mean of both weapons' speeds.
    out.update(speed=-_div(-s1 - s2, 2), name=f"{out['name']} + {w2.get('name', '?')}", dual=True)
    return out


def _first_action(flags: list, frames: int) -> int:
    hits = [f for f, v in flags if v in (1, 2, 4) and f < frames]
    if not hits:
        raise Unsupported("the animation has no action frame")
    return hits[0]


def attack(game: Game, character: str, weapon: str = "", skill: str = "attack", ias: int = 0, skill_ias: int = 0,
           weapon_ias: int | None = None, form: str = "human", weapon2: str = "", hits: int | None = None,
           one_handed: bool = False, limit: int = 300) -> dict:
    """One attack setup. Returns {setup, lines, frames (text), total (ticks), hits, breakpoints [(off-weapon or
    weapon IAS, frames text)], varies ('ias' or 'weapon_ias')}; raises Unsupported with the reason otherwise."""
    label, token, mon, cls = _who(game, character, form)
    wias = weapon_ias or 0
    if wias > ias:
        ias = wias
    if not cls:
        return _monster_attack(game, label, token, mon, weapon, skill, ias, skill_ias, limit)

    sk = game.skill("Attack" if _norm(skill) in ("", "attack", "normal", "standard", "normalattack") else skill)
    if sk is None:
        raise Unsupported(f"unknown skill '{skill}': use a skills.txt name")
    name = sk.get("skill", "?")
    mode = (sk.get("anim") or "").upper()
    do = _int(sk.get("srvdofunc"))
    uses_rate = _int(sk.get("useattackrate")) == 1
    setup = _weapon_setup(game, cls, weapon, weapon2, one_handed)
    wclass, wsm = setup["wclass"], setup["speed"]
    lines = [f"{label}, {name}, {setup['name']} (weapon class {wclass}, speed {wsm:+d})"]

    # --- Whirlwind: hits come at intervals set by the weapon alone
    if do == DO_WHIRLWIND:
        if mon is not None:
            raise Unsupported("Whirlwind while shape-shifted is not supported yet")
        if setup["dual"]:
            raise Unsupported("Whirlwind with two weapons is not supported yet (which weapon sets the interval isn't verified)")
        if wclass == "HTH":
            raise Unsupported("Whirlwind needs a weapon")
        # ITEMS_GetWeaponAttackSpeed looks the animation up by the item's own weapon class (weapons.txt wclass),
        # not the class it is held with: a two-handed sword counts as one-handed here.
        own = setup["item_class"]
        rec = game.record(token, "A1", own)
        if rec is None:
            raise Unsupported(f"no animation record {token}A1{own} in this animdata")

        def ww(v: int) -> str:
            return str(whirlwind_step(weapon_attack_length(rec[0], rec[1], setup["speed1"], v)))
        step = int(ww(wias))
        lines.append(f"Whirlwind checks for a hit every {step} ticks; only the weapon's base speed and the IAS on the "
                     f"weapon itself count ({wias}% here), not other gear or skills.")
        return {"setup": lines[0], "lines": lines, "frames": str(step), "total": step, "hits": 1,
                "breakpoints": breakpoint_table(ww, limit), "varies": "weapon_ias"}

    if mode == "SQ" and (sk.get("seqtrans") or "").upper() == "SC":
        raise Unsupported(f"{name} is cast, not swung: its speed follows faster cast rate (breakpoints kind 'fcr')")

    off_weapon = ias - wias

    # --- shape-shifted: the monster's animation, with the wereform base speed
    if mon is not None:
        if mode == "SQ":
            raise Unsupported(f"{name} (a sequence) while shape-shifted is not supported yet")
        if mode not in ATTACK_MODES and not (mode in SKILL_MODES and uses_rate):
            raise Unsupported(f"{name} is not supported yet (animation mode {mode or 'none'} doesn't follow attack speed)")
        mmode = game.form_mode(mon, mode)
        base_w, _ = game.monster_modes(mon)
        rec = game.record(token, mmode, base_w) or game.record(token, mmode, "HTH")
        neutral = game.record(token, "NU", base_w) or game.record(token, "NU", "HTH")
        human = game.record(TOKENS[cls], "A1", setup["item_class"])  # the item's own class, as above
        if rec is None or neutral is None or human is None:
            raise Unsupported(f"an animation record is missing ({token}{mmode}, {token}NU or "
                              f"{TOKENS[cls]}A1{setup['item_class']})")
        if mmode not in MON_ATTACK_MODES and not uses_rate:
            raise Unsupported(f"{name} while shape-shifted is not supported yet (mode {mmode})")
        action = _first_action(rec[2], rec[0])

        def base_speed(v_wias: int) -> int:
            # D2Common_11043: the neutral animation's length over the weapon's own attack length.
            length = (UNARMED_WEREFORM_LENGTH if wclass == "HTH"
                      else weapon_attack_length(human[0], human[1], setup["speed1"], v_wias))
            return _div(neutral[0] << 8, length) if length > 0 else rec[1]

        def run(v_off: int) -> tuple[str, int, int]:
            speed = anim_speed(base_speed(wias), attack_rate(v_off + wias, skill_ias, wsm))
            return _single_or_rollback(sk, do, rec[0], speed, action, 0, hits)
        text, total, n = run(off_weapon)
        lines.append(f"animation {token}{mmode}: {rec[0]} frames, action frame {action}; base speed {base_speed(wias)} "
                     f"(from the form's {neutral[0]}-frame neutral animation and the weapon: only its base speed and "
                     f"the {wias}% IAS on it), rate {attack_rate(ias, skill_ias, wsm)}%")
        return {"setup": lines[0], "lines": lines, "frames": text, "total": total, "hits": n,
                "breakpoints": breakpoint_table(lambda v: run(v)[0], limit), "varies": "ias",
                "weapon_ias": wias}

    # --- a player's sequence that follows attack speed (Jab, Impale, Double Swing, Frenzy, Double Throw, claws)
    if mode == "SQ":
        if not uses_rate:
            raise Unsupported(f"{name} is not supported yet (a sequence that doesn't follow attack speed)")
        num = _int(sk.get("seqnum"))
        seq = PLAYER_SEQUENCES.get(num)
        if seq is None:
            raise Unsupported(f"{name} is not supported yet (sequence {num})")
        if wclass not in seq:
            raise Unsupported(f"{name} has no sequence for weapon class {wclass} ({', '.join(seq)} do)")
        frames, events = seq[wclass]

        def run_seq(v_off: int) -> tuple[str, int, int]:
            speed = anim_speed(256, attack_rate(v_off + wias, skill_ias, wsm, sequence=True))
            ticks, total = sequence_hits(frames, events, speed)
            return _intervals(ticks, total), total, len(ticks)
        text, total, n = run_seq(off_weapon)
        lines.append(f"sequence {num}: {frames} frames, attack frames {', '.join(map(str, events))}; rate "
                     f"{attack_rate(ias, skill_ias, wsm, sequence=True)}% (sequences run 30 below a normal attack)")
        return {"setup": lines[0], "lines": lines, "frames": text, "total": total, "hits": n,
                "breakpoints": breakpoint_table(lambda v: run_seq(v)[0], limit), "varies": "ias", "weapon_ias": wias}

    # --- one animation: normal attack, throw, kick, and skills on S1-S4 that follow attack speed
    if mode not in ATTACK_MODES and not (mode in SKILL_MODES and uses_rate):
        raise Unsupported(f"{name} is not supported yet (animation mode {mode or 'none'} doesn't follow attack speed)")
    rec = game.record(token, mode, wclass)
    if rec is None:
        raise Unsupported(f"no animation record {token}{mode}{wclass} in this animdata: a {cls} can't do that with "
                          f"this weapon class")
    start = START_FRAME.get(cls, {}).get(setup["item_class"], 0) if mode in ("A1", "A2") else 0
    action = _first_action(rec[2], rec[0])

    def run_one(v_off: int) -> tuple[str, int, int]:
        speed = anim_speed(rec[1], attack_rate(v_off + wias, skill_ias, wsm))
        return _single_or_rollback(sk, do, rec[0], speed, action, start, hits)
    text, total, n = run_one(off_weapon)
    lines.append(f"animation {token}{mode}{wclass}: {rec[0]} frames at speed {rec[1]}, action frame {action}"
                 f"{f', starts on frame {start}' if start else ''}; rate {attack_rate(ias, skill_ias, wsm)}%")
    if mode == "A1":
        other = game.record(token, "A2", wclass)
        if other and (other[0], other[1]) != (rec[0], rec[1]):
            alt = plain_length(other[0], anim_speed(other[1], attack_rate(ias, skill_ias, wsm)), start)
            lines.append(f"the second attack animation ({token}A2{wclass}, {other[0]} frames) takes {alt} here")
    return {"setup": lines[0], "lines": lines, "frames": text, "total": total, "hits": n,
            "breakpoints": breakpoint_table(lambda v: run_one(v)[0], limit), "varies": "ias", "weapon_ias": wias}


def _intervals(ticks: list[int], total: int) -> str:
    """Hit ticks as the time each swing takes: up to the first hit, between hits, and from the last hit but one to
    the end."""
    if len(ticks) <= 1:
        return str(total)
    parts = [ticks[0]] + [b - a for a, b in zip(ticks, ticks[1:-1])] + [total - ticks[-2]]
    return "/".join(map(str, parts))


def default_hits(sk: dict[str, str], do: int) -> int:
    """How many hits a multi-hit skill makes at its cap, from the skill's own parameters."""
    if do == DO_STRAFE:
        return max(2, _int(sk.get("param4"), 10))
    if do == DO_FEND_ZEAL_FURY:
        m = re.search(r"par(\d)\s*\)\s*\"?\s*$", sk.get("calc1", ""))
        if m:
            return max(2, _int(sk.get(f"param{m.group(1)}"), 5))
        return max(2, _int(sk.get("calc1"), 5)) if sk.get("calc1", "").strip().isdigit() else 5
    return 5


def _single_or_rollback(sk: dict[str, str], do: int, frames: int, speed: int, action: int, start: int,
                        hits: int | None) -> tuple[str, int, int]:
    if do in (DO_STRAFE, DO_FEND_ZEAL_FURY, DO_DRAGON_TALON):
        rollback = {DO_STRAFE: _int(sk.get("param6")), DO_FEND_ZEAL_FURY: _int(sk.get("param2")), DO_DRAGON_TALON: 100}[do]
        n = max(1, min(hits or default_hits(sk, do), 30))
        ticks, total = rollback_hits(frames, speed, action, start, rollback, n)
        return _intervals(ticks, total), total, len(ticks)
    total = plain_length(frames, speed, start)
    return str(total), total, 1


def _monster_attack(game: Game, label: str, token: str, mon: dict[str, str], weapon: str, skill: str, ias: int,
                    skill_ias: int, limit: int) -> dict:
    """A mercenary's (or any monster's) attack: its A1 animation, or one of its monstats skills run as a sequence."""
    base_w, has = game.monster_modes(mon)
    none = ("", "none", "unarmed")
    w = None if _norm(weapon) in none else game.weapon(weapon)
    if w is None and _norm(weapon) not in none:
        raise Unsupported(f"unknown weapon '{weapon}'")
    wsm = _int(w.get("speed")) if w else 0
    wname = w.get("name", "?") if w else "its own weapon"
    want = _norm(skill)
    seq_name = ""
    mode = "A1"
    if want not in ("", "attack", "normal", "standard"):
        for i in range(1, 9):
            if _norm(mon.get(f"skill{i}", "")) == want:
                m = mon.get(f"sk{i}mode", "")
                if m.lower().startswith("seq"):
                    seq_name = m
                else:
                    mode = m.upper()
                break
        else:
            raise Unsupported(f"{label} has no skill '{skill}' in monstats.txt (use 'attack' for its normal attack)")
    lines = [f"{label}, {skill or 'attack'}, {wname} (speed {wsm:+d})"]
    if seq_name:
        rows = [r for r in game.rows("monseq") if _norm(r.get("sequence", "")) == _norm(seq_name)]
        if not rows:
            raise Unsupported(f"sequence {seq_name} isn't in monseq.txt")
        frames = len(rows)
        events = tuple(i for i, r in enumerate(rows) if _int(r.get("event")) in (1, 2, 4))

        def run(v: int) -> tuple[str, int, int]:
            speed = anim_speed(256, attack_rate(v, skill_ias, wsm))
            ticks, total = sequence_hits(frames, events, speed)
            return (_intervals(ticks, total) if ticks else str(total)), total, max(1, len(ticks))
        lines.append(f"sequence {seq_name}: {frames} frames, attack frames {', '.join(map(str, events)) or 'none'}; "
                     f"rate {attack_rate(ias, skill_ias, wsm)}%")
    else:
        if mode not in has:
            raise Unsupported(f"{label} has no {mode} animation (monstats2)")
        if mode not in MON_ATTACK_MODES:
            raise Unsupported(f"{label}'s {skill} (mode {mode}) is not supported yet")
        rec = game.record(token, mode, base_w) or game.record(token, mode, "HTH")
        if rec is None:
            raise Unsupported(f"no animation record {token}{mode}{base_w} in this animdata")

        def run(v: int) -> tuple[str, int, int]:
            total = plain_length(rec[0], anim_speed(rec[1], attack_rate(v, skill_ias, wsm)))
            return str(total), total, 1
        lines.append(f"animation {token}{mode}{base_w}: {rec[0]} frames at speed {rec[1]}; rate "
                     f"{attack_rate(ias, skill_ias, wsm)}%")
    text, total, n = run(ias)
    return {"setup": lines[0], "lines": lines, "frames": text, "total": total, "hits": n,
            "breakpoints": breakpoint_table(lambda v: run(v)[0], limit), "varies": "ias", "weapon_ias": 0}


# ----------------------------------------------------------------------
# Command line
# ----------------------------------------------------------------------


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    args = sys.argv[1:]
    if len(args) == 3 and args[0] == "import":
        try:
            n = import_animdata(args[1], Path(args[2]))
        except (OSError, ValueError) as e:
            raise SystemExit(f"Couldn't import: {e}")
        print(f"{args[1]}: {n} animation records stored in {DATA / (args[1] + '.json')}")
    else:
        raise SystemExit("usage: python -m d2mcp.breakpoints import <version> <animdata.d2 or an MPQ holding it>")


if __name__ == "__main__":
    main()
