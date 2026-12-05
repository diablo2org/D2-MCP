"""
Match the functions of one game version to another's, from the fingerprints in the index (internals.py).

A wrong address costs a modder far more than a missing one, so every rule needs evidence that points to exactly
one function on each side, and anything contradictory is dropped rather than resolved:

- exact   the same export ordinal in the same DLL, and only where the DLL's ordinals are verified stable between
          the two versions: of the exports that can also be matched by the strong rule, at least 5 must be
          checkable and no more than 1 in 100 may land on a different ordinal. Blizzard renumbered exports in
          some patches (all of them in some DLLs, a few in others); where the check fails, or can't be made,
          ordinals are not used at all.
- strong  strings and distinctive constants that occur in exactly one function of each version, all pointing at
          the same pair (at least one such string, or three such constants), the two functions also agreeing on
          most of their other strings, their length and how many functions they call; or decompiled code that
          is identical once addresses and names are taken out, found once in each version, 12 lines or longer.
- weak    structure only: two already matched functions call the same number of functions in the same order, so
          their unmatched callees pair up by position; kept only when nothing else claims either side.
- none    everything else.

Versions with DLLs are matched binary to binary. When only one side has the DLLs (1.14b and later link them
into Game.exe) every binary is pooled and only strings, constants and structure are used.
The result for a pair of versions is computed once and cached in the index's `map` table.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict

from . import internals

MIN_UNIQUE_STRING = 6       # shorter strings ('%s', 'rb') are too easy to share by accident
MIN_UNIQUE_CONSTS = 3       # constants alone: at least this many unique ones
MIN_STRING_OVERLAP = 0.5    # share of the larger side's strings the two functions must have in common
MIN_CONST_OVERLAP = 0.5
MIN_SHAPE_LINES = 12        # identical code counts only for functions at least this long
SIZE_FACTOR = 2.5
WEAK_SIZE_FACTOR = 2.0
WEAK_MIN_CONFIRMED = 1
ORDINAL_MIN_CHECKED = 5
ORDINAL_MAX_DISAGREE = 0.01   # one export in a hundred may disagree (the string evidence itself errs about that often)
MAX_LABEL_SHARE = 0.02      # above this share of label-only strings, compare all strings as labels
WEAK_ROUNDS = 8
CONFIDENCES = ("exact", "strong", "weak")


class Fn:
    __slots__ = ("binary", "addr", "name", "lines", "strs", "consts", "callees", "imports", "shape", "tokens", "refs")

    def __init__(self, binary, addr, name, lines, strs, consts, callees, imports, shape):
        self.binary, self.addr, self.name, self.lines = binary, addr, name, lines
        self.strs, self.consts, self.callees, self.imports, self.shape = strs, consts, callees, imports, shape
        self.tokens: frozenset = frozenset()
        self.refs: list = []  # what it calls, in order: (binary, addr) of a function, or ('?', name) when unknown

    @property
    def key(self):
        return (self.binary, self.addr)


def load(db: sqlite3.Connection, version: str) -> dict[str, list[Fn]]:
    """Every function of a version by binary, with `refs` resolved: its own binary's functions by address or
    name, and imported ordinals where exactly one DLL can be meant."""
    out: dict[str, list[Fn]] = defaultdict(list)
    for b, a, n, lines, s, c, cal, imp, sh in db.execute(
            "SELECT binary, addr, name, lines, strs, consts, callees, imports, shape FROM fn WHERE version=? ORDER BY binary, addr", (version,)):
        out[b].append(Fn(b, a, n, lines, json.loads(s), json.loads(c), json.loads(cal), json.loads(imp), sh))
    exporters: dict[int, list] = defaultdict(list)  # ordinal -> [(binary, addr)]
    for b, o, a in db.execute("SELECT binary, ordinal, addr FROM exp WHERE version=?", (version,)):
        exporters[o].append((b, a))
    imported: dict = defaultdict(set)  # (binary, ordinal) -> modules it is imported from, when the import table is known
    for b, o, dll in db.execute("SELECT binary, ordinal, dll FROM imp WHERE version=?", (version,)):
        imported[(b, o)].add(internals.module_of(dll))
    for b, fs in out.items():
        addrs = {f.addr for f in fs}
        names = Counter(f.name for f in fs)
        by_name = {f.name: f.addr for f in fs if names[f.name] == 1}
        for f in fs:
            refs = [(b, c) if c in addrs else ("?", f"{c:08x}") for c in f.callees]
            for n in f.imports:
                if n in by_name and not n.startswith("Ordinal_"):
                    if by_name[n] != f.addr:
                        refs.append((b, by_name[n]))
                elif n.startswith("Ordinal_") and n[8:].isdigit():
                    o = int(n[8:])
                    cands = [e for e in exporters.get(o, ()) if e[0] != b]
                    if (b, o) in imported:
                        cands = [e for e in cands if internals.module_of(e[0]) in imported[(b, o)]]
                    refs.append(cands[0] if len(cands) == 1 else ("?", n))
            f.refs = refs
    return out


def _is_merged(bins) -> bool:
    mods = {internals.module_of(b) for b in bins}
    return "d2common" not in mods and "game" in mods


def _tokenize(fa: list[Fn], fb: list[Fn]) -> None:
    def label_share(fs):
        n = sum(len(f.strs) for f in fs)
        return sum(1 for f in fs for s in f.strs if s.startswith("\0")) / n if n else 0.0

    as_labels = max(label_share(fa), label_share(fb)) > MAX_LABEL_SHARE
    for f in fa + fb:
        toks = set()
        for s in f.strs:
            is_label = s.startswith("\0")
            if as_labels or is_label:
                k = internals.label_key(s[1:] if is_label else s, is_label)
                if len(k) >= MIN_UNIQUE_STRING:
                    toks.add(("L", k))
            elif len(s) >= MIN_UNIQUE_STRING:
                toks.add(("S", s))
        toks.update(("C", c) for c in f.consts)
        f.tokens = frozenset(toks)


def _similar_size(f: Fn, g: Fn, factor: float = SIZE_FACTOR) -> bool:
    lo, hi = sorted((f.lines, g.lines))
    return hi <= lo * factor + 10


def _similar_calls(f: Fn, g: Fn) -> bool:
    lo, hi = sorted((len(f.refs), len(g.refs)))
    return hi <= lo * 2 + 2


def _show(tok) -> str:
    kind, v = tok
    if kind == "C":
        return f"0x{v:x}"
    s = v if len(v) <= 48 else v[:45] + "..."
    return json.dumps(s) + (" (as labelled)" if kind == "L" else "")


def _strong_tokens(fa: list[Fn], fb: list[Fn]) -> dict:
    """{A key: (B key, evidence)} from strings and constants that occur in one function on each side."""
    dfa, dfb = Counter(), Counter()
    owner_a, owner_b = {}, {}
    for f in fa:
        for t in f.tokens:
            dfa[t] += 1
            owner_a[t] = f
    for g in fb:
        for t in g.tokens:
            dfb[t] += 1
            owner_b[t] = g
    votes: dict = defaultdict(lambda: defaultdict(list))  # A key -> B key -> tokens
    for t, n in dfa.items():
        if n == 1 and dfb.get(t) == 1:
            votes[owner_a[t].key][owner_b[t].key].append(t)
    claimed_b = Counter(bk for v in votes.values() for bk in v)
    by_a = {f.key: f for f in fa}
    by_b = {g.key: g for g in fb}
    out = {}
    for ak, cands in votes.items():
        if len(cands) != 1:
            continue  # its unique tokens point at different functions
        (bk, toks), = cands.items()
        if claimed_b[bk] != 1:
            continue  # another function's unique tokens point there too
        f, g = by_a[ak], by_b[bk]
        nstr = sum(1 for t in toks if t[0] != "C")
        ncon = len(toks) - nstr
        if not (nstr >= 1 or ncon >= MIN_UNIQUE_CONSTS) or not _similar_size(f, g) or not _similar_calls(f, g):
            continue
        # Inlining moves a string into a caller: the two must also agree on most of what else they refer to.
        sa = {t for t in f.tokens if t[0] != "C"}
        sb = {t for t in g.tokens if t[0] != "C"}
        if sa or sb:
            if len(sa & sb) < MIN_STRING_OVERLAP * max(len(sa), len(sb)):
                continue
        if not nstr:
            ca, cb = f.tokens - sa, g.tokens - sb
            if len(ca & cb) < MIN_CONST_OVERLAP * max(len(ca), len(cb)):
                continue
        toks.sort(key=lambda t: (t[0] == "C", -len(str(t[1]))))
        what = " and ".join(x for x in (f"{nstr} string{'s' if nstr != 1 else ''}" if nstr else "", f"{ncon} constant{'s' if ncon != 1 else ''}" if ncon else "") if x)
        out[ak] = (bk, f"{what} found in only this function in each version: " + ", ".join(_show(t) for t in toks[:3]) + (" ..." if len(toks) > 3 else ""))
    return out


def _strong_shape(fa: list[Fn], fb: list[Fn]) -> dict:
    """{A key: (B key, evidence)}: the same code once addresses and names are stripped, found once on each side."""
    ca = Counter(f.shape for f in fa)
    cb = Counter(g.shape for g in fb)
    by_shape = {g.shape: g for g in fb}
    out = {}
    for f in fa:
        if f.lines >= MIN_SHAPE_LINES and ca[f.shape] == 1 and cb.get(f.shape) == 1:
            g = by_shape[f.shape]
            out[f.key] = (g.key, f"identical decompiled code ({f.lines} lines) once addresses and names are taken out, found once in each version")
    return out


def _strong(fa: list[Fn], fb: list[Fn]) -> dict:
    tok, shp = _strong_tokens(fa, fb), _strong_shape(fa, fb)
    out = {}
    taken = Counter(bk for bk, _ in tok.values()) + Counter(bk for ak, (bk, _) in shp.items() if tok.get(ak, (bk,))[0] != bk or ak not in tok)
    for ak in set(tok) | set(shp):
        t, s = tok.get(ak), shp.get(ak)
        if t and s:
            if t[0] != s[0]:
                continue  # the two kinds of evidence disagree
            out[ak] = (t[0], t[1] + "; also " + s[1])
        else:
            out[ak] = t or s
    # Nothing may be claimed twice.
    claimed = Counter(bk for bk, _ in out.values())
    return {ak: v for ak, v in out.items() if claimed[v[0]] == 1}


def _exports(db, version, binary) -> dict[int, tuple[int, str | None]]:
    return {o: (a, n) for o, a, n in db.execute("SELECT ordinal, addr, name FROM exp WHERE version=? AND binary=?", (version, binary))}


def _exact(db, va, vb, ba, bb, strong) -> tuple[dict, str]:
    """{A key: (B key, evidence)} by export ordinal where ordinals are verified stable, and a note on the check."""
    ea, eb = _exports(db, va, ba), _exports(db, vb, bb)
    shared = sorted(set(ea) & set(eb))
    if not ea or not eb:
        return {}, ""
    checked = agree = 0
    for o in shared:
        s = strong.get((ba, ea[o][0]))
        if s:
            checked += 1
            agree += s[0] == (bb, eb[o][0])
    if checked < ORDINAL_MIN_CHECKED:
        return {}, f"{ba}: export ordinals not used (only {checked} exports could be checked against strings, constants and code; {ORDINAL_MIN_CHECKED} needed)"
    if (checked - agree) > ORDINAL_MAX_DISAGREE * checked:
        return {}, f"{ba}: export ordinals were renumbered between {va} and {vb} ({agree} of {checked} checkable exports kept their ordinal), so ordinals are not used"
    note = f"{ba}: export ordinals stable between {va} and {vb} ({agree} of {checked} checkable exports agree)"
    out = {}
    # Several ordinals can share one address (stubs); an address is matched only if all its ordinals agree.
    targets: dict = defaultdict(set)
    for o in shared:
        targets[ea[o][0]].add(eb[o][0])
    back: dict = defaultdict(set)
    for a, bs in targets.items():
        for b in bs:
            back[b].add(a)
    ords_a: dict = defaultdict(list)
    for o in shared:
        ords_a[ea[o][0]].append(o)
    for a, bs in targets.items():
        if len(bs) != 1:
            continue
        b, = bs
        if len(back[b]) != 1:
            continue
        s = strong.get((ba, a))
        if s and s[0] != (bb, b):
            continue  # strings say otherwise: leave it unmatched
        os_ = ords_a[a]
        out[(ba, a)] = ((bb, b), f"export #{os_[0]}{' (and ' + ', '.join('#' + str(o) for o in os_[1:4]) + ')' if len(os_) > 1 else ''} of {ba} in both; "
                        f"ordinals verified stable between {va} and {vb} for this DLL ({agree} of {checked} checkable exports agree)")
    return out, note


def _weak(by_a: dict, by_b: dict, fwd: dict, allowed) -> dict:
    """{A key: (B key, evidence)} from structure: what already matched functions call.
    by_a/by_b: every function by key; fwd: matches so far; allowed(f, g): may these two be paired at all."""
    fwd = dict(fwd)
    rev = {b: a for a, b in fwd.items()}
    found: dict = {}
    for _ in range(WEAK_ROUNDS):
        votes: dict = defaultdict(lambda: defaultdict(list))
        for ak, bk in fwd.items():
            f, g = by_a.get(ak), by_b.get(bk)
            if f is None or g is None or not f.refs or len(f.refs) != len(g.refs):
                continue
            ok, confirmed = True, 0
            for x, y in zip(f.refs, g.refs):
                if x in fwd or y in rev:
                    if fwd.get(x) != y:
                        ok = False
                        break
                    confirmed += 1
            if not ok or confirmed < WEAK_MIN_CONFIRMED:
                continue
            for i, (x, y) in enumerate(zip(f.refs, g.refs)):
                if x not in fwd and y not in rev and x in by_a and y in by_b:
                    votes[x][y].append((f, g, i, len(f.refs), confirmed))
        claimed = Counter(y for v in votes.values() for y in v)
        new = {}
        for x, cands in votes.items():
            if len(cands) != 1:
                continue
            (y, why), = cands.items()
            if claimed[y] != 1:
                continue
            f, g = by_a[x], by_b[y]
            if not allowed(f, g) or not _similar_size(f, g, WEAK_SIZE_FACTOR) or len(f.refs) != len(g.refs):
                continue
            sa = {t for t in f.tokens if t[0] != "C"}
            sb = {t for t in g.tokens if t[0] != "C"}
            if (sa or sb) and len(sa & sb) < MIN_STRING_OVERLAP * max(len(sa), len(sb)):
                continue  # they refer to different strings
            pf, pg, i, n, confirmed = why[0]
            new[x] = (y, f"structure only: call {i + 1} of {n} in {pf.name} @{pf.addr:08x} and in its match {pg.name} @{pg.addr:08x}"
                         f" ({confirmed} of the other calls already matched{', ' + str(len(why)) + ' callers agree' if len(why) > 1 else ''})")
        if not new:
            break
        for x, (y, ev) in new.items():
            fwd[x] = y
            rev[y] = x
        found.update(new)
    return found


def compute(db: sqlite3.Connection, va: str, vb: str) -> tuple[dict, str]:
    """{(binary, addr) in va: ((binary, addr) in vb, confidence, evidence)}, and notes on how the pair was matched."""
    A, B = load(db, va), load(db, vb)
    notes = []
    pooled = _is_merged(A) != _is_merged(B)
    if pooled:
        groups = [(sorted(A), sorted(B))]
        notes.append(f"One of {va} and {vb} has the DLLs linked into Game.exe, so all binaries are matched together and export ordinals don't apply")
    else:
        mods_b = {internals.module_of(b): b for b in B}
        groups = [([a], [mods_b[internals.module_of(a)]]) for a in sorted(A) if internals.module_of(a) in mods_b]
    result: dict = {}
    used_b = set()
    for bins_a, bins_b in groups:
        fa = [f for b in bins_a for f in A[b]]
        fb = [f for b in bins_b for f in B[b]]
        _tokenize(fa, fb)
        strong = _strong(fa, fb)
        exact: dict = {}
        if not pooled:
            exact, note = _exact(db, va, vb, bins_a[0], bins_b[0], strong)
            if note:
                notes.append(note)
        for ak, (bk, ev) in exact.items():
            used_b.add(bk)
            result[ak] = (bk, "exact", ev)
        for ak, (bk, ev) in strong.items():
            if ak in result or bk in used_b:
                continue
            used_b.add(bk)
            result[ak] = (bk, "strong", ev)
    by_a = {f.key: f for fs in A.values() for f in fs}
    by_b = {g.key: g for gs in B.values() for g in gs}
    allowed = (lambda f, g: True) if pooled else (lambda f, g: internals.module_of(f.binary) == internals.module_of(g.binary))
    for ak, (bk, ev) in _weak(by_a, by_b, {a: v[0] for a, v in result.items()}, allowed).items():
        result[ak] = (bk, "weak", ev)
    return result, "\n".join(notes)


def ensure(db: sqlite3.Connection, va: str, vb: str) -> str:
    """Compute and cache the pair if it isn't cached; returns the notes."""
    row = db.execute("SELECT note FROM mapped WHERE from_v=? AND to_v=?", (va, vb)).fetchone()
    if row:
        return row[0]
    result, note = compute(db, va, vb)
    db.execute("DELETE FROM map WHERE from_v=? AND to_v=?", (va, vb))
    db.executemany("INSERT INTO map VALUES (?,?,?,?,?,?,?,?)",
                   [(va, vb, ak[0], ak[1], bk[0], bk[1], conf, ev) for ak, (bk, conf, ev) in result.items()])
    db.execute("INSERT OR REPLACE INTO mapped VALUES (?,?,?)", (va, vb, note))
    db.commit()
    return note


def lookup(db: sqlite3.Connection, va: str, vb: str, binary: str, addr: int):
    """(to_binary, to_addr, confidence, evidence) or None; ensure() first."""
    return db.execute("SELECT to_bin, to_addr, confidence, evidence FROM map WHERE from_v=? AND to_v=? AND from_bin=? AND from_addr=?",
                      (va, vb, binary, addr)).fetchone()
