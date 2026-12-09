"""Tests for SWAN INITIAL command support (SWAN 41.51 User Manual §4.5.3, p. 56)."""
import copy
import pytest

from swangen import generate, SpecError


def _base_spec(**overrides):
    spec = {
        "project": {"name": "INITTEST", "nr": "0001"},
        "mode": {"nonstationary": True, "dim": 2},
        "grid": {
            "length": [10000, 6000],
            "cells": [20, 12],
            "spectrum": {"mdc": 36, "flow": 0.05, "fhigh": 1.0, "msc": 30},
        },
        "inputs": [
            {
                "quantity": "bottom",
                "grid": {"cells": [20, 12], "spacing": [500, 500]},
                "read": {"file": "bathy.bot"},
            }
        ],
        "boundary": {
            "shape": {"spectrum": "jonswap", "gamma": 3.3},
            "conditions": [
                {
                    "side": "W",
                    "constant": {"hs": 1.5, "per": 8.0, "dir": 270, "dd": 2},
                }
            ],
        },
        "physics": {"gen": 3},
        "compute": {
            "nonstationary": True,
            "start": "20240101.000000",
            "step": 30,
            "unit": "MIN",
            "end": "20240101.030000",
        },
    }
    spec.update(overrides)
    return spec


# ------------------------------------------------------------------ all forms

def test_initial_default_string_and_dict():
    spec = _base_spec()
    spec["boundary"]["initial"] = "default"
    text, _ = generate(spec)
    assert "\nINIT DEFAULT\n" in text

    spec2 = _base_spec()
    spec2["boundary"]["initial"] = {"default": True}
    text2, _ = generate(spec2)
    assert "\nINIT DEFAULT\n" in text2


def test_initial_zero_string_and_dict():
    spec = _base_spec()
    spec["boundary"]["initial"] = "ZERO"
    text, _ = generate(spec)
    assert "\nINIT ZERO\n" in text

    spec2 = _base_spec()
    spec2["boundary"]["initial"] = {"zero": True, "comment": "cold start"}
    text2, _ = generate(spec2)
    assert "$ cold start\nINIT ZERO\n" in text2


def test_initial_par():
    spec = _base_spec()
    spec["boundary"]["initial"] = {
        "par": {"hs": 1.5, "per": 8, "dir": 270, "dd": "2.5"}
    }
    text, _ = generate(spec)
    assert "\nINIT PAR 1.5 8. 270. 2.5\n" in text


def test_initial_hotstart_string():
    spec = _base_spec()
    spec["boundary"]["initial"] = {"hotstart": "restart.hot"}
    text, _ = generate(spec)
    assert "\nINIT HOTSTART 'restart.hot'\n" in text


@pytest.mark.parametrize(
    "hot, expected",
    [
        ({"file": "run.hot"}, "INIT HOTSTART 'run.hot'"),
        ({"file": "run.hot", "multiple": True}, "INIT HOTSTART MULTIPLE 'run.hot'"),
        ({"file": "run.hot", "multiple": False}, "INIT HOTSTART SINGLE 'run.hot'"),
        ({"file": "run.hot", "format": "free"}, "INIT HOTSTART 'run.hot' FREE"),
        ({"file": "run.hot", "format": "unformatted"}, "INIT HOTSTART 'run.hot' UNFORMATTED"),
        (
            {"file": "run.hot", "multiple": False, "format": "unformatted"},
            "INIT HOTSTART SINGLE 'run.hot' UNFORMATTED",
        ),
        (
            {"file": "run.hot", "multiple": True, "format": "FREE"},
            "INIT HOTSTART MULTIPLE 'run.hot' FREE",
        ),
    ],
)
def test_initial_hotstart_dict_options(hot, expected):
    spec = _base_spec()
    spec["boundary"]["initial"] = {"hotstart": hot}
    text, _ = generate(spec)
    assert f"\n{expected}\n" in text


# ------------------------------------------------------------------ combinations & placement

def test_initial_block_d_ordering():
    spec = _base_spec()
    spec["boundary"]["initial"] = "zero"
    text, _ = generate(spec)
    i_read = text.index("READINP BOTTOM")
    i_boun = text.index("BOUN SIDE W")
    i_init = text.index("INIT ZERO")
    i_phys = text.index("GEN3")
    i_comp = text.index("COMPUTE NONSTAT")
    assert i_read < i_boun < i_init < i_phys < i_comp


def test_initial_alone_without_conditions_or_nest():
    spec = _base_spec(boundary={"initial": "zero"})
    text, _ = generate(spec)
    assert "\nINIT ZERO\n" in text
    assert "BOUN " not in text


