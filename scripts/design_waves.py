#!/usr/bin/env python3
"""Design wave heights (1-, 10-, 50-, 100-year Hs) at a site, from a long ERA5 record.

  1. offshore   python -m swanagent.fetch era5-record --bbox ... --start 1979 --end 2025 -o rec/
                scripts/design_waves.py offshore rec/ --lon 106.25 --lat -7.5 \\
                    --template examples/pelabuhanratu_design.yaml -o runs/
     Extreme values at the offshore ERA5 cell, the storm catalogue (every independent storm
     above the 90th percentile, with peak period and direction), and one SWAN request per
     selected storm, plus requests.txt / fetch.sh / report.sh (plain command lines).
  2. SWAN       run the lines of runs/fetch.sh, then `swanagent batch runs/requests.txt -o runs/out`
                on this machine (a few minutes per storm; rerun the same command to resume).
                Optional: push runs/ on a run/<name> branch for the GitHub workflow instead.
  3. nearshore  scripts/design_waves.py nearshore runs/ -o runs/results
     (runs/report.sh holds this line) Storm-peak Hs at every output point from the SWAN
     runs, a transfer fit per point (swanagent.transfer), every catalogue storm pushed
     through it, and GEV + GPD design values with intervals that include the fit scatter.

All return periods are mean times between exceedances (see swanagent.extremes).
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from swanagent import extremes as EV          # noqa: E402
from swanagent import transfer as TR          # noqa: E402

PERIODS = (1, 2, 5, 10, 25, 50, 100)
BEFORE_H, AFTER_H = 36, 12


# --------------------------------------------------------------------------- offshore

def load_record(folder, lon, lat, var="hs"):
    files = sorted(Path(folder).glob("era5_*.npz"))
    if not files:
        raise SystemExit(f"no era5_<year>.npz in {folder}")
    t, x = [], []
    for f in files:
        d = np.load(f)
        la, lo = d["lat"], d["lon"]
        if not t:
            # nearest cell that has data
            cand = sorted(((abs(a - lat) + abs(b - lon), i, j) for i, a in enumerate(la) for j, b in enumerate(lo)))
            for _, i, j in cand:
                if np.isfinite(d[var][:, i, j]).mean() > 0.9:
                    cell = (i, j, float(la[i]), float(lo[j]))
                    break
        t.append(d["time"]); x.append(d[var][:, cell[0], cell[1]])
    return np.concatenate(t).astype("datetime64[h]"), np.concatenate(x).astype(float), cell


def offshore(a):
    out = Path(a.out); res_dir = out / "results"; res_dir.mkdir(parents=True, exist_ok=True)
    t, hs, (ci, cj, clat, clon) = load_record(a.record, a.lon, a.lat)
    print(f"ERA5 cell {clat:.2f}N {clon:.2f}E: {len(t)} hours {str(t[0])[:10]} to {str(t[-1])[:10]}")
    res = EV.analyse(t, hs, PERIODS, rate=a.rate, n_boot=a.boot)
    txt = EV.to_text(res)
    print(txt)
    EV.return_level_plot(res, res_dir / "offshore_return_levels.png",
                         title=f"ERA5 Hs at {clat:.2f}, {clon:.2f} ({str(t[0])[:4]}-{str(t[-1])[:4]}): offshore design waves")
    # storm catalogue: every independent storm above the 90th percentile
    base = float(np.nanpercentile(hs, 90))
    pk = EV.storm_peaks(t, hs, base, a.gap)
    from swanagent.fetch import era5_record
    side = Path(a.record) / "peaks_tp_dir.npz"
    if not side.exists() or len(np.load(side)["time"]) != len(pk) or np.any(np.load(side)["time"] != t[pk]):
        era5_record([clon, clat, clon, clat], None, None, side,
                    variables=("tp", "dir", "u10", "v10"), hours=t[pk])
    sd = np.load(side)
    tp, dr = sd["tp"][:, 0, 0].astype(float), sd["dir"][:, 0, 0].astype(float)
    wind = np.hypot(sd["u10"][:, 0, 0], sd["v10"][:, 0, 0]).astype(float)
    sel = TR.select_storms(hs[pk], tp, dr, a.n_top, a.n_dir, a.n_mid)
    tmpl = yaml.safe_load(open(a.template))
    tmpl_dir = Path(a.template).resolve().parent
    # plain command lines (no shell variables), so they run as they are in PowerShell, cmd or bash
    reqs, fetch = [], ["# ERA5 for every storm window (into data/, which the requests read as ../data)"]
    if a.gmrt:
        fetch.append(f"python -m swanagent.fetch gmrt --bbox {a.bbox} -o data/{Path(a.gmrt).name}")
    rows = []
    for k, i in enumerate(pk):
        name = f"s{str(t[i])[:13].replace('-', '').replace('T', '')}"       # sYYYYMMDDHH
        chosen = k in set(sel.tolist())
        rows.append({"storm": name, "time": str(t[i]) + ":00", "hs": round(hs[i], 3), "tp": round(tp[k], 2),
                     "dir": round(dr[k], 1), "wind": round(wind[k], 1), "swan": int(chosen)})
        if not chosen:
            continue
        t0, t1 = t[i] - np.timedelta64(BEFORE_H, "h"), t[i] + np.timedelta64(AFTER_H, "h")
        r = json.loads(json.dumps(tmpl, default=str))
        r["name"] = name[:16]
        r["title"] = f"{tmpl.get('title', 'storm')} {str(t[i])[:13]} UTC, ERA5 Hs {hs[i]:.2f} m"
        r["time"]["start"], r["time"]["end"] = str(t0) + ":00", str(t1) + ":00"
        nc = f"../data/era5_{name}.nc"
        r["wind"]["era5"] = nc
        r["waves"]["era5"] = nc
        f = out / f"{name}.yaml"
        f.write_text(f"# storm {k}: ERA5 offshore peak {str(t[i])[:13]} UTC, Hs {hs[i]:.2f} m, "
                     f"Tp {tp[k]:.1f} s, dir {dr[k]:.0f}\n" + yaml.safe_dump(r, sort_keys=False))
        reqs.append(f"{out.as_posix()}/{name}.yaml")
        fetch.append(f"python -m swanagent.fetch era5 --bbox {a.bbox} --start {t0} --end {t1} -o data/era5_{name}.nc")
    with open(out / "storm_catalogue.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)
    (out / "requests.txt").write_text("# one SWAN job per selected storm\n" + "\n".join(reqs) + "\n")
    (out / "fetch.sh").write_text("\n".join(fetch) + "\n")
    (out / "report.sh").write_text("# design values at the nearshore points from the storm runs\n"
                                   "pip install -q scipy\n"
                                   f"python scripts/design_waves.py nearshore {out.as_posix()} -o {out.as_posix()}/results\n")
    meta = {"era5_cell": {"lat": clat, "lon": clon}, "record": [str(t[0]), str(t[-1])],
            "years": EV.record_years(t, hs), "base_threshold": base, "min_gap_h": a.gap,
            "storms": len(pk), "selected": len(sel), "window_h": [BEFORE_H, AFTER_H],
            "offshore": {k: res[k].to_dict() for k in ("gev", "gpd")}, "stability": res["stability"]}
    (res_dir / "offshore.json").write_text(json.dumps(meta, indent=1, default=float))
    (res_dir / "offshore.txt").write_text(txt + "\n")
    print(f"{len(pk)} storms above {base:.2f} m; {len(sel)} selected for SWAN -> {out}/requests.txt")
    return 0


# --------------------------------------------------------------------------- nearshore

def _peaks_from_outcome(o: dict) -> dict:
    """{point: (peak Hs, period, dir)} over all tables of a run and its nests."""
    got = {}
    for tab in o.get("summary") or []:
        if tab.get("kind") != "points":
            continue
        for row in tab.get("rows", []):
            p = row.get("peak") or {}
            if p.get("hs") is not None and row["name"] not in got:
                got[row["name"]] = (p["hs"], p.get("period"), p.get("direction"))
    for n in o.get("nests") or []:
        for k, v in _peaks_from_outcome(n).items():
            got[k] = v                     # the finer grid wins for points on both
    return got


def nearshore(a):
    runs = Path(a.runs); out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    cat = list(csv.DictReader(open(runs / "storm_catalogue.csv")))
    t = np.array([np.datetime64(r["time"][:13], "h") for r in cat])
    hs, tp, dr = (np.array([float(r[k]) for r in cat]) for k in ("hs", "tp", "dir"))
    meta = json.loads((out / "offshore.json").read_text()) if (out / "offshore.json").exists() else {}
    years = meta.get("years") or (t[-1] - t[0]).astype(float) / 8766.0
    sim = {}
    for r in cat:
        if r["swan"] != "1":
            continue
        f = runs / "out" / r["storm"] / "outcome.json"
        if not f.exists():
            print(f"missing run {r['storm']}"); continue
        o = json.loads(f.read_text())
        if o.get("status") not in ("PASS", "WARN"):
            print(f"run {r['storm']} status {o.get('status')}: skipped"); continue
        sim[r["storm"]] = _peaks_from_outcome(o)
    if not sim:
        raise SystemExit("no finished storm runs")
    points = sorted({p for v in sim.values() for p in v}, key=lambda p: list(next(iter(sim.values()))).index(p)
                    if p in next(iter(sim.values())) else 99)
    idx = {r["storm"]: i for i, r in enumerate(cat)}
    table, fits, design = [], {}, {}
    for p in points:
        names = [s for s in sim if p in sim[s]]
        ii = np.array([idx[s] for s in names])
        near = np.array([sim[s][p][0] for s in names])
        tr = TR.fit_transfer(p, hs[ii], tp[ii], dr[ii], near)
        fits[p] = tr
        pred = tr.predict(hs, tp, dr)
        # storm peaks pushed through the transfer, with its scatter (see transfer.nearshore_extremes)
        res = TR.nearshore_extremes(t, pred, tr.sigma, years, PERIODS, rate=a.rate, n_boot=a.boot)
        gev, gpd = res["gev"], res["gpd"]
        design[p] = res
        safe = p.lower()
        EV.return_level_plot(res, out / f"return_levels_{safe}.png",
                             title=f"{p}: Hs design values (ERA5 storms {meta.get('record', ['', ''])[0][:4]}-"
                                   f"{meta.get('record', ['', ''])[1][:4]} through SWAN, transfer scatter "
                                   f"{100 * (np.exp(tr.sigma) - 1):.0f}%)",
                             sample_labels=("annual maxima of transfer predictions (no scatter)",
                                            "storm peaks, transfer predictions (no scatter)"),
                             ref_lines=[(float(near.max()), f"largest SWAN storm peak ({names[int(np.argmax(near))][1:9]})")])
        for T in (1, 10, 50, 100):
            table.append({"point": p, "T": T,
                          "gev": gev.level(T), "gev_lo": float(np.interp(T, gev.periods, gev.lower)),
                          "gev_hi": float(np.interp(T, gev.periods, gev.upper)),
                          "gpd": gpd.level(T), "gpd_lo": float(np.interp(T, gpd.periods, gpd.lower)),
                          "gpd_hi": float(np.interp(T, gpd.periods, gpd.upper))})
    _transfer_plot(fits, sim, idx, hs, tp, dr, out / "transfer_fit.png")
    with open(out / "design_hs.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(table[0])); w.writeheader()
        w.writerows([{k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()} for r in table])
    lines = [f"Design Hs (m) from {len(sim)} SWAN storm runs and {len(cat)} ERA5 storms over {years:.1f} years.",
             "Return period = mean time between exceedances. Intervals: 90% bootstrap, incl. transfer scatter.",
             "", "| point | T (yr) | GEV (annual max) | 90% | GPD (peaks) | 90% |", "|---|---|---|---|---|---|"]
    for r in table:
        lines.append(f"| {r['point']} | {r['T']} | {r['gev']:.2f} | {r['gev_lo']:.2f}-{r['gev_hi']:.2f} | "
                     f"{r['gpd']:.2f} | {r['gpd_lo']:.2f}-{r['gpd_hi']:.2f} |")
    lines += ["", "Transfer fits (log Hs_near = a + b log Hs_off + c log Tp + d cos dir + e sin dir):",
              "| point | storms | terms | R2 | leave-one-out scatter | offshore Hs range |", "|---|---|---|---|---|---|"]
    for p, tr in fits.items():
        lines.append(f"| {p} | {tr.n} | {'+'.join(tr.terms)} | {tr.r2:.2f} | {100 * (np.exp(tr.sigma) - 1):.0f}% | "
                     f"{tr.hs_range[0]:.1f}-{tr.hs_range[1]:.1f} m |")
    if "offshore" in meta:
        lines += ["", "Offshore ERA5 cell (same method, no transfer):"]
        for k in ("gev", "gpd"):
            lv = {r["T"]: r for r in meta["offshore"][k]["return_levels"]}
            lines.append(f"- {meta['offshore'][k]['method']}: " + ", ".join(
                f"{T:g} yr {lv[T]['level']:.2f} m ({lv[T]['lower']:.2f}-{lv[T]['upper']:.2f})" for T in (1, 10, 50, 100)))
    (out / "design_hs.md").write_text("\n".join(lines) + "\n")
    (out / "design.json").write_text(json.dumps({"points": {p: {k: v.to_dict() for k, v in r.items()} for p, r in design.items()},
                                                 "transfer": {p: tr.to_dict() for p, tr in fits.items()},
                                                 "storm_peaks_swan": sim}, indent=1, default=float))
    print("\n".join(lines))
    return 0


def _transfer_plot(fits, sim, idx, hs, tp, dr, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    n = len(fits)
    cols = min(4, n); rows = int(np.ceil(n / cols))
    fig, axs = plt.subplots(rows, cols, figsize=(3.4 * cols, 3.3 * rows), dpi=120, squeeze=False,
                            layout="constrained")
    for ax, (p, tr) in zip(axs.flat, fits.items()):
        names = [s for s in sim if p in sim[s]]
        ii = np.array([idx[s] for s in names])
        obs = np.array([sim[s][p][0] for s in names])
        pr = tr.predict(hs[ii], tp[ii], dr[ii])
        sc = ax.scatter(pr, obs, c=dr[ii], cmap="hsv", vmin=0, vmax=360, s=14)
        lim = [0, max(obs.max(), pr.max()) * 1.08]
        ax.plot(lim, lim, color="0.6", lw=0.8)
        ax.set_xlim(lim); ax.set_ylim(lim)
        ax.set_title(f"{p}  R2 {tr.r2:.2f}, LOO {100 * (np.exp(tr.sigma) - 1):.0f}%", fontsize=8)
        ax.set_xlabel("transfer Hs (m)", fontsize=8); ax.set_ylabel("SWAN storm-peak Hs (m)", fontsize=8)
        ax.tick_params(labelsize=7)
    for ax in list(axs.flat)[n:]:
        ax.axis("off")
    fig.colorbar(sc, ax=axs, shrink=0.6, label="offshore mean direction (deg, from)")
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("offshore")
    p.add_argument("record"); p.add_argument("--lon", type=float, required=True); p.add_argument("--lat", type=float, required=True)
    p.add_argument("--template", required=True); p.add_argument("-o", "--out", required=True)
    p.add_argument("--bbox", default="105.8 -7.7 106.9 -6.8", help="ERA5/GMRT box of the SWAN grid")
    p.add_argument("--gmrt", default="gmrt_pelabuhanratu.asc", help="GMRT file name the template reads ('' = none)")
    p.add_argument("--rate", type=float, default=3.0, help="storms per year for the GPD threshold")
    p.add_argument("--gap", type=float, default=48.0, help="hours between independent storms")
    p.add_argument("--n-top", type=int, default=30); p.add_argument("--n-dir", type=int, default=8)
    p.add_argument("--n-mid", type=int, default=4); p.add_argument("--boot", type=int, default=1000)
    p = sub.add_parser("nearshore")
    p.add_argument("runs"); p.add_argument("-o", "--out", required=True)
    p.add_argument("--rate", type=float, default=3.0); p.add_argument("--boot", type=int, default=1000)
    a = ap.parse_args(argv)
    return offshore(a) if a.cmd == "offshore" else nearshore(a)


if __name__ == "__main__":
    raise SystemExit(main())
