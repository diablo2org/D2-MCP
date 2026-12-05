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
| Legacy 1.10 to 1.14d | 96 | everything: header, stats, skills, the player's items with what's socketed in them, the corpse, the mercenary's items, the Iron Golem's item |
| Resurrected before 3.0 | 97 to 99 | header, stats, skills, and how many items the player list holds |
| Resurrected 3.0 on (Reign of the Warlock) | 105 | the same |
| Legacy 1.09 and older, other Resurrected versions | below 96, 100 to 104 | signature, size and checksum |
| D2RLoader's extended format (bytes 6-7 read `RD`) | | signature, size and checksum, and that it's the extended format |

Resurrected's item records store each item's code Huffman-coded, with a tree that none of the sources used here
publishes, so they aren't decoded; the reply says so rather than guessing. Resurrected moved the header fields
(status 0x14, class 0x18, level 0x1B, mercenary 0x9F) and keeps the name at 0x12B in version 105, whose header is
403 bytes instead of 335. The version 97-99 name offset (0x10B) is taken from public format notes and hasn't been
checked on a real save here.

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
- **Without a table set**, the stats section is read with the vanilla widths (strength to stat points 10 bits,
  new skills 8, life, mana and stamina 21, level 7, experience 32, gold 25), skill ids assume vanilla
  `skills.txt`, and items are only counted.

Life, mana and stamina are kept in 1/256 points; the reply shows them in points, with the stored value when it
has a fraction.

#### Sources

Ported to Python from these, with thanks:

- [Nugwa628/d2-114d-codex](https://github.com/Nugwa628/d2-114d-codex), *specs/formats/d2s.md* and
  *specs/items/bitstream.md* (CC BY 4.0, adapted): the 1.14d header, checksum, sections, stats section and save
  item record. The codex builds on Legbreak's [Iblis Codex](https://github.com/CaptainLegbreak/Iblis-Codex) (MIT).
- [Nugwa628/114d-automated-test-suite](https://github.com/Nugwa628/114d-automated-test-suite),
  *tools/d2s_check.py* (MIT): the save checker this reader follows section by section.
- [Nugwa628/d2rAI-toolkit](https://github.com/Nugwa628/d2rAI-toolkit), *modkit/saves.py*,
  *knowledge/saves.md* and *knowledge/item-format.md* (MIT): Resurrected's header and version 105 offsets, and the
  extended-format marker.
- [Nugwa628/d2gamma](https://github.com/Nugwa628/d2gamma), *crates/d2-formats/src/d2s.rs* (MIT): status bits and
  section constants.

#### Limits

- Resurrected item records aren't decoded (above). Nor are the quest, waypoint and NPC sections: their markers
  are checked, their contents not reported.
- Set items' bonus lists are read one per set bit of the item's 5-bit mask.
- The tests use saves made up in the test, not real saves; the layout was checked against real 1.14d saves by the
  sources above.
