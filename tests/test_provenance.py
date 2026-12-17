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


def test_conflicting_datums_unresolved_even_when_verified():
    for verified in (False, True):
        datums = {
            "bathymetry": provenance_entry("user", value="MSL", verified=verified),
            "water_level": provenance_entry("user", value="LAT", verified=verified),
        }
        meta = standards_meta(workflow="test", standards=[], datum="MSL", datums=datums)
        # Round-trip through JSON to verify structured evidence survives serialization
        meta = json.loads(json.dumps(meta))
        da = meta["datum_alignment"]
        assert da["status"] == "unresolved"
        assert da["conflicts"] and da["conflicts"][0]["resolved"] is False
        assert any("datum" in c.lower() or "vertical" in c.lower() for c in meta["caveats"])


def test_top_level_vs_component_datum_conflict_and_missing_component():
    # Top-level datum conflicts with single component datum
    meta_top = standards_meta(
        workflow="test",
        standards=[],
        datum="MSL",
        datums={"water_level": provenance_entry("provider", value="LAT", verified=True)},
    )
    assert meta_top["datum_alignment"]["status"] == "unresolved"
    assert meta_top["datum_alignment"]["conflicts"]

    # Missing component datum
    meta_miss = standards_meta(
        workflow="test",
        standards=[],
        datum="MSL",
        datums={
            "bathymetry": provenance_entry("user", value="MSL", verified=True),
            "structure": provenance_entry("unknown", value=None, detail="omitted"),
        },
    )
    assert meta_miss["datum_alignment"]["status"] == "unresolved"
    assert "structure" in meta_miss["datum_alignment"]["missing_components"]


def test_consistent_verified_datum_and_resolved_conversion():
    # Positive aligned case: consistent verified references
    meta_ok = standards_meta(
        workflow="test",
        standards=[],
        datum="MSL",
        datum_verified=True,
        datums={
            "bathymetry": provenance_entry("user", value="MSL", verified=True),
            "water_level": provenance_entry("user", value="MSL", verified=True),
        },
    )
    assert meta_ok["datum_alignment"]["status"] == "aligned"
    assert meta_ok["datum_alignment"]["all_verified"] is True
    assert meta_ok["datum_alignment"]["conflicts"] == []
    assert meta_ok["caveats"] == []

    # Resolved conflict with explicit applied conversion evidence
    meta_conv = standards_meta(
        workflow="test",
        standards=[],
        datum="MSL",
        datum_verified=True,
        datums={
            "bathymetry": provenance_entry("user", value="MSL", verified=True),
            "water_level": provenance_entry("user", value="LAT", verified=True),
        },
        datum_conversions=[
            {
                "from_datum": "LAT",
                "to_datum": "MSL",
                "method": "tidal benchmark offset",
                "offset": -0.45,
                "units": "m",
                "direction": "add_to_source",
                "evidence": "BIG benchmark BM-01",
                "applied": True,
            }
        ],
    )
    assert meta_conv["datum_alignment"]["status"] == "aligned"
    assert meta_conv["datum_alignment"]["conversions"][0]["applied"] is True

    # Conversion with applied=False must remain unresolved
    meta_unapplied = standards_meta(
        workflow="test",
        standards=[],
        datum="MSL",
        datums={
            "bathymetry": provenance_entry("user", value="MSL", verified=True),
            "water_level": provenance_entry("user", value="LAT", verified=True),
        },
        datum_conversions=[
            {
                "from_datum": "LAT",
                "to_datum": "MSL",
                "method": "tidal benchmark offset",
                "offset": -0.45,
                "units": "m",
                "direction": "add_to_source",
                "evidence": "BIG benchmark BM-01",
                "applied": False,
            }
        ],
    )
    assert meta_unapplied["datum_alignment"]["status"] == "unresolved"


