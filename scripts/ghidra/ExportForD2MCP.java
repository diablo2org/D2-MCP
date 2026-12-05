// Writes one program's decompiled C in the layout d2-mcp reads (DECOMP_DIR):
//
//   <outDir>/<version>/<program name>.c       e.g. out/1.13c/D2Game.dll.c, out/1.14d/Game.exe.c
//
// Every function, in address order, is headed by one line
//
//   /* ==== <entry address, 8+ lowercase hex digits> <function name> ==== */
//
// followed by Ghidra's decompiled C for it (comments, signature and body). A function reached only through a
// function-pointer table (no call or jump to it, but a typed pointer to it in a data section) gets the variant
//
//   /* ==== <address> <name> (table-only: reached only through a function-pointer table) ==== */
//
// which the decomp_* and function_* tools show as "table-only". That is a heuristic: it can miss tables Ghidra
// did not type as pointers, and can mislabel a function whose only reference is a stray pointer. A function
// Ghidra can't decompile keeps its header, followed by a one-line comment saying so.
//
// Usage (headless, after the program is imported and analysed):
//   -postScript ExportForD2MCP.java <outDir> <version> [timeout=<seconds>] [table-only=off]
//     <outDir>   the folder DECOMP_DIR will point at; <outDir>/<version>/ is created
//     <version>  the game version this program belongs to: 1.09d, 1.10, 1.13c, 1.14d ... (d.dd plus an optional letter)
//     timeout    per-function decompile limit, default 60
//     table-only=off  never write the table-only variant
// The file is named after the Ghidra program, so import the binaries under their real names (D2Game.dll, Game.exe).
// It is written to <name>.c.part and renamed when complete, so an interrupted run never leaves a short file that
// the tools would read (the partial output stays in the .part file). Text is written as ISO-8859-1, which is how
// the d2-mcp tools read it; characters outside it become '?'.
//
// Adapted from tools/ghidra/ExportDecompiled.java in Nugwa628/d2-114d-codex
// (https://github.com/Nugwa628/d2-114d-codex; MIT, Copyright (c) 2026 Nugwa), rewritten here to emit one file per
// binary with the headers d2-mcp expects. The d2-114d-codex research builds on Legbreak's Iblis Codex
// (https://github.com/CaptainLegbreak/Iblis-Codex).
//@category D2MCP

import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.Function;
import ghidra.program.model.data.Pointer;
import ghidra.program.model.listing.Data;
import ghidra.program.model.listing.Listing;
import ghidra.program.model.mem.MemoryBlock;
import ghidra.program.model.symbol.Reference;
import ghidra.program.model.symbol.SourceType;

import java.io.BufferedWriter;
import java.io.IOException;
import java.io.OutputStreamWriter;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.StandardCopyOption;
import java.util.regex.Pattern;

public class ExportForD2MCP extends GhidraScript {

    // What d2mcp/decomp.py accepts as a version folder.
    private static final Pattern VERSION = Pattern.compile("\\d\\.\\d\\d[a-z]?");

    static final String HEADER = "/* ==== %s %s ==== */";
    static final String HEADER_TABLE_ONLY =
            "/* ==== %s %s (table-only: reached only through a function-pointer table) ==== */";

