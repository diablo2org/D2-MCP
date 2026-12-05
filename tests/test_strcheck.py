"""
check_strings: a mod's Resurrected string files against the game's, on strings invented for the test.

Run with `pytest`. Offline; nothing here is from the game: the keys, ids and texts are made up.
"""

import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("D2MCP_DATA_DIR", tempfile.mkdtemp(prefix="d2mcp-test-"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from d2mcp import archives_strcheck as strcheck  # noqa: E402
from d2mcp import tools_archives as tools  # noqa: E402
from d2mcp.archives_tbl import D2R_LANGUAGES  # noqa: E402


def entry(id_, key, text="text", langs=("enUS", "deDE")):
    return {"id": id_, "Key": key, **{lang: text for lang in langs}}


def write(folder: Path, name: str, entries) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(b"\xef\xbb\xbf" + json.dumps(entries).encode())


def findings(res, check):
    return [f for f in res.findings if f.check == check]


# What the "game" has: ids 100..102, one that sits above 65,535, and a gap for new ones.
GAME = [("ui.json", [
    entry(100, "durability", "Durability: %d of %d"),
    entry(101, "slain", "was slain by %s"),
    entry(102, "plain", "Hello"),
    entry(65536 + 7, "high", "High id"),
    entry(200, "pct", "Chance is 50%% on %s"),
])]


def run(mod_entries, start_id=None, game=GAME, name="ui.json", complete=True):
    """A mod file made from mod_entries plus the game's other records, as a mod's complete copy would be."""
    if complete:
        have = {e["Key"].lower() for e in mod_entries}
        mod_entries = mod_entries + [e for _n, es in game for e in es if e["Key"].lower() not in have]
    return strcheck.check([(name, mod_entries)], game, start_id)


def test_placeholders():
    res = run([
        entry(100, "durability", "Dur %d of %d"),               # same: fine
        entry(101, "slain", "was slain"),                        # one argument gone
        entry(102, "plain", "Hello %s"),                         # one argument added
        entry(65536 + 7, "high", "High id"),
    ])
    bad = {f.key: f for f in findings(res, "placeholders")}
    assert set(bad) == {"slain", "plain"} and all(f.severity == "error" for f in bad.values())
    assert "takes 0 arguments, the game's takes 1" in bad["slain"].why
    assert "%s" in bad["plain"].why and "takes 1 argument, the game's takes 0" in bad["plain"].why
    assert "ERROR placeholders: ui.json 'slain' [deDE]" in strcheck.report(res)


def test_placeholder_order_type_and_forms():
    game = [("a.json", [entry(1, "k", "%s killed %d"), entry(2, "p", "%1$s then %2$d"), entry(3, "q", "%+d, %s")])]
    res = strcheck.check([("a.json", [
        entry(1, "k", "%d killed %s"),                 # swapped: same count, other order and type
        entry(2, "p", "%2$d after %1$s"),              # positional, reordered in the text: the same arguments
        entry(3, "q", "%+d, %5.2f"),                   # %s became %f
    ])], game)
    bad = {f.key: f.why for f in findings(res, "placeholders")}
    assert set(bad) == {"k", "q"}
    assert "in another order or of another type" in bad["k"]
    assert strcheck._arguments("%2$d after %1$s") == strcheck._arguments("%1$s then %2$d")
    assert strcheck._arguments("%-5s %ld %+d %#x %hhd %i") == {1: "s", 2: "d", 3: "d", 4: "x", 5: "d", 6: "i"}


def test_percent_percent_is_a_literal():
    res = run([
        entry(100, "durability", "Dur %d of %d"),
        entry(200, "pct", "Odds: 25%% for %s"),          # %% is no argument; %s is kept
    ])
    assert not findings(res, "placeholders")
    res = run([entry(200, "pct", "Odds: 25%% for you")])   # the %s went, whatever the %% does
    assert {f.key for f in findings(res, "placeholders")} == {"pct"}
    assert strcheck._arguments("100%%d") == {}              # %% then a plain d
    assert strcheck._arguments("100%% and %%s") == {}


def test_new_keys_are_not_compared_and_unchanged_text_is_not_judged():
    res = run([entry(5000, "brandnew", "Has %s and %d"), entry(100, "durability", "Durability: %d of %d")])
    assert not res.findings
    assert (res.new_keys, res.changed_keys) == (1, 5)


def test_low_16_bits_collide():
    res = run([
        entry(100 + 65536, "n1", "x"),     # low 16 bits 100: the game's 'durability'
        entry(70000, "n2", "x"),           # low 16 bits 4464: free, but above 65,535
        entry(4464, "n3", "x"),            # ... and now that clashes with the mod's own n2
        entry(300, "n4", "x"),
        entry(300, "n5", "x"),             # the same id for another new key
        entry(7 + 2 * 65536, "n6", "x"),   # the low 16 bits of the game's 'high' (65543 -> 7)
    ])
    errors = {f.key: f.why for f in findings(res, "id") if f.severity == "error"}
    assert set(errors) == {"n1", "n3", "n5", "n6"}
    assert "the game's string 'durability'" in errors["n1"]
    assert "the mod's string 'n2' (id 70000)" in errors["n3"]
    assert "'n4'" in errors["n5"]
    warnings = [f for f in findings(res, "id") if f.severity == "warning"]
    assert [f.key for f in warnings] == ["n2"] and "above 65,535" in warnings[0].why
    assert not findings(run([entry(100, "durability", "Durability: %d of %d")]), "id")   # the game's own are fine


def test_same_key_in_two_files_needs_the_same_id():
    res = strcheck.check([("a.json", [entry(3000, "twin")]), ("b.json", [entry(3001, "twin")])], GAME)
    ids = findings(res, "id")
    assert len(ids) == 1 and ids[0].severity == "warning" and "3000 in a.json" in ids[0].why
    res = strcheck.check([("a.json", [entry(3000, "twin")]), ("b.json", [entry(3000, "twin")])], GAME)
    assert not findings(res, "id")


def test_bad_ids():
    res = run([entry("12", "s", "x"), entry(-1, "m", "x"), entry(True, "b", "x"), entry(None, "n", "x")])
    assert [f.key for f in findings(res, "id")] == ["s", "m", "b", "n"]


def test_next_free_id():
    game = [("ui.json", [entry(i, f"g{i}") for i in (10, 11, 12, 65536 + 14)])]
    res = strcheck.check([("ui.json", [entry(13, "mine"), entry(10, "g10")])], game, start_id=10)
    assert res.next_free == 15 and "from next_string_id.txt" in res.next_free_from      # 14 is taken via 65550
    assert res.free_left == 0x10000 - 15
    res = strcheck.check([("ui.json", [entry(15, "mine")])], game, start_id=10)
    assert res.next_free == 13                          # 15 is used, but 13 is still free
    res = strcheck.check([], game)                      # no next_string_id.txt: above the highest id below 65,536
    assert res.next_free == 13
    full = [("f.json", [entry(i, f"k{i}") for i in range(65530, 65536)])]
    res = strcheck.check([], full, start_id=65530)
    assert res.next_free is None and "Next free id: none" in strcheck.report(res)


def test_missing_languages_and_empty_values():
    langs = ("enUS", "deDE", "frFR")
    mod = [
        entry(1, "a", "x", langs),
        {"id": 2, "Key": "b", "enUS": "x", "deDE": "x"},                 # no frFR
        {"id": 3, "Key": "c", "enUS": "x"},                              # no deDE, no frFR
        {"id": 4, "Key": "d", "enUS": "x", "deDE": "", "frFR": "x"},     # empty
        {"id": 5, "Key": "e", "enUS": "x", "deDE": None, "frFR": "x"},   # not text
        {"id": 6, "Key": "plain", "enUS": "Hello", "deDE": "Hello", "frFR": ""},   # the game has no frFR for it
    ]
    res = strcheck.check([("ui.json", mod)], GAME)
    assert res.languages == langs
    lines = [f.why for f in findings(res, "languages")]
    assert any(w.startswith("1 string lacks the language field frFR") and "b" in w for w in lines)
    assert any(w.startswith("1 string lacks the language fields deDE, frFR") and "c" in w for w in lines)
    assert {f.key for f in findings(res, "empty")} == {"d"}       # "plain": the game has no frFR either
    assert [f.key for f in findings(res, "text")] == ["e"]
    # A locale the game has and the mod lacks everywhere is a note, once.
    res = strcheck.check([("ui.json", [entry(1, "a", "x", ("enUS",))])], GAME)
    notes = [f for f in findings(res, "languages") if f.severity == "note"]
    assert [f.language for f in notes] == ["deDE"]
    assert set(D2R_LANGUAGES) >= {"enUS", "zhCN", "ptBR"}


def test_duplicate_keys():
    game = [("ui.json", [entry(1, "twice"), entry(2, "twice")])]
    res = strcheck.check([("ui.json", [entry(1, "twice"), entry(2, "twice"), entry(3, "Mine"), entry(4, "mine")])], game)
    assert [f.key for f in findings(res, "duplicate-key")] == ["mine"]          # keys match ignoring case
    res = strcheck.check([("ui.json", [entry(1, "twice"), entry(2, "twice"), entry(5, "twice")])], game)
    assert [f.key for f in findings(res, "duplicate-key")] == ["twice"]         # a third copy is new


def test_colour_codes_and_escapes():
    res = run([
        entry(100, "durability", "ÿc1Durÿc; %d of %d"),
        entry(101, "slain", "was slain by %s ÿc"),          # cut short
        entry(102, "plain", "Helloÿ there"),                 # U+00FF but no code
        entry(300, "fine", "ÿc4fine"),
        entry(301, "esc", "line one\\nline two"),
    ])
    assert {f.key for f in findings(res, "colour-code")} == {"slain", "plain"}
    notes = findings(res, "escape")
    assert {f.key for f in notes} == {"esc"} and notes[0].severity == "note"


def test_tool_reads_folders_and_files(tmp_path):
    vanilla = tmp_path / "game" / "data" / "local" / "lng" / "strings"
    write(vanilla, "ui.json", [dict(e) for e in GAME[0][1]])
    (vanilla.parent / "next_string_id.txt").write_text("NEXT VALID ID\r\n28106\r\n")
    mod = tmp_path / "mod" / "data" / "local" / "lng" / "strings"
    write(mod, "ui.json", [entry(101, "slain", "was slain"), entry(28106, "mine", "mine"),
                            entry(100 + 65536, "clash", "x")])
    out = tools.check_strings(str(tmp_path / "mod"), str(tmp_path / "game"))
    assert "Mod: 1 file, 3 strings (1 with keys the game has, 2 new)" in out
    assert "ERROR placeholders: ui.json 'slain' [enUS]" in out and "ERROR id: ui.json 'clash'" in out
    assert "Next free id: 28107 (counting up from 28106 (from next_string_id.txt)" in out
    again = tools.check_strings([str(mod / "ui.json")], str(vanilla), limit=1)
    assert "more; raise limit" in again and again.count("ERROR") == 1
    clean = tmp_path / "clean"
    write(clean, "ui.json", [dict(e) for e in GAME[0][1]])
    assert "Nothing wrong found" in tools.check_strings(str(clean), str(vanilla))


def test_tool_says_what_is_wrong_with_its_inputs(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    good = tmp_path / "good"
    write(good, "ui.json", [entry(1, "a")])
    reply = tools.check_strings(str(empty), str(good))
    assert "mod: " in reply and "no Resurrected strings .json files" in reply
    (good / "broken.json").write_text("[{")
    fine = tmp_path / "fine"
    write(fine, "ui.json", [entry(1, "a")])
    assert "vanilla: broken.json: not valid JSON" in tools.check_strings(str(fine), str(good))
    assert tools.check_strings(str(tmp_path / "nope"), str(good)).startswith("No such file or folder")


def test_missing_keys_of_a_replaced_file():
    res = run([entry(100, "durability", "Durability: %d of %d"), entry(300, "mine", "x")], complete=False)
    gone = findings(res, "missing-keys")
    assert len(gone) == 1 and gone[0].severity == "error" and gone[0].file == "ui.json"
    assert gone[0].why.startswith("4 keys of the game's file are missing from the mod's: slain, plain, high")
    assert "and 1 more" in gone[0].why and "shows its key in game" in gone[0].why
    res = run([entry(100, "DURABILITY"), entry(101, "slain"), entry(102, "plain"), entry(65543, "high"),
               entry(200, "pct")], complete=False)
    assert not findings(res, "missing-keys")                    # keys match ignoring case
    res = run([entry(1, "other")], name="other.json", complete=False)
    assert not findings(res, "missing-keys")                    # the game has no file of that name
    res = run([e for e in GAME[0][1] if e["Key"] != "pct"], complete=False)
    assert "1 key of the game's file is missing from the mod's: pct" in findings(res, "missing-keys")[0].why


def test_override_ids():
    res = run([
        entry(150, "plain", "Hello"),            # moved to a free id
        entry(101 + 65536, "durability", "Durability: %d of %d"),   # another low 16 bits: the game's 'slain'
        entry(200 + 65536, "pct", "Chance is 50%% on %s"),           # same low 16 bits as the game's, above 65,535
    ])
    ids = {f.key: f for f in findings(res, "id")}
    assert [f.severity for f in findings(res, "id") if f.key == "plain"] == ["warning"]
    assert "differs from the game's id 102 for this key (heuristic" in ids["plain"].why
    errors = [f for f in findings(res, "id") if f.severity == "error"]
    assert [f.key for f in errors] == ["durability"] and "the game's string 'slain'" in errors[0].why
    pct = [f for f in findings(res, "id") if f.key == "pct"]
    assert [f.severity for f in pct] == ["warning", "warning"]
    assert any("above 65,535" in f.why for f in pct)
    assert not findings(run([entry(100, "durability", "Durability: %d of %d")]), "id")      # unchanged id: fine
    both = run([entry(150, "plain", "Hello"), entry(150, "mine", "x")])                       # a new key on its id
    assert [f.key for f in findings(both, "id") if f.severity == "error"] == ["mine"]


def test_enus_changed_but_other_languages_left():
    res = run([
        entry(102, "plain", "Hello"),                                                # untouched: fine
        {"id": 100, "Key": "durability", "enUS": "Dur %d of %d", "deDE": "Durability: %d of %d"},
        {"id": 101, "Key": "slain", "enUS": "slew by %s", "deDE": "was slain by %s"},
        {"id": 65543, "Key": "high", "enUS": "Changed", "deDE": "Changed"},          # both changed: fine
    ])
    stale = [f for f in findings(res, "languages") if "changed in enUS" in f.why]
    assert len(stale) == 1 and stale[0].severity == "warning"
    assert stale[0].why.startswith("2 strings changed in enUS but keep the game's text in deDE: durability")
    assert "vanilla text that contradicts the mod" in stale[0].why
    one = run([{"id": 101, "Key": "slain", "enUS": "x %s", "deDE": "was slain by %s"}])
    assert "1 string changed in enUS" in findings(one, "languages")[0].why


def test_star_widths_more_conversions_and_mixed_forms():
    assert strcheck._arguments("%*d items") == {1: "*", 2: "d"}
    assert strcheck._arguments("%.*f and %-*.*s") == {1: "*", 2: "f", 3: "*", 4: "*", 5: "s"}
    assert strcheck._arguments("%o %e %E %g %G %a %p %n") == dict(enumerate("oeEgGapn", 1))
    assert strcheck._arguments("50%% %5.1f%%") == {1: "f"}
    game = [("a.json", [entry(1, "w", "%*d items"), entry(2, "x", "%d of %d"), entry(3, "y", "%s"),
                        entry(4, "z", "%1$s then %2$s")])]
    res = strcheck.check([("a.json", [
        entry(1, "w", "%d items"),                    # the * went: one argument short
        entry(2, "x", "%d of %d"),
        entry(3, "y", "%1$s and %s"),                 # mixed forms
        entry(4, "z", "%1$s then %2$s"),
    ])], game)
    assert {f.key for f in findings(res, "placeholders")} == {"w"}
    assert "takes 1 argument, the game's takes 2" in findings(res, "placeholders")[0].why
    mixed = findings(res, "placeholders-mixed")
    assert [f.key for f in mixed] == ["y", "y"] and mixed[0].severity == "warning" and "heuristic" in mixed[0].why
    same = [("a.json", [entry(3, "y", "%1$s and %s")])]
    assert not findings(strcheck.check(same, same), "placeholders-mixed")        # as the game has it: not judged


def test_next_string_id_found_from_a_json_file_and_a_mod_root(tmp_path):
    lng = tmp_path / "game" / "data" / "local" / "lng"
    write(lng / "strings", "ui.json", [dict(e) for e in GAME[0][1]])
    (lng / "next_string_id.txt").write_text("NEXT VALID ID\r\n300\r\n")
    mod = tmp_path / "mod"
    write(mod, "ui.json", [dict(e) for e in GAME[0][1]])
    for vanilla in (lng / "strings" / "ui.json", lng / "strings", lng, tmp_path / "game"):
        out = tools.check_strings(str(mod), str(vanilla))
        assert "Next free id: 300 (counting up from 300 (from next_string_id.txt)" in out, vanilla
    (lng / "next_string_id.txt").unlink()
    assert "(counting up from 65544 " not in tools.check_strings(str(mod), str(lng))          # falls back to the top id
    assert "one above the highest id below 65,536" in tools.check_strings(str(mod), str(lng))


def test_strings_and_strings_legacy_are_read_together(tmp_path):
    def lng(root):
        return tmp_path / root / "data" / "local" / "lng"
    for root in ("game", "mod"):
        write(lng(root) / "strings", "ui.json", [entry(1, "a"), entry(2, "b")])
        write(lng(root) / "strings-legacy", "ui.json", [entry(1, "a"), entry(2, "b")])
    write(lng("mod") / "strings-legacy", "ui.json", [entry(1, "a"), entry(9, "b")])           # b: another id
    out = tools.check_strings(str(tmp_path / "mod"), str(tmp_path / "game"))
    assert "Mod: 2 files, 4 strings" in out and "Game: 2 files, 4 strings" in out
    assert "WARNING id: strings-legacy/ui.json 'b': id 9 differs from the game's id 2" in out
    assert "ERROR" not in out
    # a missing record in the legacy copy is found against the legacy file, not the HD one
    write(lng("mod") / "strings-legacy", "ui.json", [entry(1, "a")])
    out = tools.check_strings(str(tmp_path / "mod"), str(tmp_path / "game"))
    assert "ERROR missing-keys: strings-legacy/ui.json: 1 key of the game's file is missing from the mod's: b" in out
    # the mod's legacy folder alone is compared with the game's legacy file, though both game folders are read
    out = tools.check_strings(str(lng("mod") / "strings-legacy"), str(tmp_path / "game"))
    assert "Mod: 1 file, 1 string" in out and "Game: 2 files, 4 strings" in out
    assert "ERROR missing-keys: strings-legacy/ui.json" in out and "missing-keys: ui.json" not in out


def test_plural_wording():
    out = strcheck.report(run([entry(101, "slain", "was slain", ("enUS",))]))
    assert "1 error, 1 warning, 0 notes" in out and "Game: 1 file, 5 strings" in out
