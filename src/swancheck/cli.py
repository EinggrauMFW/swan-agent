"""Command line: python -m swancheck ...

  check   <run_dir> --case NAME [--ref REF_DIR]   check one case directory
  all     <runs_root> [--ref-root ROOT]          check every case found under runs_root/<case>
  selftest [--ref-root ROOT]                     run the checker on the reference outputs
  parse   <file>                                 dump a parsed .prt/.tab/.tbl/.spc/.swn
"""
from __future__ import annotations

import argparse
import os
import json
import sys
import tarfile
import tempfile
from pathlib import Path

import numpy as np

from . import parsers as P
from .cases import CASES
from .checks import Options, check_case, FAIL, WARN

DEFAULT_REPO = Path(os.environ.get("SWAN_REPO", "SWAN-Repo"))
ICON = {"PASS": "ok  ", "FAIL": "FAIL", "WARN": "warn", "SKIP": "skip"}


def case_dir(root: Path, case: str) -> Path | None:
    """Accept root/<case>/ or root/<case>/<case>/ (layout of the tarballs)."""
    for p in (root / case / case, root / case):
        if p.is_dir() and any(p.glob("*.swn")):
            return p
    return None


def extract_reference(repo: Path, dest: Path) -> Path:
    """Unpack <case>.tar.gz from the SWAN-Repo folder into dest/<case>/."""
    for case in CASES:
        tgz = repo / f"{case}.tar.gz"
        out = dest / case
        if tgz.exists() and not out.exists():
            out.mkdir(parents=True)
            with tarfile.open(tgz) as tf:
                tf.extractall(out, filter="data")
    return dest


def ref_root_from(arg: str | None, tmp: list) -> Path:
    if arg:
        return Path(arg)
    t = tempfile.mkdtemp(prefix="swanref_")
    tmp.append(t)
    return extract_reference(DEFAULT_REPO, Path(t))


def print_reports(reports, verbose: bool = False) -> None:
    for r in reports:
        print(f"\n== {r.case}/{r.run}: {r.status}")
        for c in r.checks:
            if verbose or c.status != "PASS" or c.name.split(":")[0] in ("accuracy", "analytic", "measured", "reference", "norm_end"):
                print(f"  [{ICON[c.status]}] {c.name}: {c.detail}")
            if verbose and c.name.startswith("measured"):
                for b in c.metrics.get("buoys", []):
                    print(f"         buoy {b['buoy']}: Hs {b['hs_model']:.2f} vs {b['hs_obs']:.2f} ({b['hs_err']:+.1%}), "
                          f"Tm01 {b['tm01_model']:.2f} vs {b['tm01_obs']:.2f} ({b['tm01_err']:+.1%})")


def summary(reports) -> int:
    n_fail = sum(r.status == FAIL for r in reports)
    n_warn = sum(r.status == WARN for r in reports)
    print(f"\n{len(reports)} run(s): {len(reports) - n_fail - n_warn} pass, {n_warn} warn, {n_fail} fail")
    return 1 if n_fail else 0


