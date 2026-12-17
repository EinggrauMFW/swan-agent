#!/usr/bin/env python3
"""Port & harbour engineering CLI: breakwater armour, crest level design, and agitation summary.

  python scripts/port_design.py armour --hm0 3.0 --tm10 11.0 --slope 0.5 --h-toe 6.0 --toe-ht 4.2 -o port/armour
  python scripts/port_design.py crest --periods 1,10,50,100 --hm0 1.8,2.5,3.1,3.5 --tm10 9,10,11,12 --swl 0.8,1.0,1.1,1.15 -o port/crest
  python scripts/port_design.py agitation agitation_cases.yaml -o port/agitation
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from swanagent import overtopping as OT  # noqa: E402
from swanagent import port as PT         # noqa: E402


def _floats(s: str) -> list[float]:
    return [float(v) for v in s.replace(",", " ").split()]


def armour_cmd(a) -> int:
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    res = PT.armour_design(
        a.hm0, a.tm10, slope=a.slope, rho_s=a.rho_s, rho_w=a.rho_w, kd=a.kd,
        permeability=a.permeability, damage_s=a.damage_s, n_waves=a.n_waves,
        h_toe=a.h_toe, h2_over_hs=a.h2_over_hs, toe_ht=a.toe_ht, toe_nod=a.toe_nod,
    )
    (out / "armour_design.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    lines = [
        "# Breakwater Rock Armour Design",
        "",
        f"- Inputs: Hm0 = {res['inputs']['hm0_m']:.2f} m, Tm-1,0 = {res['inputs']['tm10_s']:.1f} s, "
        f"slope 1:{res['inputs']['cot_alpha']:.2f}, ξ = {res['inputs']['xi_m10']:.2f}.",
        "",
        "| Formula | Regime / coeff | Dn50 (m) | M50 (tonnes) |",
        "|---|---|---|---|",
        f"| Hudson | K_D = {res['hudson']['kd']:g} | {res['hudson']['dn50_m']:.3f} | {res['hudson']['m50_tonnes']:.2f} |",
        f"| Van der Meer (1988) | {res['van_der_meer']['regime']} | {res['van_der_meer']['dn50_m']:.3f} | {res['van_der_meer']['m50_tonnes']:.2f} |",
        f"| Van Gent (2003) | {res['van_gent']['regime']} | {res['van_gent']['dn50_m']:.3f} | {res['van_gent']['m50_tonnes']:.2f} |",
        "",
        f"- Governing 2-layer armour thickness: **{res['layer_geometry']['thickness_m']:.2f} m** "
        f"(underlayer M50 = {res['layer_geometry']['underlayer_m50_kg']:.0f} kg).",
    ]
    if res["toe"]:
        t = res["toe"]
        lines.append(
            f"- Toe rock (Gerding/Van der Meer, ht/h = {t['ht_over_h']:.2f}, Nod = {t['nod']:g}): "
            f"Dn50 = {t['dn50_m']:.3f} m, M50 = **{t['m50_tonnes']:.2f} t**."
        )
    md = "\n".join(lines) + "\n"
    (out / "armour_design.md").write_text(md, encoding="utf-8")
    print(md)
    return 0


def crest_cmd(a) -> int:
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    T = _floats(a.periods)
    H = _floats(a.hm0)
    Tm = _floats(a.tm10)
    Z = _floats(a.swl)
    ql = tuple(_floats(a.q_limits))
    h_toe = _floats(a.h_toe) if a.h_toe else None
    res = PT.crest_design_matrix(
        T, H, Tm, Z, structure_type=a.structure_type, slope=a.slope, armour=a.armour,
        beta=a.beta, crest_width=a.crest_width, h_toe_by_T=h_toe, q_limits=ql,
        existing_crest=a.existing_crest, datum=a.datum,
    )
    (out / "crest_design.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    q_keys = list(res["req_crest_by_q"].keys())
    lines = [
        f"# Crest Level Design Matrix ({a.structure_type}, datum: {a.datum})",
        "",
        "| T (yr) | " + " | ".join(f"q <= {qk}" for qk in q_keys) + " |",
        "|---|" + "|".join("---" for _ in q_keys) + "|",
    ]
    for i, tval in enumerate(T):
        vals = [f"{res['req_crest_by_q'][qk][i]:+.2f} m" if res["req_crest_by_q"][qk][i] is not None else "—" for qk in q_keys]
        lines.append(f"| {tval:g} | " + " | ".join(vals) + " |")
    md = "\n".join(lines) + "\n"
    (out / "crest_design.md").write_text(md, encoding="utf-8")
    if not a.no_plot:
        plot_map = {k: [v if v is not None else float("nan") for v in vs] for k, vs in res["req_crest_by_q"].items()}
        OT.plot_crest_design(
            T, plot_map, out / "crest_design.png",
            existing_crest=a.existing_crest, datum=a.datum, theme=a.style,
        )
    print(md)
    return 0


def agitation_cmd(a) -> int:
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    cfg = yaml.safe_load(Path(a.config).read_text(encoding="utf-8"))
    res = PT.agitation_study(cfg["cases"], berths=cfg.get("berths"))
    (out / "agitation.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    lines = [
        "# Harbour Agitation Summary",
        "",
        "| Berth | Cases | Mean Kd | Max Kd | Worst (dir / Tp) |",
        "|---|---|---|---|---|",
    ]
    for b, st in res["summary"].items():
        if st.get("n_cases", 0) == 0:
            lines.append(f"| {b} | 0 | — | — | — |")
        else:
            wc = st["worst_case"]
            lines.append(f"| {b} | {st['n_cases']} | {st['kd_mean']:.3f} | {st['kd_max']:.3f} | {wc['dir_deg']:.0f}° / {wc['tp_s']:.1f} s |")
    md = "\n".join(lines) + "\n"
    (out / "agitation.md").write_text(md, encoding="utf-8")
    print(md)
    return 0


def main(argv=None) -> int:
    from swanagent.console import safe_console
    safe_console()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    pa = sub.add_parser("armour", help="breakwater rock armour & toe stability (Hudson, Van der Meer, Van Gent)")
    pa.add_argument("--hm0", type=float, required=True)
    pa.add_argument("--tm10", type=float, required=True)
    pa.add_argument("--slope", type=float, default=0.5)
    pa.add_argument("--rho-s", type=float, default=PT.DEFAULT_RHO_ROCK)
    pa.add_argument("--rho-w", type=float, default=PT.DEFAULT_RHO_WATER)
    pa.add_argument("--kd", type=float, default=4.0)
    pa.add_argument("--permeability", type=float, default=0.4)
    pa.add_argument("--damage-s", type=float, default=2.0)
    pa.add_argument("--n-waves", type=int, default=3000)
    pa.add_argument("--h-toe", type=float, default=None)
    pa.add_argument("--h2-over-hs", type=float, default=1.4)
    pa.add_argument("--toe-ht", type=float, default=None)
    pa.add_argument("--toe-nod", type=float, default=0.5)
    pa.add_argument("-o", "--out", required=True)

    pc = sub.add_parser("crest", help="required crest elevation vs return period & overtopping limits (EurOtop 2018)")
    pc.add_argument("--periods", required=True)
    pc.add_argument("--hm0", required=True)
    pc.add_argument("--tm10", required=True)
    pc.add_argument("--swl", required=True)
    pc.add_argument("--structure-type", choices=("rubble_mound", "slope", "vertical"), default="rubble_mound")
    pc.add_argument("--slope", type=float, default=0.5)
    pc.add_argument("--armour", default="rock_2_layers_permeable")
    pc.add_argument("--beta", type=float, default=0.0)
    pc.add_argument("--crest-width", type=float, default=0.0)
    pc.add_argument("--h-toe", default=None)
    pc.add_argument("--q-limits", default="0.1,1.0,5.0,10.0")
    pc.add_argument("--existing-crest", type=float, default=None)
    pc.add_argument("--datum", default="MSL")
    pc.add_argument("--no-plot", action="store_true")
    pc.add_argument("--style", default=None)
    pc.add_argument("-o", "--out", required=True)

    pg = sub.add_parser("agitation", help="harbour agitation coefficient table from YAML case list")
    pg.add_argument("config", help="YAML file with cases list and optional berths")
    pg.add_argument("-o", "--out", required=True)

    a = ap.parse_args(argv)
    if a.cmd == "armour":
        return armour_cmd(a)
    if a.cmd == "crest":
        return crest_cmd(a)
    return agitation_cmd(a)


if __name__ == "__main__":
    raise SystemExit(main())
