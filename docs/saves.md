### Character saves (`saves`)

Read a character save (`.d2s`) on your own disk and say what's in it. The file is only read, never written.

| Tool | What it does |
| --- | --- |
| `inspect_save` | Header (version, size, checksum checked), name, class, level, hardcore, expansion, ladder and died flags, acts completed and where the character last was, the mercenary, the stats section, points in each class skill, and the items. |

The tool reads a local path, so it's a separate group (`d2mcp.tools_saves.tools()`) that a hosted deployment can
leave out. The reading itself is in `d2mcp/saves.py`, usable from Python:

```python
from d2mcp import saves
t, _ = saves.find_tables("1.13c", "legacy")       # or None for no tables
s = saves.read_save(open("Tester.d2s", "rb").read(), t)
s.checksum_ok, s.stats, s.skills, s.lists[0].items
```

#### What it reads

| Save | Version | Read |
| --- | --- | --- |
| Legacy (layout from 1.14d) | 96 | everything: header, stats, skills, the player's items with what's socketed in them, the corpse, the mercenary's items, the Iron Golem's item |
| Resurrected | 105 | header (the flags word raw, with only hardcore 0x4 and has-died 0x8 named), stats, skills, and how many items the player list holds |
| Any other version | | signature, size and checksum |
| D2RLoader's extended format (bytes 6-7 read `RD`) | | signature, size and checksum, and that it's the extended format |

This reader doesn't decode Resurrected's item records, so for version 105 it stops at the item count and says so.
Its header is 403 bytes instead of 335, with the name at 0x12B, status at 0x14, class at 0x18, level at 0x1B and
the mercenary at 0x9F; the sections follow in the same order as Legacy's. Other versions are left alone: their
layouts aren't documented in the sources used here.

Per item: base name and code, where it is (inventory, cube or stash cell, body slot, belt slot, socket, cursor),
simple (compact) or full, quality, item level, ethereal, identified, sockets and the items in them, runeword,
personalized name, ear, quantity, gold, defence and durability. With `item_detail` it adds every property as
stat name=value (the value as saved, less Save Add), the set bonus and runeword lists, the affix ids and the set
or unique row. Affix ids and the runeword field are shown as stored, not as names.

The checksum is the game's: over every byte, `s = rotl32(s, 1) + byte`, with the checksum field at 0x0C taken as
zero. A wrong checksum or size field is reported (the game refuses such a save) and the rest is read anyway.

#### Data it needs

- **The save file**, given by path.
- **A table set**, imported with `python -m d2mcp.tables import <version> <folder, zip or mpq>` (see the README),
  passed as `version`. Left out, the default Legacy set (or `d2r` for a Resurrected save) is used when loaded.
  The widths come from it:
  - the stats section from `itemstatcost.txt`'s `CSvBits`, `CSvParam` and `CSvSigned`;
  - item properties from `Save Bits`, `Save Add` and `Save Param Bits`;
  - items also need `weapons.txt`, `armor.txt`, `misc.txt` and `itemtypes.txt`; class skill names come from
    `skills.txt` (and `playerclass.txt` when present), mercenary types from `hireling.txt`, unique and set names
    from `uniqueitems.txt` and `setitems.txt`.

  A mod's save must be read with the mod's own tables: a mod that changes a width in `itemstatcost.txt` writes
  saves the vanilla tables can't read, and the reply says which stat didn't fit.
- **Without a table set**, the stats section is read with the vanilla widths measured on 1.14d's
  `itemstatcost.txt` (strength to stat points 10 bits, new skills 8, life, mana and stamina 21, level 7,
  experience 32, gold 25), skill ids assume vanilla `skills.txt`, and items are only counted. Other versions'
  widths aren't vouched for: give their tables.

Life, mana and stamina are kept in 1/256 points; the reply shows them in points, with the stored value when it
has a fraction.

#### Sources

Ported to Python from these, with thanks:

- *Spec: Formats — Character save (.d2s, version 0x60)* (`specs/formats/d2s.md`) and *Spec: Items — Item bit
  stream* (`specs/items/bitstream.md`) by Nugwa, in [Nugwa628/d2-114d-codex](https://github.com/Nugwa628/d2-114d-codex),
  licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); adapted (rewritten as code, and the
  recorded item vectors B1-B10 used as test fixtures). The codex builds on Legbreak's
  [Iblis Codex](https://github.com/CaptainLegbreak/Iblis-Codex) (MIT), the 1.14d reconstruction it starts from.
- [Nugwa628/114d-automated-test-suite](https://github.com/Nugwa628/114d-automated-test-suite),
  *tools/d2s_check.py* (MIT): the save checker this reader follows section by section.
- [Nugwa628/d2rAI-toolkit](https://github.com/Nugwa628/d2rAI-toolkit), *modkit/saves.py*,
  *knowledge/saves.md* and *knowledge/item-format.md* (MIT): Resurrected's version 105 header, the hardcore and
  died bits, and the extended-format marker.
- [Nugwa628/d2gamma](https://github.com/Nugwa628/d2gamma), *crates/d2-formats/src/d2s.rs* (MIT): status bits and
  section constants.

#### Limits

- Resurrected item records aren't decoded (above). Nor are the quest, waypoint and NPC sections: their markers
  are checked, their contents not reported.
- Set items' lists are read one per set bit of the item's 5-bit mask; on a runeword item every slot below the
  highest bit has a terminator, then comes the runeword list (as the 1.14d writer lays them out).
- The tests use saves made up in the test, not real saves, plus the codex's ten recorded 1.14d item streams
  (read in the form the game sends to a client: the same record without the save-only fields).