def test_initial_combined_with_nest():
    spec = _base_spec(
        boundary={
            "nest": {"file": "coarse.nst", "closed": True},
            "initial": {"hotstart": {"file": "child.hot", "multiple": False}},
        }
    )
    text, _ = generate(spec)
    assert "BOUN NEST 'coarse.nst' CLOSED\nINIT HOTSTART SINGLE 'child.hot'\n" in text

    # nest + conditions must still be rejected
    bad = copy.deepcopy(spec)
    bad["boundary"]["conditions"] = [
        {"side": "W", "constant": {"hs": 1.0, "per": 8.0, "dir": 270, "dd": 2}}
    ]
    with pytest.raises(SpecError, match="cannot be combined"):
        generate(bad)


def test_hotfile_and_initial_hotstart_roundtrip():
    hot = "storm_20240101_03.hot"
    # Leg 1: cold start, write HOTFILE at end of COMPUTE
    leg1 = _base_spec()
    leg1["boundary"]["initial"] = "zero"
    leg1["compute"]["hotfile"] = hot
    t1, _ = generate(leg1)
    assert "\nINIT ZERO\n" in t1
    assert f"\nHOTFILE '{hot}'\nSTOP\n" in t1

    # Leg 2: warm restart from leg 1's HOTFILE, write next HOTFILE
    leg2 = _base_spec()
    leg2["boundary"]["initial"] = {"hotstart": {"file": hot, "format": "free"}}
    leg2["compute"] = {
        "nonstationary": True,
        "start": "20240101.030000",
        "step": 30,
        "unit": "MIN",
        "end": "20240101.060000",
        "hotfile": "storm_20240101_06.hot",
    }
    t2, _ = generate(leg2)
    assert f"\nINIT HOTSTART '{hot}' FREE\n" in t2
    assert "\nHOTFILE 'storm_20240101_06.hot'\nSTOP\n" in t2
    assert t2.index(f"INIT HOTSTART '{hot}'") < t2.index("COMPUTE NONSTAT")


def test_keyword_spelling_override():
    spec = _base_spec(layout={"keywords": {"INITIAL": "INITIAL"}})
    spec["boundary"]["initial"] = "default"
    text, _ = generate(spec)
    assert "\nINITIAL DEFAULT\n" in text

    bad = _base_spec(layout={"keywords": {"INITIAL": "INI"}})
    bad["boundary"]["initial"] = "default"
    with pytest.raises(SpecError, match="valid spelling"):
        generate(bad)


def test_unstructured_hotstart_single_warns():
    spec = _base_spec(
        grid={
            "type": "unstructured",
            "spectrum": {"mdc": 36, "flow": 0.05, "fhigh": 1.0, "msc": 30},
            "read": {"format": "adcirc"},
        },
        inputs=[
            {
                "quantity": "bottom",
                "grid": {"type": "unstructured"},
                "read": {"file": "bathy.bot"},
            }
        ],
        boundary={"initial": {"hotstart": {"file": "u.hot", "multiple": False}}},
    )
    text, warnings = generate(spec)
    assert "\nINIT HOTSTART SINGLE 'u.hot'\n" in text
    assert any("SINGLE" in w and "structured" in w for w in warnings)


@pytest.mark.parametrize("init, warns", [
    ("zero", True),
    ({"par": {"hs": 1.0, "per": 8.0, "dir": 270, "dd": 2}}, True),
    ({"hotstart": "first_guess.hot"}, False),
])
def test_stationary_initial_warns_unless_hotstart(init, warns):
    """Manual 4.5.3: a stationary run only uses INITIAL HOTSTART (as a first guess)."""
    spec = _base_spec(mode={"nonstationary": False, "dim": 2}, compute={})
    spec["boundary"]["initial"] = init
    _, warnings = generate(spec)
    assert any("stationary run" in w for w in warnings) is warns
    _, warnings = generate(_base_spec(boundary={**_base_spec()["boundary"], "initial": init}))
    assert not any("stationary run" in w for w in warnings)


# ------------------------------------------------------------------ validation errors

