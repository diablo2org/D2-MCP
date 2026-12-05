"""
The rules modcheck.py's lint applies, as data: add a row to one of these tables to add a rule.

Where each comes from is noted beside it. "D2MOO" is github.com/ThePhrozenKeep/D2MOO (the 1.10f game code,
D2Common/src/DataTbls/*.cpp unless another file is named); "Fog" is the table reader in Fog.dll that every
table goes through (D2MOO declares it as DATATBLS_CompileTxt / FOG's bin-field reader; its behaviour here was
read from the 1.09d and 1.10 binaries); "vanilla" means it was checked against Blizzard's own tables of 1.09d,
1.10, 1.11b and 1.13c, which must lint clean.

Table and column names are lower case throughout.
"""

from __future__ import annotations

from .modcheck_schema import FIELDS

# ----------------------------------------------------------------------
# Version families
# ----------------------------------------------------------------------

OLD = "1.09"   # 1.07 to 1.09: fewer tables, numeric ids where 1.10 uses names
NEW = "1.10+"  # 1.10 to 1.14d: the layout in modcheck_schema.py

# Tables only 1.10 and later have: any of them in a set marks it as NEW when no `like` version says so.
NEW_ONLY_TABLES = ("skilldesc", "monstats2", "monprop", "monumod", "sets", "pettype", "events", "monai", "monlvl")

# The tables 1.09 reads with the same reader (the table names 1.09d's D2Common passes to its loader, plus the
# ones it passes through a variable: misc, gems, sounds and the unique-monster name lists). Files outside this
# list, such as Aiparms.txt and the classic TreasureClass.txt, aren't read by the game and Blizzard's copies of
# them are ragged, so they aren't checked.
OLD_TABLES: tuple[str, ...] = (
    "arena", "armor", "armtype", "automagic", "automap", "belts", "bodylocs", "books", "charstats", "chartemplate",
    "colors", "composit", "cubemain", "difficultylevels", "elemtypes", "experience", "gamble", "gems", "hiredesc",
    "hireling", "hitclass", "inventory", "itemratio", "itemstatcost", "itemtypes", "levels", "lowqualityitems",
    "lvlmaze", "lvlprest", "lvlsub", "lvltypes", "lvlwarp", "magicprefix", "magicsuffix", "misc", "missiles",
    "monitempercent", "monmode", "monstats", "montype", "objects", "objgroup", "objmode", "objtype", "overlay",
    "playerclass", "plrmode", "plrtype", "properties", "qualityitems", "rareprefix", "raresuffix", "runes",
    "setitems", "shrines", "skills", "sounds", "states", "storepage", "superuniques", "treasureclassex",
    "uniqueappellation", "uniqueitems", "uniqueprefix", "uniquesuffix", "uniquetitle", "weapons",
)

# ----------------------------------------------------------------------
# What a reference can point at
# ----------------------------------------------------------------------

# target -> (kind, ((table, column), ...)); a column written 'a|b' is whichever of the two the table has.
# kind "name": looked up ignoring case on the first 31 characters
# (Fog copies the name into a 32-byte buffer and folds its case before comparing). kind "code": a code of up to
# 4 characters, space padded, compared as bytes, so case matters (D2MOO DATATBLS_StringToCode + FOG_GetLinkIndex).
# Every table with a `key`/`keycode` column in the schema is a target under its own name; the ones below are
# built by hand in the game.
TARGETS: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    # ItemsTbls.cpp DATATBLS_LoadItemsTxt: one linker over weapons, armor and misc.
    "items": ("code", (("weapons", "code"), ("armor", "code"), ("misc", "code"))),
    # ItemsTbls.cpp: uniqueitems and setitems add each row's `index` to their own linkers after loading.
    "uniqueitems": ("name", (("uniqueitems", "index|name"),)),  # the column is called `name` in 1.09
    "setitems": ("name", (("setitems", "index"),)),
    # MonsterTbls.cpp DATATBLS_LoadTreasureClassExTxt: the `treasure class` column, plus the classes the game
    # makes itself from item types (see modcheck.py, _treasure_classes).
    "treasureclassex": ("name", (("treasureclassex", "treasure class"),)),
    "runes": ("name", (("runes", "name"),)),
    "weaponclass": ("code", (("weaponclass", "code"),)),
}
for _table, _kinds in FIELDS.items():
    for _kind in ("key", "keycode"):
        if _kind in _kinds and _table not in TARGETS:
            TARGETS[_table] = ("name" if _kind == "key" else "code", ((_table, _kinds[_kind].split("|")[0]),))

# Targets that are a fixed list in the code rather than a table.
LITERAL_TARGETS: dict[str, tuple[str, ...]] = {
    # SkillsTbls.cpp DATATBLS_LoadSkillsTxt fills pRangeLinker with these five codes.
    "skillrange": ("none", "h2h", "rng", "both", "loc"),
}

