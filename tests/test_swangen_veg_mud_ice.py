"""Tests for SWAN 41.51 VEGETATION, MUD, ICE, and SICE command generation in swangen."""
import copy
import pytest

from swangen import generate, SpecError


def _base_spec(**overrides):
    spec = {
        "project": {"name": "PHYSTEST", "nr": "0001"},
        "set": {"convention": "nautical"},
        "grid": {
            "length": [1000, 1000],
            "cells": [10, 10],
            "spectrum": {"circle": True, "mdc": 18, "flow": 0.05, "fhigh": 0.5, "msc": 12},
        },
        "inputs": [
            {
                "quantity": "bottom",
                "grid": {"cells": [1, 1], "spacing": [1000, 1000]},
                "read": {"file": "bathy.bot"},
            }
        ],
        "boundary": {
            "shape": {"spectrum": "jonswap", "gamma": 3.3, "period": "peak", "dspr": "degrees"},
            "conditions": [{"side": "W", "constant": {"hs": 1.0, "per": 8.0, "dir": 270, "dd": 20}}],
        },
        "physics": {"gen": 3, "switch_off": ["quadrupl"]},
        "compute": {},
    }
    spec.update(overrides)
    return spec


# ------------------------------------------------------------------ VEGETATION

def test_vegetation_single_layer_and_jacobsen():
    spec = _base_spec()
    spec["physics"]["vegetation"] = {
        "height": 0.5,
        "diamtr": 0.01,
        "nstems": 100,
        "drag": 1.0,
        "comment": "salt marsh",
    }
    text, warns = generate(spec)
    assert not warns
    assert "$ salt marsh\nVEGE 1 0.5 0.01 100 1.\n" in text

    spec2 = _base_spec()
    spec2["physics"]["vegetation"] = {
        "method": "jacobsen",
        "height": 0.8,
        "diameter": 0.02,
        "nstems": 50,
        "drag": 1.2,
    }
    text2, _ = generate(spec2)
    assert "\nVEGE 2 0.8 0.02 50 1.2\n" in text2


def test_vegetation_multilayer_and_line_wrap():
    spec = _base_spec()
    spec["physics"]["vegetation"] = {
        "iveg": 1,
        "layers": [
            {"height": 0.4, "diamtr": 0.03, "nstems": 40, "drag": 1.1},
            {"height": 0.8, "diamtr": 0.01, "nstems": 120, "drag": 1.0},
        ],
    }
    text, _ = generate(spec)
    assert "\nVEGE 1 0.4 0.03 40 1.1 0.8 0.01 120 1.\n" in text

    many = _base_spec()
    many["physics"]["vegetation"] = {
        "iveg": 1,
        "layers": [{"height": 0.1, "diamtr": 0.0123, "nstems": 100 + i, "drag": 1.05} for i in range(12)],
    }
    wrapped, _ = generate(many)
    assert "VEGE 1 0.1 0.0123 100 1.05 &\n" in wrapped
    assert all(len(ln) <= 180 for ln in wrapped.splitlines())


def test_vegetation_with_nplants_input_and_keyword_override():
    spec = _base_spec(layout={"keywords": {"VEGETATION": "VEGETATION"}})
    spec["inputs"].append({
        "quantity": "nplants",
        "grid": {"cells": [10, 10], "spacing": [100, 100]},
        "read": {"file": "nplants.dat"},
    })
    spec["physics"]["vegetation"] = {"height": 1.0, "diamtr": 0.02, "drag": 1.0}
    text, _ = generate(spec)
    assert "INPGRID NPLANTS 0. 0. 0. 10 10 100. 100." in text
    assert "READINP NPLANTS 1. 'nplants.dat'" in text
    assert "\nVEGETATION 1 1. 0.02 1 1.\n" in text

    bad_kw = _base_spec(layout={"keywords": {"VEGETATION": "VEG"}})
    with pytest.raises(SpecError, match="valid spelling"):
        generate(bad_kw)


