"""
A monster's stats as the game works them out, from a table set's MonStats, MonLvl, MonUMod and Levels.

1.10+ rule set, an expansion game (functions as named in D2MOO, 1.10f):
- MONSTER_InitializeStatsAndSkills (D2Game Monster.cpp): the level (dropcalc_data.spawn), life, defence and
  experience, with the player-count bonus of MONSTER_GetHpBonus / MONSTER_GetExperienceBonus (+50% per extra player).
- DATATBLS_CalculateMonsterStatsByLevel (D2Common MonsterTbls.cpp): in every difficulty a row without noRatio takes
  MonLvl's value for its level times the MonStats column as a percentage; a noRatio row uses the MonStats column
  as the value itself. The L- columns of MonLvl are used by ladder, single player and TCP/IP games, the plain ones
  by non-ladder realm games.
- MONSTERUNIQUE_UMod2_HealthBonus, UMod4_LevelBonus, UMod16_Champion (D2Game MonsterUnique.cpp): champions, unique
  monsters and minions: life by MonUMod's constants, +3 levels (champions +2), experience x5 (champions x3).
- MONSTERMODE_UpdateModeAttackStats (D2Game MonsterMode.cpp): damage and attack rating per attack from the level
  the monster has then (with its bonus), +8/128 per extra player in Nightmare and Hell.

1.09 rule set: MonStats holds the values per difficulty; only those are reported.
"""

from __future__ import annotations

from .dropcalc_data import DIFF_SUFFIX, DIFFICULTIES, CalcError, Monster, Spawn, SuperUnique, Tables, cdiv, spawn

RESISTS = (("physical", "ResDm"), ("magic", "ResMa"), ("fire", "ResFi"), ("lightning", "ResLi"),
           ("cold", "ResCo"), ("poison", "ResPo"))
RESISTS_109 = (("physical", "DamageResist"), ("magic", "MagicResist"), ("fire", "FireResist"),
               ("lightning", "LightResist"), ("cold", "ColdResist"), ("poison", "PoisonResist"))
ATTACKS = (("A1", "attack 1"), ("A2", "attack 2"), ("S1", "skill 1"))
MAX_LIFE = (1 << 23) - 1
# MonUMod rows whose "constants" hold the life bonus in percent, per difficulty.
LIFE_BONUS_ROW = {"minion": 1, "champion": 4, "unique": 7}


def player_bonus(players: int) -> int:
    """MONSTER_GetHpBonus / MONSTER_GetExperienceBonus: percent added for the player count."""
    return 50 * (players - 1) if players <= 8 else 10 * (5 * players - 10)


def _resists(m: Monster, columns, suffix: str) -> tuple[str, list[str]]:
    values = [(name, m.num(col + suffix)) for name, col in columns]
    text = ", ".join(f"{name} {v}" for name, v in values)
    return text, [name for name, v in values if v >= 100]


