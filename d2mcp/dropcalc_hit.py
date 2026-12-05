"""
Chance to hit: the roll that decides whether a melee or missile attack lands, before block, dodge or avoid.

The same integer arithmetic in every Legacy version whose code was read (functions as named in D2MOO, 1.10f):
SUNITDMG_IsHitSuccessful (D2Game SUnitDmg.cpp), with MONSTERUNIQUE_CalculatePercentage for "x percent of y":

    toHit  = AR + AR * AR% / 100            (the percent step is MONSTERUNIQUE_CalculatePercentage)
    if defence < 0:  toHit -= defence; defence = 0
    if toHit < 0:    defence -= toHit; toHit = 0
    defence = max(defence, 0)
    factor = 100 * toHit / (toHit + defence)        100 when both are 0
    chance = 2 * attacker level * factor / (attacker level + defender level)
    chance = clamp(chance, 5, 95)

Every product and quotient is a signed 32-bit integer that truncates towards zero, so each step rounds down. With
no attack rating percent, 100 x toHit wraps once toHit passes 21,474,836; the percent step has its own limits (its
32-bit product wraps, and above 1,048,576 it divides first and rounds more coarsely). This module does the same, in
that order, and says when either happens. The game then draws a number 0-99 and hits when it is below the chance; a
hit still has to get past block.

Read for this: the 1.10f source (D2MOO) and the 1.14d executable (the codex spec), which agree. 1.13c is assumed
to be the same (the MXL Capybara calculator quotes the same formula from a Median XL 1.13c DLL, which doesn't settle
the rounding order). 1.09 and earlier follow the published formula (chance = 200% x AR / (AR + defence) x attacker
level / (attacker level + defender level), 5-95%), but their code wasn't read here, so the exact rounding there is
unchecked. Resurrected's code wasn't read: no claim is made for it.

Where the rules come from, all public:
- Nugwa628/d2-114d-codex, specs/combat/hit.md, "Combat - Attack rating, defense, chance to hit, block, avoid"
  (https://github.com/Nugwa628/d2-114d-codex, CC BY 4.0), adapted. The codex is built on Legbreak's Iblis Codex
  (https://github.com/CaptainLegbreak/Iblis-Codex, MIT).
- Nugwa628/d2gamma, crates/d2-sim/src/combat/hit.rs (MIT): the percent helper and the 32-bit order.
- ThePhrozenKeep/D2MOO (MIT): SUNITDMG_IsHitSuccessful, MONSTERUNIQUE_CalculatePercentage.
- Nugwa628/MXL-Capybara-hitcalc, source/hitcalc.c (MIT): the search for the smallest attack rating that reaches a
  chance. That tool's own choices differ from the game's and aren't followed: it clamps negative attack rating and
  defence to 0 (the game moves them into the other side), and Median XL clamps both levels to 1 or more.

A monster as the target or the attacker comes from dropcalc_monster.py, so its level and defence are what
monster_stats reports.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import dropcalc_data as dd
from .dropcalc_data import DIFF_SUFFIX, DIFFICULTIES, CalcError, cdiv
from .dropcalc_monster import ATTACKS, MonsterCalc

CLAMP_LOW, CLAMP_HIGH = 5, 95
INT_MAX = (1 << 31) - 1
TO_HIT_LIMIT = INT_MAX // 100       # 100 * toHit stays inside 32 bits up to here
BOUND = 10 ** 9                     # largest attack rating, defence or percent taken: keeps the sums inside 32 bits
MAX_LEVEL = 100_000
PLAYER_VS_MONSTER, MONSTER_VS_PLAYER = "player_vs_monster", "monster_vs_player"


def s32(x: int) -> int:
    """Wrap to a signed 32-bit integer, as the game's arithmetic does."""
    x &= 0xFFFFFFFF
    return x - (1 << 32) if x & 0x80000000 else x


