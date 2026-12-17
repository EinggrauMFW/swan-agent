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
from .spectra import hs_tm01, tail_share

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
    spc_hs_rtol: float = 0.05        # table Hs vs Hs integrated from .spc (tail added as SWAN does)
    tail_share_max: float = 0.25     # WARN when more of m0 than this is in SWAN's diagnostic tail
    fail_on_measured: bool = False   # field data: report only by default
    # field cases with buoy data are judged on the buoys; diffs vs an old-version
    # reference run are warnings (decided 2026-12-08: SWAN 41.51 changed GEN3/TRIAD defaults)
    strict_reference: bool = False



def _point_names(run_dir: Path, sname: str, n: int) -> list[str]:
    """Point names from <sname>.names (written by swanagent's request builder), else SNAME#i."""
    p = Path(run_dir) / f"{sname}.names"
    if p.exists():
        names = [ln.strip() for ln in p.read_text().splitlines() if ln.strip()]
        if len(names) == n:
            return names
    return [f"{sname}#{i + 1}" for i in range(n)]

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
              opts: Options | None = None, data_dirs: dict[str, Path] | None = None,
              parent_dir: str | Path | None = None, nest_rtol: float = 0.10) -> RunReport:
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
            # one iteration per time step (NUM NONSTAT mxitns=1, the default; SWAN prints "not
            # possible to compute accuracy, first iteration"): no convergence to check, so check
            # instead that every time step was computed. A WARN here would flag every such run.
            got, want = len(prt.steps), swn.nonstat_steps
            m = {"time_steps": got, "expected_steps": want}
            note = ("one iteration per time step, so SWAN reports no accuracy (normal for "
                    "time-varying runs with NUM NONSTAT mxitns 1)")
            if want is not None and got < want:
                rep.add("accuracy", FAIL, f"only {got} of {want} time steps computed; {note}", m)
            elif want is not None or (got and prt.stopped):
                rep.add("accuracy", PASS, (f"{got} of {want}" if want is not None else f"{got}")
                        + f" time steps computed; {note}", m)
            else:
                rep.add("accuracy", WARN, "non-stationary run without convergence lines or time steps "
                        "in the PRINT file; accuracy not checked", m)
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
        # SWAN adds an f^-pwtail tail above the top frequency to its table Hs (user manual,
        # QUANTITY/output warning; tech manual 3.77); add it here too or short wind sea near
        # the top frequency shows up as a false mismatch
        e1 = [sp.energy_1d(-1, i) if sp.data[-1][i] is not None else None for i in range(len(sp.locations))]
        hs_spc = np.array([hs_tm01(sp.freqs, e, pwtail=swn.pwtail)[0] if e is not None else np.nan for e in e1])
        rel = _rel_diff(hs_spc, pt["HS"], opts.abs_floor)
        mx = float(np.nanmax(rel)) if np.isfinite(rel).any() else 0.0
        rep.add(f"consistency:{s.fname}", PASS if mx <= opts.spc_hs_rtol else WARN,
                f"Hs from spectra (+ f^-{swn.pwtail:g} tail) vs {Path(pt.source).name}: max rel diff {mx:.2%}",
                {"max_rel": mx, "pwtail": swn.pwtail})
        # energy SWAN only carries as a diagnostic tail is not propagated, refracted or
        # diffracted: the top frequency is too low for these points
        share = np.array([tail_share(sp.freqs, e, swn.pwtail) if e is not None else np.nan for e in e1])
        names = _point_names(run_dir, s.sname, len(share))
        hi = [(names[i], share[i]) for i in range(len(share)) if np.isfinite(share[i]) and share[i] > opts.tail_share_max]
        if hi:
            top = float(sp.freqs[-1])
            rep.add(f"resolution:{s.fname}", WARN,
                    f"{len(hi)} of {len(share)} points have over {opts.tail_share_max:.0%} of their energy above the "
                    f"top frequency {top:g} Hz ({', '.join(f'{n} {v:.0%}' for n, v in hi)}): SWAN only adds that part "
                    "as a tail and does not propagate it; raise fhigh (spectrum: {fhigh: ...})",
                    {"tail_share": {n: float(v) for n, v in hi}, "fhigh": top})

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

    # 8b. nested grid boundary consistency against parent run -------------
    if parent_dir is not None:
        _check_nest_parent(rep, run_dir, swn, Path(parent_dir), tol=nest_rtol)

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


