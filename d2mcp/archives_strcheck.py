"""
Check a mod's Diablo II: Resurrected string files (data/local/lng/strings/*.json, and strings-legacy/) against the
game's own for the mistakes that crash the game or lose its text. The loading is archives_tbl's and
tools_archives's; this module takes the entries they read and finds what is wrong.

Rules that come from the sources (Nugwa628/d2rAI-toolkit, https://github.com/Nugwa628/d2rAI-toolkit, MIT licence:
modkit/strings.py and knowledge/strings.md, observed on D2R build 93847; the code here is written afresh):

- A mod's string file replaces the game's whole file of that name, so a mod file must carry every record of the
  game's file; a missing record shows its key in game.
- printf placeholders. The game formats some strings itself with sprintf-style calls (the "was slain by" fragments,
  "Durability: %d of %d"), so an override of such a key must keep the game's placeholders in the game's order: %d,
  %s, %+d, and %% for a literal percent sign. A changed %s count reads a missing argument and crashes the game. A
  string is compared with the game's string of the same key, language by language.
- string ids. The game matches ids by their low 16 bits, so a new id must not share its low 16 bits with any id in
  use (an id of 4 x 65536 + 45 answers for string 45), and stays below 65,536. All strings share one id space, a key
  in strings/ and strings-legacy/ takes the same id in both, and the game's own duplicate keys are not to be added
  to. The next free id counts up from data/local/lng/next_string_id.txt, skipping low 16 bits already in use.
- languages. The files carry 13 language fields. An override should change every language it supports, or non-English
  clients show the game's text where the mod's contradicts it.

Not from the sources, and so labelled heuristics wherever they are reported: the colour-code check (U+00FF, 'c' and a
colour character, as archives_tbl describes the code), the literal-backslash check, the mixing of positional and
plain placeholders, the %* and the less common conversions in the placeholder pattern, and warning when an override's
id differs from the game's. Keys are matched ignoring case, which is the toolkit's convention; it is not verified
against the game.

Severities are this module's. An error is something the sources say crashes (placeholders, if the game formats the
key itself), loses records or collides; a warning is probably unintended; a note is for information.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from .archives_tbl import D2R_LANGUAGES

ID_LIMIT = 0x10000                 # the game keeps the low 16 bits of an id
SEVERITIES = ("error", "warning", "note")

# %%, or %[position$][flags][width or *][.precision or *][length]conversion.
_FORMAT = re.compile(r"%%|%(?:(\d+)\$)?[-+ #0']*(\*|\d+)?(?:\.(\*|\d+)?)?(?:hh|h|ll|l|L|z|j|t)?([sdiuoxXcfeEgGapn])")
_ESCAPE = re.compile(r"\\[nrtu\"\\/]")
_CODE_CHAR = re.compile(r"[^\s\x00-\x1f]")


@dataclass
class Finding:
    severity: str
    check: str
    file: str
    key: str
    language: str
    why: str

    def line(self) -> str:
        where = self.file + (f" '{self.key}'" if self.key else "") + (f" [{self.language}]" if self.language else "")
        return f"{self.severity.upper()} {self.check}: {where.strip() or 'the mod'}: {self.why}"


@dataclass
class Result:
    findings: list[Finding] = field(default_factory=list)
    mod_files: int = 0
    mod_strings: int = 0
    vanilla_files: int = 0
    vanilla_strings: int = 0
    new_keys: int = 0
    changed_keys: int = 0
    languages: tuple[str, ...] = ()
    next_free: int | None = None
    next_free_from: str = ""
    free_left: int = 0


def _n(count: int, word: str) -> str:
    return f"{count:,} {word}" + ("" if count == 1 else "s")


def _scan(text: str) -> tuple[dict[int, str], bool, bool]:
    """The arguments a format string takes as (argument number -> conversion), and whether it has positional
    (%2$d) and plain placeholders. Plain ones count up from 1, as printf takes them; a * takes an argument of its
    own; %% takes none."""
    args: dict[int, str] = {}
    n = 0
    positional = plain = False
    for m in _FORMAT.finditer(text):
        if not m.group(4):
            continue
        for star in (m.group(2), m.group(3)):
            if star == "*":
                n += 1
                args[n] = "*"
                plain = True
        if m.group(1):
            args[int(m.group(1))] = m.group(4)
            positional = True
        else:
            n += 1
            args[n] = m.group(4)
            plain = True
    return args, positional, plain


def _arguments(text: str) -> dict[int, str]:
    return _scan(text)[0]


def _show(text: str) -> str:
    tokens = [m.group(0) for m in _FORMAT.finditer(text) if m.group(4)]
    return ", ".join(tokens) if tokens else "none"


def _clip(text: str, n: int = 50) -> str:
    text = text.replace("\r", "\\r").replace("\n", "\\n")
    return text if len(text) <= n else text[:n] + "..."


def _low(entry_id) -> int | None:
    if isinstance(entry_id, int) and not isinstance(entry_id, bool) and entry_id >= 0:
        return entry_id & (ID_LIMIT - 1)
    return None


def _keys(keys: list[str], shown: int = 3) -> str:
    return ", ".join(keys[:shown]) + (f" and {len(keys) - shown} more" if len(keys) > shown else "")


def _colour_problem(text: str) -> str | None:
    """Why a U+00FF in the text is not the start of a colour code, or None when every one is."""
    i = text.find("\u00ff")
    while i >= 0:
        code = text[i + 1:i + 3]
        if len(code) < 2 or code[0] != "c" or not _CODE_CHAR.match(code[1]):
            return (f"a colour code is U+00FF, 'c' and a colour character, but at character {i + 1} the text has "
                    f"{_clip(text[i:i + 3])!r} (heuristic)")
        i = text.find("\u00ff", i + 2)
    return None


def check(mod: list[tuple[str, list[dict]]], vanilla: list[tuple[str, list[dict]]],
          start_id: int | None = None) -> Result:
    """mod and vanilla: (file label, entries) for each strings file, entries as parse_d2r_strings gives them. A mod
    file is compared with the game's file of the same label. start_id: where the search for the next free id starts
    (next_string_id.txt); without it, one above the highest id below 65,536 in the game's files."""
    res = Result(mod_files=len(mod), vanilla_files=len(vanilla))
    add = res.findings.append

    # What the game has: entries by lower-cased key, who holds each low 16 bits, and the keys of each file.
    by_key: dict[str, list[tuple[str, dict]]] = {}
    owner16: dict[int, str] = {}
    vanilla_counts: Counter = Counter()
    vanilla_keys: dict[str, dict[str, str]] = {}          # file label (lower) -> lower key -> key
    vanilla_langs: set[str] = set()
    top = 0
    for name, entries in vanilla:
        res.vanilla_strings += len(entries)
        for e in entries:
            by_key.setdefault(e["Key"].lower(), []).append((name, e))
            vanilla_counts[(name.lower(), e["Key"].lower())] += 1
            vanilla_keys.setdefault(name.lower(), {}).setdefault(e["Key"].lower(), e["Key"])
            vanilla_langs.update(k for k in D2R_LANGUAGES if k in e)
            low = _low(e.get("id"))
            if low is not None:
                owner16.setdefault(low, e["Key"])
                if e["id"] < ID_LIMIT:
                    top = max(top, e["id"])

    mod_langs = {k for _n_, entries in mod for e in entries for k in D2R_LANGUAGES if k in e}
    res.languages = tuple(k for k in D2R_LANGUAGES if k in mod_langs)
    for k in D2R_LANGUAGES:
        if k in vanilla_langs and k not in mod_langs and mod:
            add(Finding("note", "languages", "", "", k, "no string in the mod has this language field, which the "
                        "game's files do"))

    new_owner: dict[int, tuple[str, str, int]] = {}      # low 16 bits -> (lower key, key, id) of a mod string
    new_ids: dict[str, tuple[int, str]] = {}             # lower key -> (first id, its file)
    used16 = set(owner16)
    for name, entries in mod:
        res.mod_strings += len(entries)
        seen: Counter = Counter()
        missing: dict[tuple[str, ...], list[str]] = {}
        stale: dict[tuple[str, ...], list[str]] = {}
        here: set[str] = set()
        for e in entries:
            key, lower = e["Key"], e["Key"].lower()
            if key == "":
                add(Finding("error", "structure", name, "", "", "an entry has an empty Key"))
                continue
            here.add(lower)
            seen[lower] += 1
            hits = by_key.get(lower, [])
            old = next((v for n_, v in hits if n_.lower() == name.lower()), hits[0][1] if hits else None)
            res.changed_keys += old is not None
            res.new_keys += old is None

            # ids: a new string's id must be free in the low 16 bits; so must one an override changes
            low = _low(e.get("id"))
            if low is None:
                add(Finding("error", "id", name, key, "", f"the id {e.get('id')!r} isn't a whole number, 0 or more"))
            elif old is None or e["id"] != old.get("id"):
                used16.add(low)
                if old is not None:
                    add(Finding("warning", "id", name, key, "", f"id {e['id']} differs from the game's id "
                                f"{old.get('id')} for this key (heuristic: an override keeps the game's id)"))
                clash, other = owner16.get(low), new_owner.get(low)
                if clash is not None and clash.lower() != lower:
                    add(Finding("error", "id", name, key, "", f"id {e['id']} has the low 16 bits {low}, which the "
                                f"game's string '{clash}' already uses; the game matches ids by their low 16 bits"))
                elif other is not None and other[0] != lower:
                    add(Finding("error", "id", name, key, "", f"id {e['id']} has the low 16 bits {low}, which the "
                                f"mod's string '{other[1]}' (id {other[2]}) already uses"))
                elif e["id"] >= ID_LIMIT:
                    add(Finding("warning", "id", name, key, "", f"id {e['id']} is above 65,535; the game reads only "
                                f"its low 16 bits ({low}), so give new strings ids below 65,536"))
                new_owner.setdefault(low, (lower, key, e["id"]))
                if old is None:
                    first = new_ids.setdefault(lower, (e["id"], name))
                    if first[0] != e["id"]:
                        add(Finding("warning", "id", name, key, "", f"id {e['id']} here but {first[0]} in "
                                    f"{first[1]}; a key takes the same id in every file that has it"))
            count = vanilla_counts[(name.lower(), lower)]
            if seen[lower] > 1 and seen[lower] == max(count, 1) + 1:
                add(Finding("note", "duplicate-key", name, key, "", "the key appears more than once in this file "
                            f"(the game's file has it {_n(count, 'time')}); the game has duplicates of its own, "
                            "don't add more"))

            lacking = tuple(k for k in res.languages if k not in e)
            if lacking:
                missing.setdefault(lacking, []).append(key)
            # An override that changes enUS but leaves another language as the game has it.
            if old is not None and isinstance(e.get("enUS"), str) and isinstance(old.get("enUS"), str) \
                    and e["enUS"] != old["enUS"]:
                same = tuple(k for k in res.languages if k != "enUS" and isinstance(e.get(k), str) and e[k] != ""
                             and e[k] == old.get(k))
                if same:
                    stale.setdefault(same, []).append(key)
            for lang in res.languages:
                if lang not in e:
                    continue
                text = e[lang]
                before = old.get(lang) if old is not None else None
                if not isinstance(text, str):
                    add(Finding("error", "text", name, key, lang, f"the value {_clip(repr(text))} isn't text"))
                    continue
                if text == before:
                    continue                     # as the game has it: not judged here
                if text == "":
                    if not (old is not None and before in ("", None)):
                        add(Finding("warning", "empty", name, key, lang, "the value is empty"
                                    + (f"; the game's is {_clip(before)!r}" if before else "")))
                    continue
                prior = before if isinstance(before, str) else ""
                args, positional, plain = _scan(text)
                if positional and plain and not (_scan(prior)[1] and _scan(prior)[2]):
                    add(Finding("warning", "placeholders-mixed", name, key, lang, f"placeholders {_show(text)} mix "
                                "positional (%1$s) and plain (%s) forms (heuristic: printf leaves that undefined)"))
                if isinstance(before, str):
                    want = _arguments(before)
                    if want != args:
                        how = (f"takes {_n(len(args), 'argument')}, the game's takes {len(want)}"
                               if len(args) != len(want)
                               else "takes as many arguments, but in another order or of another type")
                        add(Finding("error", "placeholders", name, key, lang,
                                    f"placeholders: {_show(text)}; the game's string has {_show(before)}. This one "
                                    f"{how}. If the game formats this key itself (it does for some), it crashes or "
                                    "garbles"))
                problem = _colour_problem(text)
                if problem and problem != _colour_problem(prior):
                    add(Finding("note", "colour-code", name, key, lang, problem))
                found = _ESCAPE.findall(text)
                if len(found) > len(_ESCAPE.findall(prior)):
                    add(Finding("note", "escape", name, key, lang, f"the text holds a literal backslash sequence "
                                f"({found[0]!r}), which shows as typed; in the JSON a line break is \\n with one "
                                "backslash (heuristic)"))
        for lacking, keys in sorted(missing.items(), key=lambda kv: -len(kv[1])):
            add(Finding("warning", "languages", name, "", "", f"{_n(len(keys), 'string')} {'lacks' if len(keys) == 1 else 'lack'} "
                        f"the language field{'' if len(lacking) == 1 else 's'} {', '.join(lacking)} (the mod's files carry "
                        f"{len(res.languages)}): {_keys(keys)}"))
        for same, keys in sorted(stale.items(), key=lambda kv: -len(kv[1])):
            add(Finding("warning", "languages", name, "", "", f"{_n(len(keys), 'string')} changed in enUS but keep "
                        f"the game's text in {', '.join(same)}: {_keys(keys)}. Change every language you support, or "
                        "non-English clients show vanilla text that contradicts the mod"))
        # The mod's file replaces the game's whole file of that name: its records must all be there.
        gone = [key for lower, key in vanilla_keys.get(name.lower(), {}).items() if lower not in here]
        if gone:
            add(Finding("error", "missing-keys", name, "", "", f"{_n(len(gone), 'key')} of the game's file "
                        f"{'is' if len(gone) == 1 else 'are'} missing from the mod's: {_keys(gone)}. A mod's file "
                        "replaces the game's whole file, and a missing record shows its key in game; ship a "
                        "complete copy"))

    # The next free id: count up from where the game says, skipping every low 16 bits in use.
    if start_id is not None:
        n = start_id
        res.next_free_from = f"{n} (from next_string_id.txt)"
    else:
        n = top + 1
        res.next_free_from = f"{n} (one above the highest id below 65,536 in the game's files given)"
    while n < ID_LIMIT and n in used16:
        n += 1
    res.next_free = n if n < ID_LIMIT else None
    res.free_left = sum(1 for i in range(n, ID_LIMIT) if i not in used16)
    order = {s: i for i, s in enumerate(SEVERITIES)}
    res.findings.sort(key=lambda f: order[f.severity])
    return res


