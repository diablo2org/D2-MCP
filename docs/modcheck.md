## Mod check

**Mod check** (a mod's `.txt` tables against vanilla: what it changes, what in it is broken)

- `mod_changes`: what a mod's tables change from a vanilla version: one line per table that differs, or with `file`, one table's changed, added and removed rows, cell by cell.
- `lint_tables`: what is broken in a set of Legacy tables (1.09 to 1.14d): references to rows that don't exist, treasure class and cube recipe mistakes, duplicate keys, ragged rows, text in number columns, values too big for their column, engine limits, misspelt or missing columns.

Both take the mod as a folder on your machine (its `data/global/excel`, or a folder holding it) or as a table version you imported. Because they read local paths, they're a group of their own: a hosted server can leave them out.

```python
from d2mcp import tools_modcheck
for f in tools_modcheck.tools():
    mcp.add_tool(f)
```

### Data it needs

The vanilla tables of the version the mod is built on, imported as described in [Data tables](../README.md#data-tables), e.g.

```bash
D2MCP_DATA_DIR=/path/to/data .venv/bin/python -m d2mcp.tables import 1.13c /path/to/patch_d2.mpq
```

Load them before serving (`d2mcp.gamedata.gamedata.load()`; `python -m d2mcp` does it). Without them `mod_changes` has nothing to compare with and `lint_tables` can't check references into tables the mod doesn't ship; both say so and how to import.

Pass the vanilla version as `like` to `lint_tables` whenever you can. It picks the rule set (1.09 or 1.10+), stands in for the tables the mod doesn't ship, and turns on the column and `Expansion` row comparisons.

### How it works

- Rows are matched by each table's key column (`code`, `name`, `index`, `skill`, `Id`...), never by position. A blank cell and `0` count as the same.
- The lint rules are data. `modcheck_schema.py` holds the column layout of the 1.10 loader: which columns the game reads, and as what (a reference, a number of 1, 2 or 4 bytes, text of N characters). It was written from D2MOO's `DATATBLS_Load*Txt` field lists (MIT). `modcheck_rules.py` holds what references point at, engine limits, and the handful of oddities in Blizzard's own tables. Add a row there to add a rule.
- Treasure classes, cube inputs and outputs, and property parameters have parsers of their own in `modcheck.py`, following how the game reads them: treasure classes are read top to bottom, and picks stop at the first empty item.
- Vanilla 1.09d, 1.10, 1.11b and 1.13c lint clean against themselves. The tests check that each seeded mistake is found and nothing else is.

### Output and limits

- Each finding gives severity, check, file, line number (the header is line 1), the row's name, the column, the value and why. Errors are values the game can't use as written, warnings are probably unintended, notes are for information.
- Findings are capped by `limit` (default 150), shared across files. Repeats of one finding (same file, column, value and reason) are counted, not listed. When 25 or more references into one table fail, one line names that table as the likely cause (rows renamed or removed, a misspelt key column). Counts per check and per file are always complete.
- Both tools cap their output at about 40 KB. `mod_changes` lists at most `limit` rows per kind (default 40, up to 500).
- A partially imported base version (some tables shipped only as patch deltas that aren't decoded) lists those tables as not comparable and names the full version to compare them against instead.
- Resurrected's tables are not linted: the rules describe Legacy. `mod_changes` works on them.
- Not checked: formulas (`calc` columns), string keys (`.tbl`), animation, map (`.ds1`/`.dt1`) and palette files, game balance, and columns that patches after 1.10 added (they're compared by name against `like`, not checked for content). The parsers for skill modes, composit tokens and monster placement aren't written yet, so those cells aren't checked. No findings means these checks passed, not that the mod works.
