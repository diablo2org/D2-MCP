**Breakpoints** (cast, hit recovery, block and attack speed frames, from your own game's animation data)

- `frame_breakpoints`: the faster cast rate, faster hit recovery or faster block rate table for a class (one per group of weapon classes that share an animation), a shape-shifted Druid, a mercenary or any monster; FCR adds the Lightning-type sequence casts, FBR adds Holy Shield.
- `attack_speed`: frames per attack for a class, weapon and skill, with the IAS breakpoints: normal attacks, throws, kicks, skills that follow attack speed (Smite, Bash...), the rewinding multi-hit skills (Zeal, Fury, Fend, Strafe, Dragon Talon) hit by hit, the sequences (Jab, Frenzy, Double Swing, Double Throw, Dragon Claw), Whirlwind, shape-shifted attacks, and mercenaries' and monsters' attacks.

Every number is computed from the game's own data, not from built-in tables: the animation table `data\global\animdata.d2` (frames and base speed of each animation, and its action frames) plus `weapons.txt`, `skills.txt`, `states.txt`, `monstats.txt`, `monstats2.txt`, `monseq.txt` and `hireling.txt` of the same version. A mod with changed animations or tables gets its own answers once its files are imported.

**What it needs.** Both halves come from your own game; nothing is shipped or downloaded.

```sh
# the .txt tables, if they aren't imported yet (see the game data section)
python -m d2mcp.tables import 1.13c /path/to/tables-or-mpq
# animdata.d2: the file itself, or an MPQ holding it (LoD: d2exp.mpq, or a patch MPQ that replaces it)
python -m d2mcp.breakpoints import 1.13c /path/to/d2exp.mpq
```

The second command writes `<data dir>/animdata/<version>.json`. Use the same version name for both. The tools take `version`; it can be left out when only one version has animation data. Without the data they answer with these instructions.

The group is `d2mcp.tools_breakpoints.tools()`. Logic and the import command are in `d2mcp/breakpoints.py`, usable from Python:

```python
from d2mcp import breakpoints as bp
game = bp.open_game("1.13c")              # a Game, or a message saying what to set up
bp.stat_breakpoints(game, "fcr", "sorceress")
bp.attack(game, "barbarian", "Phase Blade", "Whirlwind", weapon_ias=40)
```

**How it computes.** An animation advances its speed (256 = one frame a tick, 25 ticks a second) times the rate each tick. Item stats go through diminishing returns (120 × x / (120 + x)); the rate is 100 + eFCR (at most 175) for casting, 50 + eFHR for hit recovery, 50 + eFBR (100 + eFBR with Holy Shield) for blocking, and 100 + eIAS + skill IAS − weapon speed (15 to 175, 30 less for a player's sequence) for attacks. Multi-hit skills are timed by the server's rewind after each hit; Whirlwind by the weapon's own speed and the IAS on the weapon only (looked up by the item's own weapon class, so two-handed swords count as one-handed there); shape-shifted attacks by the wereform base speed taken from the form's neutral animation and the weapon.

**Limits.**

- `ias` is the total from gear including the weapon; give the weapon's own part as `weapon_ias`, which matters for Whirlwind and for shape-shifted players. Skill and aura IAS (Fanaticism, Frenzy, Burst of Speed, the wereform skills) goes in `skill_ias`.
- Not modelled: Whirlwind with two weapons or while shape-shifted, sequences while shape-shifted, player sequences other than Jab, Impale, Double Swing/Frenzy, Lightning/Chain Lightning, Double Throw and the claw sequences; casting delays (cooldowns), which are separate from the cast animation.
- The player sequences' lengths and attack frames are built into the game, not read from a file: the ones above are included as constants and are right for vanilla; a mod that changes them in its binaries won't be reflected.
- Checked against the well-known vanilla 1.13 tables for cast, hit recovery and block rates and for Whirlwind and Zeal; the shape-shifted, sequence and mercenary attack tables have not all been checked against published tables.