@pytest.mark.parametrize("bad_veg, pattern", [
    ("on", "mapping"),
    ({"height": 0.5, "drag": 1.0}, "requires height, diamtr"),
    ({"height": 0.5, "diamtr": 0.01, "diameter": 0.02, "drag": 1.0}, "not both"),
    ({"height": -0.5, "diamtr": 0.01, "drag": 1.0}, "positive"),
    ({"height": 0.5, "diamtr": 0.0, "drag": 1.0}, "positive"),
    ({"height": 0.5, "diamtr": 0.01, "drag": -1.0}, "non-negative"),
    ({"height": 0.5, "diamtr": 0.01, "nstems": 100.5, "drag": 1.0}, "integer"),
    ({"height": 0.5, "diamtr": 0.01, "nstems": True, "drag": 1.0}, "integer"),
    ({"iveg": 2, "method": "jacobsen", "height": 0.5, "diamtr": 0.01, "drag": 1.0}, "not both"),
    ({"iveg": 3, "height": 0.5, "diamtr": 0.01, "drag": 1.0}, "1 \\(suzuki\\) or 2"),
    ({"iveg": 2, "layers": [
        {"height": 0.5, "diamtr": 0.01, "nstems": 50, "drag": 1.0},
        {"height": 0.5, "diamtr": 0.02, "nstems": 80, "drag": 1.0},
    ]}, "Jacobsen.*multiple"),
    ({"layers": []}, "non-empty"),
    ({"layers": [{"height": 0.5, "diamtr": 0.01, "drag": 1.0}], "height": 0.5}, "not both"),
    ({"height": 0.5, "diamtr": 0.01, "drag": 1.0, "extra": 1}, "unknown keys"),
])
def test_vegetation_validation_errors(bad_veg, pattern):
    spec = _base_spec()
    spec["physics"]["vegetation"] = bad_veg
    with pytest.raises(SpecError, match=pattern):
        generate(spec)


# ------------------------------------------------------------------ MUD

def test_mud_constant_and_gridded():
    spec = _base_spec()
    spec["physics"]["mud"] = {"layer": 0.5, "rhom": 1300, "viscm": 0.0076, "comment": "fluid mud"}
    text, _ = generate(spec)
    assert "$ fluid mud\nMUD 0.5 1300. 0.0076\n" in text

    spec5 = _base_spec()
    spec5["physics"]["mud"] = {"layer": 0.4, "rhom": 1400, "viscm": 0.01, "rhow": 1025, "viscw": 1e-6}
    text5, _ = generate(spec5)
    assert "\nMUD 0.4 1400. 0.01 1025. 1e-06\n" in text5

    # Spatially varying mudlayer input grid
    spec_g = _base_spec()
    spec_g["inputs"].append({
        "quantity": "mudlayer",
        "grid": {"cells": [10, 10], "spacing": [100, 100]},
        "read": {"file": "mud.dat"},
    })
    spec_g["physics"]["mud"] = True
    text_g, _ = generate(spec_g)
    assert "INPGRID MUDLAYER 0. 0. 0. 10 10 100. 100." in text_g
    assert "READINP MUDLAYER 1. 'mud.dat'" in text_g
    assert "\nMUD\n" in text_g

    # Gridded mudlayer with custom rhom/viscm uses keyword syntax so layer is not clobbered
    spec_gk = copy.deepcopy(spec_g)
    spec_gk["physics"]["mud"] = {"rhom": 1450, "viscm": 0.02}
    text_gk, _ = generate(spec_gk)
    assert "\nMUD RHOM 1450. VISCM 0.02\n" in text_gk