def _auto_find_swn(tab_path: Path) -> P.SwnInput | None:
    folder = tab_path.parent
    if not folder.is_dir():
        return None
    for swn_p in sorted(folder.glob("*.swn")):
        try:
            swn = P.parse_swn(swn_p)
        except Exception:
            continue
        if swn.table_for_file(tab_path.name) is not None:
            return swn
    return None


def _to_local_coords(x: np.ndarray, y: np.ndarray, x0: float, y0: float, ang_deg: float):
    a = math.radians(ang_deg)
    ca, sa = math.cos(a), math.sin(a)
    dx, dy = np.asarray(x, float) - x0, np.asarray(y, float) - y0
    return dx * ca + dy * sa, -dx * sa + dy * ca


def _structured_grid_info(
    xs: np.ndarray, ys: np.ndarray, tab_path: Path, swn: P.SwnInput | None
) -> tuple[str, tuple[int, int] | None, tuple | None]:
    """Identify grid kind ('regular', 'curvilinear', or 'unstructured'), ``(ny, nx)``
    shape, and ``(x0, y0, angle, lx, ly, mx, my)`` when regular."""
    n = len(xs)
    if swn is not None:
        tcmd = swn.table_for_file(tab_path.name)
        loc = tcmd.sname if tcmd else None
        if loc and loc in swn.points and swn.points[loc]["type"] == "FRAM":
            nums = []
            for a in swn.points[loc]["args"]:
                try:
                    nums.append(float(a))
                except ValueError:
                    break
            if len(nums) >= 7:
                x0, y0, ang, lx, ly = nums[:5]
                mx, my = int(round(nums[5])), int(round(nums[6]))
                if (my + 1) * (mx + 1) == n:
                    return "regular", (my + 1, mx + 1), (x0, y0, ang, lx, ly, mx, my)
        if swn.cgrid and (loc == "COMPGRID" or loc is None):
            cg = swn.cgrid
            if cg.get("type") == "unstructured":
                return "unstructured", None, None
            if "cells" in cg:
                mx, my = cg["cells"]
                if (my + 1) * (mx + 1) == n:
                    if cg.get("type") == "regular":
                        x0, y0 = cg["origin"]
                        lx, ly = cg["length"]
                        return "regular", (my + 1, mx + 1), (x0, y0, cg.get("angle", 0.0), lx, ly, mx, my)
                    if cg.get("type") == "curvilinear":
                        return "curvilinear", (my + 1, mx + 1), None

    if n < 4:
        return "unstructured", None, None

    # Unrotated regular lattice check
    xu = np.unique(np.round(xs, 6))
    yu = np.unique(np.round(ys, 6))
    if xu.size >= 2 and yu.size >= 2 and xu.size * yu.size == n:
        return (
            "regular",
            (yu.size, xu.size),
            (float(xu[0]), float(yu[0]), 0.0, float(xu[-1] - xu[0]), float(yu[-1] - yu[0]), xu.size - 1, yu.size - 1),
        )

    # Rotated regular grid in SWAN row-major order: p[1] - p[0] aligns with local +u
    fin = np.isfinite(xs) & np.isfinite(ys)
    if np.all(fin) and (abs(xs[1] - xs[0]) > 0 or abs(ys[1] - ys[0]) > 0):
        ang_rad = math.atan2(float(ys[1] - ys[0]), float(xs[1] - xs[0]))
        ca, sa = math.cos(ang_rad), math.sin(ang_rad)
        dx, dy = xs - xs[0], ys - ys[0]
        U = dx * ca + dy * sa
        V = -dx * sa + dy * ca
        span = max(float(np.ptp(U)), float(np.ptp(V)), 1e-9)
        scale = span * 1e-5
        uq = np.unique(np.round(U / scale).astype(np.int64))
        vq = np.unique(np.round(V / scale).astype(np.int64))
        if uq.size >= 2 and vq.size >= 2 and uq.size * vq.size == n:
            u_vals = np.sort(np.array([float(np.mean(U[np.round(U / scale).astype(np.int64) == k])) for k in uq]))
            v_vals = np.sort(np.array([float(np.mean(V[np.round(V / scale).astype(np.int64) == k])) for k in vq]))
            du, dv = np.diff(u_vals), np.diff(v_vals)
            if (np.max(np.abs(du - du.mean())) <= 1e-2 * max(du.mean(), 1e-12)
                    and np.max(np.abs(dv - dv.mean())) <= 1e-2 * max(dv.mean(), 1e-12)):
                u0, v0 = float(u_vals[0]), float(v_vals[0])
                x0 = float(xs[0] + u0 * ca - v0 * sa)
                y0 = float(ys[0] + u0 * sa + v0 * ca)
                lx, ly = float(u_vals[-1] - u0), float(v_vals[-1] - v0)
                return ("regular", (v_vals.size, u_vals.size),
                        (x0, y0, math.degrees(ang_rad) % 360.0, lx, ly, u_vals.size - 1, v_vals.size - 1))

    # Curvilinear structured table (row-major COMPGRID): pick divisor minimizing grid-edge length
    if np.all(fin):
        span = max(float(np.ptp(xs)), float(np.ptp(ys)), 1e-9)
        best: tuple[float, int, int] | None = None
        for nx in range(2, n // 2 + 1):
            if n % nx != 0:
                continue
            ny = n // nx
            if ny < 2:
                continue
            X2, Y2 = xs.reshape(ny, nx), ys.reshape(ny, nx)
            ei = np.hypot(np.diff(X2, axis=1), np.diff(Y2, axis=1))
            ej = np.hypot(np.diff(X2, axis=0), np.diff(Y2, axis=0))
            if float(ei.max()) < 0.65 * span and float(ej.max()) < 0.65 * span:
                score = float(ei.mean() + ej.mean())
                if best is None or score < best[0]:
                    best = (score, ny, nx)
        if best is not None:
            return "curvilinear", (best[1], best[2]), None

    return "unstructured", None, None


def _reshape_regular(xs: np.ndarray, ys: np.ndarray, hs: np.ndarray, params: tuple) -> np.ndarray:
    x0, y0, ang, lx, ly, mx, my = params
    U, V = _to_local_coords(xs, ys, x0, y0, ang)
    scale = max(lx, ly, 1.0) * 1e-4
    order = np.lexsort((np.round(U / scale), np.round(V / scale)))
    return hs[order].reshape(my + 1, mx + 1)


def _bilinear_regular(H2: np.ndarray, params: tuple, qx: np.ndarray, qy: np.ndarray) -> np.ndarray:
    x0, y0, ang, lx, ly, mx, my = params
    dx, dy = lx / mx, ly / my
    qu, qv = _to_local_coords(qx, qy, x0, y0, ang)
    eps = 1e-5 * max(lx, ly, 1.0)
    inside = (qu >= -eps) & (qu <= lx + eps) & (qv >= -eps) & (qv <= ly + eps)
    i = np.clip(np.floor(qu / dx).astype(int), 0, mx - 1)
    j = np.clip(np.floor(qv / dy).astype(int), 0, my - 1)
    fx = (qu - i * dx) / dx
    fy = (qv - j * dy) / dy
    q00 = H2[j, i]
    q10 = H2[j, i + 1]
    q01 = H2[j + 1, i]
    q11 = H2[j + 1, i + 1]
    ok = inside & np.isfinite(q00) & np.isfinite(q10) & np.isfinite(q01) & np.isfinite(q11)
    out = np.full(qu.shape, math.nan, float)
    out[ok] = (
        q00[ok] * (1.0 - fx[ok]) * (1.0 - fy[ok])
        + q10[ok] * fx[ok] * (1.0 - fy[ok])
        + q01[ok] * (1.0 - fx[ok]) * fy[ok]
        + q11[ok] * fx[ok] * fy[ok]
    )
    return out


def _interp_curvilinear(
    Xp: np.ndarray, Yp: np.ndarray, Hp: np.ndarray, qx: np.ndarray, qy: np.ndarray
) -> np.ndarray:
    """Interpolate parent curvilinear (ny, nx) field at query points via quad-split triangles."""
    ny, nx = Xp.shape
    a_j, a_i = np.meshgrid(np.arange(ny - 1), np.arange(nx - 1), indexing="ij")
    j0, i0 = a_j.ravel(), a_i.ravel()
    t1 = np.column_stack([j0 * nx + i0, j0 * nx + i0 + 1, (j0 + 1) * nx + i0 + 1])
    t2 = np.column_stack([j0 * nx + i0, (j0 + 1) * nx + i0 + 1, (j0 + 1) * nx + i0])
    tris = np.vstack([t1, t2])
    xf, yf, hf = Xp.ravel(), Yp.ravel(), Hp.ravel()
    fin_v = np.isfinite(xf) & np.isfinite(yf) & np.isfinite(hf)
    tris = tris[np.all(fin_v[tris], axis=1)]
    out = np.full(qx.shape, math.nan, float)
    if tris.size == 0 or qx.size == 0:
        return out

    tx = xf[tris]
    ty = yf[tris]
    th = hf[tris]
    den = (ty[:, 1] - ty[:, 2]) * (tx[:, 0] - tx[:, 2]) + (tx[:, 2] - tx[:, 1]) * (ty[:, 0] - ty[:, 2])
    valid_tri = np.abs(den) > 1e-18
    tx, ty, th, den = tx[valid_tri], ty[valid_tri], th[valid_tri], den[valid_tri]
    if den.size == 0:
        return out

    x0, x1, x2 = tx[:, 0][None, :], tx[:, 1][None, :], tx[:, 2][None, :]
    y0, y1, y2 = ty[:, 0][None, :], ty[:, 1][None, :], ty[:, 2][None, :]
    den_b = den[None, :]
    chunk = 128
    for s in range(0, qx.size, chunk):
        px = qx[s:s + chunk][:, None]
        py = qy[s:s + chunk][:, None]
        w0 = ((y1 - y2) * (px - x2) + (x2 - x1) * (py - y2)) / den_b
        w1 = ((y2 - y0) * (px - x2) + (x0 - x2) * (py - y2)) / den_b
        w2 = 1.0 - w0 - w1
        m_min = np.minimum(np.minimum(w0, w1), w2)
        best_tri = np.argmax(m_min, axis=1)
        best_score = m_min[np.arange(len(px)), best_tri]
        hit = np.isfinite(px[:, 0]) & np.isfinite(py[:, 0]) & (best_score >= -1e-4)
        rows = np.nonzero(hit)[0]
        if rows.size:
            bt = best_tri[rows]
            out[s + rows] = w0[rows, bt] * th[bt, 0] + w1[rows, bt] * th[bt, 1] + w2[rows, bt] * th[bt, 2]
    return out


def nest_consistency(
    parent_tab: Path | str,
    child_tab: Path | str,
    tol: float = 0.10,
    parent_swn: P.SwnInput | None = None,
    child_swn: P.SwnInput | None = None,
) -> dict:
    """Compare Hs on the nested grid's outer ring with the coarse parent grid's Hs there.

    Supports unrotated regular, rotated regular, and curvilinear parent and child grids.
    At each shared output time, bilinearly interpolates regular/rotated parents and
    barycentrically interpolates curvilinear parents onto the child grid's outer ring.
    """
    parent_path, child_path = Path(parent_tab), Path(child_tab)
    pswn = parent_swn if parent_swn is not None else _auto_find_swn(parent_path)
    cswn = child_swn if child_swn is not None else _auto_find_swn(child_path)
    pt = _load_table(parent_path, pswn) if pswn else P.parse_table(parent_path)
    ct = _load_table(child_path, cswn) if cswn else P.parse_table(child_path)

    for lbl, tab in (("coarse", pt), ("nested", ct)):
        if not (tab.has("XP") and tab.has("YP") and tab.has("HS")):
            return {"status": WARN, "detail": f"{lbl} map missing XP/YP/HS columns", "metrics": {}}

    ptime = np.round(pt["TIME"], 4) if pt.has("TIME") else np.zeros(pt.data.shape[0])
    ctime = np.round(ct["TIME"], 4) if ct.has("TIME") else np.zeros(ct.data.shape[0])
    common = sorted(set(ptime.tolist()) & set(ctime.tolist()))
    if not common:
        return {"status": WARN, "detail": "coarse and nested maps share no output time", "metrics": {}}

    rel: list[float] = []
    n_pts = 0
    for t in common:
        p, c = pt.data[ptime == t], ct.data[ctime == t]
        px, py, ph = p[:, pt.columns.index("XP")], p[:, pt.columns.index("YP")], p[:, pt.columns.index("HS")]
        cx, cy, ch = c[:, ct.columns.index("XP")], c[:, ct.columns.index("YP")], c[:, ct.columns.index("HS")]

        p_kind, p_shape, p_params = _structured_grid_info(px, py, parent_path, pswn)
        c_kind, c_shape, c_params = _structured_grid_info(cx, cy, child_path, cswn)

        if p_kind == "unstructured" or p_shape is None:
            return {"status": WARN, "detail": "coarse map is unstructured or irregular; not compared", "metrics": {}}

        if c_shape is not None:
            ny_c, nx_c = c_shape
            if c_kind == "regular" and c_params is not None:
                c_x0, c_y0, c_ang, c_lx, c_ly, _, _ = c_params
                cu, cv = _to_local_coords(cx, cy, c_x0, c_y0, c_ang)
                ceps = 1e-6 * max(c_lx, c_ly, 1.0)
                ring = (cu <= ceps) | (cu >= c_lx - ceps) | (cv <= ceps) | (cv >= c_ly - ceps)
            else:
                jj, ii = np.meshgrid(np.arange(ny_c), np.arange(nx_c), indexing="ij")
                ring = ((jj == 0) | (jj == ny_c - 1) | (ii == 0) | (ii == nx_c - 1)).ravel()
        else:
            ceps = 1e-6 * max(float(np.ptp(cx)), float(np.ptp(cy)), 1e-9)
            ring = ((np.abs(cx - np.nanmin(cx)) < ceps) | (np.abs(cx - np.nanmax(cx)) < ceps)
                    | (np.abs(cy - np.nanmin(cy)) < ceps) | (np.abs(cy - np.nanmax(cy)) < ceps))

        rx, ry, rh = cx[ring], cy[ring], ch[ring]
        if p_kind == "regular" and p_params is not None:
            H2 = _reshape_regular(px, py, ph, p_params)
            hp = _bilinear_regular(H2, p_params, rx, ry)
        else:
            ny_p, nx_p = p_shape
            hp = _interp_curvilinear(px.reshape(ny_p, nx_p), py.reshape(ny_p, nx_p), ph.reshape(ny_p, nx_p), rx, ry)

        valid = np.isfinite(rh) & np.isfinite(hp) & (hp > 0.1)
        if np.any(valid):
            diffs = np.abs(rh[valid] - hp[valid]) / hp[valid]
            rel.extend(diffs.tolist())
            n_pts += int(np.sum(valid))

    if not rel:
        return {"status": WARN, "detail": "no wet nest-boundary points with Hs > 0.1 m to compare", "metrics": {}}
    arr = np.array(rel, float)
    m = {
        "median_rel_diff": float(np.median(arr)),
        "p90_rel_diff": float(np.percentile(arr, 90)),
        "n": n_pts,
        "times": len(common),
    }
    st = PASS if m["median_rel_diff"] <= tol else WARN
    if m["median_rel_diff"] >= 0.9:      # the nest lost (nearly) all its boundary waves: a broken run
        st = FAIL
    return {
        "status": st,
        "metrics": m,
        "detail": (f"Hs on the nest boundary vs coarse run: median diff {100 * m['median_rel_diff']:.1f}%, "
                   f"90th percentile {100 * m['p90_rel_diff']:.1f}% ({n_pts} point-times, {len(common)} times)"),
    }


def _find_map_table_file(folder: Path, swn: P.SwnInput) -> Path | None:
    for t in swn.tables:
        if not t.fname:
            continue
        qu = {q.upper() for q in t.quantities}
        if {"XP", "YP", "HS"} <= qu or (t.sname in swn.points and swn.points[t.sname]["type"] == "FRAM") or t.sname == "COMPGRID":
            p = folder / t.fname
            if p.exists():
                return p
    return None


def _check_nest_parent(rep: RunReport, run_dir: Path, cswn: P.SwnInput, parent_dir: Path, tol: float = 0.10):
    pswn_files = sorted(parent_dir.glob("*.swn"))
    if not pswn_files:
        rep.add("nest_boundary", WARN, f"no .swn file found in parent directory {parent_dir}")
        return
    pswn = P.parse_swn(pswn_files[0])
    ptab = _find_map_table_file(parent_dir, pswn)
    ctab = _find_map_table_file(run_dir, cswn)
    if ptab is None or ctab is None:
        rep.add("nest_boundary", WARN, "parent or nested run has no map table (XP, YP, HS) to compare")
        return
    res = nest_consistency(ptab, ctab, tol=tol, parent_swn=pswn, child_swn=cswn)
    rep.add("nest_boundary", res["status"], res["detail"], res.get("metrics") or {})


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
