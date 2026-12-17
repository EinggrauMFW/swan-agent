"""Check that every number in a report appears in the result files it cites.

Reports written with the ``swan-site-report`` skill tag each sentence, bullet or table row
with source tags such as ``[S4]`` or ``[S8, S14]``, and list in a *Source Register* table
(``| Tag | File | ... |``) which result files each tag stands for. This module reads the
report, extracts every number from each tagged block, and looks for it in the files of the
tags that block cites, within the rounding the report uses (``1.99`` matches anything in
``[1.985, 1.995]``; ``961`` matches ``960.7``).

How strict it is
----------------
A plain "is this value somewhere in the cited files" test is far too weak: a 2-decimal
number has a good chance of turning up by accident in a JSON file with a few thousand
floats. So the check is scoped:

* **Identifiers.** When a block names a point or station (``PRATU_PORT``, ``S022``,
  ``OFFSHORE`` in backticks...) and that name occurs in the cited files, the number must be
  found on a line (text files) or under a JSON object that carries that name. Found only
  elsewhere in the file it is reported as *weak*.
* **Bulk arrays** (``.npz``/``.npy`` and JSON lists of more than ``BULK`` numbers) only give
  *weak* matches.
* **Units.** The value must match as written. Rescaling is tried only when the report text
  right after the number, or the table column header, says so: ``%`` (x100), ``cm``
  (/100 from metres), ``mm``, ``kW`` (/1000 from W), ``million`` / ``10^6`` (/1e6 or
  x1000 from thousands), and ``1:N`` slopes (1/x). Signs must agree, except for latitudes
  and longitudes written with a hemisphere letter (``7.75S``) and magnitudes written after
  "by" ("underestimated by 0.45 m" against a bias of -0.45).

What it skips: years (1900-2100), integers below ``min_int`` (default 10: counts such as
"2 passes"), dates and clock times, figure/table/section/equation/clause/PR numbers, version
strings, and tokens glued to letters (``Tm01``, ``v4.5.1``). Numbers derived by hand
(ratios, differences, sector edges) can be accepted, with the reason, by an HTML comment
in the same block (the comment is invisible in the rendered report)::

    <!-- numcheck: ok 2.1 (100 yr / 47 yr record) -->
    <!-- numcheck: skip (worked example, not a result) -->

Run::

    python -m swanagent.numcheck docs/examples/pelabuhanratu/report.md --root . --root ARCHIVE

``--root`` may be given several times: register paths are looked up under each root (the
repo for ``docs/`` paths, the run archive for run outputs). A number not found while some
of its block's tags have no files under the roots is reported as *unverifiable* rather than
failed (the missing file may hold it); ``--strict`` fails on unverifiable and
weak matches and on untagged numbers too. ``--mutants`` measures how discriminating the
check is on this report: it nudges every found number by a few rounding units and counts
how many of the wrong values would still pass.
"""
from __future__ import annotations

import argparse
import glob
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

TEXT_EXT = {".md", ".txt", ".yaml", ".yml", ".csv", ".py", ".swn", ".tab", ".prt"}
BULK = 50
TAG_RE = re.compile(r"\[(S\d+(?:\s*,\s*S\d+)*)\]")
TAG_IN_LIST_RE = re.compile(r"S\d+")
COMMENT_RE = re.compile(r"<!--\s*numcheck:\s*(ok|skip)\b(.*?)-->", re.S)
# <!-- numcheck: stale S14 (reason) -->: the files at a tag's register path are not the ones the
# report used; its numbers are then reported as unverifiable instead of checked against them
STALE_RE = re.compile(r"<!--\s*numcheck:\s*stale\s+(S\d+)\b(.*?)-->", re.S)
SRC_NUM_RE = re.compile(r"(?<![A-Za-z_\d.])[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?")
REP_NUM_RE = re.compile(r"(?<![A-Za-z_\d.^{])(\d+(?:\.\d+)?)(?![\d])")
UNIT_SUFFIX = {"x", "m", "s", "km", "h", "e", "n", "w", "yr", "mm", "cm", "deg", "kw", "mwh", "l"}
ID_RE = re.compile(r"`([A-Za-z][A-Za-z0-9_]*)`|\b([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+|S\d{3})\b")
NOT_IDS = {"GUESSED", "JONSWAP", "SWAN", "TPAR", "GEV", "GPD", "DIFFRAC", "OBSTACLE", "SETUP", "TRANSP",
           "TMM10", "GEN3", "VEL", "SURFBEAT", "HOTSTART", "BOUNDSPEC", "NAUTICAL"}