class _Arith:
    """32-bit arithmetic that notes when a value didn't fit (the game wraps it silently) and when the percent
    step took its divide-first shortcut."""

    def __init__(self) -> None:
        self.wrapped = False
        self.shortcut = False

    def s32(self, x: int) -> int:
        if not -(1 << 31) <= x < (1 << 31):
            self.wrapped = True
        return s32(x)

    def percent_of(self, v: int, p: int, d: int = 100) -> int:
        """MONSTERUNIQUE_CalculatePercentage: v * p / d, in the game's order of operations, signed 32-bit,
        truncating. Above 0x100000 (or with a percent above 0x10000) it divides first for large values, which
        rounds more coarsely than v * p / d; that is the game's behaviour and is reproduced, and noted."""
        if d == 0 or p == 0:
            return 0
        if v <= 0x100000:
            if p <= 0x10000:
                return cdiv(self.s32(p * v), d)
            if d <= (p >> 4):
                self.shortcut = True
                return self.s32(v * cdiv(p, d))
        elif d <= (v >> 4):
            self.shortcut = True
            return self.s32(p * cdiv(v, d))
        return self.s32(cdiv(p * v, d))


def percent_of(v: int, p: int, d: int = 100) -> int:
    """MONSTERUNIQUE_CalculatePercentage (see _Arith.percent_of)."""
    return _Arith().percent_of(v, p, d)


@dataclass
class Hit:
    """One evaluation of the formula, with each step."""
    attack_rating: int      # as given
    to_hit: int             # AR after the percent bonus and the defence adjustments
    defence: int            # after the adjustments
    factor: int             # 100 * toHit / (toHit + defence)
    raw: int                # 2 * factor * attacker level / (attacker level + defender level), before the clamp
    chance: int             # clamped to 5-95
    wrapped: bool           # some step didn't fit in 32 bits (100 x toHit, or the percent step): the game wraps it
    shortcut: bool          # the percent step took the game's divide-first shortcut (large values)

    @property
    def clamped(self) -> bool:
        return self.raw != self.chance

    @property
    def exact(self) -> bool:
        """Whether every step is plain truncating integer arithmetic without a wrap or the shortcut: the range in
        which the chance never falls as the attack rating rises, so the searches below are guaranteed."""
        return not (self.wrapped or self.shortcut)


def chance_to_hit(attack_rating: int, defence: int, attacker_level: int, defender_level: int, ar_percent: int = 0) -> Hit:
    """The game's chance to hit, in whole percent. Raises CalcError for what the game itself can't do (both levels
    0 divides by zero) or for numbers too large to mean anything."""
    for name, v in (("attack rating", attack_rating), ("defence", defence), ("attack rating percent", ar_percent)):
        if abs(v) > BOUND:
            raise CalcError(f"The {name} {v:,} is out of range (at most {BOUND:,} either way).")
    for name, v in (("attacker level", attacker_level), ("defender level", defender_level)):
        if v < 0 or v > MAX_LEVEL:
            raise CalcError(f"The {name} is 0 to {MAX_LEVEL:,}; got {v}.")
    if attacker_level + defender_level == 0:
        raise CalcError("Both levels are 0, which divides by zero (the game would crash). Units in play have level 1 or more.")
    a = _Arith()
    to_hit = a.s32(attack_rating + a.percent_of(attack_rating, ar_percent))
    d = defence
    if d < 0:
        to_hit = a.s32(to_hit - d)
        d = 0
    if to_hit < 0:
        d = a.s32(d - to_hit)
        to_hit = 0
    d = max(d, 0)
    total = a.s32(to_hit + d)
    factor = cdiv(a.s32(100 * to_hit), total) if total else 100
    raw = cdiv(a.s32(2 * factor * attacker_level), a.s32(attacker_level + defender_level))
    return Hit(attack_rating, to_hit, d, factor, raw, min(max(raw, CLAMP_LOW), CLAMP_HIGH), a.wrapped, a.shortcut)


@dataclass
class Needed:
    """The result of a search. `value` is None when nothing in the searched range reaches the target; `chance` is then
    the best chance found, at `limit`, the largest value searched."""
    value: int | None
    chance: int
    limit: int


