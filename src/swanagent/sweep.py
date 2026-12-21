"""Sensitivity sweeps: one request, a few values of one or more inputs, one comparison table.

  swanagent sweep base.yaml --set obstacles.west_breakwater.crest=2,3,4 -o runs/sweep_crest
  swanagent sweep base.yaml --set waves.hs=3,4 --set wind.speed=10,15 -o runs/sweep_hs_wind

Each ``--set PATH=V1,V2,...`` names a value in the request by its dotted path. A path step
is a mapping key, a list index (``obstacles.0``) or the ``name`` of a list item
(``obstacles.west_breakwater``, ``nests.pratu_harb``). A path that is not found at the top
level is looked up in the nests (``nests: [...]``, at any depth) when exactly one nest has
it, so ``obstacles.west_breakwater.crest`` finds a breakwater that only the port nest has.
Values are read as YAML (``2`` is a number, ``true`` a boolean, ``goda`` a string). Several
``--set`` give every combination (``--zip`` pairs them up instead, all lists the same length).

OUT/variants/<name>.yaml holds each variant request (data paths made absolute), OUT/<name>/
its run (through ``swanagent batch``, so a stopped sweep resumes), and OUT/sweep.md,
OUT/sweep.csv and OUT/sweep.json compare Hs, period and direction at every output point of
every grid, with the change from the first variant.
"""
from __future__ import annotations

import copy
import csv
import itertools
import json
import re
from pathlib import Path

import yaml


class SweepError(ValueError):
    pass


def parse_set(text: str) -> tuple[str, list]:
    """'obstacles.0.crest=2,3,4' -> ('obstacles.0.crest', [2, 3, 4])."""
    if "=" not in text:
        raise SweepError(f"--set {text!r}: use PATH=V1,V2,... (e.g. obstacles.0.crest=2,3,4)")
    path, _, vals = text.partition("=")
    path = path.strip()
    if not path:
        raise SweepError(f"--set {text!r}: empty path")
    out = []
    for v in vals.split(","):
        v = v.strip()
        if not v:
            raise SweepError(f"--set {text!r}: empty value")
        out.append(yaml.safe_load(v))
    return path, out


def _step(node, key: str):
    """One path step: mapping key, list index or list item name. Returns (container, key)
    to write to, or raises KeyError."""
    if isinstance(node, dict):
        if key in node:
            return node, key
        raise KeyError(key)
    if isinstance(node, list):
        if re.fullmatch(r"-?\d+", key):
            i = int(key)
            if -len(node) <= i < len(node):
                return node, i
            raise KeyError(key)
        hits = [i for i, it in enumerate(node) if isinstance(it, dict) and str(it.get("name")) == key]
        if len(hits) == 1:
            return node, hits[0]
        raise KeyError(key)
    raise KeyError(key)


def _resolve(node, parts: list[str]):
    """Follow parts; the last one may be a new key of a mapping. Returns (container, key)."""
    for k, p in enumerate(parts):
        last = k == len(parts) - 1
        try:
            cont, key = _step(node, p)
        except KeyError:
            if last and isinstance(node, dict):
                return node, p                       # add a key the request did not give yet
            raise
        if last:
            return cont, key
        node = cont[key]
    raise KeyError(".".join(parts))


def _nests(req: dict, where: str = ""):
    for n in req.get("nests") or []:
        if isinstance(n, dict):
            here = f"{where}nests.{n.get('name', '?')}"
            yield here, n
            yield from _nests(n, here + ".")


def locate(req: dict, path: str):
    """(container, key, where) for a dotted path; falls back to a unique nest."""
    parts = path.split(".")
    try:
        c, k = _resolve(req, parts)
        # a brand-new top-level key is fine only when the first step exists (waves.new_key)
        if len(parts) == 1 or parts[0] in req:
            return c, k, "request"
    except KeyError:
        pass
    found = []
    for where, n in _nests(req):
        try:
            if parts[0] in n:
                c, k = _resolve(n, parts)
                found.append((c, k, where))
        except KeyError:
            continue
    if len(found) == 1:
        return found[0]
    if len(found) > 1:
        raise SweepError(f"--set {path}: found in several nests ({', '.join(f[2] for f in found)}); "
                         f"give the full path, e.g. {found[0][2]}.{path}")
    raise SweepError(f"--set {path}: not found in the request or its nests (top-level keys: {sorted(req)})")


def _tag(path: str, v) -> str:
    leaf = path.split(".")[-1]
    s = f"{leaf}{v}"
    return re.sub(r"[^A-Za-z0-9.+-]+", "_", s).strip("_")


