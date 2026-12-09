"""Checks on one SWAN run directory, optionally against a reference directory."""
from __future__ import annotations

SERIOUS_WARNINGS = (
    "boundary file exhausted",        # boundary/nest file ends before the run does
    "outside comp. grid",             # output point outside the computational grid
    "outside bottom grid",
    "no boundary",
)

import math
from dataclasses import dataclass, field, asdict
from pathlib import Path

import numpy as np

from . import parsers as P
from .cases import CASES, RunSpec
from .spectra import hs_tm01

PASS, FAIL, WARN, SKIP = "PASS", "FAIL", "WARN", "SKIP"


@dataclass
class Check:
    name: str
    status: str
    detail: str = ""
    metrics: dict = field(default_factory=dict)


@dataclass
class RunReport:
    case: str
    run: str
    run_dir: str
    checks: list[Check] = field(default_factory=list)

    @property
    def status(self) -> str:
        st = [c.status for c in self.checks]
        return FAIL if FAIL in st else WARN if WARN in st else PASS

    def add(self, *a, **k) -> Check:
        c = Check(*a, **k)
        self.checks.append(c)
        return c

    def to_dict(self) -> dict:
        d = asdict(self)
        d["status"] = self.status
        return d


@dataclass
class Options:
    hs_rtol: float = 0.05            # vs reference run
    tm01_rtol: float = 0.05
    abs_floor: float = 0.02          # m or s; ignore diffs below this
    require_norm_end: bool = True
    min_accuracy: float | None = None   # default: what the .prt says is required (99.5)
    spc_hs_rtol: float = 0.05        # table Hs vs Hs integrated from .spc
    fail_on_measured: bool = False   # field data: report only by default
    # field cases with buoy data are judged on the buoys; diffs vs an old-version
    # reference run are warnings (decided 2026-12-08: SWAN 41.51 changed GEN3/TRIAD defaults)
    strict_reference: bool = False


def _find_prt(run_dir: Path, swn: P.SwnInput) -> Path | None:
    cands = [run_dir / (swn.path.stem + ".prt"), run_dir / "PRINT"]
    cands += sorted(run_dir.glob(swn.path.stem + "*.prt"))
    for c in cands:
        if c.exists():
            return c
    prts = sorted(run_dir.glob("*.prt"))
    return prts[0] if len(prts) == 1 else None


def _load_table(path: Path, swn: P.SwnInput) -> P.Table:
    cmd = swn.table_for_file(path.name)
    return P.parse_table(path, None if (cmd and cmd.header) else (cmd.quantities if cmd else None))


def _rel_diff(a: np.ndarray, b: np.ndarray, floor: float) -> np.ndarray:
    a, b = np.asarray(a, float), np.asarray(b, float)
    d = np.abs(a - b)
    rel = d / np.maximum(np.abs(b), 1e-12)
    rel[d <= floor] = 0.0
    return rel