def _np_default(o):
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    raise TypeError(type(o))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="swancheck", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--hs-rtol", type=float, default=0.05, help="max relative Hs diff vs reference (default 0.05)")
        p.add_argument("--tm01-rtol", type=float, default=0.05, help="max relative Tm01 diff vs reference (default 0.05)")
        p.add_argument("--min-accuracy", type=float, default=None, help="override required %% of converged points")
        p.add_argument("--allow-missing-norm-end", action="store_true", help="warn instead of fail when norm_end is absent")
        p.add_argument("--fail-on-measured", action="store_true", help="fail (not warn) when field data are outside tolerance")
        p.add_argument("--strict-reference", action="store_true",
                       help="fail on reference diffs even for cases judged on buoy data")
        p.add_argument("--json", metavar="FILE", help="also write the full report as JSON")
        p.add_argument("-v", "--verbose", action="store_true")

    p = sub.add_parser("check", help="check one case directory")
    p.add_argument("run_dir")
    p.add_argument("--case", required=True, choices=sorted(CASES))
    p.add_argument("--ref", help="reference case directory (default: <ref-root>/<case>)")
    p.add_argument("--ref-root", help="root holding reference case folders (default: unpacked from SWAN-Repo)")
    p.add_argument("--no-ref", action="store_true", help="skip reference comparison")
    common(p)

    p = sub.add_parser("all", help="check every case under a root folder")
    p.add_argument("runs_root")
    p.add_argument("--ref-root", help="root holding reference case folders (default: unpacked from SWAN-Repo)")
    common(p)

    p = sub.add_parser("selftest", help="run all checks on the reference outputs themselves")
    p.add_argument("--ref-root")
    common(p)

    p = sub.add_parser("parse", help="print a parsed file")
    p.add_argument("file")
    p.add_argument("--swn", help="command file, to name the columns of a NOHEAD table")

    a = ap.parse_args(argv)
    if a.cmd == "parse":
        return _parse(a)

    # the refrac and shoal archives ship without norm_end, so selftest tolerates its absence
    allow_ne = a.allow_missing_norm_end or a.cmd == "selftest"
    opts = Options(hs_rtol=a.hs_rtol, tm01_rtol=a.tm01_rtol, min_accuracy=a.min_accuracy,
                   require_norm_end=not allow_ne, fail_on_measured=a.fail_on_measured,
                   strict_reference=a.strict_reference)
    tmp: list = []
    reports = []
    if a.cmd == "check":
        ref, data_dirs = None, {}
        if not a.no_ref:
            rr = ref_root_from(a.ref_root, tmp)
            ref = Path(a.ref) if a.ref else case_dir(rr, a.case)
            data_dirs = {c: case_dir(rr, c) for c in CASES}
        reports = check_case(a.case, Path(a.run_dir), ref, opts, data_dirs=data_dirs)
        if not reports:
            print(f"no .swn files of case {a.case} found in {a.run_dir}", file=sys.stderr)
            return 2
    else:
        ref_root = ref_root_from(a.ref_root, tmp)
        runs_root = ref_root if a.cmd == "selftest" else Path(a.runs_root)
        for case in CASES:
            rd = case_dir(runs_root, case)
            if rd is None:
                continue
            reports += check_case(case, rd, case_dir(ref_root, case), opts,
                                  data_dirs={c: case_dir(ref_root, c) for c in CASES})
    print_reports(reports, a.verbose)
    if a.json:
        Path(a.json).write_text(json.dumps([r.to_dict() for r in reports], indent=1, default=_np_default), encoding="utf-8")
    return summary(reports)


def _parse(a) -> int:
    f = Path(a.file)
    ext = f.suffix.lower()
    if ext == ".prt" or f.name == "PRINT":
        prt = P.parse_prt(f)
        print(f"version {prt.version}; stopped={prt.stopped}; errors={len(prt.errors)}; warnings={len(prt.warnings)}")
        for e in prt.errors:
            print("  E", e)
        for i, b in enumerate(prt.blocks):
            print(f"  compute {i+1}: {b.iterations} iterations, accuracy {b.accuracy} (required {b.required})")
    elif ext == ".spc":
        sp = P.parse_spc(f)
        from .spectra import hs_tm01
        print(f"{len(sp.locations)} locations, {len(sp.freqs)} {sp.freq_type}, dirs={None if sp.dirs is None else len(sp.dirs)}, "
              f"quantities={sp.quantities}, times={len(sp.times)}")
        for i, xy in enumerate(sp.locations):
            e = sp.energy_1d(-1, i)
            hs, t = hs_tm01(sp.freqs, e) if e is not None else (np.nan, np.nan)
            print(f"  loc {i}: x={xy[0]:.1f} y={xy[1]:.1f}  Hs={hs:.3f}  Tm01={t:.3f}")
    elif ext == ".swn":
        s = P.parse_swn(f)
        print(f"project {s.project} run {s.run_id}, {s.n_compute} COMPUTE")
        for t in s.tables:
            print(f"  TABLE {t.sname} {'HEAD' if t.header else 'NOHEAD'} {t.fname or '(PRINT)'} {t.quantities}")
        for t in s.specs:
            print(f"  SPEC  {t.sname} {t.kind} {t.fname}")
    else:
        cols = None
        if a.swn:
            cmd = P.parse_swn(a.swn).table_for_file(f.name)
            cols = cmd.quantities if cmd and not cmd.header else None
        t = P.parse_table(f, cols)
        print(f"run {t.run} table {t.name} SWAN {t.version}; {t.data.shape[0]} rows")
        print("  " + " ".join(f"{c:>10}" for c in t.columns))
        for row in t.data[:20]:
            print("  " + " ".join(f"{v:10.4g}" for v in row))
    return 0
