"""Evidence checks for ``docs/kb/references.bib``: DOIs, source documents and clause numbers.

A ``verified`` mark is only worth something if it records what was compared against what.
This module gives three checks that record their evidence in the entry itself, and a lint
that CI runs (``tests/test_refcheck.py``):

``doi``
    Looks up every DOI at Crossref (``api.crossref.org/works/<doi>``) and compares title,
    year, first-author surname and journal/book with the entry. On a machine that cannot
    reach Crossref, fetch the records elsewhere (a browser, another machine) into a JSON file
    ``{doi: crossref "message" object}`` and pass ``--metadata FILE``. ``--write`` records the
    result as ``x-doi-check = {DATE crossref: title ok, year ok, author ok, container ok}``.
    It never adds or changes a DOI and never changes ``x-status``.

``source``
    Checks entries against a document you have (a PDF or its text): the SWAN technical
    manual's reference list, a standard's full text. The entry's first-author surname, year
    and title words must appear together (references) or the title must appear on the first
    pages (title page). ``--write`` records ``x-source-check = {DATE <name> sha256:<12>:
    ...}``.

``clauses``
    For standards, ``x-clauses = {Cl 8 = Water level; Cl 8.2 = Seiches; Annex E = ...}``
    lists the clause numbers the repository cites with their titles. The check finds each
    number with its title words in the full text and records ``x-clause-check``. ``lint``
    then fails on any clause of that standard cited anywhere in the repository (docs, code,
    skills) that is not in ``x-clauses``: a wrong clause number cannot slip in unnoticed.

``lint`` rules (offline):

* ``x-status`` is ``verified`` or ``unverified``; ``unverified`` carries an ``x-note``.
* A ``verified`` entry carries evidence: a passing ``x-doi-check``, an ``x-source-check``,
  or an ``x-evidence`` note written by whoever checked it by hand (what was compared, against
  which page or document, when). An entry with a DOI needs a passing ``x-doi-check``.
* DOIs look like DOIs (``10.NNNN/...``).
* Every clause cited for a standard with ``x-aliases`` is in its ``x-clauses``, unless it is
  listed in ``docs/kb/unchecked_clauses.txt`` (the known, not yet checked citations; the file
  may only shrink).

Run::

    python -m swanagent.refcheck lint
    python -m swanagent.refcheck doi [--metadata crossref.json] [--write]
    python -m swanagent.refcheck source --doc swantech.pdf --name "SWAN 41.51 technical manual" \\
        --keys alves2003performance,komen1984existence [--write]
    python -m swanagent.refcheck clauses --key bs6349_1_1_2013 --doc BS6349-1-1_2013.pdf \\
        --name "BS 6349-1-1:2013 full text" [--write]

The process for checking clauses against a PDF somebody supplies is in
``docs/kb/guides/references.md``.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import re
import subprocess
import sys
import unicodedata
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BIB = ROOT / "docs" / "kb" / "references.bib"
UNCHECKED = ROOT / "docs" / "kb" / "unchecked_clauses.txt"
DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
CITE_SCAN = ["docs", "src", "scripts", ".agents/skills", "README.md", "AGENTS.md"]
STOP = {"a", "an", "the", "of", "and", "in", "on", "for", "to", "with", "by", "from", "at", "as", "its",
        "part", "s", "via", "using", "under", "into", "over", "between"}


# ----------------------------------------------------------------------------- bib parsing

@dataclass
class Entry:
    key: str
    type: str
    fields: dict
    start: int
    end: int
    order: list = field(default_factory=list)


def _read_value(text: str, i: int) -> tuple[str, int]:
    if text[i] == "{":
        depth, j = 0, i
        while j < len(text):
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
                if depth == 0:
                    return text[i + 1:j], j + 1
            j += 1
        raise ValueError("unbalanced braces")
    if text[i] == '"':
        j = text.index('"', i + 1)
        return text[i + 1:j], j + 1
    m = re.match(r"[^,}\s]+", text[i:])
    return m.group(0), i + m.end()


def parse_bib(text: str) -> dict[str, Entry]:
    """Entries of a BibTeX text, keeping their character span (for rewriting fields)."""
    out: dict[str, Entry] = {}
    for m in re.finditer(r"@(\w+)\s*\{\s*([^,\s]+)\s*,", text):
        etype = m.group(1).lower()
        if etype in ("comment", "preamble", "string"):
            continue
        i, fields, order = m.end(), {}, []
        while True:
            fm = re.compile(r"\s*([A-Za-z][\w-]*)\s*=\s*").match(text, i)
            if not fm:
                break
            val, i = _read_value(text, fm.end())
            name = fm.group(1).lower()
            fields[name] = re.sub(r"\s+", " ", val).strip()
            order.append(name)
            cm = re.compile(r"\s*,").match(text, i)
            if cm:
                i = cm.end()
        em = re.compile(r"\s*\}").match(text, i)
        end = em.end() if em else i
        out[m.group(2)] = Entry(m.group(2), etype, fields, m.start(), end, order)
    return out


def set_fields(text: str, key: str, values: dict) -> str:
    """Set (replace or add) fields of one entry, keeping the rest of the file as it is.
    A value of ``None`` removes the field."""
    e = parse_bib(text)[key]
    body = text[e.start:e.end]
    for name, val in values.items():
        line = f"  {name} = {{{val}}}"
        # a field value never holds an unbalanced brace in this bib, so a lazy match to the
        # first "}," or "}\n" at line end is enough
        pat = re.compile(rf"^[ \t]*{re.escape(name)}[ \t]*=[ \t]*\{{[^\n]*\}},?[ \t]*$", re.M)
        if val is None:
            body = pat.sub("", body, count=1)
            body = re.sub(r"\n[ \t]*\n", "\n", body)
            body = re.sub(r",(\s*)\}\s*$", r"\1}", body.rstrip()) + body[len(body.rstrip()):]
            continue
        if pat.search(body):
            body = pat.sub(lambda m: line + ("," if m.group(0).rstrip().endswith(",") else ""), body, count=1)
        else:
            close = body.rstrip().rfind("}")
            head = body[:close].rstrip()
            if not head.endswith(","):
                head += ","
            body = head + "\n" + line + "\n" + body[close:]
    return text[:e.start] + body + text[e.end:]


# ----------------------------------------------------------------------------- text helpers

def _fold(s: str) -> str:
    s = re.sub(r"\\[`'\"^~=.uvHckbdtr]\{?([A-Za-z])\}?", r"\1", s)  # {\"u} -> u
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.replace("{", "").replace("}", "")
    return s.lower()


def words(s: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", _fold(s)) if w not in STOP and len(w) > 1]


def overlap(a: str, b: str) -> float:
    """Share of ``a``'s title words found in ``b``."""
    wa = words(a)
    wb = set(words(b))
    return sum(w in wb for w in wa) / len(wa) if wa else 0.0


