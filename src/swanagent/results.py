"""One tidy results file per run: every output table of every grid in one long table.

  swanagent results RUNDIR [--format csv|parquet]    (re)build it for a finished run

After ``swanagent request`` (and ``batch``, ``sweep``, ``run``, ``swn``) the run folder gets

  results.parquet   when pyarrow is installed (the metadata below is stored inside it), or
  results.csv       otherwise, with
  results_meta.json the metadata: run, status, coordinates, direction convention, units,
                    grids (folder, parent, status, files), zones, and the column list.

One row per output location and time: ``grid`` (the run or nest name), ``kind`` (point,
transect, map), ``location`` (SWAN set name: PTS, a transect, MAP or COMPGRID), ``name``
(point name; empty for transects and maps), ``time`` (UTC, ``YYYY-MM-DD HH:MM``; empty for
stationary runs), then the SWAN quantities in lower case (``xp``, ``yp``, ``dist``, ``dep``,
``hs``, ``tps``, ``rtp``, ``tm01``, ``dir``, ``pdir``, ``dspr``, ``wind_x``, ``watlev`` ...).
Dry points and SWAN exception values are empty (NaN).

Load it in one line: ``swanagent.results.load(RUNDIR)`` (a pandas DataFrame), or
``pandas.read_parquet`` / ``read_csv`` on the file.
"""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import numpy as np

from swancheck import parsers as P

FORMAT = "swanagent-results/1"
FIXED = ["grid", "kind", "location", "name", "time"]
KINDS = {"POIN": "point", "CURV": "transect", "FRAM": "map"}
UNITS = {"xp": "m or deg lon", "yp": "m or deg lat", "dist": "m or deg", "dep": "m", "watlev": "m",
         "setup": "m", "botlev": "m", "hs": "m", "hswe": "m", "hsig": "m", "tps": "s", "rtp": "s",
         "tm01": "s", "tm02": "s", "tmm10": "s", "per": "s", "rper": "s", "dir": "deg", "pdir": "deg",
         "tdir": "deg", "dspr": "deg", "wind_x": "m/s", "wind_y": "m/s", "vel_x": "m/s", "vel_y": "m/s",
         "wlen": "m", "transp_x": "m3/s", "transp_y": "m3/s", "ubot": "m/s", "urms": "m/s", "steepness": "-",
         "qb": "-", "dissurf": "m2/s"}


def _time_text(v) -> str:
    from .summary import swan_time_text
    try:
        return swan_time_text(v) or ""
    except (TypeError, ValueError):
        return ""


