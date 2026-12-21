"""Run the SWAN refrac test case (A11) and compare with the shipped reference
output and the analytical solution.

    python verify_refrac.py /path/to/refrac.tar.gz --exe /path/to/swan.exe

Prints a JSON report and exits 0 when the run finished and Hs along the
curve agrees with the reference run and the analytical solution within the
tolerances below.
"""
from __future__ import annotations

import argparse
import bisect
import json
import shutil
import sys
import tarfile
import tempfile
from pathlib import Path

from swan_runner import parse_spec, parse_table, run_swan

TAB_COLS = ["DIST", "HS", "TM01", "DIR", "DEP", "RTP"]  # from the TABLE command
TOL_REF_HS = 0.02   # m, vs reference SWAN run (made with 41.10)
TOL_ANA_HS = 0.05   # relative, vs analytical Hs, away from the shoreline


def interp(xs, ys, x):
    j = bisect.bisect_left(xs, x)
    if j <= 0:
        return ys[0]
    if j >= len(xs):
        return ys[-1]
    x0, x1 = xs[j - 1], xs[j]
    return ys[j - 1] + (ys[j] - ys[j - 1]) * (x - x0) / (x1 - x0)


def read_ana(path):
    yp, hs = [], []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        t = line.split()
        if len(t) == 7:
            try:
                vals = [float(v) for v in t]
            except ValueError:
                continue
            yp.append(vals[0]); hs.append(vals[1])
    return yp, hs


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("tarball")
    ap.add_argument("--exe")
    ap.add_argument("--workdir", help="where to unpack and run (default: temp dir)")
    a = ap.parse_args(argv)

    root = Path(a.workdir or tempfile.mkdtemp(prefix="refrac_"))
    ref = root / "reference"
    run = root / "run"
    for d in (ref, run):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
        with tarfile.open(a.tarball) as tf:
            tf.extractall(d, filter="data")
    ref_dir = next(ref.rglob("a11refr.swn")).parent
    run_dir = next(run.rglob("a11refr.swn")).parent
    for f in ("a11ref01.tab", "a11ref01.tbl", "a11ref01.spc", "a11refr.prt"):
        (run_dir / f).unlink(missing_ok=True)  # make sure outputs are new

    res = run_swan(run_dir / "a11refr.swn", exe=a.exe, timeout=1800)
    report = {"run": res.summary()}
    if not res.completed:
        report["stdout_tail"] = res.stdout[-2000:]
        report["stderr_tail"] = res.stderr[-2000:]
        print(json.dumps(report, indent=2))
        return 1

    new = parse_table(run_dir / "a11ref01.tab", TAB_COLS)["data"]
    old = parse_table(ref_dir / "a11ref01.tab", TAB_COLS)["data"]
    valid = [i for i, h in enumerate(old["HS"]) if h >= 0 and new["HS"][i] >= 0]
    d_hs = [abs(new["HS"][i] - old["HS"][i]) for i in valid]
    d_dir = [abs(new["DIR"][i] - old["DIR"][i]) for i in valid]

    yp, hs_ana = read_ana(ref_dir / "a11refr.ana")
    # compare away from the last 200 m where depth goes to zero
    rel = [abs(new["HS"][i] - interp(yp, hs_ana, new["DIST"][i])) / interp(yp, hs_ana, new["DIST"][i])
           for i in valid if new["DIST"][i] <= 3800]

    s_new = parse_spec(run_dir / "a11ref01.spc")
    s_old = parse_spec(ref_dir / "a11ref01.spc")
    d_spec = 0.0
    for a_loc, b_loc in zip(s_new["spectra"][0], s_old["spectra"][0]):
        if a_loc and b_loc:
            d_spec = max(d_spec, max(abs(x - y) for x, y in zip(a_loc["VaDens"], b_loc["VaDens"])
                                     if x >= 0 and y >= 0))
    tbl_new = parse_table(run_dir / "a11ref01.tbl")["data"]
    tbl_old = parse_table(ref_dir / "a11ref01.tbl")["data"]
    d_tbl = max(abs(x - y) for x, y in zip(tbl_new["Hsig"], tbl_old["Hsig"]) if x >= 0 and y >= 0)

    report["compare"] = {
        "points_on_curve": len(valid),
        "max_abs_dHs_vs_reference_m": round(max(d_hs), 4),
        "max_abs_dDir_vs_reference_deg": round(max(d_dir), 3),
        "max_rel_dHs_vs_analytical_y<=3800m": round(max(rel), 4),
        "max_abs_dVaDens_spc_vs_reference": round(d_spec, 5),
        "max_abs_dHs_tbl_vs_reference_m": round(d_tbl, 4),
        "spec_locations": len(s_new["locations"]),
    }
    passed = max(d_hs) <= TOL_REF_HS and max(rel) <= TOL_ANA_HS and res.ok
    report["passed"] = passed
    print(json.dumps(report, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