class MonsterCalc:
    def __init__(self, t: Tables, ladder: bool = True):
        if t.is_d2r:
            raise CalcError(f"Monster stats are not supported for {t.version}: Resurrected's code wasn't read. Use a Legacy version.")
        self.t = t
        self.rules = t.rules
        self.ladder = ladder
        if self.rules == "1.10+":
            self.monlvl = t.need("monlvl")
            self.umod = t.sheet("monumod")
            self.diffs = t.sheet("difficultylevels")

    # -- 1.10+ -------------------------------------------------------------

    def _lvl(self, level: int, stat: str, difficulty: int) -> int:
        """MonLvl's value for a level; levels past the table use its last row."""
        rows = self.monlvl.rows
        row = rows[max(0, min(level, len(rows) - 1))]
        col = ("L-" if self.ladder else "") + stat + DIFF_SUFFIX[difficulty]
        if not self.monlvl.has(col):
            col = stat + DIFF_SUFFIX[difficulty]
        return self.monlvl.num(row, col)

    def scaled(self, m: Monster, column: str, stat: str, level: int, difficulty: int) -> int:
        value = m.num(column + DIFF_SUFFIX[difficulty])
        if m.flag("noRatio"):
            return value
        return cdiv(self._lvl(level, stat, difficulty) * value, 100)

    def _constant(self, row: int) -> int:
        if self.umod is None or row >= len(self.umod.rows):
            return 0
        return self.umod.num(self.umod.rows[row], "constants")

    def kind(self, s: Spawn, players: int) -> dict:
        """Level, life, defence, experience and attacks of one kind (normal, champion, unique, minion)."""
        m, d = s.monster, s.difficulty
        evil = m.num("Align") == 0
        bonus = player_bonus(players) if evil else 0
        life = []
        for col in ("minHP", "maxHP"):
            hp = self.scaled(m, col, "HP", s.base_level, d)
            hp = min(hp + cdiv(hp * bonus, 100), MAX_LIFE)
            if s.kind in LIFE_BONUS_ROW:
                hp += cdiv(hp * self._constant(LIFE_BONUS_ROW[s.kind] + d), 100)
            life.append(hp)
        exp = self.scaled(m, "Exp", "XP", s.base_level, d)
        exp += cdiv(exp * bonus, 100)
        if s.kind != "normal":
            exp *= 5                                  # MONSTERUNIQUE_UMod4_LevelBonus
            if s.kind == "champion":
                exp -= 2 * (exp // 5)                 # MONSTERUNIQUE_UMod16_Champion
        attack_bonus = 8 * (players - 1) if (evil and d > 0 and players >= 2) else 0
        attacks = []
        for code, label in ATTACKS:
            lo = self.scaled(m, code + "MinD", "DM", s.level, d)
            hi = self.scaled(m, code + "MaxD", "DM", s.level, d)
            th = self.scaled(m, code + "TH", "TH", s.level, d)
            if not (lo or hi or th):
                continue
            lo, hi, th = (x + cdiv(attack_bonus * x, 128) for x in (lo, hi, th))
            attacks.append((label, lo, hi, th))
        elements = []
        for n in (1, 2, 3):
            mode, etype = m.get(f"El{n}Mode"), m.get(f"El{n}Type")
            pct = m.num(f"El{n}Pct" + DIFF_SUFFIX[d])
            if not mode or not etype or not pct:
                continue
            lo = self.scaled(m, f"El{n}MinD", "DM", s.level, d)
            hi = self.scaled(m, f"El{n}MaxD", "DM", s.level, d)
            dur = m.num(f"El{n}Dur" + DIFF_SUFFIX[d])
            lo, hi, dur = (x + cdiv(attack_bonus * x, 128) for x in (lo, hi, dur))
            elements.append((etype, mode, pct, min(lo, hi), max(lo, hi), dur))
        extra = ""
        hit = 0                                       # a champion's bonus to its attack rating, in percent
        if s.kind == "champion":
            dmg, hit = self._constant(11), self._constant(10)
            if self.diffs is not None and d < len(self.diffs.rows) and self.diffs.has("ChampionDamageBonus"):
                scale = self.diffs.num(self.diffs.rows[d], "ChampionDamageBonus")
                dmg, hit = cdiv(dmg * scale, 100), cdiv(hit * scale, 100)
            extra = f"+{dmg}% damage, +{hit}% attack rating as a champion"
        return {
            "level": s.level, "life": tuple(life), "defence": self.scaled(m, "AC", "AC", s.base_level, d),
            "exp": exp, "attacks": attacks, "elements": elements, "extra": extra, "tohit_percent": hit,
        }

    def report(self, m: Monster, su: SuperUnique | None, difficulty: int, players: int, area: str | None) -> str:
        if self.rules != "1.10+":
            return self.report_109(m, difficulty)
        kinds = ["unique"] if su else ["normal", "champion", "unique", "minion"]
        lines = []
        first: Spawn | None = None
        for k in kinds:
            s = spawn(self.t, m, k, su, difficulty, area)
            first = first or s
            r = self.kind(s, players)
            lo, hi = r["life"]
            attacks = "; ".join(f"{label} {a}-{b} damage, {th} attack rating" for label, a, b, th in r["attacks"]) or "no melee attack values"
            lines.append(
                f"{'super unique' if su else k}: level {r['level']}, life {lo}" + (f"-{hi}" if hi != lo else "")
                + f", defence {r['defence']}, experience {r['exp']}\n    {attacks}"
                + "".join(f"\n    +{a}-{b} {etype} damage on {mode} ({pct}% of hits{f', {dur} frames' if dur else ''})"
                          for etype, mode, pct, a, b, dur in r["elements"])
                + (f"\n    {r['extra']}" if r["extra"] else ""))
        assert first is not None
        suffix = DIFF_SUFFIX[difficulty]
        res, immune = _resists(m, RESISTS, suffix)
        flags = [f for f in ("boss", "primeevil", "noRatio", "lUndead", "hUndead", "demon") if m.flag(f)]
        where = f", in {first.area.label()} (area level {first.area.level(difficulty)})" if first.area else ""
        head = (f"{su.key + ' (super unique of ' + m.id + ')' if su else m.id}"
                f"{f' ({m.name})' if m.name != m.id and not su else ''}: {DIFFICULTIES[difficulty].title()}{where}, "
                f"players {players}, MonLvl {'L- (ladder, single player, TCP/IP)' if self.ladder else 'plain (non-ladder realm)'} columns")
        notes = list(first.notes)
        if m.flag("noRatio"):
            notes.append("noRatio: MonStats values are used as they are, not scaled by MonLvl")
        if m.num("Align") != 0:
            notes.append("not hostile (Align is not 0): no player-count bonus")
        notes.append("life is rolled between the two values; experience is the monster's value before the killer's "
                     "level penalty and the party split; unique monsters' random modifiers (extra strong, stone skin, "
                     "resistances...) and auras are not included")
        return (head + "\n" + "\n".join(lines) + f"\nresistances: {res}\nimmune (100 or more): {', '.join(immune) or 'none'}"
                + f"\nblock {m.num('ToBlock' + suffix)}%, drain effectiveness {m.num('Drain' + suffix)}%, "
                  f"cold effect {m.num('coldeffect' + suffix)}, regen {m.num('DamageRegen')}"
                + (f"\nflags: {', '.join(flags)}" if flags else "")
                + "\nnotes: " + "; ".join(notes))

    # -- 1.09 --------------------------------------------------------------

    def report_109(self, m: Monster, difficulty: int) -> str:
        """1.09 and earlier: MonStats has the level, life, defence, experience and damage of each difficulty."""
        sfx = DIFF_SUFFIX[difficulty]
        attacks = []
        for code, label in ATTACKS:
            lo, hi, th = m.num(f"{code}MinD{sfx}"), m.num(f"{code}MaxD{sfx}"), m.num(f"{code}ToHit{sfx}")
            if lo or hi or th:
                attacks.append(f"{label} {lo}-{hi} damage, {th} attack rating")
        res, immune = _resists(m, RESISTS_109, sfx)
        element = ""
        if m.get("ElType") and m.num("ElPct"):
            element = (f"\n+{m.num('ElMinD')}-{m.num('ElMaxD')} {m.get('ElType')} damage on {m.get('ElMode')} "
                       f"({m.num('ElPct')}% of hits; one value for every difficulty)")
        return (
            f"{m.id}{f' ({m.name})' if m.name != m.id else ''}: {DIFFICULTIES[difficulty].title()}, 1.09-style tables\n"
            f"level {m.num('Level' + sfx)}, life {m.num('MinHP' + sfx)}-{m.num('MaxHP' + sfx)}, defence {m.num('AC' + sfx)}, "
            f"experience {m.num('Exp' + sfx)}\n{'; '.join(attacks) or 'no melee attack values'}{element}\n"
            f"resistances: {res}\nimmune (100 or more): {', '.join(immune) or 'none'}\n"
            "notes: these are MonStats' own per-difficulty values, which 1.09 and earlier use (no MonLvl, no area "
            "level). Not supported for this version, because that code wasn't read: the player-count scaling of life "
            "and experience, and the champion / unique / minion bonuses. The players, area and ladder parameters "
            "were ignored.")
