"""
The breakpoints group: cast, hit recovery, block and attack speed frame tables, computed from the animation data
(animdata.d2, imported by the user with `python -m d2mcp.breakpoints import`) and the same version's .txt tables.
tools() returns them. The logic is in breakpoints.py.

No `from __future__ import annotations` here: the tools' annotations must be real objects.
"""

import inspect
import logging
from typing import Callable, Literal

from . import breakpoints as bp

log = logging.getLogger(__name__)

MAX_CHARS = 6000
MAX_IAS_ROWS = 40
TICKS = f"Frames are game ticks ({bp.TICKS_PER_SECOND} a second)."


def _doc(f):
    """The docstring as it reads on a module-level function (continuation lines indented four spaces)."""
    lines = inspect.cleandoc(f.__doc__).split("\n")
    f.__doc__ = "\n".join([lines[0], *(("    " + line) if line else "" for line in lines[1:])])
    return f


def _cap(text: str) -> str:
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS].rsplit("\n", 1)[0] + "\n[... cut short]"


def _open(version: str | None) -> "bp.Game | str":
    try:
        return bp.open_game((version or "").strip() or None)
    except Exception as e:  # a damaged import, say
        log.exception("breakpoints: opening %s", version)
        return f"Couldn't read the animation data: {e}"


def _row(table: list[tuple[int, object]], stat: str) -> str:
    return "  ".join(f"{v}%:{f}" for v, f in table) if table else "(no change in range)"


def tools() -> list[Callable]:
    @_doc
    def frame_breakpoints(stat: Literal["fcr", "fhr", "fbr"], character: str, form: str = "human",
                          version: str | None = None) -> str:
        """Breakpoint table for faster cast rate (fcr), faster hit recovery (fhr) or faster block rate (fbr):
        each stat value where the animation gets a frame shorter, and the frames it takes from there, computed from
        the game's animation data (animdata.d2) and data tables for the version, so it works for mods too.
        character: a class (amazon, sorceress, necromancer, paladin, barbarian, druid, assassin), a mercenary
        (rogue, town guard, iron wolf, barbarian mercenary) or any monstats.txt Id.
        form: 'human' (default), or a shape-shift state for a class, e.g. 'werewolf', 'werebear' (states.txt).
        version: the game version the data was imported as (e.g. '1.13c'); may be left out when only one is set up.
        Players get one table per group of weapon classes that share an animation (e.g. a Paladin's hit recovery
        with a spear or staff differs), FCR adds skills cast as a sequence (Sorceress Lightning and Chain
        Lightning), FBR adds Holy Shield. Values are the item stat as on gear (before diminishing returns).
        Limits: values up to 400%; skill cast delays (cooldowns) are separate from these frames and not shown;
        sequence casts other than the Lightning sequence are listed as not supported; tables for a mod are only right if its animdata.d2 and tables are imported."""
        game = _open(version)
        if isinstance(game, str):
            return game
        stat = (stat or "").strip().lower()
        if stat not in bp.KINDS:
            return "stat must be 'fcr', 'fhr' or 'fbr'."
        try:
            groups = bp.stat_breakpoints(game, stat, character, form)
        except bp.Unsupported as e:
            return f"{game.version}: {e}."
        except Exception as e:
            log.exception("frame_breakpoints")
            return f"{game.version}: couldn't work that out ({e})."
        name = bp.KINDS[stat][1]
        out = [f"{name.capitalize()} breakpoints, {game.version} (stat value%:frames). {TICKS}"]
        for g in groups:
            if "note" in g:
                out.append(f"- {g['label']}: {g['note']}")
            else:
                out.append(f"- {g['label']} ({g['frames']}-frame animation, speed {g['speed']}):\n  "
                           f"{_row(g['table'], stat)}")
        return _cap("\n".join(out))

    @_doc
    def attack_speed(character: str, weapon: str = "", skill: str = "attack", ias: int = 0, weapon_ias: int = 0,
                     skill_ias: int = 0, form: str = "human", weapon2: str = "", hits: int | None = None,
                     version: str | None = None) -> str:
        """Attack speed: frames per attack for a setup, and the increased attack speed (IAS) breakpoints, computed
        from the game's animation data (animdata.d2) and data tables for the version.
        character: a class, a mercenary (rogue, town guard, iron wolf, barbarian mercenary) or a monstats.txt Id.
        weapon: a weapons.txt name or code ('' for unarmed; a mercenary's own weapon if left out).
        skill: a skills.txt name ('attack' for a normal attack): Zeal, Fury, Fend, Strafe and Dragon Talon are timed
        hit by hit with the animation rewinds; Jab, Frenzy, Double Swing, Double Throw, Dragon Claw as sequences;
        Whirlwind by its own weapon-only rule; Smite, Bash, Kick and other skills that follow attack speed.
        ias: total IAS from all gear including the weapon. weapon_ias: the part of it on the weapon (it counts twice
        for shape-shifted players and alone for Whirlwind). skill_ias: IAS from skills and auras (Fanaticism,
        Frenzy, Burst of Speed, the wereform skills' IAS, Blessed Aim's...), added after diminishing returns, can
        be negative (Holy Freeze, slows).
        form: 'human', or 'werewolf' / 'werebear' (or another shape-shift state). weapon2: the other hand's weapon
        for a Barbarian or Assassin holding two. hits: how many hits a multi-hit skill makes (default: its maximum).
        version: the game version the data was imported as, e.g. '1.13c'.
        The reply gives frames per hit separated by '/' (the last part is the final hit and the follow-through),
        then the IAS (from gear other than the weapon) at which that changes. Limits: no dual-wield Whirlwind, no
        Whirlwind or sequences while shape-shifted, no throwing-skill specifics beyond the throw animation; Fury
        and other shape-shifted skills use the documented wereform base-speed rule; mods are right only if their
        animdata.d2 and tables are imported."""
        game = _open(version)
        if isinstance(game, str):
            return game
        try:
            r = bp.attack(game, character, weapon, skill, ias=int(ias), skill_ias=int(skill_ias),
                          weapon_ias=int(weapon_ias), form=form, weapon2=weapon2, hits=hits)
        except bp.Unsupported as e:
            return f"{game.version}: {e}."
        except Exception as e:
            log.exception("attack_speed")
            return f"{game.version}: couldn't work that out ({e})."
        out = [f"{game.version}: {r['setup']}"]
        out += [f"  {line}" for line in r["lines"][1:]]
        out.append(f"Frames: {r['frames']} ({r['total']} ticks in all, {r['hits']} hit{'s' if r['hits'] != 1 else ''}). "
                   f"{TICKS}")
        rows = r["breakpoints"]
        if r["varies"] == "weapon_ias":
            head = "Breakpoints by IAS on the weapon itself:"
        elif r.get("weapon_ias"):
            head = f"Breakpoints by IAS from gear other than the weapon (the weapon's {r['weapon_ias']}% counted):"
        else:
            head = "Breakpoints by IAS:"
        shown = rows[:MAX_IAS_ROWS]
        out.append(head)
        out += [f"  {v}%: {f}" for v, f in shown]
        if len(rows) > len(shown):
            out.append(f"  [... {len(rows) - len(shown)} more]")
        return _cap("\n".join(out))

    return [frame_breakpoints, attack_speed]