def attack_rating_needed(defence: int, attacker_level: int, defender_level: int, target: int, ar_percent: int = 0) -> Needed:
    """The smallest attack rating whose chance to hit is at least `target` percent, by search on the exact integer
    formula. The search covers the ratings from 0 up to the largest one whose arithmetic is plain truncating 32-bit
    integer steps (no wrap, no divide-first shortcut in the percent step: about 21 million with no percent bonus,
    and no more than 1,048,576 with one), and in that range the chance never falls as the rating rises, so the
    answer is the true minimum there. `value` is None when that range doesn't reach the target. For a target of 5
    or less rating 0 is returned, because 5% is the floor."""
    if ar_percent < -100:
        raise CalcError("The attack rating percent can't be below -100.")

    def hit(ar: int) -> Hit:
        return chance_to_hit(ar, defence, attacker_level, defender_level, ar_percent)

    if not hit(0).exact:
        raise CalcError("These numbers (a very large attack rating percent or a defence far below 0) leave the range of plain "
                        "32-bit arithmetic even at attack rating 0, where the search is only guaranteed; use hit_chance "
                        "without a target to evaluate the game's arithmetic directly.")
    lo, hi = 0, BOUND                          # the largest rating whose arithmetic stays exact
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if hit(mid).exact:
            lo = mid
        else:
            hi = mid - 1
    top = lo
    if hit(top).chance < target:
        return Needed(None, hit(top).chance, top)
    lo, hi = 0, top
    while lo < hi:
        mid = (lo + hi) // 2
        if hit(mid).chance >= target:
            hi = mid
        else:
            lo = mid + 1
    return Needed(lo, hit(lo).chance, top)


def defence_needed(attack_rating: int, attacker_level: int, defender_level: int, target: int, ar_percent: int = 0) -> Needed:
    """The smallest defence (0 or more) that holds the chance to hit to `target` percent or less, by search on the
    exact formula (the chance never falls as defence rises, while the arithmetic stays exact; the attack rating must
    be one for which it does). `value` is None when even the largest defence taken (1,000,000,000) leaves the chance
    above the target, as the 5% floor or rounding can."""
    def hit(d: int) -> Hit:
        return chance_to_hit(attack_rating, d, attacker_level, defender_level, ar_percent)

    if not hit(0).exact or not hit(BOUND).exact:
        raise CalcError("This attack rating (with its percent bonus) is too large for the game's plain 32-bit arithmetic, "
                        "so the defence it needs can't be searched exactly.")
    if hit(BOUND).chance > target:
        return Needed(None, hit(BOUND).chance, BOUND)
    lo, hi = 0, BOUND
    while lo < hi:
        mid = (lo + hi) // 2
        if hit(mid).chance <= target:
            hi = mid
        else:
            lo = mid + 1
    return Needed(lo, hit(lo).chance, BOUND)


# -- a monster as one side -----------------------------------------------------------------------


@dataclass
class Foe:
    label: str
    level: int
    defence: int
    attacks: list[tuple[str, int]]      # (what, attack rating) for each attack the monster has
    notes: list[str]
    tohit_percent: int = 0              # percent added to its attack rating (a champion's bonus)


def foe(t: dd.Tables, source: str, monster_type: str, difficulty: int, players: int, area: str | None, ladder: bool) -> Foe:
    """A monster's level, defence and attack ratings as monster_stats works them out."""
    s = dd.resolve_spawn(t, source, monster_type, difficulty, area)
    if s is None:
        close = dd.suggest_sources(t, source)
        raise CalcError(f"No monster or super unique called '{source}' in {t.version}'s MonStats / SuperUniques."
                        + (f" Close: {', '.join(close)}." if close else ""))
    where = f", in {s.area.label()} (area level {s.area.level(difficulty)})" if s.area else ""
    label = f"{s.title}{where}, {DIFFICULTIES[difficulty].title()}, level {s.level}"
    if t.is_d2r:
        raise CalcError(f"Monster levels and defence are not supported for {t.version}: Resurrected's code wasn't read. Use a Legacy version.")
    calc = MonsterCalc(t, ladder)
    if calc.rules == "1.10+":
        r = calc.kind(s, players)
        notes = list(s.notes)
        if r["tohit_percent"]:
            notes.append(f"a champion's attack rating gets +{r['tohit_percent']}% (MonUMod, scaled by DifficultyLevels) "
                         "before the roll, as the game applies it")
        return Foe(label, r["level"], r["defence"], [(a, th) for a, _, _, th in r["attacks"] if th], notes,
                   r["tohit_percent"])
    if s.kind != "normal":
        raise CalcError("1.09-style tables have no champion, unique or minion bonuses here: use monster_type='normal'.")
    m, sfx = s.monster, DIFF_SUFFIX[difficulty]
    attacks = [(label_, m.num(f"{code}ToHit{sfx}")) for code, label_ in ATTACKS if m.num(f"{code}ToHit{sfx}")]
    return Foe(label, m.num("Level" + sfx), m.num("AC" + sfx), attacks,
               list(s.notes) + ["1.09-style tables: MonStats' own per-difficulty level, defence and attack rating "
                                "(no player-count scaling)"])


