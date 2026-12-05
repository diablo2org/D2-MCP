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
- `bin_table_info`: record count and record size of a compiled `.bin` table, loose or inside an MPQ.
- `read_bin_table`: the records of a compiled `.bin` table field by field (numbers, bits, text, codes, links to other
  tables' rows), using the 1.14d field layouts of [d2-114d-codex](https://github.com/Nugwa628/d2-114d-codex); or the
  table's layout itself. Pick records by number or by key code (`hax` in `weapons.bin`), and columns by name.

### Data

Every tool works on paths you pass it: your game folder's `d2data.mpq`, `d2exp.mpq`, `patch_d2.mpq`, a mod's MPQ or
folder, or files you extracted. Nothing is downloaded and nothing is stored under the data folder.

`read_bin_table` also needs the field layouts, read from a clone of d2-114d-codex in the data folder (`git pull`
there to update):

```bash
git clone https://github.com/Nugwa628/d2-114d-codex data/repos/d2-114d-codex
```

It reads `specs/data/tables.tsv` (each table's `.txt` and `.bin` names, record size, key column) and
`specs/data/fields.tsv` (each column's type, length, offset and linked table). Without the clone it says it isn't set
up; the other tools need nothing.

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
- `bin_table_info` reports the header only, for a file of any version.
- `read_bin_table` decodes 1.14d files only. A file is refused unless its count times the 1.14d record size is
  exactly the bytes after the count; a file from another version that happens to have the same record size would
  still decode wrongly, so say where the file comes from. The `*code.bin` files (compiled formulas) aren't record
  tables and are refused.
- In `read_bin_table`: a link to a table keyed by a code (item types, items, body locations) shows the linked
  code, read from that table's `.bin` beside the file or in the same MPQ folder; a link to a table keyed by a name
  (skills, monsters, states) shows only the index, since a `.bin` keeps no names. String ids are numbers (look them
  up with `read_strings`; 5382 is the game's "no string" id and is left out like 0). Formula fields are offsets
  into the `*code.bin` buffer, not decoded. For a field a table-specific callback writes (cubemain's inputs and
  outputs, monstats' skill modes, monstats2's composite choices, monpreset's `Place`), the layout gives a slot
  number rather than an offset; the tool shows the parts of that slot the codex's `specs/data/callbacks.md` names
  (flags, item index, quantity, choice indexes...) as stored, and nothing for a callback it doesn't describe.
- The layouts don't record whether an integer is signed, so a 2- or 4-byte value in the top half of its range also
  shows its signed reading (`65531 (-5 if signed)`); property parameters are read as signed. Values are as stored,
  before the fix-ups the game applies after loading. Files over 32 MB are refused, and a long reply stops at a
  record boundary and says where to carry on.
- Everything returned is whatever is in the files you point at: say which game version, patch or mod they come
  from.

### Credits

The Huffman and ADPCM codecs are ported from [StormLib](https://github.com/ladislav-zezula/StormLib)
(Ladislav Zezula, MIT licence); the PKWARE DCL code tables come from `blast` in zlib's `contrib/blast`
(Mark Adler, zlib licence). The full notices are in `d2mcp/archives_codecs.py`.

The `.bin` field layouts come from [d2-114d-codex](https://github.com/Nugwa628/d2-114d-codex) by Nugwa628 (specs
under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)): read at runtime from your clone, not copied into
this package; the decoding rules are adapted from its `specs/data/loading.md` and `field-types.md`. The codex builds
on Legbreak's [Iblis Codex](https://github.com/CaptainLegbreak/Iblis-Codex) (MIT), the 1.14d reconstruction it
starts from.