@pytest.mark.parametrize("bad_mud, pattern", [
    (True, "layer thickness is required"),
    ({}, "layer thickness is required"),
    (123, "true or a mapping"),
    ({"layer": -0.1}, "non-negative"),
    ({"layer": 0.5, "rhom": 0}, "positive"),
    ({"layer": 0.5, "viscm": -0.01}, "positive"),
    ({"layer": True}, "number"),
    ({"layer": 0.5, "foo": 1}, "unknown keys"),
])
def test_mud_validation_errors(bad_mud, pattern):
    spec = _base_spec()
    spec["physics"]["mud"] = bad_mud
    with pytest.raises(SpecError, match=pattern):
        generate(spec)


# ------------------------------------------------------------------ ICE & SICE

def test_ice_and_sice_variants():
    # Default R19 with constant ICE and ICEWIND
    spec = _base_spec(ice={"aice": 0.8, "hice": 0.5, "comment": "sea ice"})
    spec["set"]["icewind"] = 1
    spec["physics"]["sice"] = True
    text, warns = generate(spec)
    assert not warns
    assert "SET NAUTICAL ICEWIND 1" in text
    assert "$ sea ice\nICE 0.8 0.5\n" in text
    assert "\nSICE\n" in text

    # Partial R19 coefficients pad remaining slots with 0. so Meylan default c4 is not kept
    spec_r19 = _base_spec(ice={"aice": 0.7})
    spec_r19["physics"]["sice"] = {"method": "r19", "c2": 0.002}
    text_r19, _ = generate(spec_r19)
    assert "\nICE 0.7 0.\n" in text_r19
    assert "\nSICE R19 0. 0. 0.002 0. 0. 0. 0.\n" in text_r19

    # Coeffs list padded to 7
    spec_c = _base_spec(ice={"aice": 0.6})
    spec_c["physics"]["sice"] = {"coeffs": [0.0, 0.0, 0.001, 0.0, 0.02]}
    text_c, _ = generate(spec_c)
    assert "\nSICE R19 0. 0. 0.001 0. 0.02 0. 0.\n" in text_c

    # D15, M18, R21B
    for method, val, expected in [
        ("d15", {"method": "d15", "chf": 0.12}, "SICE D15 0.12"),
        ("m18", {"method": "m18"}, "SICE M18"),
        ("r21b", {"method": "r21b", "npf": 4.0}, "SICE R21B 2.9 4."),
        ("r21b", {"method": "r21b", "chf": 3.1, "npf": 4.2}, "SICE R21B 3.1 4.2"),
    ]:
        s = _base_spec(ice={"aice": 0.8, "hice": 0.5})
        s["physics"]["sice"] = val
        t, w = generate(s)
        assert not w
        assert f"\n{expected}\n" in t


def test_ice_mixed_gridded_and_constant():
    # AICE from input grid + constant hice via ICE 0. <hice>
    spec = _base_spec(ice={"hice": 0.6})
    spec["inputs"].append({
        "quantity": "aice",
        "grid": {"cells": [10, 10], "spacing": [100, 100]},
        "read": {"file": "aice.dat"},
    })
    spec["physics"]["sice"] = {"method": "d15"}
    text, warns = generate(spec)
    assert not warns
    assert "INPGRID AICE" in text
    assert "ICE 0. 0.6" in text
    assert "SICE D15" in text

    # Both AICE and HICE gridded -> no ICE command needed
    spec2 = _base_spec()
    spec2["inputs"].extend([
        {"quantity": "aice", "grid": {"cells": [10, 10], "spacing": [100, 100]}, "read": {"file": "aice.dat"}},
        {"quantity": "hice", "grid": {"cells": [10, 10], "spacing": [100, 100]}, "read": {"file": "hice.dat"}},
    ])
    spec2["physics"]["sice"] = {"method": "m18", "chf": 0.059}
    text2, warns2 = generate(spec2)
    assert not warns2
    assert "\nICE " not in text2
    assert "SICE M18 0.059" in text2


