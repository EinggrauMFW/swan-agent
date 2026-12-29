"""Capture curves, point spectra and record-based WEC yield. No optional dependencies."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np
import yaml

from . import energy as en
from .names import unsafe_name
from .standards import standards_meta


def load_capture_curve(path):
    """YAML arrays or long-form CSV. Internally use increasing Hz and periodic degrees."""
    path = Path(path)
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
        if not rows:
            raise ValueError("empty capture curve")
        data = {k: [r[k] for r in rows] for k in rows[0]}
    else:
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("expected a capture curve mapping")

    def one(a, b):
        if (a in data) == (b in data):
            raise ValueError(f"provide exactly one of {a} and {b}")
        return a if a in data else b

    key = one("freqs_hz", "periods_s")
    value = one("capture_width_m", "p_abs_per_a2_w")
    f = np.asarray(data[key], float)
    v = np.asarray(data[value], float)
    if f.ndim != 1 or not np.all(np.isfinite(f) & (f > 0)):
        raise ValueError("frequencies or periods must be positive and finite")
    if key == "periods_s":
        f = 1 / f
    if not np.all(np.isfinite(v) & (v >= 0)):
        raise ValueError("responses must be finite and nonnegative")
    d = np.asarray(data.get("relative_dirs_deg", []), float)
    if d.ndim != 1 or not np.isfinite(d).all():
        raise ValueError("invalid relative_dirs_deg")
    if d.size and path.suffix.lower() == ".csv":
        # Each frequency/direction pair occurs once, in any row order.
        f, i = np.unique(f, return_inverse=True)
        d, j = np.unique(d, return_inverse=True)
        grid = np.full((len(f), len(d)), np.nan)
        grid[i, j] = v
        if v.size != grid.size or np.isnan(grid).any():
            raise ValueError("CSV must contain each frequency/direction pair once")
        v = grid
    if f.size < 2 or np.unique(f).size != f.size:
        raise ValueError("need at least two distinct frequencies with no duplicates")
    if v.shape != ((f.size, d.size) if d.size else f.shape):
        raise ValueError("response shape must match frequency and direction axes")
    if d.size:
        d = d % 360
        if np.unique(d).size != d.size:
            raise ValueError("duplicate directions modulo 360")
        v = v[:, np.argsort(d)]
        d = np.sort(d)
    limit = float(data.get("kl_limit", 1))
    if not np.isfinite(limit) or limit <= 0:
        raise ValueError("kl_limit must be finite and positive")
    return dict(freq=np.sort(f), dirs=d, values=v[np.argsort(f)], width=value == "capture_width_m",
                name=data.get("name", path.stem), source=data.get("source", path.name),
                archetype=str(data.get("archetype", "heave")).lower(), limit=limit, declared_limit="kl_limit" in data)


def response(curve, f, depth, dirs=None, axis=None):
    """Absorbed watts per amplitude squared. Interpolate in Hz, zero outside the measured band."""
    x, v, angles = curve["freq"], curve["values"], curve["dirs"]
    if angles.size:
        if dirs is None:
            raise ValueError("a directional curve needs SPEC2D")
        at_f = np.stack([np.interp(f, x, col, left=0, right=0) for col in v.T], axis=1)
        rel = np.asarray(dirs) - (axis or 0.)
        p = np.array([np.interp(rel, angles, row, period=360) for row in at_f])
    else:
        p = np.interp(f, x, v, left=0, right=0)
        if dirs is not None:
            p = p[:, None]
        if axis is not None:
            if dirs is None:
                raise ValueError("--axis-deg needs SPEC2D, directional spread is unknown for SPEC1D")
            p = p * np.cos(np.deg2rad(np.asarray(dirs) - axis)) ** 2
    if curve["width"]:
        factor = .5 * en.RHO * en.G * en.group_velocity(1 / f, depth)
        p = p * (factor[:, None] if dirs is not None else factor)
    return p


def absorbed_kw(curve, freq, density, depth=None, dirs=None, axis=None):
    """Integrate stationary variance density per Hz (and per degree for SPEC2D)."""
    f, e = np.asarray(freq, float), np.asarray(density, float)
    if f.ndim != 1 or f.size < 2 or not np.all(np.isfinite(f) & (f > 0)) or np.any(np.diff(f) <= 0):
        raise ValueError("expected increasing positive AFREQ")
    if e.shape != ((f.size, len(dirs)) if dirs is not None else f.shape) or not np.all(np.isfinite(e) & (e >= 0)):
        raise ValueError("invalid variance density")
    p = response(curve, f, depth, dirs, axis)
    if dirs is not None:
        d = np.sort(np.asarray(dirs) % 360)
        gaps = np.diff(np.r_[d, d[0] + 360])
        if not np.allclose(gaps, gaps[0], atol=.01):
            raise ValueError("expected uniformly spaced full-circle NDIR bins")
        e = (p * e).sum(axis=1) * (360 / len(d))
    else:
        e = p * e
    return float(.002 * np.trapezoid(e, f))


def _spectra(folder, source):
    """Resolve SPECOUT point sets within the grid selected by maps."""
    from swancheck.parsers import parse_swn
    if source:
        grid = source["grid"]
        if unsafe_name(grid):
            raise ValueError("invalid SWAN grid folder name")
        grids = [folder if grid == "main" else folder / grid]
    else:
        grids = sorted({p.parent for p in folder.rglob("*.spc")})
    for grid in grids:
        decks = sorted(grid.glob("*.swn"))
        if decks:
            deck = parse_swn(decks[0])
            for cmd in deck.specs:
                if source and cmd.sname != source["set"]:
                    continue
                if deck.points.get(cmd.sname, {}).get("type", "POIN") != "POIN":
                    continue
                path = grid / cmd.fname
                if path.suffix.lower() == ".spc" and path.is_file():
                    yield path, grid / f"{cmd.sname}.names"
        else:
            # Legacy standalone spectra have no deck. Never apply PTS names to unrelated sets.
            files = sorted(grid.glob("*.spc"))
            for path in files:
                names = "PTS" if len(files) == 1 or path.stem.lower().endswith("_pts") else path.stem
                yield path, grid / f"{names}.names"


def point_spectrum(folder, name, xy, source=None):
    """Match by point set and name, then by coordinates at SWAN table precision."""
    from swan_runner import parse_spec
    from .convert import _print_error
    matches = []
    if source:
        xy = source["xy"]
    for path, names_file in _spectra(folder, source):
        names = names_file.read_text(encoding="utf-8").splitlines() if names_file.exists() else []
        if names and name not in names:
            continue
        spec = parse_spec(path)
        loc = np.asarray(spec["locations"])
        if names:
            if len(names) != len(loc):
                raise ValueError(f"{path}: point count differs from {names_file.name}")
            ids = [j for j, n in enumerate(names) if n == name]
        elif xy is not None:
            spherical = source["spherical"] if source else any(
                line.strip().upper().startswith("LONLAT") for line in path.read_text(encoding="utf-8").splitlines())
            tol = [_print_error(np.asarray([v]), spherical) for v in xy]
            ids = np.flatnonzero((np.abs(loc - xy) <= tol).all(axis=1))
        else:
            ids = [0] if len(loc) == 1 else []
        matches.extend((path, spec, j) for j in ids)
    if len(matches) != 1:
        raise ValueError(f"{folder}: expected one spectrum for {name}, found {len(matches)}")
    path, spec, j = matches[0]
    if spec["freq_type"] != "AFREQ" or len(spec["spectra"]) != 1:
        raise ValueError(f"{path}: need one stationary AFREQ spectrum")
    q = spec["quantities"][0]
    if q["name"].lower() != "vadens":
        raise ValueError(f"{path}: expected variance density")
    block = spec["spectra"][0][j]
    if block is None:
        raise ValueError(f"{path}: NODATA for wet point {name}")
    dirs = spec["dirs"] or None
    frame = spec.get("dir_type")
    if dirs and frame is None:  # compatible with runners before #162
        frame = next((line.split()[0].upper() for line in path.read_text(encoding="utf-8").splitlines()
                      if line.strip().upper().startswith(("NDIR", "CDIR"))), None)
    if dirs and frame == "CDIR":
        raise ValueError(f"{path}: use nautical NDIR, not CDIR")
    density = np.asarray(block["density" if dirs else q["name"]], float)
    # SWAN 41.51 writes the VaDens exception below the low-frequency cutoff.
    # Match energy.spectrum_power there, but reject a completely missing wet spectrum.
    missing = density == q["exception"]
    if missing.all() and q["exception"] < 0:
        raise ValueError(f"{path}: no variance densities for {name}")
    return spec["freq"], np.where(missing, 0., density), dirs


def _reference(curve, table, depth, axis, electrical):
    """Tabulate on-axis JONSWAP at occurrence centres, normalising both m0 and Te."""
    from swancheck.coastal import jonswap
    he, te = (np.asarray(table[k], float) for k in ("hs_edges", "te_edges"))
    h, t = (he[1:] + he[:-1]) / 2, (te[1:] + te[:-1]) / 2
    x = np.geomspace(.15, 60, 3000)
    shape = jonswap(x, 1., gamma=3.3)
    shape /= np.trapezoid(shape, x)
    ratio = np.trapezoid(shape / x, x)
    # x = f * Tp. Integrate in x so the shape has unit variance at every period.
    unit = []
    for period in t:
        p = response(curve, x * ratio / period, depth, [axis or 0.], axis)
        unit.append(.002 * np.trapezoid(shape * p[:, 0], x))
    power = electrical((h[:, None] / 4) ** 2 * unit, h[:, None])
    return dict(name=curve["name"], source="JONSWAP gamma=3.3, aligned waves",
                hs_centres=h.tolist(), te_centres=t.tolist(), power_kw=power.tolist())


def _states(root, point, record, curve, depth, axis, active):
    meta = json.loads((root / "states.json").read_text(encoding="utf-8"))
    states = meta["states"]
    legacy = "assign" not in record or "p_off" not in record
    if not legacy:
        ids, offshore = record["assign"], record["p_off"]
    else:
        with np.load(root / "states.npz") as source:
            if not np.array_equal(source["time"], record["time"]):
                raise ValueError("states.npz and point record times differ")
            ids, offshore = source["assign"], source["p"]
    if ids.shape != active.shape or offshore.shape != active.shape or ids.dtype.kind not in "iu":
        raise ValueError("invalid state assignments or offshore power")
    if np.any((ids < 0) | (ids >= len(states))):
        raise ValueError("invalid state index")
    if "ran" in record and not np.all(record["ran"][ids[active]]):
        raise ValueError("rerun maps to store reassigned missing states")
    for key in ("hs", "te", "dir"):
        if "state_" + key in record and not np.allclose(record["state_" + key], [s[key] for s in states]):
            raise ValueError("state definitions differ from transfer.npz")
    if not np.all(np.isfinite(offshore[active]) & (offshore[active] >= 0)):
        raise ValueError("invalid offshore power")
    scale = np.zeros(len(states))
    details = []
    for k in np.unique(ids[active]):
        s = states[k]
        if unsafe_name(s["name"]):
            raise ValueError("invalid SWAN state folder name")
        folder = root / "out" / s["name"]
        if not folder.is_dir():
            folder = root / s["name"]
        outcome = folder / "outcome.json"
        if outcome.exists() and json.loads(outcome.read_text(encoding="utf-8"))["status"] not in ("PASS", "WARN"):
            raise ValueError(f"{folder}: failed SWAN run")
        if not np.isfinite(s["p_off"]) or s["p_off"] <= 0:
            raise ValueError("state offshore power must be positive")
        source = point.get("spectrum_sources", {}).get(s["name"])
        f, e, d = point_spectrum(folder, point["site"], point.get("xy"), source)
        absorbed = absorbed_kw(curve, f, e, depth, d, axis)
        scale[k] = absorbed / s["p_off"]
        details.append(dict(name=s["name"], mechanical_kw=absorbed))
    result = np.zeros(len(active))
    result[active] = scale[ids[active]] * offshore[active]
    return result, details


def read_record(path, transfer=None):
    """A transferred NPZ or a CSV with time, hs, te and optional dry (0/1)."""
    path = Path(path)
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
        data = {"time": [r["time"] for r in rows],
                "dry": [bool(int(r.get("dry", 0))) for r in rows]}
        for key in ("hs", "te"):
            data[key] = np.array([float(r[key] or "nan") for r in rows])
    else:
        with np.load(path) as z:
            data = dict(z)
    t = np.asarray(data["time"], "datetime64[s]")
    h, te = (np.asarray(data[k], float) for k in ("hs", "te"))
    dry = np.asarray(data.get("dry", np.zeros(t.size)), bool)
    if t.ndim != 1 or not t.size or any(v.shape != t.shape for v in (h, te, dry)):
        raise ValueError("record needs matching time, hs, te and optional dry vectors")
    if np.isnat(t).any() or np.any(np.diff(t).astype(float) <= 0):
        raise ValueError("record timestamps must increase strictly")
    if t.size > 2 and not np.all(np.diff(t) == t[1] - t[0]):
        raise ValueError("record requires a regular UTC time step")
    if transfer is not None and path.suffix.lower() == ".csv" and Path(transfer).is_file():
        with np.load(transfer) as saved:
            if not np.array_equal(saved["time"], t):
                raise ValueError("CSV and transfer.npz times differ; supply NPZ with assign and p_off")
            for key in ("assign", "p_off", "ran", "state_hs", "state_te", "state_dir"):
                if key in saved:
                    data[key] = saved[key]
            if ("assign" in data) != ("p_off" in data):
                raise ValueError("incomplete transfer assignments; rerun maps")
    valid = ~dry & np.isfinite(h) & ((h == 0) | ((h > 0) & np.isfinite(te) & (te > 0)))
    if not valid.any():
        raise ValueError("record has no valid wet hours")
    data.update(time=t, hs=h, te=te, valid=valid)
    return data


def _weights(record):
    """Give each observed month its share of a 365.25-day year across all valid samples."""
    months = en._months(record["time"][record["valid"]]) - 1
    days = np.array([31, 28.25, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31])
    weights = days[months] / np.bincount(months)[months]
    return weights / weights.sum()


def record_yield(record, power_kw, availability):
    """Net monthly contributions and annualised full-year means on the same basis as analyse."""
    t, valid = record["time"], record["valid"]
    step = float(np.median(np.diff(t).astype(float))) / 3600 if t.size > 1 else 1.
    t = t[valid]
    p = power_kw[valid] * availability
    year, month = en._years(t), en._months(t)
    factor = en.HOURS_PER_YEAR / 1000
    annual = {str(y): float(p[year == y].mean() * factor) for y in np.unique(year)
              if (year == y).sum() * step >= .9 * en.HOURS_PER_YEAR}
    weights = _weights(record)
    weighted = p * weights
    monthly = {m: float(weighted[month == j].sum() * factor) for j, m in enumerate(en.MONTHS, 1)}
    return dict(annual_aep_mwh=annual, monthly_aep_mwh=monthly,
                missing_months=[m for j, m in enumerate(en.MONTHS, 1) if j not in month],
                interannual=en.interannual_yield(list(annual.values())),
                valid_hours=float(len(t) * step), excluded_hours=float((~valid).sum() * step))


def matrix_record_yield(record, table, pm, availability):
    """Apply the same occurrence bins and nearest-centre lookup used for bulk matrix AEP."""
    matrix = en._matrix_on_bins(table, pm["power_kw"], pm.get("hs_centres"), pm.get("te_centres"))
    active = record["valid"] & (record["hs"] > 0)
    indices = []
    for k in ("hs", "te"):
        edges = np.asarray(table[k + "_edges"])
        v = record[k]
        active &= (v >= edges[0]) & (v <= edges[-1])
        indices.append(np.minimum(np.searchsorted(edges, v, side="right") - 1, len(edges) - 2))
    p = np.zeros(len(active))
    p[active] = matrix[indices[0][active], indices[1][active]]
    stats = record_yield(record, p, availability)
    valid = record["valid"]
    weights = _weights(record)
    stats["gross_aep_mwh"] = float(np.average(p[valid], weights=weights)) * en.HOURS_PER_YEAR / 1000
    stats["operating_hours_per_yr"] = float(np.average(p[valid] > 0, weights=weights)) * en.HOURS_PER_YEAR
    return stats


def spectral_yield(point, record, states_dir, curve, *, axis_deg=None, pto_eff=1., availability=1.,
                   rated_kw=None, cut_in_hs=0., cut_out_hs=None, name=None):
    """Return a spectral assessment and the equivalent electrical reference matrix."""
    depth = point.get("depth_m")
    if depth is not None and (not np.isfinite(depth) or depth <= 0):
        raise ValueError("depth_m must be positive")
    if not (0 <= availability <= 1 and 0 <= pto_eff <= 1):
        raise ValueError("availability and PTO efficiency must be in [0, 1]")
    if rated_kw is not None and not (np.isfinite(rated_kw) and rated_kw > 0):
        raise ValueError("rated power must be finite and positive")
    if axis_deg is not None and not np.isfinite(axis_deg):
        raise ValueError("axis must be finite")
    if not np.isfinite(cut_in_hs) or cut_in_hs < 0 or (cut_out_hs is not None and
                                                       not (np.isfinite(cut_out_hs) and cut_out_hs > cut_in_hs)):
        raise ValueError("invalid Hs operating range")

    def electrical(mechanical, hs):
        on = (hs >= cut_in_hs) & (hs > 0)
        if cut_out_hs is not None:
            on &= hs < cut_out_hs
        return np.where(on, np.minimum(mechanical * pto_eff, rated_kw or np.inf), 0.)

    warnings = []
    defaults = ["gamma=3.3 (reference JONSWAP)", "saturation_model=linear_clip"]
    heave = curve["archetype"] in ("heave", "axisymmetric", "point_absorber")
    if not curve["declared_limit"] and not curve["dirs"].size and axis_deg is None and heave:
        defaults.append("kl_limit=1 (axisymmetric heave screening)")
    if axis_deg is not None and not curve["dirs"].size:
        defaults.append("directional projection exponent=2")
        warnings.append("Bilateral cos^2 projection has 180-degree symmetry. Rear waves receive full "
                        "on-axis response. Supply a directional curve for one-sided devices.")
    if depth is None:
        defaults.append("depth=deep water")
    if axis_deg is None:
        defaults.append("axis_deg=0 (directional curve)" if curve["dirs"].size else "axis_deg=None (omnidirectional)")
        if curve["dirs"].size:
            axis_deg = 0.
    if pto_eff == 1:
        defaults.append("pto_eff=1")
    if availability == 1:
        defaults.append("availability=1")
    if rated_kw is None:
        defaults.append("rated_kw=None (no clipping or capacity factor)")
    if cut_in_hs == 0:
        defaults.append("cut_in_hs=0")
    if cut_out_hs is None:
        defaults.append("cut_out_hs=None")
    if curve["declared_limit"] or (not curve["dirs"].size and axis_deg is None and heave):
        f = curve["freq"]
        peak = np.max(curve["values"], axis=1) if curve["dirs"].size else curve["values"]
        width = peak if curve["width"] else peak / (.5 * en.RHO * en.G * en.group_velocity(1 / f, depth))
        kl = en.wavenumber(1 / f, depth) * width
        if np.any(kl > curve["limit"] * (1 + 1e-6)):
            warnings.append(f"Capture width exceeds {curve['archetype']} bound kL={curve['limit']:g} at {f[kl.argmax()]:g} Hz "
                            f"(maximum kL={kl.max():.4g}). Check units and device type.")
    h, valid = record["hs"], record["valid"]
    if not valid.all():
        warnings.append("Dry or missing samples excluded. Annualising wet hours can overstate whole-year output.")
    mech, states = _states(Path(states_dir), point, record, curve, depth, axis_deg, valid & (h > 0))
    p = electrical(mech, h)
    weights = _weights(record)
    gross_kw = float(np.average(p[valid], weights=weights))
    gross = gross_kw * en.HOURS_PER_YEAR / 1000
    net_kw = gross_kw * availability
    matrix = _reference(curve, point["occurrence"], depth, axis_deg, electrical)
    if rated_kw is not None:
        matrix["rated_power_kw"] = rated_kw
    # Compare both methods on the same hours, including an explicit --record override.
    ref = matrix_record_yield(record, point["occurrence"], matrix, 1.)["gross_aep_mwh"]
    if gross == 0:
        warnings.append("Matrix bias is undefined at zero spectral yield.")
    settings = dict(axis_deg=axis_deg, pto_eff=pto_eff, availability=availability, rated_kw=rated_kw,
                    cut_in_hs=cut_in_hs, cut_out_hs=cut_out_hs, gamma=3.3, saturation_model="linear_clip",
                    direction_model="periodic table" if curve["dirs"].size else
                    "cos^2" if axis_deg is not None else "omnidirectional")
    meta = standards_meta(workflow="wec_spectral_yield", standards=[], defaulted_inputs=defaults,
                          extrapolated=["Response set to zero outside supplied frequency band."],
                          caveats=["Stationary spectra scaled by offshore power. No array interactions or seasonal downtime.",
                                   "The reference uses aligned unimodal waves. Bias includes binning and heading effects.",
                                   *warnings])
    meta["settings"] = settings
    meta["settings"]["depth_m"] = depth
    meta["settings"]["frequency_band_hz"] = [float(curve["freq"][0]), float(curve["freq"][-1])]
    result = dict(device=name or curve["name"], capture_source=curve["source"], states=states,
                  rated_power_kw=rated_kw, availability=availability, gross_aep_mwh=gross,
                  net_aep_mwh=gross * availability, mean_power_kw=net_kw,
                  mean_mechanical_kw=float(np.average(mech[valid], weights=weights)), capacity_factor_pct=100 * net_kw / rated_kw if rated_kw else None,
                  operating_hours_per_yr=float(np.average(p[valid] > 0, weights=weights)) * en.HOURS_PER_YEAR,
                  matrix_net_aep_mwh=ref * availability,
                  spectral_vs_matrix_bias_pct=100 * (ref - gross) / gross if gross else None,
                  warnings=warnings, standards_meta=meta, **record_yield(record, p, availability))
    return result, matrix
