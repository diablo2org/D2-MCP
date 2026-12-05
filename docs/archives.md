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
- `bin_table_info` reports the header only; the fields of a record aren't decoded.
- Everything returned is whatever is in the files you point at: say which game version, patch or mod they come
  from.

### Credits

The Huffman and ADPCM codecs are ported from [StormLib](https://github.com/ladislav-zezula/StormLib)
(Ladislav Zezula, MIT licence); the PKWARE DCL code tables come from `blast` in zlib's `contrib/blast`
(Mark Adler, zlib licence). The full notices are in `d2mcp/archives_codecs.py`.