    @Override
    protected void run() throws Exception {
        String[] args = getScriptArgs();
        if (args.length < 2) {
            printerr("usage: ExportForD2MCP.java <outDir> <version> [timeout=<seconds>] [table-only=off]");
            return;
        }
        String version = args[1].trim();
        if (!VERSION.matcher(version).matches()) {
            printerr("version must look like 1.09d, 1.10, 1.13c or 1.14d, not '" + version + "'");
            return;
        }
        int timeout = 60;
        boolean tableOnly = true;
        for (int i = 2; i < args.length; i++) {
            String a = args[i].trim().toLowerCase();
            if (a.startsWith("timeout=")) {
                timeout = Integer.parseInt(a.substring("timeout=".length()));
            } else if (a.equals("table-only=off")) {
                tableOnly = false;
            } else {
                printerr("unknown option '" + args[i] + "'");
                return;
            }
        }
        String binary = currentProgram.getName().replaceAll("[^A-Za-z0-9._-]", "_");
        Path folder = Path.of(args[0]).resolve(version);
        Files.createDirectories(folder);
        Path target = folder.resolve(binary + ".c");
        Path part = folder.resolve(binary + ".c.part");

        Listing listing = currentProgram.getListing();
        DecompInterface decomp = new DecompInterface();
        if (!decomp.openProgram(currentProgram)) {
            printerr("the decompiler could not open " + binary + ": " + decomp.getLastMessage());
            return;
        }
        int done = 0, failed = 0, tables = 0;
        boolean complete = false;
        // Replace what ISO-8859-1 can't hold (a '™' in a string) instead of failing the whole export.
        try (BufferedWriter out = new BufferedWriter(new OutputStreamWriter(Files.newOutputStream(part),
                StandardCharsets.ISO_8859_1.newEncoder()
                        .onUnmappableCharacter(CodingErrorAction.REPLACE)
                        .onMalformedInput(CodingErrorAction.REPLACE)))) {
            // getFunctions(true) walks the functions in address order.
            for (Function f : currentProgram.getFunctionManager().getFunctions(true)) {
                if (monitor.isCancelled()) {
                    break;
                }
                Address entry = f.getEntryPoint();
                String addr = String.format("%08x", entry.getOffset());
                String name = f.getName().replaceAll("\\s", "_");
                boolean table = tableOnly && reachedOnlyThroughTable(listing, f);
                out.write(String.format(table ? HEADER_TABLE_ONLY : HEADER, addr, name));
                out.write("\n");
                if (table) {
                    tables++;
                }
                DecompileResults r = decomp.decompileFunction(f, timeout, monitor);
                if (r != null && r.decompileCompleted() && r.getDecompiledFunction() != null) {
                    String c = r.getDecompiledFunction().getC().replace("\r\n", "\n");
                    out.write(c);
                    if (!c.endsWith("\n")) {
                        out.write("\n");
                    }
                } else {
                    failed++;
                    String why = r == null ? "no result" : String.valueOf(r.getErrorMessage());
                    out.write("/* decompilation failed: " + why.replaceAll("[\\r\\n]+", " ").replace("*/", "* /") + " */\n");
                }
                out.write("\n");
                if (++done % 2000 == 0) {
                    println(binary + ": " + done + " functions");
                }
            }
            complete = !monitor.isCancelled();
        } catch (Exception e) {
            printerr(binary + ": failed after " + done + " functions (" + e + "); partial output left in " + part);
            throw e;
        } finally {
            decomp.dispose();
        }
        if (!complete) {
            printerr(binary + ": cancelled after " + done + " functions; partial output left in " + part
                    + ", " + target + " not written");
            return;
        }
        moveInto(part, target);
        println(String.format("ExportForD2MCP: %s %s: %d functions (%d table-only, %d failed to decompile) -> %s",
                version, binary, done, tables, failed, target));
    }

    private static void moveInto(Path part, Path target) throws IOException {
        try {
            Files.move(part, target, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
        } catch (AtomicMoveNotSupportedException e) {
            Files.move(part, target, StandardCopyOption.REPLACE_EXISTING);
        }
    }

    /**
     * A heuristic: true when nothing calls or jumps to the function and a pointer to it sits in a typed pointer
     * in a data section. References the loader made (PE export directory, ELF dynamic and init tables, source
     * IMPORTED) and anything in the file headers are ignored, as are pointers from instructions such as a pushed
     * callback. It only sees tables Ghidra's analysis typed as pointers, so it misses some, and a stray pointer
     * can still make it label a function that is not really table-only.
     */
    private boolean reachedOnlyThroughTable(Listing listing, Function f) {
        boolean fromTable = false;
        for (Reference ref : getReferencesTo(f.getEntryPoint())) {
            if (ref.getReferenceType().isFlow()) {
                return false;
            }
            if (ref.getSource() == SourceType.IMPORTED) {
                continue;
            }
            Data d = listing.getDataContaining(ref.getFromAddress());
            if (d == null || !(d.getDataType() instanceof Pointer)) {
                continue;
            }
            MemoryBlock block = currentProgram.getMemory().getBlock(ref.getFromAddress());
            if (block == null || block.getName().equalsIgnoreCase("Headers")) {
                continue;
            }
            fromTable = true;
        }
        return fromTable;
    }
}
