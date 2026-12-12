"""Tests for swanagent.refcheck: references.bib evidence, DOI comparison, clause citations."""
from __future__ import annotations

from pathlib import Path

from swanagent import refcheck as R

BIB_OK = """@article{smith2001waves,
  author = {Smith, J. and Jones, K.},
  title = {Breaking of random waves on beaches},
  journal = {Coastal Engineering},
  year = {2001},
  volume = {40},
  pages = {10--20},
  doi = {10.1016/xyz.2001.1},
  x-status = {verified},
  x-doi-check = {2026-12-12 crossref: title ok, year ok, author ok, container ok, volume ok, pages ok}
}

@techreport{std2013,
  author = {{BSI}},
  title = {Maritime works},
  year = {2013},
  x-status = {unverified},
  x-note = {full text not seen},
  x-aliases = {BS 9999}
}
"""
MSG = {"title": ["Breaking of random waves on beaches"], "author": [{"family": "Smith"}],
       "container-title": ["Coastal Engineering"], "volume": "40", "page": "10-20",
       "issued": {"date-parts": [[2001, 3]]}}


def test_repository_bib_passes_lint():
    assert R.lint() == []


def test_lint_rejects_verified_without_evidence():
    bad = BIB_OK.replace("  x-doi-check = {2026-12-12 crossref: title ok, year ok, author ok, container ok, "
                         "volume ok, pages ok}\n", "").replace("x-status = {verified},", "x-status = {verified}")
    probs = R.lint(bad, roots=[], unchecked=set())
    assert any("smith2001waves" in p and "without evidence" in p for p in probs)
    assert R.lint(BIB_OK, roots=[], unchecked=set()) == []


def test_lint_rejects_a_recorded_mismatch_and_unverified_without_note():
    bad = BIB_OK.replace("year ok,", "year MISMATCH (registry [2000]),").replace(
        "  x-note = {full text not seen},\n", "")
    probs = "\n".join(R.lint(bad, roots=[], unchecked=set()))
    assert "mismatch" in probs and "std2013: unverified entry needs an x-note" in probs


def test_compare_doi_fields():
    e = R.parse_bib(BIB_OK)["smith2001waves"]
    assert R.compare_doi(e, MSG)["ok"]
    wrong = dict(MSG, title=["Something else entirely about tides"], volume="41")
    res = R.compare_doi(e, wrong)
    assert not res["ok"] and res["title"].startswith("MISMATCH") and res["volume"].startswith("MISMATCH")
    s = R.doi_check_string(R.compare_doi(e, dict(MSG, registry="datacite")), "2026-12-12")
    assert s.startswith("2026-12-12 datacite: title ok") and R.doi_check_passes(s)
    assert not R.doi_check_passes(R.doi_check_string(res, "2026-12-12"))
    # an article number is not a page range
    assert R.compare_doi(e, dict(MSG, page="32"))["pages"].startswith("n/a")


def test_cited_clauses_and_ratchet(tmp_path):
    doc = tmp_path / "page.md"
    doc.write_text("Seiches follow BS 9999 Cl. 8.2 and Annex E; tides per Goda (2000) eq. 3.1.\n"
                   "BS 9999:2025 Annex I is another edition.\n")
    entries = R.parse_bib(BIB_OK)
    cited = R.cited_clauses(entries, [doc])
    assert set(cited["std2013"]) == {"Cl 8.2", "Annex E"}
    probs = R.lint(BIB_OK, roots=[doc], unchecked=set())
    assert sum("not in x-clauses" in p for p in probs) == 2
    assert R.lint(BIB_OK, roots=[doc], unchecked={("std2013", "Cl 8.2"), ("std2013", "Annex E")}) == []


def test_unchecked_list_only_shrinks():
    # 33 ISO/IEC clause citations were unchecked when the list was made (2026-12-12);
    # check clauses against the full text and remove lines, never add new unchecked ones
    assert len(R.read_unchecked()) <= 33


def test_find_clause_needs_number_and_title():
    text = "8 Water levels\n8.2 Seiches\nSome text (7.18) here\n"
    assert R.find_clause("Cl 8.2", "Seiches", text)
    assert R.find_clause("Cl 8.2", "Tsunami run-up", text) is None
    assert R.find_clause("Eq 7.18", "(number only)", text)
    assert R.find_clause("Eq 7.19", "(number only)", text) is None


def test_set_fields_adds_replaces_and_removes():
    t = R.set_fields(BIB_OK, "std2013", {"x-note": "seen", "x-evidence": "2026-12-12 catalogue"})
    f = R.parse_bib(t)["std2013"].fields
    assert f["x-note"] == "seen" and f["x-evidence"] == "2026-12-12 catalogue"
    t = R.set_fields(t, "std2013", {"x-evidence": None})
    assert "x-evidence" not in R.parse_bib(t)["std2013"].fields
    assert R.parse_bib(t)["smith2001waves"].fields == R.parse_bib(BIB_OK)["smith2001waves"].fields
