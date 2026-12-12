# Checking references, DOIs and clauses

`docs/kb/references.bib` is the one bibliography. An entry is `x-status = {verified}` only when
a check is recorded in the entry itself, so anyone can see what was checked, against what, and
when. `python -m swanagent.refcheck lint` enforces this in CI (`tests/test_refcheck.py`).
Never invent a DOI, a clause number or a clause title: if it cannot be checked, the entry stays
`unverified` with an `x-note` saying what is missing.

## Evidence fields

| Field | Written by | Says |
|---|---|---|
| `x-doi-check` | `refcheck doi --write` | date, registry (Crossref or DataCite) and field-by-field result: title, year, first author, journal, volume, pages |
| `x-source-check` | `refcheck source --write` | date, document name and `sha256` prefix, and where the entry was found (reference list or title page) |
| `x-clauses` | by hand, from the full text | `Cl 8.2 = Seiches; Annex E = ...`: every clause the repo cites, with its title as printed |
| `x-clause-check` | `refcheck clauses --write` | date, document name, `sha256` prefix and `N/N clause numbers found with their titles` |
| `x-evidence` | by hand | any other check (publisher page, catalogue entry), with date and what was read |
| `x-aliases`, `x-editions` | by hand | names used to cite a standard in the repo ("BS 6349-1-1"), and the editions an entry covers |

Rules that `lint` checks:

- `verified` needs at least one of `x-doi-check`, `x-source-check`, `x-evidence`;
- a `verified` entry with a `doi` needs a passing `x-doi-check` (no `MISMATCH`);
- an `unverified` entry needs an `x-note`;
- `x-clauses` needs an `x-clause-check` that covers all of them;
- every clause cited in `docs/`, `.agents/skills/`, `src/` or `scripts/` with a standard's alias
  (for example "BS 6349-1-1 Cl. 8.2") is either in that entry's `x-clauses` or listed in
  `docs/kb/unchecked_clauses.txt`. That list may only shrink: remove a line once the clause is
  checked (`lint` reports lines that are now checked).

## DOIs

```bash
python -m swanagent.refcheck doi                                # fetches api.crossref.org
python -m swanagent.refcheck doi --metadata docs/kb/doi_metadata.json --write --date YYYY-MM-DD
```

Where Crossref is blocked (some sandboxes), fetch the records elsewhere (a browser, another
machine) into a JSON file `{doi: crossref message}` and pass it with `--metadata`. DataCite DOIs
(datasets, theses: `10.24381/...`, `10.25923/...`, `10.4233/...`) are not in Crossref; store
their record in the same shape with `"registry": "datacite"`. `docs/kb/doi_metadata.json` is
the snapshot behind the current `x-doi-check` values. Two cases are accepted and recorded, not
hidden: a registry `page` that is an article number (ICCE papers), and a year one off from the
registry when the entry's `x-note` names both years (volumes dated across two years).

To add a DOI to an entry that has none, take it only from a registry search result whose
title, authors, journal, volume and pages all match, then run `doi --write`.

## Documents Faris supplies (manuals, standards)

1. Upload the PDF (or a text extract). Note what it is: title, edition, date.
2. Reference lists (for example the SWAN technical manual):
   `python -m swanagent.refcheck source --doc FILE --name "SWAN 41.51 technical manual reference list" --keys k1,k2 --write`
   finds each entry by first author, year and title words.
3. Title page of the cited document itself:
   `python -m swanagent.refcheck source --doc FILE --name "..." --keys KEY --title-page --write`.
4. Clauses: read the document's table of contents and add every clause the repo cites to the
   entry's `x-clauses`, with the title as printed (`(number only)` for equation numbers, which
   are checked for existence only; what an equation says is compared with the code by hand and
   recorded in `x-evidence`). Then
   `python -m swanagent.refcheck clauses --key KEY --doc FILE --name "... full text supplied by Faris" --write`.
   Fix any clause it cannot find: the citation is wrong, or the clause belongs to another
   edition (cite that edition, or add it to `x-editions`).
5. `python -m swanagent.refcheck cited` lists every cited clause and whether it is checked;
   `lint` must pass before the PR.

Paywalled standards read only from a public table of contents stay `unverified`, and their
cited clauses stay in `docs/kb/unchecked_clauses.txt`, until someone supplies the full text.