def check_run(run_dir: str | Path, swn_name: str, case: str = "", ref_dir: str | Path | None = None,
              spec: RunSpec | None = None, bench_dir: str | Path | None = None,
              opts: Options | None = None, data_dirs: dict[str, Path] | None = None) -> RunReport:
    """Check one run. `data_dirs` maps case name -> folder, for benchmarks stored in another case. `bench_dir` holds .ana/data files (defaults to ref_dir, then run_dir)."""
    opts = opts or Options()
    run_dir = Path(run_dir)
    bench_dir = Path(bench_dir or ref_dir or run_dir)
    rep = RunReport(case=case, run=Path(swn_name).stem, run_dir=str(run_dir))
    swn_path = run_dir / swn_name
    if not swn_path.exists() and ref_dir:
        swn_path = Path(ref_dir) / swn_name
    if not swn_path.exists():
        rep.add("input", FAIL, f"{swn_name} not found")
        return rep
    swn = P.parse_swn(swn_path)

    # 1. normal end ------------------------------------------------------
    ne = run_dir / "norm_end"
    if ne.exists():
        rep.add("norm_end", PASS, ne.read_text(errors="replace").strip())
    else:
        rep.add("norm_end", FAIL if opts.require_norm_end else WARN, "norm_end not found in run directory")

    # 2. print file ------------------------------------------------------
    prt_path = _find_prt(run_dir, swn)
    prt = None
    if prt_path is None:
        rep.add("prt", FAIL, "no .prt (PRINT) file found")
    else:
        prt = P.parse_prt(prt_path)
        if prt.errors:
            rep.add("prt_errors", FAIL, f"{len(prt.errors)} error line(s): " + " | ".join(prt.errors[:5]))
        else:
            rep.add("prt_errors", PASS, f"no errors; {len(prt.warnings)} warning(s)",
                    {"warnings": sorted(set(prt.warnings))})
        # warnings that usually mean the setup does not do what was asked
        serious = sorted({w for w in prt.warnings for pat in SERIOUS_WARNINGS if pat in w.lower()})
        if serious:
            rep.add("prt_warnings", WARN, " | ".join(serious[:5]), {"warnings": serious})
        if not prt.stopped:
            rep.add("prt_stop", FAIL, "PRINT file does not reach STOP (run aborted or still running)")
        if prt.nan_found:
            rep.add("prt_nan", FAIL, "NaN found in PRINT file")

        # 3. convergence ---------------------------------------------------
        if not prt.blocks and swn.nonstationary:
            # one iteration per time step (NUM NONSTAT mxitns=1, the default): SWAN prints no
            # convergence lines, so there is nothing to check
            rep.add("accuracy", WARN, "non-stationary run without convergence lines "
                    "(one iteration per time step); accuracy not checked")
        elif not prt.blocks:
            rep.add("accuracy", FAIL, "no iteration / accuracy lines found in PRINT file")
        else:
            bad = []
            for i, b in enumerate(prt.blocks):
                req = opts.min_accuracy if opts.min_accuracy is not None else (b.required or 99.5)
                fa = b.final_accuracy
                if fa is None or fa < req:
                    bad.append((i, fa, req, b.iterations))
            finals = [b.final_accuracy for b in prt.blocks]
            m = {"computations": len(prt.blocks), "final_accuracy": finals,
                 "iterations": [b.iterations for b in prt.blocks]}
            if bad:
                i, fa, req, n = bad[0]
                rep.add("accuracy", FAIL, f"{len(bad)}/{len(prt.blocks)} computation(s) below required accuracy; "
                        f"first: #{i+1} reached {fa}% after {n} iterations ({req}% required)", m)
            else:
                req = prt.blocks[-1].required or 99.5
                rep.add("accuracy", PASS, f"final accuracy {finals[-1]}% >= {req}% "
                        f"after {prt.blocks[-1].iterations} iterations", m)

    # 4. output files exist and parse -----------------------------------
    tables: dict[str, P.Table] = {}
    for t in swn.tables:
        if not t.fname:
            continue
        p = run_dir / t.fname
        if not p.exists():
            rep.add(f"output:{t.fname}", FAIL, "missing")
            continue
        try:
            tab = _load_table(p, swn)
        except Exception as e:  # noqa: BLE001
            rep.add(f"output:{t.fname}", FAIL, f"could not parse: {e}")
            continue
        tables[t.fname] = tab
        bad = [c for c in tab.columns if np.isnan(tab[c]).all()]
        status = WARN if tab.data.shape[0] == 0 else PASS
        rep.add(f"output:{t.fname}", status, f"{tab.data.shape[0]} rows, columns {tab.columns}"
                + (f"; all-exception columns {bad}" if bad else ""))
    spectra: dict[str, P.Spectra] = {}
    for s in swn.specs:
        p = run_dir / s.fname
        if not p.exists():
            rep.add(f"output:{s.fname}", FAIL, "missing")
            continue
        try:
            sp = P.parse_spc(p)
        except Exception as e:  # noqa: BLE001
            rep.add(f"output:{s.fname}", FAIL, f"could not parse: {e}")
            continue
        spectra[s.fname] = sp
        rep.add(f"output:{s.fname}", PASS, f"{len(sp.locations)} locations, {len(sp.freqs)} freqs, "
                f"{'2D' if sp.is_2d else '1D'}, {len(sp.times)} time(s)")

    # 5. internal consistency: Hs from spectra vs Hs in point table -----
    for s in swn.specs:
        sp = spectra.get(s.fname)
        if sp is None:
            continue
        pt = next((tables[t.fname] for t in swn.tables
                   if t.fname in tables and t.sname == s.sname and tables[t.fname].has("HS")), None)
        if pt is None or pt.data.shape[0] != len(sp.locations):
            continue
        hs_spc = np.array([hs_tm01(sp.freqs, sp.energy_1d(-1, i))[0] if sp.data[-1][i] is not None else np.nan
                           for i in range(len(sp.locations))])
        rel = _rel_diff(hs_spc, pt["HS"], opts.abs_floor)
        mx = float(np.nanmax(rel)) if np.isfinite(rel).any() else 0.0
        rep.add(f"consistency:{s.fname}", PASS if mx <= opts.spc_hs_rtol else WARN,
                f"Hs from spectra vs {Path(pt.source).name}: max rel diff {mx:.2%}", {"max_rel": mx})

    # 6. compare with reference outputs ---------------------------------
    if ref_dir and (spec is None or spec.has_reference) and Path(ref_dir).resolve() != run_dir.resolve():
        ref_dir = Path(ref_dir)
        for fname, tab in tables.items():
            rp = ref_dir / fname
            if not rp.exists():
                rep.add(f"reference:{fname}", SKIP, "no reference file")
                continue
            ref = _load_table(rp, swn)
            if ref.data.shape[0] != tab.data.shape[0]:
                rep.add(f"reference:{fname}", FAIL, f"row count {tab.data.shape[0]} vs reference {ref.data.shape[0]}")
                continue
            for q, tol in (("HS", opts.hs_rtol), ("TM01", opts.tm01_rtol)):
                if not (tab.has(q) and ref.has(q)):
                    continue
                a, b = tab[q], ref[q]
                nan_mismatch = int((np.isnan(a) != np.isnan(b)).sum())
                ok = ~np.isnan(a) & ~np.isnan(b)
                rel = _rel_diff(a[ok], b[ok], opts.abs_floor)
                mx = float(rel.max()) if rel.size else 0.0
                imax = int(np.flatnonzero(ok)[rel.argmax()]) if rel.size else -1
                bias = float(np.mean(a[ok] - b[ok])) if rel.size else 0.0
                bad_st = WARN if (spec and spec.measured and not opts.strict_reference) else FAIL
                st = PASS if mx <= tol and nan_mismatch == 0 else bad_st
                rep.add(f"reference:{fname}:{q}", st,
                        f"max rel diff {mx:.2%} (row {imax}, tol {tol:.0%}), mean bias {bias:+.4f}"
                        + (f", {nan_mismatch} wet/dry mismatches" if nan_mismatch else ""),
                        {"max_rel": mx, "row": imax, "bias": bias, "n": int(ok.sum()),
                         "ref_version": ref.version, "run_version": tab.version})
    elif ref_dir and spec is not None and not spec.has_reference:
        rep.add("reference", SKIP, "no reference outputs ship for this run")

    # 7. analytical solution --------------------------------------------
    if spec and spec.analytic:
        a = spec.analytic
        anap = bench_dir / a.ana_file
        tab = tables.get(a.table_file)
        if not anap.exists():
            rep.add("analytic", SKIP, f"{a.ana_file} not found in {bench_dir}")
        elif tab is None:
            rep.add("analytic", FAIL, f"{a.table_file} missing, cannot compare")
        else:
            ana = P.parse_ana(anap)
            x = tab[a.coord]
            hs = tab["HS"]
            m = ~np.isnan(hs) & (x >= ana["YP"].min()) & (x <= ana["YP"].max())
            if tab.has("DEP"):
                m &= tab["DEP"] >= a.min_depth
            if a.max_coord is not None:
                m &= x <= a.max_coord
            hs_ana = np.interp(x[m], ana["YP"], ana["HS"])
            rel = np.abs(hs[m] - hs_ana) / hs_ana
            mx = float(rel.max()) if rel.size else math.nan
            rms = float(np.sqrt(np.mean(rel ** 2))) if rel.size else math.nan
            at = float(x[m][rel.argmax()]) if rel.size else math.nan
            st = PASS if rel.size and mx <= a.hs_rtol else FAIL
            rep.add("analytic:HS", st, f"{a.table_file} vs {a.ana_file}: max rel err {mx:.2%} at {a.coord}={at:.0f} m, "
                    f"rms {rms:.2%}, {int(m.sum())} points (tol {a.hs_rtol:.0%})",
                    {"max_rel": mx, "rms_rel": rms, "n": int(m.sum())})
            if ana.columns.count("DIR") and tab.has("DIR"):
                d_ana = np.interp(x[m], ana["YP"], ana["DIR"])
                dd = np.abs((tab["DIR"][m] - d_ana + 180) % 360 - 180)
                rep.add("analytic:DIR", PASS if dd.max() <= 2.0 else WARN,
                        f"max direction error {dd.max():.2f} deg (tol 2 deg)", {"max_abs": float(dd.max())})

    # 8. coastal features: obstacles and wave setup -----------------------
    _check_coastal(rep, swn, tables)

    # 9. field measurements ---------------------------------------------
    if spec and spec.measured:
        ms = spec.measured
        tab = tables.get(ms.table_file)
        if tab is None:
            rep.add("measured", FAIL, f"{ms.table_file} missing, cannot compare")
        else:
            obs: dict[int, tuple[float, float]] = {}
            mdir = bench_dir
            if ms.data_case and data_dirs and data_dirs.get(ms.data_case):
                mdir = Path(data_dirs[ms.data_case])
            for buoy, f in ms.spectra.items():
                fp = mdir / f
                if fp.exists():
                    fr, e = P.read_measured_spectrum(fp)
                    obs[buoy] = hs_tm01(fr, e, ms.fmin, ms.fmax)
            if ms.params_file and (mdir / ms.params_file).exists():
                for b, v in P.read_measured_params(mdir / ms.params_file).items():
                    obs.setdefault(b, (v.get("HS", math.nan), v.get("TM01", math.nan)))
            if not obs:
                rep.add("measured", SKIP, "no measurement files found")
            else:
                rows = []
                worst = {"HS": 0.0, "TM01": 0.0}
                for b, (h_o, t_o) in sorted(obs.items()):
                    h_m, t_m = tab["HS"][b], tab["TM01"][b]
                    eh, et = (h_m - h_o) / h_o, (t_m - t_o) / t_o
                    worst["HS"] = max(worst["HS"], abs(eh))
                    worst["TM01"] = max(worst["TM01"], abs(et))
                    rows.append({"buoy": b, "hs_obs": round(h_o, 3), "hs_model": round(float(h_m), 3), "hs_err": round(float(eh), 4),
                                 "tm01_obs": round(t_o, 3), "tm01_model": round(float(t_m), 3), "tm01_err": round(float(et), 4)})
                ok = worst["HS"] <= ms.hs_rtol and worst["TM01"] <= ms.tm01_rtol
                st = PASS if ok else (FAIL if opts.fail_on_measured else WARN)
                rep.add("measured:HS_TM01", st,
                        f"{len(rows)} buoys; worst Hs err {worst['HS']:.1%}, worst Tm01 err {worst['TM01']:.1%} "
                        f"(tol {ms.hs_rtol:.0%}/{ms.tm01_rtol:.0%})", {"buoys": rows})
    return rep


