#!/usr/bin/env python3
"""Check SWAN's obstacles, diffraction and wave setup, as driven by swanagent, against
reference solutions on synthetic cases (about 5 minutes with a serial SWAN).

    python scripts/validate_coastal.py -o runs/coastal [--fig docs/figures/coastal_validation.png]

Cases (all at constant or plane depth, no wind):
  transmission   long breakwater, transmission 0.5      Hs behind / incident vs 0.5
  reflection     long breakwater, reflection 0.5         Hs in front / incident vs sqrt(1 + 0.25)
  diffraction    tip of a long absorbing breakwater      Hs/Hs0 behind it vs the Fresnel half-plane
                 (with and without DIFFRACTION)          solution averaged over the spectrum (Goda)
  setup          1:50 plane beach, Hs 1.5 m, Tp 8 s      Hs and setup vs a 1D Battjes-Janssen +
                                                         momentum-balance model
Writes results.json into the output folder and one figure (coastal_validation.png, or --fig).
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

from swanagent.pipeline import run_request
from swancheck import coastal as CO
from swancheck.parsers import parse_table

PROP = {"switch_off": ["windgrowth", "quadrupl", "wcapping"]}           # linear propagation
BREAK = {"breaking": True, "switch_off": ["windgrowth", "quadrupl", "wcapping"]}


def _run(req, out, name):
    o = run_request(req, out / name)
    if o.status == "FAIL":
        raise SystemExit(f"{name}: run failed\n{o.report_text()}")
    return out / name


def _map(folder, stem):
    tab = parse_table(next(folder.glob(f"{stem}_map.tab")))
    return CO.map_fields(tab, "HS")


def _at(x, y, f, xq, yq):
    i = np.clip(np.rint((np.asarray(xq) - x[0]) / (x[1] - x[0])).astype(int), 0, x.size - 1)
    j = np.clip(np.rint((np.asarray(yq) - y[0]) / (y[1] - y[0])).astype(int), 0, y.size - 1)
    return f[j, i]


def case_trans_refl(out):
    res = {}
    base = {"domain": {"origin": [0, 0], "length": [2000, 1500], "resolution": 20},
            "bathymetry": {"depth": 15}, "waves": {"hs": 1.0, "tp": 8, "dir": 180, "spread": 20, "sides": ["S"]},
            "physics": PROP, "map": True}
    line = [[-10, 750], [2010, 750]]
    for nm, ob, side, expect in (("transmission", {"transmission": 0.5}, +1, CO.transmitted_hs(1.0, 0.5)),
                                 ("reflection", {"transmission": 0.0, "reflection": 0.5}, -1,
                                  CO.reflected_hs(1.0, 0.5))):
        req = dict(base, name=nm[:5], obstacles=[{"name": "bw", "line": line, **ob}])
        x, y, hs = _map(_run(req, out, nm), nm[:5])
        xs = np.arange(700, 1301, 20)
        hs_in = 1.0          # boundary Hs; constant depth and no dissipation (the sea in front holds reflected energy too)
        ys = 750 + side * np.array([40, 100, 200])
        val = float(np.median([_at(x, y, hs, xs, yy) for yy in ys])) / hs_in
        res[nm] = {"expected": round(expect, 3), "swan": round(val, 3),
                   "rel_err": round(abs(val - expect) / expect, 4), "tol": 0.05,
                   "where": f"median over x 700-1300 m, 40-200 m {'behind' if side > 0 else 'in front of'} the line, / boundary Hs"}
    return res


def case_diffraction(out):
    tip = (800.0, 300.0)
    base = {"domain": {"origin": [0, 0], "length": [2000, 1000], "resolution": 10},
            "bathymetry": {"depth": 10},
            "waves": {"hs": 1.0, "tp": 8, "dir": 180, "spread": 10, "sides": ["S"]},
            "physics": PROP, "map": True,
            "obstacles": [{"name": "bw", "line": [[-10, tip[1]], [tip[0], tip[1]]]}]}
    L = CO.wavelength(8, 10)
    rows, curves = {}, {}
    for diff in (True, False):
        nm = "diffr" if diff else "nodiffr"
        req = dict(base, name=nm, diffraction=diff)
        x, y, hs = _map(_run(req, out, nm), nm)
        hs0 = float(np.median(_at(x, y, hs, np.arange(1500, 1901, 10), 100)))
        for k in (3, 6, 9):
            yy = round((tip[1] + k * L) / 10) * 10
            xs = np.arange(400, 1301, 10.0)
            sw = _at(x, y, hs, xs, yy) / hs0
            ref = CO.fresnel_kd(xs, np.full_like(xs, yy), tip, 90.0, 10.0, 8.0, spread=10.0, open_side=-1)
            curves[(nm, k)] = (xs, sw, ref)
            rows.setdefault(nm, {})[f"{k}L"] = {"rmse": round(float(np.sqrt(np.mean((sw - ref) ** 2))), 3),
                                                "kd_shadow_line_swan": round(float(np.interp(tip[0], xs, sw)), 3),
                                                "kd_shadow_line_ref": round(float(np.interp(tip[0], xs, ref)), 3)}
    return {"wavelength_m": round(L, 1), "rows": rows, "tol_rmse": 0.10}, curves


def case_setup(out):
    req = {"name": "setup", "domain": {"origin": [0, 0], "length": [700, 2000], "resolution": [5, 50]},
           "bathymetry": {"slope": {"start": 10, "end": -4, "axis": "x"}},
           "waves": {"hs": 1.5, "tp": 8, "dir": 270, "spread": 10, "sides": ["W"]},
           "physics": BREAK, "setup": True, "map": False,
           "transects": [{"name": "T1", "start": [0, 1000], "end": [700, 1000], "n": 140}]}
    f = _run(req, out, "setup")
    t = parse_table(f / "setup_t1.tab")
    x, hs, su, tm = t["XP"], t["HS"], t["SETUP"], t["TM01"]
    h = 10 - 14 * x / 700
    hs_r, su_r = CO.bj_setup_1d(x, h, float(hs[0]), 8.0, tm01=float(tm[0]))
    ok = np.isfinite(hs) & np.isfinite(hs_r) & (h > 0.5)
    rel = np.abs(hs[ok] - hs_r[ok]) / hs_r[ok]
    s_sw, s_ref = float(np.nanmax(su)), float(np.nanmax(su_r[ok]))
    # compare the setup where both are defined and the still-water depth is above 0.5 m
    s_sw_cmp = float(np.nanmax(su[ok]))
    res = {"hs_max_rel_err": round(float(rel.max()), 3), "hs_rms_rel_err": round(float(np.sqrt(np.mean(rel ** 2))), 3),
           "setup_swan_at_h0.5": round(s_sw_cmp, 3), "setup_ref_at_h0.5": round(s_ref, 3),
           "setup_rel_err": round(abs(s_sw_cmp - s_ref) / s_ref, 3), "setup_swan_max": round(s_sw, 3),
           "setdown_swan": round(float(np.nanmin(su)), 3), "setdown_ref": round(float(np.nanmin(su_r)), 3),
           "tol_hs": 0.10, "tol_setup": 0.20}
    return res, (x, h, hs, hs_r, su, su_r)


def figure(curves, setup_data, path, theme=None):
    from swanagent import style
    plt = style.use(theme)
    fig, axs = plt.subplots(2, 2, figsize=(11, 7.5))
    for ax, k in zip((axs[0, 0], axs[0, 1]), (3, 9)):
        xs, sw, ref = curves[("diffr", k)]
        _, sw0, _ = curves[("nodiffr", k)]
        ax.plot(xs, ref, color=style.color("reference", theme), lw=2.2,
                label="Fresnel half-plane, random waves (reference)")
        ax.plot(xs, sw, color=style.series(0, theme), lw=1.6, label="SWAN with DIFFRACTION")
        ax.plot(xs, sw0, color=style.series(1, theme), lw=1.4, ls=(0, (4, 3)), label="SWAN without")
        ax.axvline(800, color=style.color("border", theme), lw=0.8)
        ax.set_title(f"Behind a breakwater tip, {k} wavelengths downwave", loc="left")
        ax.set_xlabel("x (m); breakwater left of x = 800 m")
        ax.set_ylabel("Hs / Hs incident")
        ax.set_ylim(0, 1.25)
        ax.grid(True, axis="y")
    axs[0, 0].legend(fontsize=8, loc="upper left")
    x, h, hs, hs_r, su, su_r = setup_data
    ax = axs[1, 0]
    ax.plot(x, hs_r, color=style.color("reference", theme), lw=2.2, label="1D Battjes-Janssen (reference)")
    ax.plot(x, hs, color=style.series(0, theme), lw=1.6, label="SWAN")
    ax.set_title("Hs across a 1:50 beach", loc="left")
    ax.set_xlabel("x (m); shoreline at x = 500 m")
    ax.set_ylabel("Hs (m)")
    ax.legend(fontsize=8)
    ax.grid(True, axis="y")
    ax = axs[1, 1]
    ax.axhline(0, color=style.color("border", theme), lw=0.8)
    ax.plot(x, su_r, color=style.color("reference", theme), lw=2.2, label="1D momentum balance (reference)")
    ax.plot(x, su, color=style.series(2, theme), lw=1.6, label="SWAN SETUP")
    ax.set_title("Wave setup across the beach", loc="left")
    ax.set_xlabel("x (m)")
    ax.set_ylabel("Setup (m)")
    ax.legend(fontsize=8)
    ax.grid(True, axis="y")
    fig.tight_layout()
    style.save(fig, path, theme=theme, close=True, meta={
        "figure_id": "D3",
        "caption": "Coastal physics benchmarks: breakwater diffraction and 1D wave setup vs reference solutions.",
        "units": {"Hs": "m", "setup": "m", "x": "m"},
        "source_footer": "Source: SWAN 41.51 coastal benchmarks",
    })


def main(argv=None):
    from swanagent.console import safe_console
    safe_console()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("-o", "--out", default="runs/coastal")
    ap.add_argument("--fig", default=None, help="figure path (default OUT/coastal_validation.png)")
    ap.add_argument("--style", default=None, help="figure style theme name or YAML path")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    tr = case_trans_refl(out)
    df, curves = case_diffraction(out)
    su, sdata = case_setup(out)
    res = {"transmission_reflection": tr, "diffraction": df, "setup": su}
    verdict = {}
    for k, v in tr.items():
        verdict[k] = v["rel_err"] <= v["tol"]
    verdict["diffraction"] = all(r["rmse"] <= df["tol_rmse"] for r in df["rows"]["diffr"].values())
    verdict["setup"] = su["hs_max_rel_err"] <= su["tol_hs"] and su["setup_rel_err"] <= su["tol_setup"]
    res["verdict"] = {k: "PASS" if v else "FAIL" for k, v in verdict.items()}
    (out / "results.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    figure(curves, sdata, a.fig or out / "coastal_validation.png", theme=a.style)
    print(json.dumps(res, indent=2))
    return 0 if all(verdict.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