def first_surname(author: str) -> str:
    first = re.split(r"\s+and\s+", author)[0].strip().strip("{}")
    sur = first.split(",")[0] if "," in first else first.split()[-1]
    return words(sur)[-1] if words(sur) else _fold(sur)


def doc_text(path: Path) -> str:
    """Text of a PDF (``pdftotext`` from poppler, else the optional ``pypdf``) or of a text file."""
    raw = path.read_bytes()
    if raw[:5] != b"%PDF-":
        return raw.decode("utf-8", errors="replace")
    try:
        return subprocess.run(["pdftotext", str(path), "-"], capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        import pypdf  # optional: pip install pypdf
        return "\n".join((p.extract_text() or "") for p in pypdf.PdfReader(str(path)).pages)


def sha12(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def today() -> str:
    return _dt.date.today().isoformat()


# ----------------------------------------------------------------------------- DOI check

def fetch_crossref(doi: str, timeout: float = 20.0) -> dict:
    req = urllib.request.Request(f"https://api.crossref.org/works/{doi}",
                                 headers={"User-Agent": "swan-agent refcheck (https://github.com/EinggrauMFW/swan-agent)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())["message"]


def compare_doi(e: Entry, msg: dict) -> dict:
    """Field-by-field comparison of an entry with its Crossref record."""
    f = e.fields
    title = " ".join(msg.get("title") or [])
    sub = " ".join(msg.get("subtitle") or [])
    res = {}
    t_ov = max(overlap(f.get("title", ""), title + " " + sub), overlap(title, f.get("title", "")))
    res["title"] = "ok" if t_ov >= 0.8 else f"MISMATCH ({title!r})"
    years = set()
    for k in ("published-print", "published-online", "issued", "published"):
        dp = (msg.get(k) or {}).get("date-parts") or [[None]]
        if dp and dp[0] and dp[0][0]:
            years.add(int(dp[0][0]))
    y = f.get("year")
    res["year"] = "ok" if (y and y.isdigit() and int(y) in years) else (
        "not in entry" if not y else f"MISMATCH (registry {sorted(years)})")
    if res["year"].startswith("MISMATCH") and y.isdigit() and years:
        # a volume dated across two years (e.g. "1980--1981") is accepted only when the entry's
        # x-note names both years; the check string still records the registry year
        ry = min(years, key=lambda v: abs(v - int(y)))
        note = f.get("x-note", "")
        if abs(ry - int(y)) == 1 and str(ry) in note and y in note:
            res["year"] = f"ok (registry {ry}; x-note: {note})"
    auth = msg.get("author") or []
    if auth and f.get("author") and not f["author"].startswith("{"):
        cr = words(auth[0].get("family", "") or auth[0].get("name", ""))
        res["author"] = "ok" if cr and first_surname(f["author"]) in cr else f"MISMATCH ({auth[0].get('family')!r})"
    else:
        res["author"] = "n/a"
    cont = " ".join(msg.get("container-title") or [])
    mine = f.get("journal") or f.get("booktitle") or ""
    if mine and cont:
        res["container"] = "ok" if max(overlap(mine, cont), overlap(cont, mine)) >= 0.6 else f"MISMATCH ({cont!r})"
    else:
        res["container"] = "n/a"
    for k, ck in (("volume", "volume"), ("pages", "page")):
        if f.get(k) and msg.get(ck):
            a = re.sub(r"\D+", "-", f[k]).strip("-")
            b = re.sub(r"\D+", "-", str(msg[ck])).strip("-")
            if k == "pages" and "-" not in b and "-" in a:
                res[k] = f"n/a (registry gives article number {msg[ck]})"
            else:
                res[k] = "ok" if a == b else f"MISMATCH (registry {msg[ck]})"
    res["ok"] = all(v.split(" ")[0] in ("ok", "n/a") for k, v in res.items() if k != "ok")
    res["registry"] = msg.get("registry", "crossref")
    return res


def doi_check_string(res: dict, date: str | None = None) -> str:
    parts = ", ".join(f"{k} {v}" for k, v in res.items() if k not in ("ok", "registry"))
    return f"{date or today()} {res.get('registry', 'crossref')}: {parts}"


def doi_check_passes(value: str) -> bool:
    return bool(value) and ("crossref:" in value or "datacite:" in value) and "MISMATCH" not in value and "title ok" in value


# ----------------------------------------------------------------------------- source check

def check_reference_in(e: Entry, text: str, window: int = 400) -> str | None:
    """Where a reference-list document cites the entry (surname + year + title words), or None."""
    f = e.fields
    sur, year = first_surname(f.get("author", "")), f.get("year", "")
    flat = _fold(text)
    best = 0.0
    for m in re.finditer(re.escape(sur), flat):
        chunk = flat[max(0, m.start() - 50): m.start() + window]
        if year and year not in chunk:
            continue
        best = max(best, overlap(f.get("title", ""), chunk))
        if best >= 0.7:
            return f"{sur} {year}, {best:.0%} of title words"
    return None


def check_title_page(e: Entry, text: str, chars: int = 6000) -> str | None:
    head = text[:chars]
    ov = overlap(e.fields.get("title", ""), head)
    return f"title page, {ov:.0%} of title words" if ov >= 0.8 else None


# ----------------------------------------------------------------------------- clauses

def parse_clauses(value: str) -> dict[str, str]:
    """``{"Cl 8.2": "Seiches", ...}`` from an ``x-clauses`` value."""
    out = {}
    for part in value.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[norm_clause(k)] = v.strip()
    return out


def norm_clause(s: str) -> str:
    s = s.strip().replace("–", "-")
    m = re.match(r"(?i)(cl\.?|clause|sec\.?|section|annex|tables?|eqs?\.?|ch\.?|chapter|fig\.?)\s*([A-Z]?[\d.]*\d|[A-Z])$", s)
    if not m:
        return s
    kind = m.group(1).lower().rstrip(".")
    kind = {"clause": "Cl", "cl": "Cl", "sec": "Cl", "section": "Cl", "annex": "Annex", "table": "Table", "tables": "Table",
            "eq": "Eq", "eqs": "Eq", "ch": "Ch", "chapter": "Ch", "fig": "Fig"}[kind]
    return f"{kind} {m.group(2)}"


def find_clause(cid: str, title: str, text: str) -> str | None:
    """Locate a clause heading (number followed by its title words) in a standard's text."""
    kind, num = cid.split(" ", 1)
    lines = text.splitlines()
    if kind == "Eq":
        # equation numbers are only checked for existence ("(7.18)", "Equation 7.18", "Eq. 7.18");
        # what the equation says is compared with the code by hand (x-evidence)
        n = re.escape(num)
        hit = (re.search(rf"(?:\(|\bEquations?\s+|\bEqs?\.\s*){n}(?![.\d])", text)
               or re.search(rf"\b(?:Equations|Eqs\.)\s+[\d.]+(?:,\s*[\d.]+)*\s*(?:,|and)\s*{n}(?![.\d])", text)
               or re.search(rf"\S\s+{n}\s*$", text, re.M))  # number printed at the right margin
        return f"equation {num} present" if hit else None
    pat = {"Annex": rf"^\s*Annex\s+{re.escape(num)}\b", "Table": rf"\bTable\s+{re.escape(num)}\b",
           "Fig": rf"\bFigure\s+{re.escape(num)}\b", "Ch": rf"^\s*(?:Chapter\s+)?{re.escape(num)}\s+\S"}.get(
        kind, rf"^\s*(?:Section\s+|Clause\s+)?{re.escape(num)}\.?\s+\S")
    rx = re.compile(pat, re.I)
    best = (0.0, None)
    for i, ln in enumerate(lines):
        if rx.search(ln):
            ctx = " ".join(lines[i:i + 4])
            ov = overlap(title, ctx) if title and not title.startswith("(number only)") else 1.0
            if ov > best[0]:
                best = (ov, i + 1)
    return f"line {best[1]} ({best[0]:.0%} of title words)" if best[1] and best[0] >= 0.6 else None


def cited_clauses(entries: dict, roots: list[Path] | None = None) -> dict[str, dict[str, list[str]]]:
    """``{bib key: {clause id: [file:line, ...]}}`` for every clause cited with a standard alias."""
    roots = roots or [ROOT / p for p in CITE_SCAN]
    aliases = []
    for k, e in entries.items():
        for a in (e.fields.get("x-aliases") or "").split(";"):
            if a.strip():
                aliases.append((a.strip(), k))
    aliases.sort(key=lambda x: -len(x[0]))
    if not aliases:
        return {}
    alias_re = re.compile("|".join(re.escape(a) for a, _ in aliases))
    key_of = dict(aliases)
    ref_re = re.compile(r"(?i)\b(Cl\.|Clause|Sec\.|Section|Annex|Tables?|Eqs?\.|Ch\.|Chapter)\s*"
                        r"((?-i:[A-Z])?\d+(?:\.\d+)*|(?-i:[A-Z])\b)((?:\s*(?:,|&|and|–|-|to)\s*(?!Cl\.|Sec\.|Annex|Table|Eq|Ch\.)"
                        r"(?:(?-i:[A-Z])?\d+(?:\.\d+)*|(?-i:[A-Z])\b))*)")
    out: dict = {}
    files = []
    for r in roots:
        if r.is_file():
            files.append(r)
        elif r.is_dir():
            files += [p for p in r.rglob("*") if p.suffix in (".md", ".py", ".yaml", ".yml") and p.is_file()]
    for p in files:
        if p.resolve() == Path(__file__).resolve():
            continue
        for ln_no, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for am in alias_re.finditer(line):
                key = key_of[am.group(0)]
                # the clause list runs until the next standard name, a ';', '|' or ')' at depth 0
                seg = line[am.end():]
                nxt = alias_re.search(seg)
                seg = seg[:nxt.start()] if nxt else seg
                # ... and stops at another citation ("Goda (2000)", "Goda's (2000)") or a ';' / '|'
                seg = re.split(r"[;|]|\bvs\b|\bsee\b|\b[A-Z][a-z]+(?:'s)?\s*\(?(?:19|20)\d{2}\b|\b[A-Z][a-z]+ et al\.|\(?\b(?:19|20)\d{2}\s+ed(?:ition|n?\.)",
                               seg)[0][:160]
                # another edition (e.g. "BS 6349-1-1:2025", "DNV-RP-C205 (2021)") is not this entry
                ed = re.match(r"\s*(?::|\(|,)\s*(\d{4})\b", seg)
                if ed and ed.group(1) != entries[key].fields.get("year") and ed.group(1) not in (
                        entries[key].fields.get("x-editions", "")):
                    continue
                for rm in ref_re.finditer(seg):
                    kind = rm.group(1)
                    for cid in _expand(kind, rm.group(2), rm.group(3)):
                        out.setdefault(key, {}).setdefault(cid, []).append(f"{_rel(p)}:{ln_no}")
    return out


def _rel(p: Path) -> str:
    try:
        return str(p.resolve().relative_to(ROOT))
    except ValueError:
        return str(p)


def _expand(kind: str, first: str, rest: str) -> list[str]:
    nums = [first]
    seps = re.findall(r"(,|&|and|–|-|to)\s*([A-Z]?\d+(?:\.\d+)*|[A-Z]\b)", rest)
    ids = []
    for sep, n in seps:
        if sep in ("–", "-", "to"):
            a, b = nums[-1], n
            pa, pb = a.rsplit(".", 1) if "." in a else ("", a), b.rsplit(".", 1) if "." in b else ("", b)
            if pa[0] == pb[0] and pa[1].isdigit() and pb[1].isdigit() and int(pb[1]) - int(pa[1]) < 40:
                pre = pa[0] + "." if pa[0] else ""
                nums += [f"{pre}{k}" for k in range(int(pa[1]) + 1, int(pb[1]) + 1)]
                continue
        nums.append(n)
    for n in nums:
        ids.append(norm_clause(f"{kind} {n}"))
    return ids


# ----------------------------------------------------------------------------- lint

def read_unchecked(path: Path = UNCHECKED) -> set:
    if not path.exists():
        return set()
    out = set()
    for ln in path.read_text(encoding="utf-8").splitlines():
        ln = ln.split("#")[0].strip()
        if ln:
            key, cid = ln.split(":", 1)
            out.add((key.strip(), norm_clause(cid)))
    return out


def lint(text: str | None = None, roots: list[Path] | None = None, unchecked: set | None = None) -> list[str]:
    text = BIB.read_text(encoding="utf-8") if text is None else text
    entries = parse_bib(text)
    unchecked = read_unchecked() if unchecked is None else unchecked
    probs = []
    for k, e in entries.items():
        f = e.fields
        st = f.get("x-status")
        if st not in ("verified", "unverified"):
            probs.append(f"{k}: x-status must be verified or unverified (got {st!r})")
            continue
        if f.get("doi") and not DOI_RE.match(f["doi"]):
            probs.append(f"{k}: doi {f['doi']!r} does not look like a DOI")
        if st == "unverified" and not f.get("x-note"):
            probs.append(f"{k}: unverified entry needs an x-note saying what is missing")
        if st == "verified":
            ev = [x for x in ("x-doi-check", "x-source-check", "x-evidence") if f.get(x)]
            if not ev:
                probs.append(f"{k}: verified without evidence (add x-doi-check, x-source-check or x-evidence)")
            if f.get("doi") and not doi_check_passes(f.get("x-doi-check", "")):
                probs.append(f"{k}: verified entry with a DOI needs a passing x-doi-check "
                             f"(python -m swanagent.refcheck doi --write)")
            if f.get("x-doi-check") and "MISMATCH" in f["x-doi-check"]:
                probs.append(f"{k}: x-doi-check records a mismatch: {f['x-doi-check']}")
        if f.get("x-clauses") and not f.get("x-clause-check"):
            probs.append(f"{k}: x-clauses listed but no x-clause-check records where they were checked")
        elif f.get("x-clauses"):
            m = re.search(r"(\d+)/(\d+) clause", f["x-clause-check"])
            n = len(parse_clauses(f["x-clauses"]))
            if not m or int(m.group(1)) != int(m.group(2)) or int(m.group(2)) != n:
                probs.append(f"{k}: x-clause-check does not cover all {n} x-clauses "
                             f"(re-run python -m swanagent.refcheck clauses --key {k} ... --write)")
    cited = cited_clauses(entries, roots)
    for k, cl in cited.items():
        have = set(parse_clauses(entries[k].fields.get("x-clauses", "")))
        for cid, where in sorted(cl.items()):
            if cid not in have and (k, cid) not in unchecked:
                probs.append(f"{k}: {cid} cited ({', '.join(where[:3])}) but not in x-clauses "
                             f"(check it against the full text, or list it in docs/kb/unchecked_clauses.txt)")
    stale = [f"{k}: {c}" for k, c in sorted(unchecked)
             if k in entries and c in parse_clauses(entries[k].fields.get("x-clauses", ""))]
    for s in stale:
        probs.append(f"unchecked_clauses.txt lists {s}, which is now checked: remove the line")
    return probs


# ----------------------------------------------------------------------------- CLI

def _cmd_doi(a) -> int:
    text = BIB.read_text(encoding="utf-8")
    entries = parse_bib(text)
    meta = json.loads(Path(a.metadata).read_text(encoding="utf-8")) if a.metadata else {}
    meta = {k.lower(): v.get("message", v) for k, v in meta.items()}
    rows, bad = [], 0
    for k, e in entries.items():
        doi = e.fields.get("doi")
        if not doi:
            continue
        msg = meta.get(doi.lower())
        if msg is None and not a.metadata:
            try:
                msg = fetch_crossref(doi)
            except Exception as ex:  # network blocked, 404...
                rows.append((k, doi, f"NOT FETCHED ({type(ex).__name__}: {ex})"))
                bad += 1
                continue
        if msg is None:
            rows.append((k, doi, "NOT IN METADATA FILE"))
            bad += 1
            continue
        res = compare_doi(e, msg)
        s = doi_check_string(res, a.date)
        rows.append((k, doi, s))
        bad += not res["ok"]
        if a.write:
            text = set_fields(text, k, {"x-doi-check": s})
    for k, doi, s in rows:
        print(f"{k:32} {doi:38} {s}")
    if a.write:
        BIB.write_text(text, encoding="utf-8")
    print(f"{len(rows)} DOIs, {bad} not confirmed")
    return 1 if bad else 0


def _cmd_source(a) -> int:
    text = BIB.read_text(encoding="utf-8")
    entries = parse_bib(text)
    doc = Path(a.doc)
    dtext = doc_text(doc)
    keys = a.keys.split(",") if a.keys else [k for k, e in entries.items()
                                             if a.name.lower() in (e.fields.get("x-checked-against", "")).lower()]
    bad = 0
    for k in keys:
        e = entries[k]
        hit = check_title_page(e, dtext) if a.title_page else check_reference_in(e, dtext)
        print(f"{k:32} {hit or 'NOT FOUND'}")
        if hit and a.write:
            text = set_fields(text, k, {"x-source-check": f"{a.date or today()} {a.name} sha256:{sha12(doc)}: {hit}"})
        bad += hit is None
    if a.write:
        BIB.write_text(text, encoding="utf-8")
    return 1 if bad else 0


def _cmd_clauses(a) -> int:
    text = BIB.read_text(encoding="utf-8")
    e = parse_bib(text)[a.key]
    doc = Path(a.doc)
    dtext = doc_text(doc)
    cl = parse_clauses(e.fields.get("x-clauses", ""))
    found, missing = [], []
    for cid, title in cl.items():
        hit = find_clause(cid, title, dtext)
        print(f"{cid:12} {title[:50]:50} {hit or 'NOT FOUND'}")
        (found if hit else missing).append(cid)
    if a.write and not missing:
        text = set_fields(text, a.key, {"x-clause-check": f"{a.date or today()} {a.name} sha256:{sha12(doc)}: "
                                                          f"{len(found)}/{len(cl)} clause numbers found with their titles"})
        BIB.write_text(text, encoding="utf-8")
    elif a.write:
        print("not written: fix or remove the clauses not found first")
    return 1 if missing else 0


def _cmd_lint(a) -> int:
    probs = lint()
    for p in probs:
        print(p)
    print(f"{len(probs)} problems")
    return 1 if probs else 0


def _cmd_cited(a) -> int:
    entries = parse_bib(BIB.read_text(encoding="utf-8"))
    for k, cl in sorted(cited_clauses(entries).items()):
        have = set(parse_clauses(entries[k].fields.get("x-clauses", "")))
        for cid, where in sorted(cl.items()):
            print(f"{k:22} {cid:12} {'checked' if cid in have else 'NOT CHECKED':12} {', '.join(where[:4])}")
    return 0


def main(argv=None) -> int:
    from .console import safe_console
    safe_console()
    p = argparse.ArgumentParser(prog="python -m swanagent.refcheck", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("lint", help="offline evidence rules (CI)")
    sub.add_parser("cited", help="list every clause cited for a standard and whether it is checked")
    d = sub.add_parser("doi", help="compare every DOI with its Crossref record")
    d.add_argument("--metadata", help="JSON {doi: crossref message} fetched elsewhere")
    d.add_argument("--write", action="store_true")
    d.add_argument("--date")
    s = sub.add_parser("source", help="check entries against a document (reference list or title page)")
    s.add_argument("--doc", required=True)
    s.add_argument("--name", required=True, help="what the document is, recorded in the evidence")
    s.add_argument("--keys", help="comma-separated keys (default: entries whose x-checked-against names --name)")
    s.add_argument("--title-page", action="store_true", help="match the title on the first pages instead")
    s.add_argument("--write", action="store_true")
    s.add_argument("--date")
    c = sub.add_parser("clauses", help="find each x-clauses number + title in a standard's full text")
    c.add_argument("--key", required=True)
    c.add_argument("--doc", required=True)
    c.add_argument("--name", required=True)
    c.add_argument("--write", action="store_true")
    c.add_argument("--date")
    a = p.parse_args(argv)
    return {"lint": _cmd_lint, "doi": _cmd_doi, "source": _cmd_source, "clauses": _cmd_clauses,
            "cited": _cmd_cited}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