@pytest.mark.parametrize(
    "bad_initial, pattern",
    [
        ("bogus", "unknown mode"),
        (123, "string or mapping"),
        (["zero"], "string or mapping"),
        ({}, "exactly one"),
        ({"default": True, "zero": True}, "exactly one"),
        ({"unknown": True}, "unknown mode"),
        ({"par": "1 2 3 4"}, "mapping"),
        ({"par": {"hs": 1.0, "per": 8.0, "dir": 270}}, "missing required keys"),
        ({"par": {"hs": 1.0, "per": 8.0, "dir": 270, "dd": 2, "extra": 5}}, "unknown keys"),
        ({"par": {"hs": "bad", "per": 8.0, "dir": 270, "dd": 2}}, "expected a number"),
        ({"hotstart": ""}, "file name is required"),
        ({"hotstart": "   "}, "file name is required"),
        ({"hotstart": 42}, "file name or mapping"),
        ({"hotstart": {}}, "file name is required"),
        ({"hotstart": {"file": ""}}, "file name is required"),
        ({"hotstart": "x" * 37}, "36 characters"),
        ({"hotstart": {"file": "x" * 37}}, "36 characters"),
        ({"hotstart": "bad'name.hot"}, "quote"),
        ({"hotstart": {"file": "a.hot", "extra": 1}}, "unknown keys"),
        ({"hotstart": {"file": "a.hot", "multiple": "yes"}}, "boolean"),
        ({"hotstart": {"file": "a.hot", "format": "binary"}}, "free or unformatted"),
    ],
)
def test_initial_invalid_specs(bad_initial, pattern):
    spec = _base_spec()
    spec["boundary"]["initial"] = bad_initial
    with pytest.raises(SpecError, match=pattern):
        generate(spec)


def test_swan_hotfile_hotstart_roundtrip(tmp_path):
    """Live SWAN 41.51 round-trip: Leg 1 writes HOTFILE, Leg 2 resumes via INIT HOTSTART."""
    from swan_runner import find_swan_exe
    from swanagent.pipeline import run_spec
    from swancheck.parsers import parse_table

    try:
        exe = find_swan_exe()
    except FileNotFoundError:                 # find_swan_exe raises when there is none
        exe = None
    if exe is None:
        pytest.skip("no SWAN executable")

    inp = tmp_path / "inputs"
    inp.mkdir()
    # Flat 10 m bathymetry on a 2x2 input grid covering 1000 x 1000 m
    (inp / "bot.dat").write_text("10.0 10.0\n10.0 10.0\n")

    def _leg_spec(nr, *, start, end, hotfile=None, hotstart=None):
        spec = {
            "project": {"name": "hotcheck", "nr": nr},
            "set": {"convention": "nautical"},
            "mode": {"nonstationary": True},
            "grid": {
                "origin": [0, 0],
                "length": [1000, 1000],
                "cells": [10, 10],
                "spectrum": {"circle": True, "mdc": 18, "flow": 0.05, "fhigh": 0.5, "msc": 12},
            },
            "inputs": [{
                "quantity": "bottom",
                "grid": {"origin": [0, 0], "cells": [1, 1], "spacing": [1000, 1000]},
                "read": {"file": "bot.dat", "idla": 1},
            }],
            "boundary": {
                "shape": {"spectrum": "jonswap", "gamma": 3.3, "period": "peak", "dspr": "degrees"},
                "conditions": [{"side": "W", "constant": {"hs": 1.5, "per": 8.0, "dir": 270.0, "dd": 25.0}}],
            },
            "physics": {"gen": {"generation": 3}, "switch_off": ["quadrupl"]},
            "numerics": {"prop": "bsbt"},
            "outputs": [{
                "points": {"name": "PTS", "xy": [[500, 500]]},
                "requests": [{"table": {"file": "pts.tab", "quantities": ["TIME", "HSIGN"],
                                        "output": {"start": start, "step": 10, "unit": "MIN"}}}],
            }],
            "compute": {"nonstationary": True, "start": start, "step": 10, "unit": "MIN", "end": end},
        }
        if hotfile:
            spec["compute"]["hotfile"] = hotfile
        if hotstart:
            spec["boundary"]["initial"] = {"hotstart": {"file": hotstart, "format": "free"}}
        return spec

    leg1 = run_spec(_leg_spec("L1", start="20240101.000000", end="20240101.002000", hotfile="state.hot"),
                    tmp_path / "leg1", input_dir=inp)
    assert leg1.status != "FAIL", leg1.report_text(True)
    hot_path = tmp_path / "leg1" / "state.hot"
    assert hot_path.exists() and hot_path.stat().st_size > 0

    inp2 = tmp_path / "inputs2"
    inp2.mkdir()
    (inp2 / "bot.dat").write_text("10.0 10.0\n10.0 10.0\n")
    (inp2 / "state.hot").write_bytes(hot_path.read_bytes())

    leg2 = run_spec(_leg_spec("L2", start="20240101.002000", end="20240101.004000", hotstart="state.hot"),
                    tmp_path / "leg2", input_dir=inp2)
    assert leg2.status != "FAIL", leg2.report_text(True)
    tab1 = parse_table(tmp_path / "leg1" / "pts.tab")
    tab2 = parse_table(tmp_path / "leg2" / "pts.tab")
    assert len(tab2["HS"]) >= 2
    # Leg 2 starts from the hotfile: its first output (t=00:20) is leg 1's last state.
    # Without INIT HOTSTART it would start near zero (about 0.02 m here).
    assert tab2["HS"][0] == pytest.approx(tab1["HS"][-1], rel=0.01)
