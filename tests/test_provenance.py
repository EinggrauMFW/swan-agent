"""RUN-09: Structured provenance in standards_meta (user / provider / default / unknown)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from swanagent import numcheck, onshore, overtopping
from swanagent.standards import (
    DISCLOSURE_KEYS,
    PROVENANCE_SOURCES,
    missing_disclosure,
    provenance_entry,
    standards_meta,
    summarize_provenance,
    swan_run_meta,
)


def test_provenance_sources_and_entry_validation():
    assert PROVENANCE_SOURCES == ("user", "provider", "default", "unknown")
    e = provenance_entry("provider", value="GMRT v4.5", detail="auto-fetched bathymetry")
    assert e == {
        "source": "provider",
        "value": "GMRT v4.5",
        "detail": "auto-fetched bathymetry",
        "verified": False,
    }
    with pytest.raises(ValueError):
        provenance_entry("guessed")  # not one of the four canonical provenance sources


def test_standards_meta_extends_with_structured_provenance():
    m = standards_meta(
        workflow="design_waves",
        standards=["DNV-RP-C205 (2017)"],
        datum=None,
        provenance={
            "waves": provenance_entry("provider", value="ERA5", detail="1979-2025 hourly"),
            "bottom_friction": provenance_entry("default", value="JONSWAP 0.038"),
            "output_points": provenance_entry("user", value=["P1"]),
        },
    )
    # Legacy keys preserved
    assert all(k in m for k in DISCLOSURE_KEYS)
    assert missing_disclosure(m) == []
    # Omitted datum must be unspecified and unknown, never presented as surveyed
    assert m["datum"] == "unspecified"
    assert m["provenance"]["datum"]["source"] == "unknown"
    assert m["provenance"]["datum"]["value"] is None
    assert m["provenance"]["datum"]["verified"] is False

    summary = summarize_provenance(m)
    assert summary["provider"] == ["waves"]
    assert summary["default"] == ["bottom_friction"]
    assert summary["user"] == ["output_points"]
    assert summary["unknown"] == ["datum"]


def test_recorded_datum_is_not_verified_unless_explicit():
    m = standards_meta(workflow="x", standards=[], datum="MSL (BIG tide model)")
    assert m["datum"] == "MSL (BIG tide model)"
    assert m["provenance"]["datum"]["source"] == "user"
    assert m["provenance"]["datum"]["value"] == "MSL (BIG tide model)"
    assert m["provenance"]["datum"]["verified"] is False

    m_ver = standards_meta(
        workflow="x",
        standards=[],
        datum="LWS (local benchmark BM-01)",
        datum_source="user",
        datum_verified=True,
    )
    assert m_ver["provenance"]["datum"]["verified"] is True


def test_independent_datums_flag_mismatch():
    m = standards_meta(
        workflow="overtopping_and_runup",
        standards=[],
        datum="MSL",
        datums={
            "bathymetry": provenance_entry("provider", value="MSL (GMRT)"),
            "water_level": provenance_entry("provider", value="MSL 1986-2005 (GTSM)"),
            "structure": provenance_entry("unknown", value=None, detail="crest datum omitted"),
        },
    )
    assert m["provenance"]["bathymetry_datum"]["source"] == "provider"
    assert m["provenance"]["water_level_datum"]["source"] == "provider"
    assert m["provenance"]["structure_datum"]["source"] == "unknown"
    assert any("datum" in c.lower() for c in m["caveats"])


def test_swan_run_meta_populates_structured_provenance():
    spec = {"physics": {"gen": {"generation": 3}, "breaking": True, "friction": True}, "inputs": []}
    m = swan_run_meta(spec, {})
    assert m["datum"] == "unspecified"
    assert m["provenance"]["datum"]["source"] == "unknown"
    assert m["provenance"]["datum"]["verified"] is False
    assert m["provenance"]["bottom_friction"]["source"] == "default"
    assert m["provenance"]["depth_breaking"]["source"] == "default"
    assert m["provenance"]["water_level"]["source"] == "default"

    req = {
        "datum": "MSL (local gauge)",
        "bathymetry": {"source": "gmrt"},
        "waves": {"source": "era5"},
        "wind": {"source": "era5"},
        "water_level": {"source": "gtsm"},
    }
    spec_custom = {
        "physics": {
            "breaking": {"alpha": 1.0, "gamma": 0.6},
            "friction": {"type": "madsen", "kn": 0.1},
        },
        "inputs": [],
    }
    m2 = swan_run_meta(spec_custom, req)
    assert m2["provenance"]["datum"]["source"] == "user"
    assert m2["provenance"]["datum"]["verified"] is False
    assert m2["provenance"]["bathymetry"]["source"] == "provider"
    assert m2["provenance"]["waves"]["source"] == "provider"
    assert m2["provenance"]["wind"]["source"] == "provider"
    assert m2["provenance"]["water_level"]["source"] == "provider"
    assert m2["provenance"]["bottom_friction"]["source"] == "user"
    assert m2["provenance"]["depth_breaking"]["source"] == "user"


def test_overtopping_omitted_datum_is_not_labeled_msl():
    cfg = {
        "site": "Test",
        "water_levels": {"MSL": 0.0},
        "structures": [
            {
                "name": "BW1",
                "type": "rubble_mound",
                "crest": 4.0,
                "toe": -5.0,
                "slope": 0.5,
                "waves": {"hs": {100: 2.0}, "tp": 10.0},
            }
        ],
    }
    out = overtopping.assess_config(cfg)
    sm = out["standards_meta"]
    assert sm["datum"] == "unspecified"
    assert sm["provenance"]["datum"]["source"] == "unknown"
    assert sm["provenance"]["datum"]["verified"] is False
    assert any("datum" in d.lower() for d in sm["defaulted_inputs"])


def test_onshore_toe_design_omitted_datum_is_not_labeled_msl(tmp_path):
    design = {
        "points": {
            "P1": {
                "gev": {
                    "periods": [1, 10, 50, 100],
                    "levels": [1.5, 2.2, 2.8, 3.1],
                    "lower": [1.3, 1.9, 2.4, 2.6],
                    "upper": [1.7, 2.5, 3.2, 3.6],
                }
            }
        },
        "standards_meta": standards_meta(workflow="design_waves", standards=[], datum=None),
    }
    dp = tmp_path / "design.json"
    dp.write_text(json.dumps(design), encoding="utf-8")
    res = onshore.toe_design_table(dp, point="P1", toe_depth=6.0)
    sm = res["standards_meta"]
    assert res["datum"] == "unspecified"
    assert sm["datum"] == "unspecified"
    assert sm["provenance"]["datum"]["source"] == "unknown"
    assert sm["provenance"]["datum"]["verified"] is False


def test_numcheck_flags_report_presenting_unknown_datum_as_surveyed(tmp_path):
    (tmp_path / "run").mkdir()
    meta = standards_meta(workflow="swan_run", standards=[], datum=None)
    (tmp_path / "run" / "res.json").write_text(
        json.dumps({"hs": 2.21, "standards_meta": meta}),
        encoding="utf-8",
    )
    reg = "\n## Appendix A\n\n| Tag | File | What it gives |\n|---|---|---|\n| S1 | `run/res.json` | toe Hs |\n"
    bad = tmp_path / "bad.md"
    bad.write_text("Toe Hm0 is 2.21 m referenced to surveyed MSL [S1].\n" + reg, encoding="utf-8")
    res = numcheck.check_report(bad, [tmp_path])
    assert not res["ok"]
    assert res["undisclosed"] and res["undisclosed"][0]["tag"] == "S1"