def test_demak_yaml_and_provider_vs_local_file_classification():
    import yaml

    root = Path(__file__).resolve().parent.parent
    req = yaml.safe_load((root / "examples" / "demak_mangrove.yaml").read_text(encoding="utf-8"))
    p = swan_run_meta({}, req)["provenance"]

    # bathymetry: {esri: ../data/gmrt_demak.asc} -> user local file + format, upstream origin NOT inferred from "gmrt" substring
    assert p["bathymetry"]["source"] == "user"
    assert p["bathymetry"]["format"] == "esri"
    assert p["bathymetry"]["local_file"] == "../data/gmrt_demak.asc"
    assert p["bathymetry"]["upstream_origin"] == "unknown"

    # waves/wind: {era5: ../data/era5_demak_202501.nc} -> explicit provider key + local file separately
    assert p["waves"]["source"] == "provider"
    assert p["waves"]["provider"] == "era5"
    assert p["waves"]["local_file"] == "../data/era5_demak_202501.nc"
    assert p["wind"]["source"] == "provider"
    assert p["wind"]["provider"] == "era5"
    assert p["wind"]["local_file"] == "../data/era5_demak_202501.nc"

    # water_level: {stofs: htp, file: ../data/stofs_htp_demak_202501.nc} -> provider key wins over generic file
    assert p["water_level"]["source"] == "provider"
    assert p["water_level"]["provider"] == "stofs"
    assert p["water_level"]["local_file"] == "../data/stofs_htp_demak_202501.nc"

    # Misleading filename alone must NOT be classified as provider
    p_mislead = swan_run_meta(
        {},
        {
            "bathymetry": {"file": "../data/era5_gmrt_fake.bot"},
            "waves": {"unsupported_key": 123},
        },
    )["provenance"]
    assert p_mislead["bathymetry"]["source"] == "user"
    assert p_mislead["bathymetry"].get("upstream_origin") == "unknown"
    assert p_mislead["waves"]["source"] == "unknown"


def test_strict_boolean_validation_rejects_quoted_false_and_non_bools():
    # Quoted "false", "0", "no", ints must NEVER silently become True
    for bad in ("false", "False", "0", "no", "true", 0, 1):
        with pytest.raises((TypeError, ValueError)):
            provenance_entry("user", value="MSL", verified=bad)
        with pytest.raises((TypeError, ValueError)):
            standards_meta(workflow="test", standards=[], datum="MSL", datum_verified=bad)
        with pytest.raises((TypeError, ValueError)):
            standards_meta(
                workflow="test",
                standards=[],
                datum="MSL",
                datum_verified=True,
                datums={"water_level": provenance_entry("user", value="LAT", verified=True)},
                datum_conversions=[
                    {
                        "from_datum": "LAT",
                        "to_datum": "MSL",
                        "offset": -0.45,
                        "units": "m",
                        "direction": "add_to_source",
                        "evidence": "BM-01",
                        "applied": bad,
                    }
                ],
            )
    # None / omitted defaults cleanly to False
    e = provenance_entry("user", value="MSL", verified=None)
    assert e["verified"] is False
    m = standards_meta(workflow="test", standards=[], datum="MSL", datum_verified=None)
    assert m["provenance"]["datum"]["verified"] is False