MONTHS = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"
STRIP_PATTERNS = [
    r"<!--.*?-->",
    r"\]\([^)]*\)",  # link / image targets
    TAG_RE.pattern,
    r"(?:Figures?|Fig\.|Tables?|Sections?|Appendix|Annex|Ch\.|Chapter|Part|eqs?\.|Eqs?\.|Cl\.|Clause|"
    r"PR|Rev|Revision|Class|Level|Phase|Step)\s*[A-Z]?\d+(?:\.\d+)*(?:\s*(?:[-–,]|and|to)\s*\d+(?:\.\d+)*)*",
    r"\b(?:ISO|IEC|TS|BS|SNI|EM|DNVGL-RP-|DNV-RP-|RP-|No\.|Pd T)[\w\s.\-/:]*?\d[\d\-.:/]*",
    r"SWAN\s+\d+\.\d+\w*",
    r"\b\d{2}(?:\.\d)?\s*%\s*(?=(?:bootstrap\s+)?(?:CI|confidence|bootstrap|interval|:))",
    rf"\d{{1,2}}(?:\s*[-–]\s*\d{{1,2}})?\s+{MONTHS}",
    rf"{MONTHS}\s+\d{{1,2}}\b",
    r"\b\d{2}:\d{2}(?::\d{2})?\b",  # clock times (two-digit hours, so 1:20 slopes stay)
    r"\b\d{1,2}\s*UTC\b",
    r"\d{4}-\d{2}-\d{2}(?:T\d{2}(?::\d{2})?)?",
    r"10\^\{?-?\d+\}?",
    r"_\{[^}]*\}",
    r"\\[A-Za-z]+",
]
STRIP_RE = re.compile("|".join(f"(?:{p})" for p in STRIP_PATTERNS), re.S)


@dataclass
class Block:
    line: int
    text: str
    tags: list
    ok: set = field(default_factory=set)
    skip: bool = False
    reason: str = ""
    header: list | None = None  # table column headers, for table rows


@dataclass
class Number:
    text: str
    value: float
    decimals: int
    hints: tuple = ()


@dataclass
class Record:
    """A piece of a source file: one text line, one JSON object's numbers, or one array."""
    context: str
    values: np.ndarray
    bulk: bool = False


def _decimals(s: str) -> int:
    return len(s.split(".")[1]) if "." in s else 0


# ----------------------------------------------------------------------------- report side

def split_blocks(md: str) -> list[Block]:
    """Split markdown into checkable blocks: each table row, and each paragraph / list item.

    Front matter, headings and code fences are left out. Table rows carry their header.
    """
    lines = md.splitlines()
    blocks, cur, start = [], [], 0
    in_code = False
    in_front = bool(lines) and lines[0].strip() == "---"
    header = None

    def flush():
        nonlocal cur
        if cur:
            blocks.append(_make_block(start, "\n".join(cur)))
        cur = []

    for i, raw in enumerate(lines, 1):
        s = raw.strip()
        if in_front:
            if i > 1 and s == "---":
                in_front = False
            continue
        if s.startswith("```"):
            flush(); in_code = not in_code; continue
        if in_code:
            continue
        if not s.startswith("|"):
            header = None
        if not s or s.startswith("#"):
            flush(); continue
        if s.startswith("|"):
            flush()
            cells = [c.strip() for c in s.strip("|").split("|")]
            if re.fullmatch(r"[\s:|-]+", s.strip("|")):
                continue
            if header is None:
                header = cells
                continue
            b = _make_block(i, s)
            b.header = header
            blocks.append(b)
            continue
        if re.match(r"([-*+]|\d+\.)\s", s) or s.startswith("![") or s.startswith(">"):
            flush()
        if not cur:
            start = i
        cur.append(s)
    flush()
    return [b for b in blocks if b.text]


