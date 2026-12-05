# Ghidra export for the decompiled-binaries tools

`ExportForD2MCP.java` is a Ghidra script (Ghidra 11 or 12, Java) that writes a program's decompiled C in the layout the `decomp_search`, `decomp_function` and `function_*` tools read from `DECOMP_DIR`. You run it on your own game files; nothing here ships or fetches any Blizzard data.

It is adapted from `tools/ghidra/ExportDecompiled.java` in [Nugwa628/d2-114d-codex](https://github.com/Nugwa628/d2-114d-codex) (MIT, Copyright (c) 2026 Nugwa). The d2-114d-codex research builds on Legbreak's Iblis Codex (https://github.com/CaptainLegbreak/Iblis-Codex).

## What it writes

```
<outDir>/<version>/<program name>.c     e.g. dump/1.13c/D2Game.dll.c, dump/1.14d/Game.exe.c
```

One file per binary, every function in address order, each headed by

```
/* ==== 6fce44f0 FUN_6fce44f0 ==== */
```

(the entry address as 8 lowercase hex digits, then the name) followed by Ghidra's decompiled C: comments, signature, body. A function nothing calls or jumps to, but that a typed pointer in a data section points at (a handler table), gets `/* ==== <addr> <name> (table-only: reached only through a function-pointer table) ==== */` instead, which the tools show as "table-only". That is a heuristic and may miss or mislabel some functions: Ghidra only records the tables its analysis typed as pointers (an untyped table of handlers is missed), loader markup such as the export directory is ignored, and a stray pointer can still make an ordinary function look table-only. Pass `table-only=off` to never write the variant. A function Ghidra can't decompile keeps its header and gets a one-line `/* decompilation failed: ... */`.

The file is named after the Ghidra program, so import the binaries under their real names (`D2Game.dll`, `Game.exe`). It is written as `<name>.c.part` and renamed when finished, so a cancelled or failed run doesn't leave a short file behind (the partial output stays in the `.part` file, and the run says so). The version has to look like `1.09d`, `1.10`, `1.13c`, `1.14d` (the script refuses anything else). Text is written as ISO-8859-1, which is how the tools read it; a character it can't hold (a `™` in a comment) becomes `?`.

## Run it

Per patch: put that patch's DLLs and EXE in one folder (`D2Client.dll D2Common.dll D2Game.dll ... Game.exe`; 1.14b and later have only `Game.exe`), then import, analyse and export in one headless run:

```sh
GHIDRA=/path/to/ghidra_12.x_PUBLIC
$GHIDRA/support/analyzeHeadless /path/to/projects D2MCP-1.13c -import /path/to/1.13c-files \
    -scriptPath /path/to/d2-mcp/scripts/ghidra \
    -postScript ExportForD2MCP.java /path/to/dump 1.13c
```

`-import` takes a folder or several files, and the post-script runs once per imported program, after its analysis. Do one run per version, each with its own project name (`D2MCP-1.13c`, `D2MCP-1.14d`...), so the programs of two patches don't collide on `D2Game.dll`. Then:

```sh
export DECOMP_DIR=/path/to/dump
```

To export again later from the analysed project (say after renaming functions in the GUI, which later exports pick up), skip the import and the analysis:

```sh
$GHIDRA/support/analyzeHeadless /path/to/projects D2MCP-1.13c -process D2Game.dll -noanalysis -readOnly \
    -scriptPath /path/to/d2-mcp/scripts/ghidra -postScript ExportForD2MCP.java /path/to/dump 1.13c
```

Options after the version: `timeout=<seconds>` (per function, default 60) and `table-only=off`.

## What to expect

- Use Ghidra's default analysis. The tools rely on it: Ghidra's string analysis labels strings `s_<first 32 characters>_<address>`, which is what string searches match (the tools' notes say 1.11 to 1.13d dumps label almost no strings, so search constants there).
- Keep the PE loader's image base (the DLLs load at addresses like `6fc00000`), so the addresses in the dumps are the ones D2 modders quote.
- Time (measured on 1.14d's `Game.exe` with Ghidra 12.1.4 on a desktop; yours will differ): roughly ten minutes to analyse and a few to decompile. Decompiling is single-threaded; progress is printed every 2000 functions.
- Some functions can fail to decompile in the time limit; they're counted in the final line and marked in the file.
- Tested on Ghidra 12.1.4 with JDK 21; 12.1.4 failed on JDK 25 in those runs, so use 21. Ghidra 11 should work (the script uses only long-standing GhidraScript and decompiler APIs) but hasn't been run.

Without Ghidra, `tests/test_ghidra_export.py` checks the header format in the script against what `d2mcp/decomp.py` reads.