def test_conversion_requires_finite_offset_units_direction_evidence_and_pair():
    base_datums = {"water_level": provenance_entry("user", value="LAT", verified=True)}

    # 1. Method name alone (no finite offset/units/direction) must NOT resolve conflict
    m_method_only = standards_meta(
        workflow="test",
        standards=[],
        datum="MSL",
        datum_verified=True,
        datums=base_datums,
        datum_conversions=[
            {"from_datum": "LAT", "to_datum": "MSL", "method": "offset", "evidence": "fixture", "applied": True}
        ],
    )
    assert m_method_only["datum_alignment"]["status"] == "unresolved"

    # 2. Missing evidence -> unresolved
    m_no_ev = standards_meta(
        workflow="test",
        standards=[],
        datum="MSL",
        datum_verified=True,
        datums=base_datums,
        datum_conversions=[
            {"from_datum": "LAT", "to_datum": "MSL", "offset": -0.45, "units": "m", "direction": "add_to_source", "applied": True}
        ],
    )
    assert m_no_ev["datum_alignment"]["status"] == "unresolved"

    # 3. Non-finite or invalid offset -> rejected or unresolved
    for bad_off in (float("nan"), float("inf"), "not-a-number", True):
        m_bad_off = standards_meta(
            workflow="test",
            standards=[],
            datum="MSL",
            datum_verified=True,
            datums=base_datums,
            datum_conversions=[
                {
                    "from_datum": "LAT",
                    "to_datum": "MSL",
                    "offset": bad_off,
                    "units": "m",
                    "direction": "add_to_source",
                    "evidence": "BM-01",
                    "applied": True,
                }
            ],
        )
        assert m_bad_off["datum_alignment"]["status"] == "unresolved"

    # 4. Unrelated datum pair -> unresolved
    m_other = standards_meta(
        workflow="test",
        standards=[],
        datum="MSL",
        datum_verified=True,
        datums=base_datums,
        datum_conversions=[
            {
                "from_datum": "CD",
                "to_datum": "NAVD88",
                "offset": 0.2,
                "units": "m",
                "direction": "add_to_source",
                "evidence": "BM-01",
                "applied": True,
            }
        ],
    )
    assert m_other["datum_alignment"]["status"] == "unresolved"

    # 5. Genuine positive fixture survives JSON round-trip with exact bool types
    m_ok = standards_meta(
        workflow="test",
        standards=[],
        datum="MSL",
        datum_verified=True,
        datums=base_datums,
        datum_conversions=[
            {
                "from_datum": "LAT",
                "to_datum": "MSL",
                "method": "tidal benchmark offset",
                "offset": -0.45,
                "units": "m",
                "direction": "add_to_source",
                "evidence": "BIG benchmark BM-01",
                "applied": True,
            }
        ],
    )
    reloaded = json.loads(json.dumps(m_ok))
    assert reloaded["datum_alignment"]["status"] == "aligned"
    assert reloaded["datum_alignment"]["all_verified"] is True
    assert reloaded["datum_alignment"]["conversions"][0]["applied"] is True
    assert reloaded["datum_alignment"]["conversions"][0]["offset"] == -0.45


@pytest.mark.parametrize("section", ["root", "bathymetry", "water_level", "tide"])
@pytest.mark.parametrize("bad_val", ["false", "true", "0", "no", 0, 1, ["false"], {"v": False}])
def test_swan_run_meta_rejects_nonboolean_datum_flags(section, bad_val):
    import yaml

    if section == "root":
        req_dict = {"datum": "MSL", "datum_verified": bad_val}
    else:
        req_dict = {"datum": "MSL", section: {"datum": "MSL", "datum_verified": bad_val}}

    with pytest.raises(ValueError) as ei:
        swan_run_meta({}, req_dict)
    assert "datum_verified" in str(ei.value)

    # Also test YAML-parsed quoted "false"
    if bad_val == "false":
        body = 'datum: MSL\ndatum_verified: "false"'
        if section != "root":
            body = "datum: MSL\n" + section + ":\n  " + body.replace("\n", "\n  ")
        req_yaml = yaml.safe_load(body)
        with pytest.raises(ValueError):
            swan_run_meta({}, req_yaml)


@pytest.mark.parametrize("section", ["root", "bathymetry", "water_level", "tide"])
@pytest.mark.parametrize("literal,expected", [("false", False), ("true", True), ("null", False)])
def test_swan_run_meta_preserves_boolean_flags_after_json(section, literal, expected):
    import yaml

    body = f"datum: MSL\ndatum_verified: {literal}"
    if section != "root":
        body = "datum: MSL\n" + section + ":\n  " + body.replace("\n", "\n  ")
    req = yaml.safe_load(body)
    key = {"root": "datum", "tide": "water_level_datum"}.get(section, f"{section}_datum")
    meta = json.loads(json.dumps(swan_run_meta({}, req)))
    val = meta["provenance"][key]["verified"]
    assert type(val) is bool and val is expected
    # Verified top-level datum must not mark unverified component as verified
    if section == "root" and expected is True:
        req2 = {"datum": "MSL", "datum_verified": True, "bathymetry": {"datum": "MSL"}}
        m2 = json.loads(json.dumps(swan_run_meta({}, req2)))
        assert m2["provenance"]["datum"]["verified"] is True
        assert m2["provenance"]["bathymetry_datum"]["verified"] is False


