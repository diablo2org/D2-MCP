## Drop calculator (`dropcalc` group)

Exact drop chances, monster stats and affix odds, worked out from a version's own data tables: any vanilla patch or mod you've imported (see [Data tables](../README.md#data-tables)). Nothing is simulated. The chance of "at least one per kill" is computed exactly over the treasure class tree, including the limit of 6 items per kill.

**Tools**

- `drop_chances(source, difficulty="hell", players=1, party=1, mf=0, item=None, quality=None, version=None, quest=False, limit=15, monster_type="normal", area=None, mlvl=None)`: a kill's chance to drop an item (base, base at one quality, a unique or a set item), or the most likely drops. The source is a monster (MonStats Id or name), a super unique, or a treasure class written as `tc:<name>`.
- `monster_stats(monster, difficulty="hell", players=1, area=None, version=None, ladder=True)`: level, life, defence, damage and attack rating, experience, resistances and immunities, for a normal monster, champion, unique and minion.
- `item_affixes(item, ilvl, quality="magic", version=None, limit=40)`: the prefixes and suffixes a base item can roll at an item level. For magic items, each affix's chance to be on the item. For rares, the pool and each affix's share of one pick.

Every answer names the version it's for, and the notes say what was assumed.

**What it needs**

One full table set per version, imported with `python -m d2mcp.tables import`. A version that came from a patch MPQ holding only changed tables won't have everything. The calculator then says which table is missing and which versions have it. Import a folder that has the complete `data/global/excel` set instead.

| Tool | Tables |
|---|---|
| `drop_chances` | TreasureClassEx, MonStats, ItemTypes, weapons, armor, misc, UniqueItems, SetItems, ItemRatio, Levels; Sets and SuperUniques when present |
| `monster_stats` | MonStats, MonLvl, Levels; MonUMod and DifficultyLevels when present |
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

The group lives in `d2mcp/tools_dropcalc.py`. `tools()` returns the three functions, ready to register:

```python
from d2mcp import tools_dropcalc
for fn in tools_dropcalc.tools():
    mcp.add_tool(fn)
```

The logic is in `dropcalc.py` (treasure classes and the quality roll), `dropcalc_data.py` (tables, monsters, areas), `dropcalc_monster.py` and `dropcalc_affix.py`. The tests in `tests/test_dropcalc.py` run on a tiny made-up table set, with every expected number worked out by hand.
