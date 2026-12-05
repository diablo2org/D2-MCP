### Functions across versions (`internals`)

Follow one function of Blizzard's binaries from one game version to another: give it by address, export
ordinal, Ghidra name or a name from the D2MOO / Redivivus source clones, and get its address in each other
version you indexed, with a confidence and the evidence for it.

| Tool | What it does |
| --- | --- |
| `function_across_versions` | A function's counterparts in other versions, each with a confidence (exact, strong, weak) and the evidence. |
| `function_fingerprint` | What the index recorded for one function: names, export ordinals, length, strings, constants, calls. |
| `function_index_status` | Which versions are indexed, how many functions, and how many names were joined from source clones. |

These tools read local files you point them at, so they're a separate group (`d2mcp.tools_internals.tools()`)
that a hosted deployment can leave out.

#### Data it needs

- **Your own Ghidra output**, the same folder the decomp tools read (`DECOMP_DIR`): one subfolder per version
  (`1.10`, `1.13c`, `1.14d`...), each holding `<binary>.c` with every function headed
  `/* ==== <addr> <name> ==== */`. Nothing is shipped or fetched.
- **Optional: the game binaries** the dumps were made from, laid out the same way (`<version>/<binary>`). With
  them, strings Ghidra shortened to 32-character labels are read in full, export ordinals come from the PE export
  table, and imported ordinals are tied to the DLL they come from. Without them, ordinals are taken only from the
  export comments Ghidra writes into exported functions, which often means none.
- **Optional: source clones** in the data folder (`d2moo_repo`, `redivivus_repo`, the same clones the code tools
  use). Their address comments, `.def` files and `.cpp.map` files give the functions readable names, and you can
  look a function up by those names.

#### Set up

```sh
export D2MCP_DATA_DIR=/path/to/data      # the index goes to $D2MCP_DATA_DIR/internals/index.sqlite
python -m d2mcp.internals build --decomp /path/to/ghidra-output [--bins /path/to/binaries] [--versions 1.10,1.13c,1.14d]
python -m d2mcp.internals names          # re-read names from the source clones only (build does this too)
python -m d2mcp.internals status
```

`--decomp` defaults to `DECOMP_DIR`, `--bins` to `D2MCP_BINS_DIR`. `--versions` re-indexes only those versions
and keeps the rest. As a guide, three versions (about 50,000 functions) index in about 20 seconds into a 15 MB
file using under 100 MB of memory. Matching a pair of versions happens on the first lookup between them, takes
one to a few seconds, and is cached in the index; rebuilding a version clears its cached matches.

#### How matching works, and its limits

Matching is deliberately cautious, because a wrong address costs a modder far more than a missing one. Each
rule needs evidence that points at exactly one function on each side; anything contradictory is dropped.

- **exact**: the same export ordinal in the same DLL, used only where that DLL's ordinals are checked stable
  between the two versions against the strong matches (Blizzard renumbered every export of some DLLs in some
  patches, e.g. D2Common between 1.10 and 1.13c, so ordinals are often not used at all).
- **strong**: strings or distinctive constants that occur in only this function in each version, with the two
  functions also agreeing on their other strings, length and number of calls; or identical decompiled code (12
  lines or more) once addresses, labels and local names are taken out, found once in each version.
- **weak**: structure only. Two matched functions call the same number of functions in the same order, so their
  unmatched callees pair up by position. Check these before relying on them.

Limits:

- Most functions get no match. Small functions, and functions without strings or unusual constants whose code
  changed between versions, have nothing to tell them apart. "No counterpart found" means not enough evidence,
  not that the function was removed. As a rough guide, between 1.10 and 1.14d about 7% of 1.10's functions are
  matched; between 1.10 and 1.13c about 15%.
- 1.14b and later have the DLLs merged into Game.exe. Matching to or from those versions pools every binary and
  can't use export ordinals.
- Results are directional and computed per pair; a lookup from A to B may find what B to A doesn't.
- An export can be a thunk in one version and the function itself in another; the exact rule then gives the
  thunk on one side.
- Names from the source clones are joined by address and ordinal as the clones record them. Different clones
  name the same function differently, and a clone's address comment can be wrong.
