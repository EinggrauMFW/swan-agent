#!/usr/bin/env python3
"""Does SWAN's wave set-up (SETUP) give the same answer on several OpenMP threads as on one?

The SWAN 41.51 user manual says set-up "is not supported in case of parallel runs using either
MPI or OpenMP". This script builds set-up decks with swanagent, runs each on one thread and on
several, and compares every grid point at full (single) precision, plus the hotfile, which holds
the whole wave spectrum at every grid point.

    python scripts/check_setup_openmp.py -o runs/setup-omp [--threads 2,3,4,8] [--repeat 2]
        [--case NAME ...] [--reference-exe SERIAL_SWAN]

Cases (no data needed):
  beach    1:50 plane beach, stationary, breaking only
  ripbar   barred coast with rip channels, a shoal and a small island, oblique waves, stationary, wind
  storm    the ripbar coast in a 6-hour storm with a moving tide (time-varying)
  harbour  the ripbar coast with a breakwater (OBSTACLE) and DIFFRACTION, stationary
A case that differs also runs without SETUP, so a difference caused by OpenMP alone is not blamed
on SETUP.

Needs an OpenMP build of SWAN (the official downloads are) and scipy. --reference-exe also
compares with a separate serial build. Exit code 0: all identical; 1: something differs.
Writes results.json into the output folder.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

from swan_runner import run_swan
from swanagent import request as RQ
from swanagent.paths import swan_exe
from swangen import generate

FIELDS = {"HS": "Hsig", "TM01": "Tm01", "TM02": "Tm02", "RTP": "RTpeak", "DIR": "Dir",
          "DEP": "Depth", "SETUP": "Setup"}
UNITS = {"HS": "m", "TM01": "s", "TM02": "s", "RTP": "s", "DIR": "deg", "DEP": "m", "SETUP": "m"}


def ripbar_asc(path: Path, lx=1000, ly=1200, dx=10):
    """Bed elevation (m, up): slope from -9 m to +2 m, a bar cut by two rip channels, a shoal
    and an island that stays dry."""
    x, y = np.arange(0, lx + 1, dx, float), np.arange(0, ly + 1, dx, float)
    X, Y = np.meshgrid(x, y)
    z = -9 + 11 * X / lx
    gap = np.exp(-((Y - 380) / 60) ** 2) + np.exp(-((Y - 850) / 45) ** 2)
    z += 1.6 * np.exp(-((X - 620 - 25 * np.sin(Y / 110)) / 45) ** 2) * (1 - np.clip(gap, 0, 1))
    z += 2.5 * np.exp(-((X - 300) / 90) ** 2 - ((Y - 700) / 110) ** 2)
    z += 6.5 * np.exp(-((X - 480) / 35) ** 2 - ((Y - 250) / 35) ** 2)
    head = f"ncols {x.size}\nnrows {y.size}\nxllcorner {-dx / 2}\nyllcorner {-dx / 2}\ncellsize {dx}\nNODATA_value -9999\n"
    path.write_text(head + "\n".join(" ".join(f"{v:.3f}" for v in row) for row in z[::-1]) + "\n",
                    encoding="utf-8")
    return path


def cases(out: Path) -> dict[str, dict]:
    asc = str(ripbar_asc(out / "ripbar.asc").resolve())
    beach = {"domain": {"origin": [0, 0], "length": [700, 2000], "resolution": [5, 50]},
             "bathymetry": {"slope": {"start": 10, "end": -4, "axis": "x"}},
             "waves": {"hs": 1.5, "tp": 8, "dir": 270, "spread": 10, "sides": ["W"]},
             "physics": {"breaking": True, "switch_off": ["windgrowth", "quadrupl", "wcapping"]}}
    coast = {"domain": {"origin": [0, 0], "length": [1000, 1200], "resolution": 10},
             "bathymetry": {"esri": {"path": asc}},
             "waves": {"hs": 2.0, "tp": 9, "dir": 250, "spread": 20, "sides": ["W"]},
             "wind": {"speed": 15, "dir": 240},
             "spectrum": {"mdc": 24, "flow": 0.05, "fhigh": 1.0}}
    t = ["2024-01-01T00:00", "2024-01-01T03:00", "2024-01-01T06:00"]
    storm = dict(coast, domain=dict(coast["domain"], resolution=20),
                 time={"start": t[0], "end": t[2], "step": "10 min", "output": "1 hr"},
                 waves={"series": [dict(time=a, hs=h, tp=p, dir=d) for a, h, p, d in
                                   zip(t, (1.0, 3.0, 1.8), (7, 11, 10), (240, 260, 285))]},
                 wind={"series": [dict(time=a, speed=s, dir=d) for a, s, d in
                                  zip(t, (6, 20, 10), (230, 260, 290))]},
                 water_level={"series": [dict(time=a, level=v) for a, v in zip(t, (-0.8, 1.2, -0.3))]})
    harbour = dict(coast, diffraction=True, obstacles=[
        {"name": "bw", "line": [[705, 480], [705, 760]], "transmission": 0.1, "reflection": 0.3}])
    return {"beach": beach, "ripbar": coast, "storm": storm, "harbour": harbour}


def write_deck(folder: Path, req: dict, setup: bool) -> Path:
    """The deck swanagent writes, plus every field on the computational grid and a hotfile.

    ``TRIAD`` becomes ``TRIAD LTA``: SWAN 41.51's default (DCTA) turns the whole run into NaN, on
    one thread too, as soon as set-up floods a dry grid point (docs/kb/coastal-structures.md)."""
    folder.mkdir(parents=True, exist_ok=True)
    spec, _ = RQ.build(dict(req, name="c", map=False, setup=setup,
                            points=[{"name": "P", "x": 500, "y": 600}]), folder)
    q = " ".join(k for k in FIELDS if setup or k != "SETUP")
    when = " OUTPUT 20240101.000000 1 HR" if "time" in req else ""
    lines, done = [], False
    for ln in generate(spec)[0].splitlines():
        if ln.startswith("COMPUTE") and not done:
            lines.append(f"BLOCK 'COMPGRID' NOHEAD 'fields.mat' LAY 3 {q}{when}")
            done = True
        if ln.startswith("STOP"):
            lines.append("HOTFILE 'end.hot'")
        lines.append("TRIAD LTA" if ln.strip() == "TRIAD" else ln)
    deck = folder / "deck.swn"
    deck.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return deck


def fields(folder: Path) -> dict[str, np.ndarray]:
    from scipy.io import loadmat
    m = {k: v for k, v in loadmat(folder / "fields.mat").items() if not k.startswith("__")}
    out = {}
    for q, stem in FIELDS.items():
        ks = sorted(k for k in m if k == stem or k.startswith(stem + "_"))
        if ks:
            v = np.stack([m[k] for k in ks])
            v[~np.isfinite(v)] = np.nan          # SWAN's dry points are signalling NaNs; nanmin trips on them
            out[q] = v
    return out


def diff(a: dict, b: dict) -> dict:
    r = {}
    for q in a:
        fa, fb = np.isfinite(a[q]), np.isfinite(b[q])
        d = np.abs(a[q].astype(float) - b[q].astype(float))[fa & fb]
        if q == "DIR":
            d = np.minimum(d, 360 - d)
        r[q] = {"max": float(d.max()), "wet_dry_mismatch": int((fa != fb).sum())}
    return r


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-o", "--out", default="runs/setup-omp")
    ap.add_argument("--threads", default="2,3,4,8")
    ap.add_argument("--repeat", type=int, default=2, help="runs per thread count (a race can come and go)")
    ap.add_argument("--case", action="append", choices=["beach", "ripbar", "storm", "harbour"])
    ap.add_argument("--reference-exe", help="also compare with this (serial) SWAN")
    a = ap.parse_args(argv)
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    exe = swan_exe()
    sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
    res = {"exe": str(exe), "exe_sha256": sha(exe), "cases": {}}
    same = True
    for name, req in cases(out).items():
        if a.case and name not in a.case:
            continue
        for setup in (True, False):
            if not setup and all(v["identical"] for v in res["cases"][name]["runs"].values()):
                break
            label = name if setup else f"{name}_nosetup"
            deck = write_deck(out / label / "input", req, setup)

            def go(tag, threads, which=exe):
                r = run_swan(deck, out / label / tag, exe=which, omp_threads=threads, mpi=1)
                if not r.ok:
                    raise SystemExit(f"{label}/{tag}: {r.errors}")
                return r, fields(out / label / tag), sha(out / label / tag / "end.hot")
            r1, f1, h1 = go("t1", 1)
            row = {"version": r1.version, "grid_values": int(f1["HS"].size),
                   "wet_values": int(np.isfinite(f1["HS"]).sum()), "iterations": len(r1.accuracy),
                   "seconds_1": round(r1.elapsed_s, 1),
                   "range": {q: [float(np.nanmin(v)), float(np.nanmax(v))] for q, v in f1.items()}, "runs": {}}
            todo = [(f"t{n}_{k + 1}", n, exe) for n in map(int, a.threads.split(",")) for k in range(a.repeat)]
            if a.reference_exe:
                todo.insert(0, ("reference", 1, a.reference_exe))
            for tag, n, which in todo:
                r, f, h = go(tag, n, which)
                d = diff(f1, f)
                equal = h == h1 and all(v["max"] == 0 and not v["wet_dry_mismatch"] for v in d.values())
                same &= equal
                row["runs"][tag] = {"identical": equal, "hotfile_identical": h == h1, "diff": d,
                                    "iterations_equal": r.accuracy == r1.accuracy, "seconds": round(r.elapsed_s, 1)}
                worst = ", ".join(f"{q} {v['max']:.2g} {UNITS[q]}" for q, v in d.items() if v["max"])
                print(f"{label:16s} {tag:10s} {'identical' if equal else 'DIFFERS ' + worst}  "
                      f"({r.elapsed_s:.1f} s, one thread {r1.elapsed_s:.1f} s)", flush=True)
            res["cases"][label] = row
            (out / "results.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    print("ALL IDENTICAL" if same else "SOME RUNS DIFFER", "->", out / "results.json")
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