def _make_block(line: int, text: str) -> Block:
    tags = sorted({t for m in TAG_RE.finditer(text) for t in TAG_IN_LIST_RE.findall(m.group(1))},
                  key=lambda t: int(t[1:]))
    b = Block(line, text, tags)
    for m in COMMENT_RE.finditer(text):
        if m.group(1) == "skip":
            b.skip, b.reason = True, m.group(2).strip()
        else:
            rest = m.group(2)
            b.ok |= set(re.findall(r"[-+]?\d+(?:\.\d+)?", rest.split("(")[0]))
            b.reason = rest.strip()
    return b


def _hints(after: str, before: str, header: str = "") -> tuple:
    a = after[:12].lower()
    h = []
    if a.lstrip().startswith("%"):
        h.append("percent")
    if re.match(r"\s*cm\b", a):
        h.append("cm")
    if re.match(r"\s*mm\b", a):
        h.append("mm")
    if re.match(r"\s*kw\b", a) or "kw" in header.lower():
        h.append("kilo")
    if re.match(r"\s*million", a) or "10^6" in header or "million" in header.lower():
        h.append("million")
    if re.search(r"1\s*:\s*$", before):
        h.append("slope")
    return tuple(h)


def report_numbers(text: str, min_int: int = 10, header: str = "") -> list[Number]:
    """Numbers in one block of report text that should be traceable to a source."""
    raw = text.replace("−", "-").replace(" ", " ")
    clean = STRIP_RE.sub(lambda m: " " * len(m.group(0)), raw)
    out = []
    last_end = 0
    for m in REP_NUM_RE.finditer(clean):
        tok = m.group(1)
        after = clean[m.end():]
        tail = re.match(r"[A-Za-z]+", after)
        if tail and tail.group(0).lower() not in UNIT_SUFFIX:
            continue
        if re.match(r"\.\d", after):  # version strings like 4.5.1
            continue
        v = float(tok)
        if "." not in tok and (1900 <= v <= 2100 or v < min_int):
            continue
        before = clean[max(0, m.start() - 6):m.start()]
        # a hyphen is a minus sign after a space, bracket, '|', '/', '=', '~' or at the start
        if re.search(r"(?:^|[\s(|/=~;:,])-$", clean[max(0, m.start() - 2):m.start()]) or \
                (m.start() == 1 and clean[0] == "-"):
            v = -v
            tok = "-" + tok
        # 7.75S / 7.5W are negative latitudes / longitudes (also under a "Latitude (S)" header)
        hints = _hints(after, before, header)
        # 7.75S / 7.5W (or a "Latitude (S)" column) are negative latitudes / longitudes; the
        # source may write them either way (-7.75 or 7.75S), so both signs are tried
        if (tail and tail.group(0) in ("S", "W")) or re.search(r"\((?:deg\s*)?[SW]\)", header):
            v, tok = -v, ("-" + tok if not tok.startswith("-") else tok[1:])
            hints += ("hemisphere",)
        # "underestimated by 0.45-0.60 m": a magnitude, the source may store it as a negative bias
        if re.search(r"\bby\s*~?$", clean[max(0, m.start() - 6):m.start()]) or (
                out and "magnitude" in out[-1].hints and re.fullmatch(r"\s*[-–]\s*", clean[last_end:m.start()])):
            hints += ("magnitude",)
        out.append(Number(tok, v, _decimals(tok), hints))
        last_end = m.end()
    return out


