"""Wave run-up and overtopping: EurOtop (2018) for structures, Stockdon (2006) for beaches.

Formulas (EurOtop 2018 = Van der Meer et al., *Manual on wave overtopping of sea defences
and related structures*, 2nd ed., www.overtopping-manual.com). ``Hm0`` and ``Tm-1,0`` at the
toe of the structure, ``Rc`` crest freeboard above the still water level, ``tan a`` the
front slope, ``xi = tan a / sqrt(Hm0 / L0)`` with ``L0 = g Tm-1,0^2 / (2 pi)``:

* **Run-up** (eq. 5.1-5.2): ``Ru2% / Hm0 = 1.65 gb gf gbeta xi``, at most
  ``1.0 gf,surging gbeta (4 - 1.5 / sqrt(gb xi))``; design/assessment approach 1.75
  instead of 1.65 (one standard deviation up). ``gf,surging = gf + (xi - 1.8)(1 - gf) / 8.2``
  for ``xi > 1.8``.
* **Sloping dikes, smooth or rough** (eq. 5.10-5.11, mean): ``q / sqrt(g Hm0^3) =
  0.023 / sqrt(tan a) gb xi exp(-(2.7 Rc / (xi Hm0 gb gf gbeta gv))^1.3)``, at most
  ``0.09 exp(-(1.5 Rc / (Hm0 gf gbeta g*))^1.3)``; design approach 0.026 / 2.5 and
  0.1035 / 1.35.
* **Rubble mound breakwaters** (eq. 6.5, steep 1:1.33-1:2 armoured slopes): ``q / sqrt(g
  Hm0^3) = 0.09 exp(-(1.5 Rc / (Hm0 gf gbeta))^1.3)`` (design 0.1035 / 1.35), times the
  crest-width factor ``Cr = 3.06 exp(-1.5 Gc / Hm0)`` (at most 1) when the armour crest is
  ``Gc`` wide; ``gbeta = 1 - 0.0063 |beta|`` (eq. 6.9), dikes ``1 - 0.0033 |beta|`` (eq. 5.29).
* **Vertical walls, no influencing foreshore** (eq. 7.1, mean only): ``q / sqrt(g Hm0^3) =
  0.047 exp(-(2.35 Rc / Hm0)^1.3)``.
* **Tolerable discharges** (EurOtop 2018 tables 3.1-3.4): ``LIMITS`` and ``people_limit``.

Beaches, Stockdon et al. (2006): ``R2 = 1.1 (0.35 bf sqrt(H0 L0) + sqrt(H0 L0 (0.563 bf^2 +
0.004)) / 2)``, and ``R2 = 0.043 sqrt(H0 L0)`` on dissipative beaches (``xi0 < 0.3``); ``H0``
is the deep-water Hs (the nearshore Hs de-shoaled), ``L0`` from Tp, ``bf`` the foreshore
slope. Total water level = still water level + R2, compared with the dune toe or berm crest
(Sallenger 2000 regimes: swash, collision, overwash).

Roughness factors ``GAMMA_F`` (EurOtop 2018 table 6.2). Only numpy is needed.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

G = 9.81
TP_OVER_TM10 = 1.1         # EurOtop: Tp = 1.1 Tm-1,0 for single-peaked spectra

GAMMA_F = {                # EurOtop 2018 table 6.2 (and 5.x for smooth slopes)
    "smooth": 1.0, "concrete": 1.0, "asphalt": 1.0, "grass": 1.0, "basalt": 0.90,
    "rock_1_layer_impermeable": 0.60, "rock_2_layers_impermeable": 0.55,
    "rock_1_layer_permeable": 0.45, "rock_2_layers_permeable": 0.40,
    "cubes_1_layer": 0.49, "cubes_2_layers": 0.47, "antifer": 0.50, "haro": 0.47,
    "tetrapod": 0.38, "dolos": 0.43, "accropode": 0.46, "xbloc": 0.45, "core-loc": 0.44,
    "cubipod_1_layer": 0.49, "cubipod_2_layers": 0.47,
}

# EurOtop 2018 tolerable mean discharges, l/s per m (tables 3.1, 3.2, 3.4; lower bound of a range)
LIMITS = {
    "breakwater_no_damage": (1.0, "rubble mound breakwater, no damage (Hm0 > 5 m)"),
    "breakwater_rear_designed": (5.0, "rubble mound breakwater, rear side designed for overtopping (5-10)"),
    "grass_maintained": (5.0, "grass crest and landward slope, maintained, Hm0 1-3 m"),
    "grass_unmaintained": (0.1, "grass crest and landward slope, unmaintained"),
    "buildings": (1.0, "building structure elements, Hm0 1-3 m"),
    "equipment": (1.0, "equipment set back 5-10 m"),
    "small_boats": (1.0, "safe for smaller boats 5-10 m behind the wall, Hm0 3-5 m"),
    "large_yachts": (5.0, "safe for larger yachts, Hm0 > 5 m"),
    "people": (None, "people on the crest (limit depends on Hm0: 10-20 l/s/m at 1 m, 1 at 2 m, 0.3 at 3 m)"),
    "cars": (None, "cars on or close behind the crest (75 at Hm0 1 m, 10-20 at 2 m, 5 at 3 m)"),
}


def people_limit(hm0) -> float:
    """EurOtop 2018 table 3.4: tolerable q (l/s/m) for trained people on a crest, by Hm0
    (log-interpolated between 1 m: 10, 2 m: 1, 3 m: 0.3; no limit below 0.5 m)."""
    if hm0 < 0.5:
        return float("inf")
    return float(10 ** np.interp(hm0, [1.0, 2.0, 3.0], np.log10([10.0, 1.0, 0.3])))


def cars_limit(hm0) -> float:
    if hm0 < 0.5:
        return float("inf")
    return float(10 ** np.interp(hm0, [1.0, 2.0, 3.0], np.log10([75.0, 10.0, 5.0])))


def limit_value(key, hm0):
    if key == "people":
        return people_limit(hm0)
    if key == "cars":
        return cars_limit(hm0)
    return LIMITS[key][0]


# --------------------------------------------------------------------------- basics

def l0(tm10):
    return G * np.asarray(tm10, float) ** 2 / (2 * math.pi)


def iribarren(tan_a, hm0, tm10):
    return np.asarray(tan_a, float) / np.sqrt(np.asarray(hm0, float) / l0(tm10))


def gamma_beta(beta, kind="slope"):
    """Oblique waves: |beta| (deg) between the wave direction and the structure normal."""
    b = min(abs(float(beta)), 80.0)
    return 1 - (0.0063 if kind == "rubble_mound" else 0.0033) * b


def gamma_f_surging(gf, xi):
    if xi <= 1.8:
        return gf
    return min(1.0, gf + (xi - 1.8) * (1 - gf) / 8.2)


def runup(hm0, tm10, tan_a, gf=1.0, gb=1.0, gbeta=1.0, approach="mean"):
    """EurOtop 2018 Ru2% (m) on a slope (eq. 5.1-5.2)."""
    xi = float(iribarren(tan_a, hm0, tm10))
    c1 = 1.75 if approach == "design" else 1.65
    a = c1 * gb * gf * gbeta * xi
    b = 1.0 * gamma_f_surging(gf, xi) * gbeta * (4 - 1.5 / math.sqrt(gb * xi))
    return hm0 * min(a, b), xi


def q_slope(hm0, tm10, tan_a, rc, gf=1.0, gb=1.0, gbeta=1.0, gv=1.0, gstar=1.0, approach="mean"):
    """EurOtop 2018 mean overtopping (m3/s per m) on a sloping dike or seawall (eq. 5.10-5.13)."""
    xi = float(iribarren(tan_a, hm0, tm10))
    a, b, c, d = (0.026, 2.5, 0.1035, 1.35) if approach == "design" else (0.023, 2.7, 0.09, 1.5)
    rc = max(rc, 0.0)
    qa = a / math.sqrt(tan_a) * gb * xi * math.exp(-(b * rc / (xi * hm0 * gb * gf * gbeta * gv)) ** 1.3)
    qb = c * math.exp(-(d * rc / (hm0 * gf * gbeta * gstar)) ** 1.3)
    return min(qa, qb) * math.sqrt(G * hm0 ** 3)


def q_rubble_mound(hm0, rc, gf=0.4, gbeta=1.0, crest_width=None, approach="mean"):
    """EurOtop 2018 mean overtopping (m3/s per m) on a rubble mound breakwater (eq. 6.5, 6.8)."""
    c, d = (0.1035, 1.35) if approach == "design" else (0.09, 1.5)
    rc = max(rc, 0.0)
    q = c * math.exp(-(d * rc / (hm0 * gf * gbeta)) ** 1.3) * math.sqrt(G * hm0 ** 3)
    if crest_width:
        q *= min(1.0, 3.06 * math.exp(-1.5 * crest_width / hm0))
    return q


def q_vertical(hm0, rc):
    """EurOtop 2018 eq. 7.1, vertical wall without influencing foreshore, mean (m3/s per m)."""
    rc = max(rc, 0.0)
    return 0.047 * math.exp(-(2.35 * rc / hm0) ** 1.3) * math.sqrt(G * hm0 ** 3)


def deshoal(hs, tp, depth):
    """Deep-water equivalent Hs (linear shoaling, normal incidence) of Hs at ``depth``."""
    from .energy import group_velocity
    cg0 = G * tp / (4 * math.pi)
    cg = float(group_velocity(tp, depth))
    return hs * math.sqrt(cg / cg0)


def to_toe(hs, tp, depth_from, depth_toe, breaker=0.55):
    """Carry Hs from ``depth_from`` to the structure toe at ``depth_toe`` by linear shoaling
    (normal incidence) and cap it at ``breaker * depth_toe`` (depth-limited irregular waves).
    Returns (Hm0 at the toe, True if capped)."""
    from .energy import group_velocity
    if depth_toe >= depth_from:
        h = hs
    else:
        h = hs * math.sqrt(float(group_velocity(tp, depth_from)) / float(group_velocity(tp, depth_toe)))
    cap = breaker * depth_toe
    return (min(h, cap), h > cap)


def stockdon(hs, tp, beach_slope, depth=None):
    """Stockdon et al. (2006) 2 % run-up (m above the still water level), set-up and swash,
    from Hs at ``depth`` (de-shoaled to deep water; ``depth`` None = already deep water)."""
    h0 = deshoal(hs, tp, depth) if depth else hs
    L0 = float(l0(tp))
    xi0 = beach_slope / math.sqrt(h0 / L0)
    hl = math.sqrt(h0 * L0)
    setup = 0.35 * beach_slope * hl
    swash = math.sqrt(h0 * L0 * (0.563 * beach_slope ** 2 + 0.004))
    r2 = 0.043 * hl if xi0 < 0.3 else 1.1 * (setup + swash / 2)
    return {"R2": r2, "setup": setup, "swash": swash, "H0": h0, "L0": L0, "xi0": xi0,
            "dissipative": xi0 < 0.3}


def sallenger(twl, dune_toe=None, dune_crest=None):
    if dune_crest is not None and twl > dune_crest:
        return "overwash"
    if dune_toe is not None and twl > dune_toe:
        return "collision"
    return "swash"


# --------------------------------------------------------------------------- design inputs

def design_waves(design_json, point, method="gev", periods=(1, 10, 50, 100), top=5):
    """Return-period Hs at ``point`` from a design.json of scripts/design_waves.py, with the
    Tp and direction of the ``top`` largest SWAN storm peaks at that point (median)."""
    d = json.loads(Path(design_json).read_text())
    p = d["points"][point][method]
    rl = {float(r["T"]): r for r in p["return_levels"]}
    peaks = sorted([s[point] for s in (d.get("storm_peaks_swan") or {}).values() if point in s], key=lambda r: -r[0])
    tp = float(np.median([r[1] for r in peaks[:top]])) if peaks else None
    dr = float(np.median([r[2] for r in peaks[:top]])) if peaks else None
    out = []
    for T in periods:
        if float(T) not in rl:
            raise ValueError(f"{point}: no {T}-year level in {design_json} (has {sorted(rl)})")
        r = rl[float(T)]
        out.append({"T": float(T), "hs": r["level"], "lower": r.get("lower"), "upper": r.get("upper")})
    return {"point": point, "method": p.get("method", method), "levels": out, "tp": tp, "dir": dr,
            "tp_source": f"median Tp of the {min(top, len(peaks))} largest SWAN storm peaks at {point}",
            "storm_peaks": peaks[:top]}


# --------------------------------------------------------------------------- one structure

def assess_structure(s: dict, waves: dict, levels: dict) -> dict:
    """Run-up and overtopping of one structure for every (return period, water level)."""
    kind = s.get("type", "rubble_mound")
    est = set(s.get("estimated") or [])
    rows = []
    gf = s.get("gamma_f")
    if isinstance(gf, str):
        gf = GAMMA_F[gf]
    if gf is None:
        gf = GAMMA_F["rock_2_layers_permeable"] if kind == "rubble_mound" else 1.0
    tan_a = 1.0 / float(s["slope"]) if s.get("slope") else None
    beta = 0.0
    if s.get("faces") is not None and waves.get("dir") is not None:
        beta = abs(((waves["dir"] - float(s["faces"])) + 180) % 360 - 180)
    if s.get("beta") is not None:
        beta = float(s["beta"])
    gbeta = gamma_beta(beta, "rubble_mound" if kind == "rubble_mound" else "slope") if beta < 90 else 0.0
    tp = float(s.get("tp") or waves.get("tp"))
    tm = tp / TP_OVER_TM10
    for lev_name, swl in levels.items():
        for w in waves["levels"]:
            r = {"T": w["T"], "level": lev_name, "swl": float(swl), "hs_point": w["hs"], "tp": tp, "tm10": tm,
                 "beta": beta, "gamma_beta": gbeta}
            if kind == "beach":
                st = stockdon(w["hs"], tp, float(s["beach_slope"]), waves.get("depth"))
                twl = swl + st["R2"]
                r.update({"R2": st["R2"], "setup": st["setup"], "H0": st["H0"], "xi0": st["xi0"], "twl": twl,
                          "regime": sallenger(twl, s.get("dune_toe"), s.get("dune_crest"))})
                rows.append(r)
                continue
            h_toe = swl - float(s["toe"])
            hm0, capped = to_toe(w["hs"], tp, float(waves.get("depth") or h_toe), h_toe, s.get("breaker", 0.55))
            rc = float(s["crest"]) - swl
            r.update({"toe_depth": h_toe, "hm0": hm0, "depth_limited": capped, "rc": rc})
            if kind == "vertical":
                q_m = q_vertical(hm0, rc); q_d = None
                ru, xi = 1.8 * hm0, float("nan")
            else:
                ru, xi = runup(hm0, tm, tan_a, gf, 1.0, gbeta)
                ru_d, _ = runup(hm0, tm, tan_a, gf, 1.0, gbeta, "design")
                r["ru2_design"] = ru_d
                if kind == "rubble_mound":
                    q_m = q_rubble_mound(hm0, rc, gf, gbeta, s.get("crest_width"))
                    q_d = q_rubble_mound(hm0, rc, gf, gbeta, s.get("crest_width"), "design")
                else:
                    q_m = q_slope(hm0, tm, tan_a, rc, gf, 1.0, gbeta)
                    q_d = q_slope(hm0, tm, tan_a, rc, gf, 1.0, gbeta, approach="design")
            r.update({"xi": xi, "ru2": ru, "q_mean_l": q_m * 1000, "q_design_l": None if q_d is None else q_d * 1000})
            checks = {}
            for key in s.get("limits") or []:
                lim = limit_value(key, hm0)
                q = r["q_design_l"] if r["q_design_l"] is not None else r["q_mean_l"]
                checks[key] = {"limit_l": lim, "ok": bool(q <= lim)}
            r["checks"] = checks
            rows.append(r)
    out = {"name": s["name"], "type": kind, "estimated": sorted(est), "gamma_f": gf, "beta": beta,
           "gamma_beta": gbeta, "note": s.get("note", ""), "rows": rows,
           "geometry": {k: s.get(k) for k in ("crest", "toe", "slope", "crest_width", "faces", "beach_slope",
                                               "dune_toe", "dune_crest") if s.get(k) is not None}}
    if kind != "beach" and s.get("crest") is not None:
        out["crest_sensitivity"] = crest_sensitivity(s, waves, levels, gf, tan_a, gbeta, tp)
    return out


def crest_sensitivity(s, waves, levels, gf, tan_a, gbeta, tp, span=1.5, n=13):
    """Overtopping of the largest return period at the highest water level for crest levels
    within +-``span`` m of the given one (the crest is often the least known input)."""
    lev_name, swl = max(levels.items(), key=lambda kv: kv[1])
    w = max(waves["levels"], key=lambda w: w["T"])
    h_toe = swl - float(s["toe"])
    hm0, _ = to_toe(w["hs"], tp, float(waves.get("depth") or h_toe), h_toe, s.get("breaker", 0.55))
    tm = tp / TP_OVER_TM10
    crests = np.linspace(float(s["crest"]) - span, float(s["crest"]) + span, n)
    q = []
    for c in crests:
        rc = c - swl
        if s.get("type") == "vertical":
            q.append(q_vertical(hm0, rc) * 1000)
        elif s.get("type", "rubble_mound") == "rubble_mound":
            q.append(q_rubble_mound(hm0, rc, gf, gbeta, s.get("crest_width"), "design") * 1000)
        else:
            q.append(q_slope(hm0, tm, tan_a, rc, gf, 1.0, gbeta, approach="design") * 1000)
    return {"T": w["T"], "level": lev_name, "swl": swl, "hm0": hm0, "crest": crests.tolist(), "q_l": q}


def assess_config(cfg: dict, base: Path | None = None) -> dict:
    """Assess every structure and beach of a structures YAML (see
    examples/pelabuhanratu_structures.yaml)."""
    base = Path(base or ".")
    levels = {str(k): float(v) for k, v in (cfg.get("water_levels") or {"MSL": 0.0}).items()}
    out = {"site": cfg.get("site", ""), "water_levels": levels, "datum": cfg.get("datum", ""),
           "structures": [], "notes": cfg.get("notes", [])}
    for s in cfg.get("structures") or []:
        wv = dict(s.get("waves") or cfg.get("waves") or {})
        if "design_json" in wv:
            p = Path(wv["design_json"])
            p = p if p.is_absolute() else base / p
            dw = design_waves(p, wv["point"], wv.get("method", "gev"), wv.get("periods", (1, 10, 50, 100)))
            dw["depth"] = wv.get("depth")
            if wv.get("tp"):
                dw["tp"] = float(wv["tp"]); dw["tp_source"] = "given"
            if wv.get("dir") is not None:
                dw["dir"] = float(wv["dir"])
        else:
            dw = {"point": wv.get("point", ""), "method": "given", "depth": wv.get("depth"),
                  "tp": wv.get("tp"), "dir": wv.get("dir"), "tp_source": "given",
                  "levels": [{"T": float(T), "hs": float(h)} for T, h in (wv.get("hs") or {}).items()]}
        lv = {str(k): float(v) for k, v in (s.get("water_levels") or levels).items()}
        r = assess_structure(s, dw, lv)
        r["waves"] = {k: dw.get(k) for k in ("point", "method", "tp", "dir", "depth", "tp_source")}
        r["waves"]["hs"] = {w["T"]: w["hs"] for w in dw["levels"]}
        out["structures"].append(r)
    from .standards import standards_meta
    guessed = [f"{s['name']}:{g}" for s in out["structures"] for g in (s.get("estimated") or [])]
    out["standards_meta"] = standards_meta(
        workflow="overtopping_and_runup",
        standards=["EurOtop 2018 Ch. 2-7 (Tables 3.1-3.4, 6.2)",
                   "USACE EM 1110-2-1100 Part II Ch. II-4 & Part VI Ch. VI-5",
                   "SE Menteri PU 07/SE/M/2010", "SE Dirjen SDA 11/SE/D/2021"],
        datum=out.get("datum") or "bathymetry MSL",
        guessed_inputs=guessed,
        not_assessed=["armour_unit_stability_hudson_vandermeer", "cross_shore_storm_erosion"],
        caveats=["EurOtop empirical discharges scatter by factor 2-3 around mean; verify guessed geometry by survey"],
    )
    return out


# --------------------------------------------------------------------------- reporting

def _q(v):
    if v is None:
        return "-"
    if v < 0.001:
        return "<0.001"
    return f"{v:.3f}" if v < 0.1 else (f"{v:.2f}" if v < 10 else f"{v:.0f}")


def to_markdown(res: dict) -> str:
    L = [f"# Run-up and overtopping, {res.get('site', '')}", "",
         "Still water levels (m, " + (res.get("datum") or "datum of the bathymetry") + "): "
         + ", ".join(f"{k} {v:+.2f}" for k, v in res["water_levels"].items()) + ".", ""]
    for s in res["structures"]:
        w = s["waves"]
        L += [f"## {s['name']} ({s['type'].replace('_', ' ')})", ""]
        geo = ", ".join(f"{k} {v}" for k, v in s["geometry"].items())
        L.append(f"Geometry: {geo}. Guessed: **{', '.join(s['estimated']) or 'none'}**.")
        if s.get("note"):
            L.append(s["note"])
        L.append(f"Waves: return-period Hs at {w['point']} ({w['method']}), Tp {w['tp']:.1f} s ({w['tp_source']})"
                 + (f", from {w['dir']:.0f} deg" if w.get("dir") is not None else "")
                 + (f", point depth {w['depth']} m" if w.get("depth") else "") + ".")
        if s["type"] != "beach":
            L.append(f"Wave angle to the structure normal {s['beta']:.0f} deg (gamma_beta {s['gamma_beta']:.2f}); "
                     f"roughness gamma_f {s['gamma_f']:.2f}.")
            L += ["", "| T (yr) | water level | SWL (m) | Hm0 toe (m) | Rc (m) | Ru2% (m) | q mean (l/s/m) | q design (l/s/m) | limits |",
                  "|---|---|---|---|---|---|---|---|---|"]
            for r in s["rows"]:
                ch = "; ".join(f"{k} {'ok' if c['ok'] else 'EXCEEDED'} ({_q(c['limit_l'])})" for k, c in r["checks"].items())
                L.append(f"| {r['T']:.0f} | {r['level']} | {r['swl']:+.2f} | {r['hm0']:.2f}{' (depth-limited)' if r['depth_limited'] else ''} | "
                         f"{r['rc']:.2f} | {r['ru2']:.2f} | {_q(r['q_mean_l'])} | {_q(r['q_design_l'])} | {ch} |")
            cs = s.get("crest_sensitivity")
            if cs:
                i0 = int(np.argmin(np.abs(np.array(cs["crest"]) - s["geometry"]["crest"])))
                lo, hi = cs["q_l"][max(i0 - 4, 0)], cs["q_l"][min(i0 + 4, len(cs['q_l']) - 1)]
                L += ["", f"Crest sensitivity ({cs['T']:.0f}-yr waves, {cs['level']}): q design {_q(cs['q_l'][i0])} l/s/m at "
                      f"+{s['geometry']['crest']:.1f} m, {_q(lo)} at {cs['crest'][max(i0 - 4, 0)]:+.1f} m, "
                      f"{_q(hi)} at {cs['crest'][min(i0 + 4, len(cs['crest']) - 1)]:+.1f} m."]
        else:
            L += ["", "| T (yr) | water level | SWL (m) | Hs at point (m) | H0 (m) | setup (m) | R2 (m) | total water level (m) | regime |",
                  "|---|---|---|---|---|---|---|---|---|"]
            for r in s["rows"]:
                L.append(f"| {r['T']:.0f} | {r['level']} | {r['swl']:+.2f} | {r['hs_point']:.2f} | {r['H0']:.2f} | "
                         f"{r['setup']:.2f} | {r['R2']:.2f} | {r['twl']:+.2f} | {r['regime']} |")
        L.append("")
    if res.get("notes"):
        L += ["## Notes", ""] + [f"- {n}" for n in res["notes"]]
    return "\n".join(L) + "\n"


def plot_results(res: dict, out) -> list:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    out = Path(out); files = []
    for s in res["structures"]:
        tag = s["name"].lower().replace(" ", "_")
        levels = list(dict.fromkeys(r["level"] for r in s["rows"]))
        cols = ["#2c6fbb", "#e67e22", "#c0392b", "#16a085"]
        if s["type"] == "beach":
            fig, ax = plt.subplots(figsize=(6.5, 4), constrained_layout=True)
            for c, lv in zip(cols, levels):
                rr = [r for r in s["rows"] if r["level"] == lv]
                ax.plot([r["T"] for r in rr], [r["twl"] for r in rr], "-o", color=c, label=f"SWL {lv} + R2")
            for k, ls in (("dune_toe", "--"), ("dune_crest", ":")):
                if s["geometry"].get(k) is not None:
                    ax.axhline(s["geometry"][k], color="k", ls=ls, lw=0.8, label=k.replace("_", " ") + " (guessed)"
                               if k in s["estimated"] else k.replace("_", " "))
            ax.set_xscale("log"); ax.set_xlabel("return period of Hs (years)"); ax.set_ylabel("level (m)")
            ax.set_title(f"{s['name']}: total water level (Stockdon 2% run-up)", fontsize=9); ax.legend(fontsize=7)
            f = out / f"runup_{tag}.png"; fig.savefig(f, dpi=130); plt.close(fig); files.append(f)
            continue
        fig, axs = plt.subplots(1, 2, figsize=(11, 4.2), constrained_layout=True)
        ax = axs[0]
        for c, lv in zip(cols, levels):
            rr = [r for r in s["rows"] if r["level"] == lv]
            T = [r["T"] for r in rr]
            ax.plot(T, [max(r["q_mean_l"], 1e-4) for r in rr], "-o", color=c, label=f"{lv}, mean")
            if rr[0]["q_design_l"] is not None:
                ax.plot(T, [max(r["q_design_l"], 1e-4) for r in rr], "--", color=c, label=f"{lv}, design")
        seen = {}
        for r in s["rows"]:
            for k, ch in r["checks"].items():
                if np.isfinite(ch["limit_l"]) and k not in ("people", "cars"):
                    seen.setdefault(ch["limit_l"], set()).add(k.replace("_", " "))
        for v, names in seen.items():
            ax.axhline(v, color="grey", lw=0.7, ls=":")
            ax.annotate(", ".join(sorted(names)), (s["rows"][0]["T"], v), fontsize=6, color="grey",
                        xytext=(2, 2), textcoords="offset points")
        ax.set_xscale("log"); ax.set_yscale("log"); ax.set_ylim(1e-4, None)
        ax.set_xlabel("return period of Hs (years)"); ax.set_ylabel("mean overtopping q (l/s per m)")
        ax.set_title(f"{s['name']}: EurOtop 2018 overtopping", fontsize=9); ax.legend(fontsize=6)
        cs = s.get("crest_sensitivity")
        ax = axs[1]
        if cs:
            ax.plot(cs["crest"], np.maximum(cs["q_l"], 1e-4), "-", color="#c0392b")
            ax.axvline(s["geometry"]["crest"], color="k", lw=0.8, ls="--",
                       label="crest used" + (" (guessed)" if "crest" in s["estimated"] else ""))
            for v in seen:
                ax.axhline(v, color="grey", lw=0.7, ls=":")
            ax.set_yscale("log"); ax.set_ylim(1e-4, None)
            ax.set_xlabel("crest level (m)"); ax.set_ylabel("q design (l/s per m)")
            ax.set_title(f"Crest sensitivity: {cs['T']:.0f}-yr Hs, {cs['level']} (SWL {cs['swl']:+.2f} m)", fontsize=9)
            ax.legend(fontsize=7)
        f = out / f"overtopping_{tag}.png"; fig.savefig(f, dpi=130); plt.close(fig); files.append(f)
    return files