def test_ice_warnings_and_errors():
    # ice without physics.sice warns
    s_no_sice = _base_spec(ice={"aice": 0.5, "hice": 0.4})
    _, w1 = generate(s_no_sice)
    assert any("without physics.sice" in w for w in w1)

    # physics.sice without ice or aice grid warns
    s_no_ice = _base_spec()
    s_no_ice["physics"]["sice"] = {"method": "d15"}
    _, w2 = generate(s_no_ice)
    assert any("no ice concentration" in w for w in w2)
    assert any("hice" in w for w in w2)

    # Errors
    with pytest.raises(SpecError, match="0..1"):
        generate(_base_spec(ice={"aice": 1.2, "hice": 0.5}))
    with pytest.raises(SpecError, match="non-negative"):
        generate(_base_spec(ice={"aice": 0.5, "hice": -0.1}))
    with pytest.raises(SpecError, match="aice is required"):
        generate(_base_spec(ice={"hice": 0.5}))
    with pytest.raises(SpecError, match="ice.hice is required"):
        s = _base_spec(ice={"aice": 0.5})
        s["physics"]["sice"] = {"method": "d15"}
        generate(s)
    with pytest.raises(SpecError, match="set.icewind"):
        s = _base_spec()
        s["set"]["icewind"] = 2
        generate(s)
    with pytest.raises(SpecError, match="chf/npf"):
        s = _base_spec(ice={"aice": 0.5})
        s["physics"]["sice"] = {"method": "r19", "chf": 0.1}
        generate(s)
    with pytest.raises(SpecError, match="only accepts chf"):
        s = _base_spec(ice={"aice": 0.5, "hice": 0.5})
        s["physics"]["sice"] = {"method": "d15", "npf": 2.0}
        generate(s)
    with pytest.raises(SpecError, match="1 to 7"):
        s = _base_spec(ice={"aice": 0.5})
        s["physics"]["sice"] = {"method": "r19", "coeffs": [0.1] * 8}
        generate(s)


# ------------------------------------------------------------------ ordering & wrapping

def test_command_ordering_and_long_table_wrapping():
    spec = _base_spec(
        wind={"speed": 10, "dir": 270},
        ice={"aice": 0.7, "hice": 0.4},
        physics={
            "gen": {"generation": 3},
            "breaking": True,
            "friction": True,
            "triad": True,
            "vegetation": {"height": 0.5, "diamtr": 0.01, "nstems": 80, "drag": 1.0},
            "mud": {"layer": 0.3, "rhom": 1300, "viscm": 0.0076},
            "sice": {"method": "d15", "chf": 0.1},
            "obstacles": [{"transmission": 0.5, "line": [[100, 100], [100, 900]]}],
            "setup": True,
            "diffraction": True,
            "switch_off": ["quadrupl"],
        },
        outputs=[{
            "points": {"name": "PTS", "xy": [[500, 500]]},
            "requests": [{
                "table": {
                    "header": True,
                    "file": "very_long_output_table_name.tab",
                    "quantities": [
                        "TIME", "XP", "YP", "DEP", "WATLEV", "SETUP", "HS", "TPS",
                        "RTP", "TM01", "DIR", "PDIR", "DSPR", "WIND", "VEL",
                        "DISVEG", "NPLANTS", "DISMUD", "AICE", "HICE", "DISICE",
                    ],
                    "output": {"start": "20240101.000000", "step": 1, "unit": "HR"},
                }
            }],
        }],
    )
    text, _ = generate(spec)
    lines = [ln for ln in text.splitlines() if ln and not ln.startswith("$")]
    assert all(len(ln) <= 180 for ln in text.splitlines())
    order_prefixes = [
        "SET", "CGRID", "INPGRID", "READINP", "WIND", "ICE", "BOUN",
        "GEN3", "BREA", "FRIC", "TRIAD", "VEGE", "MUD", "SICE",
        "OBST", "SETUP", "DIFFRAC", "OFF", "POINTS", "TABLE", "COMPUTE", "STOP",
    ]
    positions = [next(i for i, ln in enumerate(lines) if ln.startswith(p)) for p in order_prefixes]
    assert positions == sorted(positions), f"out-of-order commands: {list(zip(order_prefixes, positions))}"