# The codes of the small fixed tables that 1.10 and later ship only compiled (.bin), used when a set has no
# .txt for them. They're the same in every version (1.09d still has the .txt files).
BUILTIN_KEYS: dict[str, tuple[str, ...]] = {
    "playerclass": ("ama", "sor", "nec", "pal", "bar", "dru", "ass"),
    "bodylocs": ("head", "neck", "tors", "rarm", "larm", "rrin", "lrin", "belt", "feet", "glov"),
    "storepage": ("armo", "weap", "mag", "misc"),
    "colors": ("whit", "lgry", "dgry", "blac", "lblu", "dblu", "cblu", "lred", "dred", "cred", "lgrn", "dgrn",
               "cgrn", "lyel", "dyel", "lgld", "dgld", "lpur", "dpur", "oran", "bwht"),
    "hitclass": ("hth", "1hss", "1hsl", "2hss", "2hsl", "1ht", "2ht", "club", "staf", "bow", "xbow", "claw", "over"),
    "hiredesc": ("farw", "carw", "comb", "def", "off", "fire", "cold", "ltng"),
}

# References the loader doesn't link itself (the cell is kept as a raw code and looked up when used), so they
# aren't in the schema: (table, columns joined with '|', target, where it's looked up).
EXTRA_REFS: tuple[tuple[str, str, str, str], ...] = (
    ("uniqueitems", "code", "items", "ItemsTbls.cpp: dwBaseItemCode is resolved with DATATBLS_GetItemRecordFromItemCode"),
    ("setitems", "item", "items", "ItemsTbls.cpp: szItemCode, as above"),
    ("gamble", "code", "items", "ItemsTbls.cpp DATATBLS_LoadGambleTxt asserts every code is an item"),
    ("weapons", "normcode|ubercode|ultracode", "items", "the normal/exceptional/elite forms of the item"),
    ("armor", "normcode|ubercode|ultracode", "items", "as weapons"),
    ("misc", "normcode|ubercode|ultracode", "items", "as weapons"),
    ("weapons", "nightmareupgrade|hellupgrade|tmogtype", "items", "vendor upgrades and transmogrify results"),
    ("armor", "nightmareupgrade|hellupgrade|tmogtype", "items", "as weapons"),
    ("misc", "nightmareupgrade|hellupgrade|tmogtype", "items", "as weapons"),
    ("charstats", "item1|item2|item3|item4|item5|item6|item7|item8|item9|item10", "items", "starting items"),
    ("books", "scrollspellcode|bookspellcode", "items", "the scroll and tome item of each book row"),
)

# Reference columns to leave alone: (table, column) -> why.
SKIP_REFS: dict[tuple[str, str], str] = {}

# The same for the OLD family only. On top of these, a reference cell that holds a plain number is left alone
# in the OLD family: 1.09 refers to skills, missiles, states and more by row number where 1.10 uses names
# (vanilla 1.09d: monstats' Skill1-5 and MissA/MissS/MissC/MissSQ, skills' State1-3, missiles' Skill are all
# numbers).
SKIP_REFS_OLD: dict[tuple[str, str], str] = {
    ("skills", "range"): "1.09's range column holds the words 'range' and 'none', not 1.10's range codes",
}

# Tables whose names may repeat in the OLD family: 1.09 reaches their rows by number, not by name, and vanilla
# 1.09d repeats a dozen missile names, two skill names and an overlay name.
OLD_NAMES_MAY_REPEAT: tuple[str, ...] = ("missiles", "skills", "overlay")

# Cell values that mean "nothing" in a reference column, by target ("*" = any target). From vanilla: Blizzard's
# own tables use these as placeholders and the game treats a failed lookup as no reference.
PLACEHOLDERS: dict[str, tuple[str, ...]] = {
    # by column name: the "no upgrade / no transmogrify" filler of weapons, armor and misc
    "nightmareupgrade": ("xxx",), "hellupgrade": ("xxx",), "tmogtype": ("xxx",),
    # charstats' unused starting-item slots
    **{f"item{n}": ("0",) for n in range(1, 11)},
}

# A reference cell that starts with this is switched off on purpose: Blizzard's tables comment values out this
# way ('*enr' in UniqueItems' prop columns, '*end*  do not remove' in monequip), and the lookup just fails.
COMMENT_PREFIX = "*"

# Vanilla's own dangling references and other oddities: (table, column, value in lower case) -> what it is.
# These are in Blizzard's files, so a mod that keeps them hasn't broken anything. Matched in every version.
VANILLA_ODDITIES: dict[tuple[str, str, str], str] = {
    ("missiles", "pclthitfunc", "*16"): "royalstrikechainlightning: a commented-out function number, 1.10 on",
    ("missiles", "psrvhitfunc", "*12"): "the same row",
    ("misc", "rarity", "999"): "more than the column's one byte holds; on rows that never spawn (1.09d on)",
    ("objects", "token", "nu0"): "the Dummy row's token is three characters where two are kept (1.09d on)",
    ("lvlmaze", "level", "#ref!"): "a spreadsheet error Blizzard left in 1.09d's 'Act 1 - Cave 1 Treasure' row",
    ("runes", "t1code1", "dmg-demons"): "Runeword106 (Plague, never enabled): the property is 'dmg-demon' (1.11b on)",
    ("runes", "t1code3", "life"): "Runeword110 (Principle, never enabled): the property is 'hp' (1.11b)",
    ("superuniques", "tc(h)", "fangskin (h)"): "no such treasure class in 1.11b on: Fangskin has no Hell drops of his own",
}