def block_ids(text: str) -> set:
    ids = set()
    for a, b in ID_RE.findall(text):
        t = a or b
        if t in NOT_IDS or len(t) < 3:
            continue
        if a and not (re.search(r"[A-Z]", t) and (t.isupper() or "_" in t or re.search(r"\d", t))):
            continue  # backticked but not a name (e.g. `harb`, `swh`)
        ids.add(t)
    return ids


def scope_ids(b: Block) -> set:
    """Names that scope a block's numbers: those of a table row, or of a block naming one point.

    A paragraph that names several points mixes their numbers, so it is not scoped.
    """
    ids = block_ids(b.text)
    return ids if (b.header or (len(ids) == 1 and len(b.text) < 200)) else set()


def segments(b: Block, min_int: int = 10) -> list[tuple[list, list]]:
    """``[(tags, numbers)]`` for a block.

    A table row is one segment (its tags cover every cell; each cell is read with its column
    header for unit hints). Prose is cut after each tag group, so in "A is 1.2 m [S1]. B is
    3.4 m [S2]." the 1.2 is looked for in S1's files and the 3.4 in S2's. Text after the last
    tag group belongs to that group.
    """
    if b.header:
        cells = [c.strip() for c in b.text.strip().strip("|").split("|")]
        nums = []
        for j, c in enumerate(cells):
            nums += report_numbers(c, min_int, b.header[j] if j < len(b.header) else "")
        return [(b.tags, nums)]
    out, pos = [], 0
    for m in TAG_RE.finditer(b.text):
        tg = sorted(set(TAG_IN_LIST_RE.findall(m.group(1))), key=lambda t: int(t[1:]))
        out.append((tg, report_numbers(b.text[pos:m.end()], min_int)))
        pos = m.end()
    rest = report_numbers(b.text[pos:], min_int)
    if out:
        out[-1] = (out[-1][0], out[-1][1] + rest)
    else:
        out.append(([], rest))
    return out


# ----------------------------------------------------------------------------- source side

def parse_register(md: str) -> dict[str, list[str]]:
    """``{tag: [path, ...]}`` from the report's source register table (``| Tag | File | ...``)."""
    reg: dict[str, list[str]] = {}
    header = None
    for raw in md.splitlines():
        s = raw.strip()
        if not s.startswith("|"):
            header = None
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if header is None:
            low = [c.lower() for c in cells]
            if "tag" in low and any(c.startswith("file") for c in low):
                header = low
            else:
                header = []
            continue
        if not header or re.fullmatch(r"[\s:|-]+", s.strip("|")):
            continue
        tag = cells[header.index("tag")] if len(cells) > header.index("tag") else ""
        if not re.fullmatch(r"S\d+", tag):
            continue
        paths = [p for c in cells for p in re.findall(r"`([^`]+)`", c)]
        reg.setdefault(tag, []).extend(p for p in paths if re.search(r"\.\w+$|\*", p) and " " not in p)
    return reg


def register_lines(md: str) -> set:
    """Line numbers of the source register table (left out of the check)."""
    out, on = set(), False
    for i, raw in enumerate(md.splitlines(), 1):
        s = raw.strip()
        if re.match(r"\|\s*Tag\s*\|\s*File", s, re.I):
            on = True
        elif not s.startswith("|"):
            on = False
        if on:
            out.add(i)
    return out


def resolve_register(reg: dict, roots: list[Path]) -> tuple[dict, dict]:
    """Map each tag's register paths to files under ``roots``.

    A path not found as given is also tried next to the tag's previous path, so
    ``a/b/results.md, summary.json`` finds ``a/b/summary.json``.
    Returns ``({tag: [files]}, {tag: [paths not found]})``.
    """
    found, missing = {}, {}
    for tag, paths in reg.items():
        files, miss, prev = [], [], None
        for p in paths:
            cands = [Path(p)]
            if prev is not None:
                cands += [prev / p, prev.parent / p]
            hit = []
            for c in cands:
                for r in roots:
                    hit = [Path(h) for h in sorted(glob.glob(str(r / c))) if Path(h).is_file()]
                    if hit:
                        break
                if hit:
                    prev = c.parent
                    break
            if hit:
                files += hit
            else:
                miss.append(p)
        found[tag], missing[tag] = files, miss
    return found, missing