@pytest.mark.parametrize(
    "units,direction",
    [
        ("unknown", "add_to_source"),
        ("m", "unknown"),
        ("unknown", "unknown"),
        ("seconds", "add_to_source"),
        ("m", "sideways"),
        ("", "add_to_source"),
        ("m", ""),
        ("   ", "add_to_source"),
    ],
)
def test_conversion_rejects_unsupported_units_and_direction(units, direction):
    conv = {
        "from_datum": "LAT",
        "to_datum": "MSL",
        "method": "benchmark offset",
        "offset": -0.45,
        "units": units,
        "direction": direction,
        "evidence": "BM-01",
        "applied": True,
    }
    meta = standards_meta(
        workflow="test",
        standards=[],
        datum="MSL",
        datum_verified=True,
        datums={"water_level": provenance_entry("user", value="LAT", verified=True)},
        datum_conversions=[conv],
    )
    meta = json.loads(json.dumps(meta))
    assert meta["datum_alignment"]["status"] == "unresolved"
    assert meta["datum_alignment"]["conflicts"][0]["resolved"] is False

    # Non-string containers for units or direction must be rejected before string coercion
    for bad_container in (["m"], {"u": "m"}, 1):
        with pytest.raises(ValueError):
            standards_meta(
                workflow="test",
                standards=[],
                datum="MSL",
                datum_verified=True,
                datums={"water_level": provenance_entry("user", value="LAT", verified=True)},
                datum_conversions=[{**conv, "units": bad_container, "direction": "add_to_source"}],
            )
        with pytest.raises(ValueError):
            standards_meta(
                workflow="test",
                standards=[],
                datum="MSL",
                datum_verified=True,
                datums={"water_level": provenance_entry("user", value="LAT", verified=True)},
                datum_conversions=[{**conv, "units": "m", "direction": bad_container}],
            )


def test_conversion_preserves_signed_direction_after_round_trip():
    # Positive control: LAT -> MSL (converting water_level=LAT into top-level datum=MSL)
    pos = standards_meta(
        workflow="test",
        standards=[],
        datum="MSL",
        datum_verified=True,
        datums={"water_level": provenance_entry("user", value="LAT", verified=True)},
        datum_conversions=[
            {
                "from_datum": "LAT",
                "to_datum": "MSL",
                "method": "benchmark offset",
                "offset": -0.45,
                "units": " M ",
                "direction": "ADD_TO_SOURCE",
                "evidence": "BM-01",
                "applied": True,
            }
        ],
    )
    pos = json.loads(json.dumps(pos))
    assert pos["datum_alignment"]["status"] == "aligned"
    c = pos["datum_alignment"]["conversions"][0]
    assert c["from_datum"] == "LAT" and c["to_datum"] == "MSL"
    assert c["offset"] == -0.45 and c["units"] == "m" and c["direction"] == "add_to_source"
    assert c["evidence"] == "BM-01" and c["applied"] is True

    # Reversed pair (MSL -> LAT) does NOT convert component water_level=LAT into target datum=MSL
    rev = standards_meta(
        workflow="test",
        standards=[],
        datum="MSL",
        datum_verified=True,
        datums={"water_level": provenance_entry("user", value="LAT", verified=True)},
        datum_conversions=[
            {
                "from_datum": "MSL",
                "to_datum": "LAT",
                "method": "benchmark offset",
                "offset": -0.45,
                "units": "m",
                "direction": "add_to_source",
                "evidence": "BM-01",
                "applied": True,
            }
        ],
    )
    assert rev["datum_alignment"]["status"] == "unresolved"