# Columns Blizzard's own header has twice: (table, column).
VANILLA_REPEATED_COLUMNS: tuple[tuple[str, str], ...] = (
    ("armor", "mindam"), ("armor", "maxdam"),  # armor.txt carries the pair again further right, 1.09d on
)

# Duplicate keys Blizzard ships: (table, key in lower case) -> what it is. "*" as the key excuses a whole table.
VANILLA_DUPLICATES: dict[tuple[str, str], str] = {
    ("monseq", "*"): "a sequence is several rows, one per frame, all carrying the sequence's name",
    ("monstats", "cr_lancer8"): "1.11b on has the row twice (hcIdx 617 and 723)",
}

# ----------------------------------------------------------------------
# Engine limits
# ----------------------------------------------------------------------

# (table, most rows the game takes, what happens past it, source). Rows are counted the way the game does:
# without the header and without 'Expansion' marker rows.
ROW_LIMITS: tuple[tuple[str, int, str, str], ...] = (
    ("itemstatcost", 511, "the game asserts (stops) at load",
     "D2MOO ItemsTbls.cpp DATATBLS_LoadItemStatCostTxt: D2_ASSERT(nItemStatCostTxtRecordCount <= MAX_STATS), MAX_STATS 511"),
    ("states", 255, "the game warns 'Exceeded maximum allowable number of states' at load",
     "D2MOO DataTbls.cpp DATATBLS_LoadStatesTxt: nStatesTxtRecordCount >= 256"),
    ("pettype", 255, "rows past 256 are cut off",
     "D2MOO DataTbls.cpp DATATBLS_LoadPetTypeTxt: nPetTypeTxtRecordCount >= 256"),
    ("monumod", 256, "rows past 256 are cut off",
     "D2MOO MonsterTbls.cpp DATATBLS_LoadMonUModTxt: 'monumod.txt exceeded %d entries', 256"),
    ("superuniques", 511, "rows past 512 are cut off",
     "D2MOO MonsterTbls.cpp DATATBLS_LoadSuperUniquesTxt: 'Cut off superuniques at %d entries', 512"),
    ("uniqueitems", 32766, "the game warns that the table exceeded its maximum",
     "D2MOO ItemsTbls.cpp DATATBLS_LoadUniqueItemsTxt: nUniqueItemsTxtRecordCount >= 32767"),
    ("sets", 32766, "the game warns that the table exceeded its maximum",
     "D2MOO ItemsTbls.cpp DATATBLS_LoadSetsTxt / SetItemsTxt: record count >= 32767"),
    ("setitems", 32766, "the game warns that the table exceeded its maximum", "as sets"),
    ("skills", 32766, "the game warns that the table exceeded its maximum",
     "D2MOO SkillsTbls.cpp DATATBLS_LoadSkills_SkillDescTxt: nSkillsTxtRecordCount >= 32767"),
    ("skilldesc", 32766, "the game warns that the table exceeded its maximum", "as skills"),
    ("monequip", 32766, "the game warns that the table exceeded its maximum",
     "D2MOO MonsterTbls.cpp DATATBLS_LoadMonEquipTxt: nMonEquipTxtRecordCount >= 32767"),
    ("treasureclassex", 65534, "the game asserts (stops) at load",
     "D2MOO MonsterTbls.cpp DATATBLS_LoadSomeMonsterTxts: D2_ASSERT(nTreasureClassEx < USHRT_MAX); the count also "
     "includes the classes made from item types, so the real room is smaller"),
)

# (table, column, lowest, highest, source): values outside are reported.
VALUE_RANGES: tuple[tuple[str, str, int, int, str], ...] = (
    ("missiles", "collidetype", 0, 8,
     "D2MOO MissilesTbls.cpp DATATBLS_LoadMissilesTxt: 'Range error ... CollideType ... between 0 and 8'"),
    ("superuniques", "hcidx", 0, 65,
     "D2MOO MonsterTbls.cpp DATATBLS_LoadSuperUniquesTxt: 'Invalid hcIdx (%d) -- value must be between 0 and 65'"),
)

# Most set items one set can have: D2MOO ItemsTbls.cpp DATATBLS_LoadSetItemsTxt, 'Error: too many items in set'
# once pSetsTxt[nSetId].nSetItems reaches 6.
MAX_SET_ITEMS = 6

# Bytes a number column can hold, by schema kind: the reader stores the parsed number truncated to the field's
# size (Fog, the numeric case of the field switch: *(char*) / *(short*) / *(int*) = value).
# A `bit` column is set by any number but 0, so it has no range. The widths are 1.10's: not applied to OLD.
NUMBER_RANGES = {"n1": (-128, 255), "n2": (-32768, 65535), "n4": (-(2**31), 2**32 - 1), "bit": None}