def _nums(s: str) -> list:
    out = []
    for m in SRC_NUM_RE.finditer(s):
        try:
            out.append(float(m.group(0)))
        except ValueError:
            pass
    return out


def _json_records(obj, ctx: str, out: list):
    if isinstance(obj, dict):
        names = " ".join(f"{k}={v}" for k, v in obj.items() if isinstance(v, str))
        here = f"{ctx} {names}".strip()
        scal = [float(v) for v in obj.values() if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if scal:
            out.append(Record(here + " " + " ".join(obj), np.asarray(scal)))
        for k, v in obj.items():
            if isinstance(v, (dict, list)):
                _json_records(v, f"{here} {k}", out)
    elif isinstance(obj, list):
        flat = [v for v in obj if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if flat and len(flat) == len(obj):
            out.append(Record(ctx, np.asarray(flat, float), bulk=len(flat) > BULK))
        elif all(isinstance(v, list) for v in obj) and obj:
            vals = np.asarray([x for row in obj for x in (row if isinstance(row, list) else [])
                               if isinstance(x, (int, float))], float)
            out.append(Record(ctx, vals, bulk=len(vals) > BULK))
        else:
            for i, v in enumerate(obj):
                _json_records(v, f"{ctx}[{i}]", out)


def source_records(path: Path) -> list[Record]:
    """A result file as records: lines of text, JSON objects, or arrays (``.npz``/``.npy``)."""
    if path.suffix in (".npz", ".npy"):
        data = np.load(path, allow_pickle=False)
        items = [(k, data[k]) for k in data.files] if path.suffix == ".npz" else [("", data)]
        out = []
        for k, a in items:
            a = np.asarray(a)
            if np.issubdtype(a.dtype, np.number):
                v = a.astype(float).ravel()
                out.append(Record(f"{path.name}:{k}", v[np.isfinite(v)], bulk=True))
        return out
    if path.suffix == ".json":
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError):
            return []
        out: list[Record] = []
        _json_records(obj, "", out)
        return out
    if path.suffix.lower() not in TEXT_EXT:
        return []
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        v = _nums(line)
        if v:
            out.append(Record(line, np.asarray(v, float)))
    return out


# ----------------------------------------------------------------------------- matching

def _scales(num: Number) -> list[tuple[str, float]]:
    """(name, factor) such that ``source * factor`` is what the report writes."""
    s = [("", 1.0)]
    h = set(num.hints)
    if "percent" in h:
        s.append(("x100", 100.0))
    if "cm" in h:
        s.append(("m->cm", 100.0))
    if "mm" in h:
        s.append(("m->mm", 1000.0))
    if "kilo" in h:
        s.append(("W->kW", 1e-3))
    if "million" in h:
        s += [("->million", 1e-6), ("thousand->million", 1e-3)]
    return s


def value_in(num: Number, vals: np.ndarray) -> str | None:
    """How ``num`` (as rounded in the report) is found in ``vals``, or None."""
    vals = np.asarray(vals, float)
    if not len(vals):
        return None
    tol = 0.5 * 10 ** (-num.decimals) * (1 + 1e-9) + 1e-12
    signs = (1.0, -1.0) if {"hemisphere", "magnitude"} & set(num.hints) else (1.0,)
    for name, f in _scales(num):
        for sg in signs:
            v = sg * num.value
            lo, hi = sorted(((v - tol) / f, (v + tol) / f))
            if np.any((vals >= lo) & (vals <= hi)):
                return (name or "as written") + ("" if sg > 0 else ", other sign")
    if "slope" in num.hints and num.value > 0:
        lo, hi = 1 / (num.value + tol), 1 / max(num.value - tol, 1e-12)
        if np.any((vals >= lo) & (vals <= hi)):
            return "1/x"
    return None


def classify(num: Number, records: list[Record], ids: set) -> tuple[str, str]:
    """``("found" | "weak" | "missing", how)`` for one number against a block's records."""
    scoped = [r for r in records if ids and any(re.search(rf"(?<![A-Za-z0-9_]){re.escape(i)}(?![A-Za-z0-9_])",
                                                          r.context) for i in ids)]
    for r in scoped:
        how = value_in(num, r.values)
        if how and not r.bulk:
            return "found", how
    weak = None
    for r in records:
        how = value_in(num, r.values)
        if how is None:
            continue
        if not r.bulk and not scoped:
            return "found", how
        weak = weak or ("bulk array" if r.bulk else "outside the named point's lines") + f", {how}"
    return ("weak", weak) if weak else ("missing", "")


# ----------------------------------------------------------------------------- driver

def check_report(path: str | Path, roots: list[str | Path], min_int: int = 10,
                 tags: list[str] | None = None) -> dict:
    """Check every tagged number of a report against its cited files.

    ``tags`` limits the check to blocks citing at least one of these tags (and looks only in
    those tags' files), e.g. the tags whose sources live in the repository.
    """
    path = Path(path)
    md = path.read_text(encoding="utf-8")
    roots = [Path(r) for r in roots] or [path.parent]
    reg = parse_register(md)
    files, missing_paths = resolve_register(reg, roots)
    stale = {m.group(1): m.group(2).strip() for m in STALE_RE.finditer(md)}
    for t, why in stale.items():
        files[t] = []
        missing_paths[t] = [f"stale: {why or 'archived files are not the run the report used'}"]
    skip_lines = register_lines(md)
    rec_cache: dict[Path, list] = {}

    def recs(tag_list):
        out = []
        for t in tag_list:
            for f in files.get(t, []):
                if f not in rec_cache:
                    rec_cache[f] = source_records(f)
                out += rec_cache[f]
        return out

    res = {"report": str(path), "roots": [str(r) for r in roots],
           "register": {t: [str(f) for f in fs] for t, fs in files.items()},
           "missing_paths": {t: m for t, m in missing_paths.items() if m},
           "unknown_tags": [], "checked": 0, "found": 0, "accepted": 0,
           "weak": [], "mismatches": [], "unverifiable": [], "untagged": [], "skipped_blocks": [],
           "accepted_items": [], "stale_tags": stale}
    unknown = set()
    for b in split_blocks(md):
        if b.line in skip_lines:
            continue
        if b.skip:
            if any(n for _, n in segments(b, min_int)):
                res["skipped_blocks"].append({"line": b.line, "reason": b.reason})
            continue
        ids = scope_ids(b)
        for seg_tags, nums in segments(b, min_int):
            if not nums or (tags is not None and not set(seg_tags) & set(tags)):
                continue
            if not seg_tags:
                res["untagged"].append({"line": b.line, "numbers": [n.text for n in nums], "text": b.text[:160]})
                continue
            unknown |= {t for t in seg_tags if t not in reg}
            use = [t for t in seg_tags if files.get(t) and (tags is None or t in tags)]
            records = recs(use)
            # some cited files are not available (a missing file may hold the number)
            absent = [t for t in seg_tags if not files.get(t) or missing_paths.get(t)]
            for n in nums:
                res["checked"] += 1
                if n.text in b.ok or n.text.lstrip("+-") in b.ok:
                    res["accepted"] += 1
                    res["accepted_items"].append({"line": b.line, "number": n.text, "reason": b.reason})
                    continue
                item = {"line": b.line, "number": n.text, "tags": seg_tags, "text": b.text[:200]}
                status, how = classify(n, records, ids) if use else ("missing", "")
                if status == "found":
                    res["found"] += 1
                elif absent:
                    item["missing_tags"] = absent
                    res["unverifiable"].append(item)
                elif status == "weak":
                    item["how"] = how
                    res["weak"].append(item)
                else:
                    item["searched"] = use
                    item["ids"] = sorted(ids)
                    res["mismatches"].append(item)
    res["unknown_tags"] = sorted(unknown, key=lambda t: int(t[1:]))
    res["undisclosed"] = disclosure_gaps(md, files)
    res["ok"] = not res["mismatches"] and not res["unknown_tags"] and not res["undisclosed"]
    return res


DISCLOSE_RE = re.compile(r"(?i)guess|default|extrapolat|assumed|unspecified|unknown|unverified")


def disclosed_items(path: Path) -> dict[str, list[str]]:
    """``{key: items}`` of non-empty guessed/defaulted/extrapolated lists or unknown provenance in a result JSON."""
    from swanagent.standards import DISCLOSURE_KEYS
    if path.suffix.lower() != ".json":
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[str, list[str]] = {}

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in DISCLOSURE_KEYS and isinstance(v, list) and v:
                    out.setdefault(k, []).extend(str(x) for x in v)
                elif k == "provenance" and isinstance(v, dict):
                    for pname, pentry in v.items():
                        if isinstance(pentry, dict) and pentry.get("source") == "unknown":
                            detail = pentry.get("detail") or "unknown provenance"
                            out.setdefault("unknown_provenance", []).append(f"{pname}: {detail}")
                else:
                    walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(obj)
    return out


def disclosure_gaps(md: str, files: dict) -> list[dict]:
    """Tags whose result JSON lists guessed, defaulted or extrapolated inputs, but where no
    report text citing that tag says so (GUESSED / default / extrapolated / assumed)."""
    gaps = []
    blocks = [b for b in split_blocks(md)]
    for t, fs in files.items():
        items: dict[str, list[str]] = {}
        for f in fs:
            for k, v in disclosed_items(Path(f)).items():
                items.setdefault(k, []).extend(v)
        if not items:
            continue
        said = any(DISCLOSE_RE.search(b.text) for b in blocks
                   if re.search(rf"\b{t}\b", b.text))
        if not said:
            gaps.append({"tag": t, "items": items})
    return gaps


def mutant_rate(path: str | Path, roots: list[str | Path], min_int: int = 10, steps=(3, -3, 7)) -> dict:
    """How many wrong values the check would let through on this report.

    Every number the check finds is nudged by ``steps`` units of its last decimal; the share of
    nudged values still classed as ``found`` is the pass rate of wrong numbers.
    """
    path = Path(path)
    md = path.read_text(encoding="utf-8")
    files, _ = resolve_register(parse_register(md), [Path(r) for r in roots])
    skip_lines = register_lines(md)
    tot = passed = 0
    by: dict = {}
    cache: dict = {}
    for b in split_blocks(md):
        if b.line in skip_lines or b.skip:
            continue
        ids = scope_ids(b)
        kind = "table" if b.header else "prose"
        for seg_tags, nums in segments(b, min_int):
            seg_use = [t for t in seg_tags if files.get(t)]
            seg_rec = []
            for t in seg_use:
                for f in files[t]:
                    if f not in cache:
                        cache[f] = source_records(f)
                    seg_rec += cache[f]
            for n in nums:
                if classify(n, seg_rec, ids)[0] != "found":
                    continue
                for d in steps:
                    m = Number(n.text, n.value + d * 10 ** (-n.decimals), n.decimals, n.hints)
                    if (m.value > 0) != (n.value > 0):
                        continue
                    ok = classify(m, seg_rec, ids)[0] == "found"
                    tot += 1
                    passed += ok
                    by.setdefault(kind, [0, 0])
                    by[kind][0] += 1
                    by[kind][1] += ok
    return {"mutants": tot, "still_found": passed, "pass_rate": passed / tot if tot else 0.0,
            "by_kind": {k: {"mutants": v[0], "still_found": v[1], "pass_rate": v[1] / v[0]} for k, v in by.items()}}


def format_result(res: dict, verbose: bool = False) -> str:
    L = [f"numcheck {res['report']}",
         f"  {res['checked']} numbers checked: {res['found']} found in cited files, "
         f"{len(res['weak'])} weak (only in bulk arrays or away from the named point), "
         f"{res['accepted']} accepted by numcheck comments, {len(res['mismatches'])} NOT FOUND, "
         f"{len(res['unverifiable'])} unverifiable (cited files missing)"]
    if res["unknown_tags"]:
        L.append(f"  tags cited but not in the source register: {', '.join(res['unknown_tags'])}")
    for t, m in res["missing_paths"].items():
        L.append(f"  {t}: register paths not found under the roots: {', '.join(m)}")
    if res["mismatches"]:
        L.append("  NOT FOUND in the cited files:")
        for it in res["mismatches"]:
            ids = f" ids {','.join(it['ids'])}" if it.get("ids") else ""
            L.append(f"    line {it['line']}: {it['number']} [{', '.join(it['tags'])}]{ids}  {it['text'][:100]!r}")
    if res["weak"] and verbose:
        L.append("  weak matches:")
        for it in res["weak"]:
            L.append(f"    line {it['line']}: {it['number']} [{', '.join(it['tags'])}] ({it['how']})")
    if verbose and res["unverifiable"]:
        L.append("  unverifiable (no cited file available):")
        for it in res["unverifiable"]:
            L.append(f"    line {it['line']}: {it['number']} [{', '.join(it['tags'])}]")
    if verbose and res["accepted_items"]:
        L.append("  accepted by numcheck comments:")
        for it in res["accepted_items"]:
            L.append(f"    line {it['line']}: {it['number']} ({it['reason']})")
    if res["untagged"]:
        L.append(f"  {len(res['untagged'])} blocks hold numbers but cite no source tag"
                 + (":" if verbose else " (use -v to list)"))
        if verbose:
            for it in res["untagged"]:
                L.append(f"    line {it['line']}: {', '.join(it['numbers'])}")
    for g in res.get("undisclosed", []):
        what = "; ".join(f"{k}: {', '.join(v[:3])}" for k, v in g["items"].items())
        L.append(f"  {g['tag']}: its results list {what}, but no text citing {g['tag']} says "
                 "GUESSED / default / extrapolated")
    L.append("  OK" if res["ok"] else "  FAILED")
    return "\n".join(L)


def main(argv=None) -> int:
    from .console import safe_console
    safe_console()
    p = argparse.ArgumentParser(prog="python -m swanagent.numcheck", description=__doc__.split("\n")[0])
    p.add_argument("report")
    p.add_argument("--root", action="append", default=[],
                   help="folder the register paths are relative to (repeatable; default: the report's folder)")
    p.add_argument("--tags", help="only check blocks citing these tags, e.g. S8,S10,S11")
    p.add_argument("--min-int", type=int, default=10, help="skip integers below this (counts)")
    p.add_argument("--strict", action="store_true",
                   help="also fail on weak and unverifiable numbers and untagged blocks")
    p.add_argument("--mutants", action="store_true", help="report how many nudged (wrong) values still pass")
    p.add_argument("--json", help="write the full result as JSON")
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args(argv)
    res = check_report(a.report, a.root, a.min_int, a.tags.split(",") if a.tags else None)
    if a.strict and (res["unverifiable"] or res["untagged"] or res["weak"]):
        res["ok"] = False
    print(format_result(res, a.verbose))
    if a.mutants:
        m = mutant_rate(a.report, a.root or [Path(a.report).parent], a.min_int)
        res["mutants"] = m
        print(f"  discrimination: {m['still_found']} of {m['mutants']} nudged values still pass "
              f"({100 * m['pass_rate']:.0f}%; " + ", ".join(
                  f"{k} {100 * v['pass_rate']:.0f}% of {v['mutants']}" for k, v in m["by_kind"].items()) + ")")
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=1), encoding="utf-8")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
