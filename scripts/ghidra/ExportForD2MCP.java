// Writes one program's decompiled C in the layout d2-mcp reads (DECOMP_DIR):
//
//   <outDir>/<version>/<program name>.c       e.g. out/1.13c/D2Game.dll.c, out/1.14d/Game.exe.c
//
// Every function, in address order, is headed by one line
//
//   /* ==== <entry address, 8+ lowercase hex digits> <function name> ==== */
//
// followed by Ghidra's decompiled C for it (comments, signature and body). A function reached only through a
// function-pointer table (no call or jump to it, but a pointer to it sitting in defined data) gets the variant
//
//   /* ==== <address> <name> (table-only: reached only through a function-pointer table) ==== */
//
// which the decomp_* and function_* tools show as "table-only". A function Ghidra can't decompile keeps its
// header, followed by a one-line comment saying so.
//
// Usage (headless, after the program is imported and analysed):
//   -postScript ExportForD2MCP.java <outDir> <version> [timeout=<seconds>] [table-only=off]
//     <outDir>   the folder DECOMP_DIR will point at; <outDir>/<version>/ is created
//     <version>  the game version this program belongs to: 1.09d, 1.10, 1.13c, 1.14d ... (d.dd plus an optional letter)
//     timeout    per-function decompile limit, default 60
//     table-only=off  never write the table-only variant
// The file is named after the Ghidra program, so import the binaries under their real names (D2Game.dll, Game.exe).
// It is written to <name>.c.part and renamed when complete, so an interrupted run never leaves a short file that
// the tools would read. Text is written as ISO-8859-1, which is how the d2-mcp tools read it.
//
// Adapted from Nugwa628/d2-114d-codex tools/ghidra/ExportDecompiled.java (MIT,
// https://github.com/Nugwa628/d2-114d-codex), which builds on Legbreak's Iblis Codex
// (MIT, https://github.com/CaptainLegbreak/Iblis-Codex). Rewritten here to emit one file per binary with the
// headers d2-mcp expects.
//@category D2MCP

import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.Function;
import ghidra.program.model.listing.Listing;
import ghidra.program.model.symbol.Reference;

import java.io.BufferedWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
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
        try (BufferedWriter out = Files.newBufferedWriter(part, StandardCharsets.ISO_8859_1)) {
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
        } finally {
            decomp.dispose();
        }
        if (!complete) {
            printerr(binary + ": cancelled after " + done + " functions; nothing written to " + target);
            return;
        }
        Files.move(part, target, StandardCopyOption.REPLACE_EXISTING);
        println(String.format("ExportForD2MCP: %s %s: %d functions (%d table-only, %d failed to decompile) -> %s",
                version, binary, done, tables, failed, target));
    }

    /**
     * True when nothing calls or jumps to the function and at least one pointer to it sits in defined data
     * (a table of callbacks or handlers). A pointer from an instruction, such as a pushed callback, does not
     * count, nor does a function that is an exported entry point with no references at all. This only finds the
     * tables Ghidra's analysis typed as pointers, so some table-only functions are missed; none are invented.
     */
    private boolean reachedOnlyThroughTable(Listing listing, Function f) {
        boolean fromData = false;
        for (Reference ref : getReferencesTo(f.getEntryPoint())) {
            if (ref.getReferenceType().isFlow()) {
                return false;
            }
            if (listing.getDataContaining(ref.getFromAddress()) != null) {
                fromData = true;
            }
        }
        return fromData;
    }
}