def _names(folder: Path, sname: str, n: int) -> list[str]:
    p = folder / f"{sname}.names"
    if p.exists():
        names = [ln.strip() for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if n in (0, len(names)):              # 0: the number of points is not known yet
            return names
    return [f"{sname}#{i + 1}" for i in range(n)]


def _n_points(info: dict) -> int | None:
    args = info.get("args") or []
    nums = []
    for a in args:
        try:
            nums.append(float(a))
        except (TypeError, ValueError):
            return None                       # POINTS 'X' FILE '...': count from the names file
    return len(nums) // 2 or None


def _grids(rundir: Path) -> list[tuple[Path, dict]]:
    """(folder, outcome) of the run and its nests, coarse first; spin-up folders skipped."""
    out = []
    for oc in sorted(rundir.rglob("outcome.json"), key=lambda p: (len(p.parts), str(p))):
        if "spinup" in oc.relative_to(rundir).parts:
            continue
        try:
            out.append((oc.parent, json.loads(oc.read_text(encoding="utf-8"))))
        except (OSError, ValueError):
            continue
    return out


def _parent_map(top: dict) -> dict:
    par = {}

    def walk(d):
        for n in d.get("nests") or []:
            par[n.get("name")] = d.get("name")
            walk(n)
    walk(top)
    return par


def collect(rundir: str | Path, kinds: tuple[str, ...] | None = None) -> tuple[list[dict], dict]:
    """Rows (one dict per location and time) and metadata of a finished run folder. ``kinds``
    reads only those tables, e.g. ``("point", "transect")`` to leave out large maps."""
    rundir = Path(rundir)
    grids = _grids(rundir)
    if not grids:
        raise FileNotFoundError(f"{rundir}: no outcome.json (not a finished swanagent run)")
    top = grids[0][1]
    parents = _parent_map(top)
    rows: list[dict] = []
    meta_grids = []
    zones = {}
    for folder, oc in grids:
        name = oc.get("name") or folder.name
        swn_p = folder / f"{name}.swn"
        if not swn_p.exists():
            cand = sorted(folder.glob("*.swn"))
            swn_p = cand[0] if cand else None
        files = []
        if swn_p is not None:
            swn = P.parse_swn(swn_p)
            for t in swn.tables:
                if not t.fname or not (folder / t.fname).exists():
                    continue
                info = swn.points.get(t.sname, {})
                kind = KINDS.get(str(info.get("type", ""))[:4].upper(), "map")
                if kinds is not None and kind not in kinds:
                    continue
                try:
                    tab = P.parse_table(folder / t.fname, None if t.header else P.expand_quantities(t.quantities))
                except Exception:  # noqa: BLE001
                    continue
                cols = [c.lower() for c in tab.columns]
                ti = cols.index("time") if "time" in cols else None
                npts = None
                names: list[str] = []
                if kind == "point":
                    npts = _n_points(info)
                    if npts is None:
                        npts = len(_names(folder, t.sname, 0)) or None
                    nrow = tab.data.shape[0]
                    if not npts or nrow % npts:
                        npts = nrow
                    names = _names(folder, t.sname, npts)
                for i, r in enumerate(tab.data):
                    row = {"grid": name, "kind": kind, "location": t.sname,
                           "name": names[i % npts] if kind == "point" else "",
                           "time": _time_text(r[ti]) if ti is not None else ""}
                    for c, v in zip(cols, r):
                        if c == "time":
                            continue
                        row[c] = None if (v is None or (isinstance(v, float) and math.isnan(v))) else float(v)
                    rows.append(row)
                files.append(t.fname)
        zp = folder / "zones.json"
        if zp.exists():
            try:
                zones[name] = json.loads(zp.read_text(encoding="utf-8"))
            except ValueError:
                pass
        meta_grids.append({"name": name, "folder": str(folder.relative_to(rundir)) or ".",
                           "parent": parents.get(name), "status": oc.get("status"), "tables": files})
    qcols = []
    for r in rows:
        for c in r:
            if c not in FIXED and c not in qcols:
                qcols.append(c)
    meta = {"format": FORMAT, "run": top.get("name"), "status": top.get("status"),
            "coordinates": top.get("coordinates", "cartesian"),
            "direction_convention": ("nautical: coming from, clockwise from north"
                                     if top.get("convention") == "nautical"
                                     else "cartesian: going to, counter-clockwise from the x-axis"),
            "time": "UTC, YYYY-MM-DD HH:MM; empty for stationary runs",
            "columns": FIXED + qcols, "units": {c: UNITS[c] for c in qcols if c in UNITS},
            "grids": meta_grids, "zones": zones, "rows": len(rows)}
    return rows, meta


def write(rundir: str | Path, fmt: str = "auto") -> Path:
    """Write the tidy results file into the run folder; returns its path."""
    rundir = Path(rundir)
    rows, meta = collect(rundir)
    cols = meta["columns"]
    for old in ("results.csv", "results.parquet"):
        (rundir / old).unlink(missing_ok=True)
    if fmt == "auto":
        try:
            import pyarrow  # noqa: F401
            fmt = "parquet"
        except ImportError:
            fmt = "csv"
    if fmt == "parquet":
        import pyarrow as pa
        import pyarrow.parquet as pq
        arrays = {}
        for c in cols:
            vals = [r.get(c) for r in rows]
            arrays[c] = pa.array(vals, type=pa.string() if c in FIXED else pa.float64())
        table = pa.table(arrays).replace_schema_metadata({"swanagent": json.dumps(meta)})
        path = rundir / "results.parquet"
        pq.write_table(table, path)
    elif fmt == "csv":
        path = rundir / "results.csv"
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(cols)
            for r in rows:
                # floats unrounded: 6 significant figures move a UTM northing by metres
                w.writerow(["" if r.get(c) is None else r[c] for c in cols])
    else:
        raise ValueError(f"format {fmt!r}: use csv, parquet or auto")
    meta["file"] = path.name
    (rundir / "results_meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return path


def load(rundir: str | Path):
    """The run's tidy results as a pandas DataFrame (``df.attrs['meta']`` holds the metadata)."""
    import pandas as pd
    rundir = Path(rundir)
    if (rundir / "results.parquet").exists():
        df = pd.read_parquet(rundir / "results.parquet")
    elif (rundir / "results.csv").exists():
        df = pd.read_csv(rundir / "results.csv", dtype={c: str for c in FIXED}, keep_default_na=False)
        for c in df.columns:
            if c not in FIXED:
                df[c] = pd.to_numeric(df[c].replace("", np.nan))
    else:
        write(rundir)
        return load(rundir)
    mp = rundir / "results_meta.json"
    if mp.exists():
        df.attrs["meta"] = json.loads(mp.read_text(encoding="utf-8"))
    return df
