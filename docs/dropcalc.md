## Drop calculator (`dropcalc` group)

Exact drop chances, monster stats, affix odds and the chance to hit, worked out from a version's own data tables: any vanilla patch or mod you've imported (see [Data tables](../README.md#data-tables)). Nothing is simulated. The chance of "at least one per kill" is computed exactly over the treasure class tree, including the limit of 6 items per kill.

**Tools**

- `drop_chances(source, difficulty="hell", players=1, party=1, mf=0, item=None, quality=None, version=None, quest=False, limit=15, monster_type="normal", area=None, mlvl=None)`: a kill's chance to drop an item (base, base at one quality, a unique or a set item), or the most likely drops. The source is a monster (MonStats Id or name), a super unique, or a treasure class written as `tc:<name>`.
- `monster_stats(monster, difficulty="hell", players=1, area=None, version=None, ladder=True)`: level, life, defence, damage and attack rating, experience, resistances and immunities, for a normal monster, champion, unique and minion.
- `item_affixes(item, ilvl, quality="magic", version=None, limit=40)`: the prefixes and suffixes a base item can roll at an item level. For magic items, each affix's chance to be on the item. For rares, the pool and each affix's share of one pick.
- `hit_chance(attack_rating=None, defense=None, attacker_level=None, defender_level=None, monster=None, difficulty="hell", players=1, area=None, version=None, target=None, direction="player_vs_monster", monster_type="normal", ladder=True, attack_rating_percent=0)`: the chance an attack hits, before block, dodge or avoid, or the attack rating that reaches a chance. With plain numbers it needs no tables.

Every answer names the version it's for, and the notes say what was assumed.

**What it needs**

One full table set per version, imported with `python -m d2mcp.tables import`. A version that came from a patch MPQ holding only changed tables won't have everything. The calculator then says which table is missing and which versions have it. Import a folder that has the complete `data/global/excel` set instead.

| Tool | Tables |
|---|---|
| `drop_chances` | TreasureClassEx, MonStats, ItemTypes, weapons, armor, misc, UniqueItems, SetItems, ItemRatio, Levels; Sets and SuperUniques when present |
| `monster_stats` | MonStats, MonLvl, Levels; MonUMod and DifficultyLevels when present |
| `hit_chance` | Nothing for plain numbers. With `monster`: what `monster_stats` needs |
| `item_affixes` | MagicPrefix, MagicSuffix, ItemTypes, weapons, armor, misc, plus the drop tables above; Properties when present |

**What the drop calculator follows**

These are the 1.10+ rules, as reconstructed in D2MOO. The quality roll was also checked against the 1.13c D2Game.dll.

- The treasure class comes from MonStats `TreasureClass1-3` by monster type, or `TreasureClass4` for the quest drop, or the SuperUniques `TC` columns.
- In Nightmare and Hell, a monster that isn't a boss or `noRatio` takes its level from the area (`Levels.txt` `MonLvl2Ex`/`MonLvl3Ex`). Its class then moves up its group (`group`/`level` columns) to the last row at or below that level.
- `NoDrop` changes with the number of players. The exponent is `(players - party) / 2 + party`.
- Positive and negative picks are handled, as are nested classes.
- The item-type classes (`armo3`, `weap87`...) are built from the items' levels and the types' `Rarity`.
- The quality roll uses ItemRatio, magic find with its diminishing returns for unique, set and rare, and the class's `Unique/Set/Rare/Magic` modifiers. A nested class keeps the larger value.
- A unique needs its `lvl` at or below the item level. When none qualifies, it drops as a rare.
- A set item that can't roll drops as a magic item. Set 29 drops only from a hell bovine.

**What the chance to hit follows**

The roll that decides whether a melee or missile attack lands, before block, dodge, avoid or evade. Read for this: the 1.10f source (D2MOO `SUNITDMG_IsHitSuccessful`) and the 1.14d executable, which agree. 1.13c is assumed to be the same, and so are the versions between. 1.09 and earlier use the published formula (200% x AR / (AR + defence) x attacker level / (attacker level + defender level), held to 5-95%), but their code wasn't read, so the rounding there is unchecked. Resurrected's code wasn't read, and nothing is claimed for it.

- Steps, each a signed 32-bit integer that truncates towards zero:
  1. `toHit = AR + AR x AR% / 100`.
  2. A negative defence is added to `toHit` and becomes 0. A negative `toHit` is added to the defence and becomes 0.
  3. `factor = 100 x toHit / (toHit + defence)`, or 100 when both are 0.
  4. `chance = 2 x factor x attacker level / (attacker level + defender level)`, held to 5-95%.
- The answer shows each step, so you can see where a rounding lands. The factor is cut to a whole percent before the levels apply, so the result can be a point under the unrounded formula. Both levels at 0 divide by zero (the game would crash): the tool refuses that. A level 0 on one side is allowed.
- With no attack rating percent, 100 x `toHit` wraps past 21,474,836, as the game's does. The percent step has its own limits: its 32-bit product wraps, and above 1,048,576 (or a percent above 65,536) the game divides first and rounds more coarsely. The answer reproduces both and says so when either happens.
- `target` turns it round. For `player_vs_monster` it gives the smallest attack rating that reaches that chance, found by search on the exact integer formula, and one less is shown to prove it. The search covers attack ratings from 0 up to where the arithmetic stays plain truncating 32-bit steps (about 21 million, or 1,048,576 with an `attack_rating_percent`); in that range the chance never falls as the rating rises, so the answer is the true minimum. It says so when nothing in that range reaches the target, and when the levels are the reason (a level 10 attacker against level 30 can't pass 49% unless the defence is 0). For `monster_vs_player` it gives the smallest defence that keeps the monster's chance at or under the target.
- With `monster`, its level and defence are what `monster_stats` reports for that difficulty, players, area and `monster_type`. In `player_vs_monster` you give the attack rating and your character level. In `monster_vs_player` you give your defence and character level, and the answer lists each of the monster's attacks with its attack rating as `monster_stats` shows it. A champion's attack rating bonus (MonUMod, scaled by DifficultyLevels) is applied as the game does. `defense`, `defender_level` and `attack_rating` replace the tables' values.
- Not applied. Work these out and pass the result as `defense`:
  - The defender's `armorclass_vs_hth` (melee) or `armorclass_vs_missile` bonus, which the game adds on top of the defence shown on its sheet.
  - The attacker's `ignore target defense`, which makes a monster's defence 0, but not for unique monsters, super uniques, bosses or hirelings.
  - The attacker's `target defense -x%`, which takes x% (at most 100) off the defence: halved against players, bosses, super uniques and hirelings, and in full against other monsters, including uniques and champions.
  - Auras and curses on the target, such as Holy Shield and Decrepify.
- Also not applied: unique monsters' modifiers, and the block, dodge, avoid and evade that follow a hit. A running player defending against a melee attack is hit without this roll; missiles always roll. Pass the attack rating after the item and skill bonuses you want counted, or give the percent as `attack_rating_percent`.

Credit: the rules are from "Spec: Combat - Attack rating, defense, chance to hit, block, avoid" (`specs/combat/hit.md`) in [Nugwa628/d2-114d-codex](https://github.com/Nugwa628/d2-114d-codex), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) and adapted here, which builds on Legbreak's [Iblis Codex](https://github.com/CaptainLegbreak/Iblis-Codex); d2gamma's `combat/hit.rs` (MIT); D2MOO (MIT); and the search for the smallest attack rating follows the MXL Capybara hit calculator (MIT).

**Limits**

- Only 1.10 and later Legacy rules, in an expansion game. Tables in the 1.09 layout (no treasure class groups, no MonLvl) are refused for drops and affixes. `monster_stats` shows their flat per-difficulty values. Resurrected's tables are refused, because its drop code wasn't read.
- Not modelled:
  - A unique that already dropped in the same game, which becomes a rare.
  - Rare or magic rolls that fail for lack of affixes.
  - Items that find no room on the ground.
  - Per-entry modifiers in a treasure class row (`"cu=..."`), which an expansion game doesn't apply.
  - Classic games.
- Ladder-only uniques count as droppable. The answer lists them.
- Names are the tables' own spellings, because no string tables are read. Codes always work.
- Chests and other objects can only be given as a treasure class (`tc:Act 5 (H) Chest A`).
- `monster_stats` leaves out unique monsters' random modifiers and auras. Experience is the monster's value before the level penalty and the party split.
- For rares, `item_affixes` gives each affix's share of one pick, not its chance to be on the item. A rare picks 3 to 6 affixes in turn. Staff mods, automagic and sockets from the base are separate rolls and aren't listed.

**Using it in your own server**

The group lives in `d2mcp/tools_dropcalc.py`. `tools()` returns the four functions, ready to register:

```python
from d2mcp import tools_dropcalc
for fn in tools_dropcalc.tools():
    mcp.add_tool(fn)
```

The logic is in `dropcalc.py` (treasure classes and the quality roll), `dropcalc_data.py` (tables, monsters, areas), `dropcalc_monster.py`, `dropcalc_affix.py` and `dropcalc_hit.py` (the chance to hit). The tests in `tests/test_dropcalc.py` and `tests/test_hit.py` run on a tiny made-up table set, with every expected number worked out by hand.