def variants(req: dict, sets: list[tuple[str, list]], zip_: bool = False, stem: str = "run"):
    """[(name, request, {path: value})] for every combination (or zipped tuple)."""
    if not sets:
        raise SweepError("give at least one --set PATH=V1,V2,...")
    if zip_:
        n = {len(v) for _, v in sets}
        if len(n) != 1:
            raise SweepError("--zip needs the same number of values in every --set")
        combos = list(zip(*[v for _, v in sets]))
    else:
        combos = list(itertools.product(*[v for _, v in sets]))
    out, seen = [], set()
    for combo in combos:
        r = copy.deepcopy(req)
        vals = {}
        for (path, _), v in zip(sets, combo):
            c, k, _where = locate(r, path)
            c[k] = v
            vals[path] = v
        name = "_".join([stem] + [_tag(p, v) for p, v in vals.items()])
        if name in seen:
            raise SweepError(f"two variants would both be called {name}")
        seen.add(name)
        out.append((name, r, vals))
    return out


def write_variants(base: str | Path, sets, out: str | Path, zip_: bool = False) -> list[tuple[str, Path, dict]]:
    from . import pipeline as PL
    from . import request as RQ
    base = Path(base)
    req = RQ.resolve_paths(PL.load_spec(base), base.resolve().parent)
    vdir = Path(out) / "variants"
    vdir.mkdir(parents=True, exist_ok=True)
    rows = []
    for name, r, vals in variants(req, sets, zip_, stem=base.stem):
        p = vdir / f"{name}.yaml"
        head = "# sweep variant of {}: {}\n".format(base.name, ", ".join(f"{k}={v}" for k, v in vals.items()))
        p.write_text(head + yaml.safe_dump(r, sort_keys=False, allow_unicode=True), encoding="utf-8")
        rows.append((name, p, vals))
    return rows