def report(res: Result, limit: int = 100) -> str:
    n = Counter(f.severity for f in res.findings)
    out = [f"Mod: {_n(res.mod_files, 'file')}, {_n(res.mod_strings, 'string')} "
           f"({res.changed_keys:,} with keys the game has, {res.new_keys:,} new). "
           f"Game: {_n(res.vanilla_files, 'file')}, {_n(res.vanilla_strings, 'string')}. "
           f"Language fields in the mod: {', '.join(res.languages) or 'none'}."]
    if res.findings:
        by_check = Counter((f.severity, f.check) for f in res.findings)
        out.append(f"{_n(n['error'], 'error')}, {_n(n['warning'], 'warning')}, {_n(n['note'], 'note')}: "
                   + "; ".join(f"{c} {s} {k}" for (s, k), c in sorted(by_check.items(),
                                                                          key=lambda i: SEVERITIES.index(i[0][0]))))
        out += [f.line() for f in res.findings[:limit]]
        if len(res.findings) > limit:
            out.append(f"... {len(res.findings) - limit} more; raise limit to see them.")
    else:
        out.append("Nothing wrong found by these checks.")
    if res.next_free is None:
        out.append(f"Next free id: none; counting up from {res.next_free_from} runs past 65,535.")
    else:
        out.append(f"Next free id: {res.next_free} (counting up from {res.next_free_from}, skipping low 16 bits in "
                   f"use by the game's files given and by the mod); {res.free_left:,} ids free from there below "
                   "65,536.")
    return "\n".join(out)
