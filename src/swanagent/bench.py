"""Run every benchmark run end to end through the pipeline and tabulate pass/fail.

For each run in swancheck's registry: generate the .swn from its swangen spec
(or use the tarball's own .swn when no spec exists, e.g. ring), stage the case's
input files, run SWAN, check against reference / analytical / buoy data,
and summarise the waves.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from .paths import SPEC_DIR, CACHE, swan_repo
from .pipeline import run_spec, make_figures
from swancheck.cases import CASES
from swancheck.cli import extract_reference, case_dir
from swancheck.checks import Options


def reference_root(repo: Path | None = None) -> Path:
    repo = Path(repo) if repo else swan_repo()
    dest = CACHE / "reference"
    dest.mkdir(parents=True, exist_ok=True)
    return extract_reference(repo, dest)


def run_benchmarks(runs_root, cases=None, ref_root=None, omp_threads=None, log=print,
                   plots: dict | None = None) -> list[dict]:
    """``plots``: None for no figures, else keyword arguments for pipeline.make_figures."""
    runs_root = Path(runs_root)
    ref_root = Path(ref_root) if ref_root else reference_root()
    data_dirs = {c: case_dir(ref_root, c) for c in CASES}
    # norm_end is written by every 41.51 run, so it is required here (the selftest relaxes it)
    opts = Options()
    rows = []
    for cname, case in CASES.items():
        if cases and cname not in cases:
            continue
        ref = case_dir(ref_root, cname)
        if ref is None:
            log(f"{cname}: no reference folder, skipped")
            continue
        # outputs of every run in this case: never staged as inputs
        import swan_runner as SR
        others = set()
        for r in case.runs:
            if (ref / r.swn).exists():
                others |= set(SR.declared_outputs((ref / r.swn).read_text(errors="replace", encoding="utf-8")))
        others |= {"norm_end"}
        for r in case.runs:
            stem = Path(r.swn).stem
            spec = SPEC_DIR / f"{stem}.yaml"
            kw = dict(spec=spec) if spec.exists() else dict(swn=ref / r.swn)
            t0 = time.time()
            out = run_spec(workdir=runs_root / cname / stem, input_dir=ref, case=cname,
                           ref_dir=ref, data_dirs=data_dirs, check_opts=opts,
                           omp_threads=omp_threads, name=stem, exclude=others, **kw)
            if plots is not None:
                make_figures(out, **plots)
            row = {
                "case": cname, "run": stem, "status": out.status, "swn": out.swn_source,
                "seconds": round(time.time() - t0, 1),
                "accuracy": (out.run or {}).get("final_accuracy_pct"),
                "checks": {c["name"]: c["status"] for c in out.checks},
                "key": [f"{c['name']}: {c['detail']}" for c in out.checks
                        if c["name"].split(":")[0] in ("analytic", "measured", "reference") or c["status"] != "PASS"],
                "error": out.error, "workdir": str(out.workdir), "figures": out.figures,
            }
            rows.append(row)
            log(out.report_text())
    (runs_root / "bench.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    (runs_root / "bench.md").write_text(to_markdown(rows), encoding="utf-8")
    return rows


def to_markdown(rows) -> str:
    L = ["| case | run | .swn | result | final accuracy | time s | key checks |",
         "|---|---|---|---|---|---|---|"]
    for r in rows:
        key = "<br>".join(r["key"]) if r["key"] else ""
        if r["error"]:
            key = f"error: {r['error']}<br>" + key
        L.append(f"| {r['case']} | {r['run']} | {r['swn']} | {r['status']} | {r['accuracy']}% | {r['seconds']} | {key} |")
    n = {s: sum(r["status"] == s for r in rows) for s in ("PASS", "WARN", "FAIL")}
    L.append("")
    L.append(f"{len(rows)} runs: {n['PASS']} pass, {n['WARN']} warn, {n['FAIL']} fail")
    return "\n".join(L) + "\n"