def collect(rundir: str | Path) -> dict:
    """Status and point results of a finished request run, nested grids included:
    {"status", "grids": {grid: {point: {"hs", "period", "direction"}}}}. Time-varying runs
    report each point's peak Hs (with its period and direction)."""
    rundir = Path(rundir)
    res = {"status": None, "grids": {}}
    top = rundir / "outcome.json"
    if not top.exists():
        return res
    res["status"] = json.loads(top.read_text(encoding="utf-8")).get("status")
    for oc in sorted(rundir.rglob("outcome.json"), key=lambda p: len(p.parts)):
        try:
            d = json.loads(oc.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        g = res["grids"].setdefault(d.get("name") or oc.parent.name, {})
        for s in d.get("summary") or []:
            if s.get("kind") != "points":
                continue
            for row in s.get("rows") or []:
                pk = row.get("peak") or {}
                ex = row.get("extra") or {}
                g[str(row.get("name"))] = {
                    "hs": pk.get("hs", row.get("hs")),
                    "period": pk.get("period", row.get("period")),
                    "direction": pk.get("direction", row.get("direction")),
                    # last output time for time-varying runs (the peak has no QB/depth)
                    "qb": ex.get("QB"),
                    "depth": ex.get("DEP"),
                }
        # worst status of the nested runs counts too
        st = d.get("status")
        order = {"PASS": 0, "WARN": 1, "FAIL": 2}
        if st and order.get(st, 2) > order.get(res["status"] or "PASS", 0):
            res["status"] = st
    return res


def _f(v, nd=3):
    return "" if v is None else f"{v:.{nd}f}"


def compare(out: str | Path, rows: list[tuple[str, Path, dict]]) -> dict:
    """Write OUT/sweep.{csv,md,json} from the variant runs."""
    out = Path(out)
    runs = [(name, vals, collect(out / name)) for name, _p, vals in rows]
    params = list(rows[0][2]) if rows else []
    recs = []
    for name, vals, res in runs:
        for grid, pts in res["grids"].items():
            for pt, q in pts.items():
                recs.append({"variant": name, **{p: vals[p] for p in params}, "status": res["status"],
                             "grid": grid, "point": pt, **q})
    base_hs = {(r["grid"], r["point"]): r["hs"] for r in recs if r["variant"] == runs[0][0]} if runs else {}
    for r in recs:
        b = base_hs.get((r["grid"], r["point"]))
        r["hs_change_pct"] = (None if b in (None, 0) or r["hs"] is None else round(100 * (r["hs"] / b - 1), 2))
    with open(out / "sweep.csv", "w", newline="", encoding="utf-8") as fh:
        cols = ["variant", *params, "status", "grid", "point", "hs", "period", "direction", "hs_change_pct"]
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in recs:
            w.writerow({k: r.get(k) for k in cols})
    # markdown: one row per grid/point, one Hs column per variant
    keys = []
    for r in recs:
        k = (r["grid"], r["point"])
        if k not in keys:
            keys.append(k)
    hs = {(r["variant"], r["grid"], r["point"]): r for r in recs}
    L = [f"# Sweep: {', '.join(params)}", "",
         "| variant | " + " | ".join(params) + " | status |", "|---|" + "---|" * len(params) + "---|"]
    for name, vals, res in runs:
        L.append(f"| {name} | " + " | ".join(str(vals[p]) for p in params) + f" | {res['status'] or 'not run'} |")
    L += ["", f"Hs (m) at each output point; in brackets the change from {runs[0][0] if runs else '-'}.", "",
          "| grid | point | " + " | ".join(n for n, _, _ in runs) + " |",
          "|---|---|" + "---|" * len(runs)]
    for g, p in keys:
        cells = []
        for k, (n, _, _) in enumerate(runs):
            r = hs.get((n, g, p))
            if r is None or r["hs"] is None:
                cells.append("-")
            else:
                ch = r["hs_change_pct"]
                cells.append(_f(r["hs"]) + ("" if k == 0 or ch is None else f" ({ch:+.1f}%)"))
        L.append(f"| {g} | {p} | " + " | ".join(cells) + " |")
    states = point_states(recs, [n for n, _, _ in runs])
    if len(runs) > 1 and states:
        L += ["", "Wet fraction and breaking fraction (QB) at each output point over the variants "
              "(a point that dries in some variants, or sits in the breaker zone where its Hs follows "
              "the water depth, is a misleading station: report it with care).", "",
              "| grid | point | wet | Hs min-max (m) | depth min-max (m) | QB max | flags |",
              "|---|---|---|---|---|---|---|"]
        for st in states:
            hsr = "-" if st.get("hs_min") is None else f"{st['hs_min']:.2f}-{st['hs_max']:.2f}"
            dr = "-" if st.get("depth_min") is None else f"{st['depth_min']:.2f}-{st['depth_max']:.2f}"
            L.append(f"| {st['grid']} | {st['point']} | {st['wet']}/{st['variants']} | {hsr} | {dr} | "
                     f"{_f(st.get('qb_max'), 2) or '-'} | {', '.join(st['flags']) or '-'} |")
    (out / "sweep.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    summary = {"parameters": params, "variants": [{"name": n, "values": v, "status": r["status"]} for n, v, r in runs],
               "points": recs, "point_states": states}
    (out / "sweep.json").write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8")
    return summary


def point_states(recs: list[dict], variants: list[str], qb_surf: float = 0.05,
                 pump_corr: float = 0.7, pump_min_range: float = 0.10) -> list[dict]:
    """Per grid/point over the sweep variants: wet count, Hs and depth range, highest QB and
    flags ``dries`` (no Hs in some variants), ``surf_zone`` (QB >= qb_surf) and ``pumping``
    (in the breaker zone and Hs follows depth). Same thresholds as swancheck's points check."""
    import numpy as np
    keys: dict = {}
    for r in recs:
        keys.setdefault((r["grid"], r["point"]), {})[r["variant"]] = r
    out = []
    for (g, p), by in keys.items():
        rows = [by.get(v) for v in variants]
        wet = [r for r in rows if r is not None and r.get("hs") is not None]
        st = {"grid": g, "point": p, "variants": len(variants), "wet": len(wet), "flags": []}
        if wet:
            hs = [r["hs"] for r in wet]
            st |= {"hs_min": min(hs), "hs_max": max(hs)}
        deps = [r["depth"] for r in rows if r is not None and r.get("depth") is not None]
        if deps:
            st |= {"depth_min": min(deps), "depth_max": max(deps)}
        qbs = [r["qb"] for r in wet if r.get("qb") is not None]
        if qbs:
            st["qb_max"] = max(qbs)
        if len(wet) < len(variants):
            st["flags"].append("dries")
        if st.get("qb_max", 0.0) >= qb_surf:
            st["flags"].append("surf_zone")
            pairs = [(r["hs"], r["depth"]) for r in wet if r.get("depth") is not None]
            if len(pairs) >= 3:
                h, d = np.array(pairs, float).T
                if np.ptp(d) >= pump_min_range and np.std(h) > 0:
                    c = float(np.corrcoef(h, d)[0, 1])
                    st["hs_depth_corr"] = round(c, 3)
                    if c >= pump_corr:
                        st["flags"].append("pumping")
        out.append(st)
    return out


def run_sweep(base, set_args: list[str], out, zip_: bool = False, jobs: int = 1, threads: int | None = None,
              timeout: float = 21600, redo: bool = False, plot: bool = True, dry_run: bool = False,
              log=print) -> dict:
    sets = [parse_set(s) for s in set_args]
    rows = write_variants(base, sets, out, zip_)
    log(f"sweep: {len(rows)} variants in {Path(out) / 'variants'}")
    if dry_run:
        return {"variants": [{"name": n, "file": str(p), "values": v} for n, p, v in rows]}
    from .batch import run_batch
    run_batch([str(p) for _, p, _ in rows], out, jobs=jobs, threads=threads, timeout=timeout,
              redo=redo, plot=plot, log=log)
    return compare(out, rows)