# -- the answer ----------------------------------------------------------------------------------


def _working(h: Hit, alvl: int, dlvl: int, ar_percent: int) -> str:
    ar = f"{h.attack_rating:,}" + (f" + {ar_percent}% = {s32(h.attack_rating + percent_of(h.attack_rating, ar_percent)):,}"
                                   if ar_percent else "")
    out = (f"  attack rating {ar} against defence {h.defence:,}: factor 100 x {h.to_hit:,} / ({h.to_hit:,} + {h.defence:,}) = "
           f"{h.factor}%; chance 2 x {h.factor} x {alvl} / ({alvl} + {dlvl}) = {h.raw}%"
           + (f", held to {h.chance}% by the 5-95% clamp" if h.clamped else "") + f". Chance to hit: {h.chance}%.")
    if h.wrapped:
        out += (" Some step doesn't fit in 32 bits (100 x the to-hit value, or the percent step's product): the game wraps "
                "it around, so this figure is the game's arithmetic and not a meaningful chance.")
    if h.shortcut:
        out += (" The percent step is past 1,048,576 (or the percent past 65,536), where the game divides first and so "
                "rounds more coarsely; that is reproduced here.")
    return out


def report(attack_rating: int | None, defense: int | None, attacker_level: int | None, defender_level: int | None,
           monster: str | None, difficulty: str, players: int, area: str | None, version: str | None, target: int | None,
           direction: str, monster_type: str, ladder: bool, ar_percent: int) -> str:
    n = dd.norm(direction or PLAYER_VS_MONSTER)
    if n in ("player", "playervsmonster", "pvm", "playerattacks", "melee"):
        mode = PLAYER_VS_MONSTER
    elif n in ("monster", "monstervsplayer", "mvp", "monsterattacks"):
        mode = MONSTER_VS_PLAYER
    else:
        raise CalcError("direction is 'player_vs_monster' (default: the player attacks a monster) or 'monster_vs_player'.")
    if target is not None:
        if isinstance(target, float) and not target.is_integer():
            raise CalcError("target is a whole percent: the game's chance is a whole number.")
        target = int(target)
        if not 0 <= target <= 100:
            raise CalcError("target is a percent from 0 to 100.")
    notes: list[str] = []
    head = ""
    foe_ = None
    version_text = "no tables used"
    if monster and monster.strip():
        t = dd.open_tables(version)
        diff = dd.difficulty_index(difficulty)
        players = max(1, min(int(players), 8))
        foe_ = foe(t, monster.strip(), monster_type, diff, players, area, ladder)
        notes += foe_.notes
        version_text = f"{t.label()} tables, players {players}"
        head = foe_.label
    elif mode == MONSTER_VS_PLAYER and attack_rating is None:
        raise CalcError("monster_vs_player needs a monster (to get its attack ratings and level), or attack_rating and attacker_level.")

    if mode == PLAYER_VS_MONSTER or foe_ is None:
        alvl = attacker_level
        if alvl is None:
            raise CalcError("attacker_level is needed: the attacker's level (for a player, the character level).")
        dlvl = defender_level if defender_level is not None else (foe_.level if foe_ else None)
        defence = defense if defense is not None else (foe_.defence if foe_ else None)
        if dlvl is None or defence is None:
            raise CalcError("Give defense and defender_level, or a monster to take them from.")
        if foe_ and (defense is not None or defender_level is not None):
            notes.append("defense / defender_level you gave replace the monster's")
        who = (f"player level {alvl} attacking {head}" if foe_ else f"attacker level {alvl}, defender level {dlvl}")
        out = [f"Chance to hit, {who}; Legacy rules (1.10 to 1.14d), {version_text}."]
        if attack_rating is not None:
            h = chance_to_hit(attack_rating, defence, alvl, dlvl, ar_percent)
            out.append(_working(h, alvl, dlvl, ar_percent))
        elif target is None:
            raise CalcError("Give attack_rating for the chance to hit, or target for the attack rating that reaches it.")
        if target is not None:
            if target > CLAMP_HIGH:
                raise CalcError(f"The chance to hit never goes above {CLAMP_HIGH}%, so target {target} can't be reached.")
            found = attack_rating_needed(defence, alvl, dlvl, target, ar_percent)
            need = found.value
            if target <= CLAMP_LOW:
                out.append(f"  Target {target}%: {CLAMP_LOW}% is the floor, so any attack rating reaches it.")
            elif need is None:
                cap = 2 * 99 * alvl // (alvl + dlvl) if defence > 0 and (alvl + dlvl) else None
                why = (f" With a defence above 0 the factor can't reach 100%, so these levels allow at most {cap}%."
                       if cap is not None and cap < target else
                       f" The search stops there because past it the arithmetic wraps or takes the divide-first shortcut, "
                       f"where the chance is no longer guaranteed to rise with the rating.")
                out.append(f"  Target {target}%: no attack rating up to {found.limit:,} reaches it (best {found.chance}%)." + why)
            else:
                prev = chance_to_hit(need - 1, defence, alvl, dlvl, ar_percent).chance if need > 0 else None
                out.append(f"  Target {target}%: the smallest attack rating is {need:,}"
                           + (f" (one less, {need - 1:,}, gives {prev}%)" if prev is not None else " (0 already reaches it)")
                           + (f"; that's the rating after your {ar_percent}% bonus is added on top" if ar_percent else "") + ".")
    else:
        alvl = attacker_level if attacker_level is not None else foe_.level
        if defense is None or defender_level is None:
            raise CalcError("monster_vs_player needs the player's defense and defender_level (their character level).")
        dlvl, defence = defender_level, defense
        rows = [(label, th) for label, th in foe_.attacks] if attack_rating is None else [("given", attack_rating)]
        if attack_rating is None and not rows:
            raise CalcError(f"{head} has no attack rating values (no melee attacks in its tables); give attack_rating.")
        out = [f"Chance to hit, {head} attacking a player (level {dlvl}, defence {defence:,}); Legacy rules, {version_text}."]
        pc = ar_percent if attack_rating is not None else foe_.tohit_percent
        for label, th in rows:
            h = chance_to_hit(th, defence, alvl, dlvl, pc)
            out.append(f"  {label}:" + _working(h, alvl, dlvl, pc)[1:])
            if target is not None:
                found = defence_needed(th, alvl, dlvl, target, pc)
                out.append(f"    Defence needed to hold it to {target}% or less: "
                           + (f"{found.value:,} (the chance there is {found.chance}%)." if found.value is not None
                              else f"not reachable (still {found.chance}% at a defence of {BOUND:,}); the 5% floor stops lower targets."))
        if foe_.level != alvl:
            notes.append("attacker_level replaces the monster's level")
        notes.append("a monster's attack rating is its attack's value in monster_stats (a unit's tohit stat is set from "
                     "it), with +1/16 per extra player in Nightmare/Hell; curses on the monster and its modifiers aren't applied")
    notes.append("the attack rating is taken as given: percent bonuses to it go in attack_rating_percent or are already in "
                 "the figure. The defence is taken as given too, so work these out first and pass the result: the "
                 "armorclass_vs_hth (melee) or armorclass_vs_missile bonus the defender has on top of the defence "
                 "shown on its sheet; the attacker's 'ignore target defense' (item_ignoretargetac), which makes a monster's "
                 "defence 0 but not for unique monsters, super uniques, bosses or hirelings; and its 'target defense -x%' "
                 "(item_fractionaltargetac), which takes x% off the defence (x capped at 100), halved against players, "
                 "bosses, super uniques and hirelings and in full against other monsters, uniques and champions included. "
                 "Auras and curses on the target (Holy Shield, Decrepify...) are not read")
    notes.append("this is the roll only: a hit then has to get past block, dodge, avoid or evade, which have their own "
                 "chances. A running player defending against a melee attack is hit without this roll (missiles always roll)")
    return "\n".join(out) + "\nNotes: " + "; ".join(notes)