def _check_coastal(rep: RunReport, swn: P.SwnInput, tables: dict) -> None:
    """Obstacles: Hs on both sides of each line (WARN when SWAN left it without effect, which
    happens when the line has dry cells on one side or misses the grid lines).
    Setup: finite and plausible next to the run's highest Hs."""
    from . import coastal as CO
    maps = []
    for t in swn.tables:
        info = swn.points.get(t.sname, {})
        tab = tables.get(t.fname)
        if tab is None or info.get("type") not in ("FRAM", None) or tab.has("DIST"):
            continue
        if info.get("type") is None and t.sname.upper() not in ("COMPGRID", "BOTTGRID"):
            continue
        mf = CO.map_fields(tab, "HS", info.get("args") if info.get("type") == "FRAM" else None)
        if mf is not None:
            maps.append((t, tab, mf))
    for i, ob in enumerate(swn.obstacles):
        nm = f"obstacle:{ob.get('name') or i + 1}"
        if not maps:
            rep.add(nm, SKIP, "no map output to look at both sides of the obstacle")
            continue
        x, y, hs = maps[0][2]
        left, right, n = CO.obstacle_sides(x, y, hs, ob["line"])
        if not n:
            rep.add(nm, WARN, "no wet map cells next to the obstacle line: SWAN needs wet cells on both sides")
            continue
        hi, lo = max(left, right), min(left, right)
        ratio = lo / hi if hi > 0 else math.nan
        tr = ob.get("trans")
        tvals = ob.get("trans_values") or []
        tmode = ob.get("trans_mode")
        if tr is not None:
            tr_txt = f", transmission {tr:g}"
            max_tr: float | None = tr
        elif tvals:
            tr_txt = f", {'TRANS2D' if tmode == 'trans2d' else 'TRANS1D'} Kt {min(tvals):g}-{max(tvals):g}"
            max_tr = max(tvals)
        elif tmode == "dam":
            tr_txt = ", DAM formula"
            max_tr = None
        else:
            tr_txt, max_tr = "", None
        detail = (f"Hs next to the line: {hi:.2f} m on the exposed side, {lo:.2f} m on the sheltered side "
                  f"(ratio {ratio:.2f}{tr_txt})")
        no_effect = hi > 0.05 and ratio > 0.98 and (max_tr is None or max_tr < 0.9) and not ob.get("refl")
        metrics = {"hs_exposed": hi, "hs_sheltered": lo, "ratio": ratio, "line": [list(p) for p in ob["line"]]}
        if tmode:
            metrics["trans_mode"] = tmode
        if tvals:
            metrics["trans_range"] = [min(tvals), max(tvals)]
        rep.add(nm, WARN if no_effect else PASS,
                detail + ("; the obstacle has no visible effect: check it crosses wet grid lines" if no_effect else ""),
                metrics)
    if swn.setup:
        found = False
        for t in swn.tables:
            tab = tables.get(t.fname)
            if tab is None or not tab.has("SETUP") or not tab.has("HS"):
                continue
            found = True
            su, hs = tab["SETUP"], tab["HS"]
            ok = np.isfinite(su)
            if not ok.any():
                rep.add(f"setup:{t.fname}", WARN, "SETUP has no finite values")
                continue
            smax, smin, hmax = float(np.nanmax(su)), float(np.nanmin(su)), float(np.nanmax(hs))
            plaus = smax <= 0.5 * max(hmax, 0.1) and smin >= -0.25 * max(hmax, 0.1)
            rep.add(f"setup:{t.fname}", PASS if plaus else WARN,
                    f"setup {smin:+.3f} to {smax:+.3f} m (highest Hs in the table {hmax:.2f} m)"
                    + ("" if plaus else "; larger than the usual 0.2-0.3 x Hs at a beach, check the grid edges"),
                    {"setup_max": smax, "setup_min": smin, "hs_max": hmax})
        if not found:
            rep.add("setup", WARN, "SETUP computed but no table writes it")


def check_case(case: str, run_dir: str | Path, ref_dir: str | Path | None = None,
               opts: Options | None = None, only_existing: bool = True,
               data_dirs: dict[str, Path] | None = None) -> list[RunReport]:
    c = CASES[case]
    out = []
    for r in c.runs:
        if only_existing and not (Path(run_dir) / r.swn).exists():
            continue
        if only_existing and not r.has_reference and ref_dir and Path(ref_dir).resolve() == Path(run_dir).resolve():
            # reference tree: nothing to check for runs that were never run
            continue
        out.append(check_run(run_dir, r.swn, case, ref_dir, r, bench_dir=ref_dir or run_dir, opts=opts,
                             data_dirs=data_dirs))
    return out
