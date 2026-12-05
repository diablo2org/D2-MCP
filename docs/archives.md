## Archives

**Archives** (the game's MPQ archives and string files on your own disk)

- `mpq_list`: what's inside an MPQ: header facts, counts by file type, then members with size, packed size and storage.
- `mpq_read`: one member: text members (the `.txt` tables, lists) as text in pages, binary ones as a summary and a hex dump.
- `mpq_extract`: write one member, or every member matching a pattern, into a folder, keeping the folder structure.
- `mpq_create`: pack a folder into a new MPQ (format version 1), then read it back and compare every member.
- `read_strings`: look up a string by key or number, or search text, in `string.tbl`, `expansionstring.tbl`,
  `patchstring.tbl` (loose, in a folder or a mod folder, or inside MPQs) or in Resurrected's JSON string files;
  says which file the game takes a key from and which files it overrides.
- `tbl_to_json`: turn a `.tbl` into editable JSON, one string per line.
- `json_to_tbl`: build a `.tbl` from that JSON (or a plain list of `{"key", "text"}`), with the hash table and CRC
  the game checks, and read it back before writing.
- `check_strings`: check a mod's Resurrected string files (`data/local/lng/strings/*.json`) against the game's own for
  what crashes the game or breaks its text: printf placeholders that differ from the game's string of the same key,
  new ids that collide with another string's low 16 bits, missing or empty languages, colour codes cut short. Ends
  with the next free id.
- `bin_table_info`: record count and record size of a compiled `.bin` table, loose or inside an MPQ.

### Data

None to set up. Every tool works on paths you pass it: your game folder's `d2data.mpq`, `d2exp.mpq`, `patch_d2.mpq`,
a mod's MPQ or folder, or files you extracted. Nothing is downloaded and nothing is stored under the data folder.

Because these tools read and write local paths, they are their own group. Register them on a local stdio server
only; a hosted server should leave them out:

```python
from d2mcp import tools_archives

for f in tools_archives.tools():
    mcp.add_tool(f)
```

No extra dependencies: the codecs (PKWARE DCL, zlib, bzip2, the format's Huffman and ADPCM) are in the standard
library or written in Python here.

### What it reads and writes

- MPQ format version 1, the Diablo II era archive (32-byte header): stored, imploded and multi-compressed members
  (zlib, bzip2, PKWARE, Huffman, ADPCM mono and stereo), encrypted or not (with or without the position-adjusted
  key), in sectors or as a single unit, with or without sector checksums (present, not verified).
- Member names come from the archive's own `(listfile)`. An archive without one lists its members as
  `FileNNNNNNNN.xxx` (the block number), readable by that name; pass `listfile=` a text file of names to name
  them. An encrypted member without a known name is still read when its key can be recovered from its sector table.
- `mpq_create` writes a new archive with zlib (default), bzip2, PKWARE, the older whole-file implode flag, or no
  compression, plus a `(listfile)`.
- `.tbl` string tables: the index, hash table and CRC-16 are rebuilt as the game's own files lay them out, so a
  table converted to JSON and back unchanged is the same file byte for byte.

### Checking a mod's strings

`check_strings(mod, vanilla)` takes the mod's `data/local/lng/strings` folder, a mod folder holding `data/local/lng`
(its `strings` and `strings-legacy` are both read, and a file in `strings-legacy` is compared with the game's
`strings-legacy` file of that name), or `.json` files, and the game's own the same way, extracted from your install.
The check is only as complete as the game files you give, so give them all. A `next_string_id.txt` beside the game's
`strings` folder (or in `data/local/lng` above a `.json` file) starts the search for a free id.

Findings are errors, warnings and notes. An **error** is something the notes this tool rests on say crashes, loses
records or collides; a **warning** is probably unintended; a **note** is for information. Anything marked
*heuristic* is this tool's judgement, not from those notes.

- **missing-keys** (error): a mod's file replaces the game's whole file of that name, so a key the game's file has
  and the mod's lacks shows as its key in game. Grouped per file, with the first few keys.
- **placeholders** (error): the game formats some strings itself (`%d`, `%s`, `%+d`, `%1$s`, `%*d`, and `%%` for a
  literal percent sign, which takes no argument), so an override must keep the game's placeholders in the game's
  order; if the game formats the key itself, a changed `%s` count reads a missing argument and crashes it. The
  string is compared with the game's string of the same key and language; a positional `%2$d` is compared by its
  position, and a `*` width or precision takes an argument of its own. The conversions are `s d i u o x X c f e E g
  G a p n` (the notes name `%d %s %+d %%`; the rest are *heuristic*). A bare `%` followed by a space and a
  conversion letter (`50% off`) reads as a placeholder, as printf would. Only keys the game has can be compared: a
  new key's placeholders, and the ones the engine fills in for it, aren't checked.
- **placeholders-mixed** (warning, *heuristic*): a string that has both positional (`%1$s`) and plain (`%s`)
  placeholders, when the game's string doesn't.
- **ids**: the game matches ids by their low 16 bits. A new key, or an override whose id changed, whose id has the
  low 16 bits of a game string or of another string of the mod, is an error (an id of 4 x 65536 + 45 answers for
  string 45); an id above 65,535 that collides with nothing is a warning; a key with different ids in different files
  is a warning (use one id for a key in `strings/` and `strings-legacy/`). An override whose id differs from the
  game's is a warning (*heuristic*). Ids that aren't whole numbers are errors.
- **languages**: strings missing a language field the mod's files carry (grouped per file); strings changed in enUS
  that keep the game's text in another language (the notes say to fill every language you support with your text, or
  non-English clients show vanilla text that contradicts the mod); languages the game's files have and none of the
  mod's strings do (a note); empty values when the game's isn't empty, and values that aren't text. The 13 fields are
  `enUS`, `zhTW`, `deDE`, `esES`, `frFR`, `itIT`, `koKR`, `plPL`, `esMX`, `jaJP`, `ptBR`, `ruRU`, `zhCN`.
- **duplicate-key** (note): a key more often in a mod file than in the game's file of that name. The game has
  duplicates of its own; the notes say not to add more.
- **colour-code** (note, *heuristic*, not from the sources): a U+00FF not followed by `c` and a colour character, a
  code cut short. The shape of the code is as `archives_tbl` describes it; which colour characters are valid isn't
  checked.
- **escape** (note, *heuristic*, not from the sources): the string, once the JSON is read, holds a backslash followed
  by `n`, `r`, `t`, `u`, `"`, `\` or `/`. That comes from a doubled backslash in the file (`\\n`) and shows as typed;
  a single one (`\n` in the JSON) is the line break.
- **Next free id**: counted up from `next_string_id.txt` when there is one (else one above the highest id below
  65,536 in the game files given), skipping every low 16 bits in use in the game's files and in the mod, and staying
  below 65,536.

Keys are matched ignoring case. That is the convention of the toolkit the rules come from; it hasn't been verified
against the game, so a key that differs from the game's only by case is treated as the same key. A string the mod
leaves exactly as the game has it isn't judged. A file that isn't valid JSON stops the run with its parse error, for
the mod or for the game's.

The rules are from [Nugwa628/d2rAI-toolkit](https://github.com/Nugwa628/d2rAI-toolkit) (MIT licence), `modkit/strings.py`
and `knowledge/strings.md`, observed on D2R build 93847; this tool does not read them from the game. The code is
written here, not copied.

### Limits

- Not read: MPQ format version 2 and later (later Blizzard games), LZMA and sparse compression, patch files,
  Resurrected's CASC storage (point `read_strings` at extracted JSON instead). Signatures and sector checksums are
  not verified.
- `mpq_create` only makes a new archive; it can't add to or change an existing one. Member names must fit Latin-1.
  Archives it writes are checked with this package's reader only, not loaded by the game.
- `.tbl` files built by `json_to_tbl` are checked by reading them back, not loaded by the game. A table holds at
  most 65,535 strings; a key repeated in one file is found at its first entry.
- Unpacking is pure Python: big extractions are slow, so `mpq_extract` stops after about 100 seconds (or its file
  limit) and says how to carry on.
- `check_strings` doesn't run the game, and finds only what the rules above describe: no findings means those checks
  passed. Entries without a `Key` aren't read (as `read_strings`). Classic `.tbl` tables aren't checked.
- `bin_table_info` reports the header only; the fields of a record aren't decoded.
- Everything returned is whatever is in the files you point at: say which game version, patch or mod they come
  from.

### Credits

The Huffman and ADPCM codecs are ported from [StormLib](https://github.com/ladislav-zezula/StormLib)
(Ladislav Zezula, MIT licence); the PKWARE DCL code tables come from `blast` in zlib's `contrib/blast`
(Mark Adler, zlib licence). The full notices are in `d2mcp/archives_codecs.py`.
