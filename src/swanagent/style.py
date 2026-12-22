"""Shared figure style, semantic palettes, validation, metadata, and sidecars.

This is the single module in swan-agent that names colours, colour maps, fonts,
and dpi. Every plotting routine in ``swanagent`` and ``scripts/`` calls:

    from swanagent import style
    plt = style.use(theme)
    fig, ax = style.figure("1col", aspect=0.8)
    cmap = style.cmap("hs")
    c = style.color("model")
    style.save(fig, out, meta=meta)

Theme precedence (highest first):
1. Explicit ``theme`` argument / ``--style NAME|path/to/theme.yaml``
2. Environment variable ``SWANAGENT_STYLE``
3. ``Figure style:`` line in ``project-context.md`` (in cwd or parent dirs)
4. Default ``swan``
"""
from __future__ import annotations

import copy
import datetime as _dt
import json
import math
import os
import re
import subprocess
import sys
import warnings
from pathlib import Path
from typing import Any

import numpy as np
import yaml

THEMES_DIR = Path(__file__).resolve().parent / "themes"
DEFAULT_THEME = "swan"
ENV_STYLE = "SWANAGENT_STYLE"
ENV_ALLOW_UNSAFE = "SWANAGENT_ALLOW_UNSAFE_PALETTE"

REQUIRED_CMAP_ROLES = (
    "hs",
    "period",
    "power",
    "depth",
    "spectrum",
    "occurrence",
    "difference",
    "direction",
    "probability",
)
SEQUENTIAL_ROLES = ("hs", "period", "power", "depth", "spectrum", "occurrence", "probability")
DIVERGING_ROLES = ("difference",)
CYCLIC_ROLES = ("direction",)

REQUIRED_COLOR_ROLES = ("land", "coast", "structure", "nest", "reference", "guessed")
VALIDATION_COLOR_INDEX = {"model": 0, "observed": 1, "analytic": 2, "offshore": 3}

BANNED_CMAPS = frozenset({
    "jet", "jet_r",
    "rainbow", "rainbow_r",
    "hsv", "hsv_r",
    "nipy_spectral", "nipy_spectral_r",
    "gist_ncar", "gist_ncar_r",
    "gist_rainbow", "gist_rainbow_r",
    "rdylgn", "rdylgn_r",
    "spectral", "spectral_r",
})

# Safe matplotlib fallbacks when optional cmocean is not installed
_CMOCEAN_FALLBACKS = {
    "thermal": "viridis",
    "haline": "cividis",
    "matter": "magma_r",
    "amp": "magma_r",
    "deep": "Blues",
    "tempo": "Blues",
    "balance": "RdBu_r",
    "phase": "twilight",
    "gray": "gray",
    "ice": "Blues_r",
    "dense": "Purples",
    "algae": "Greens",
    "solar": "inferno",
    "speed": "YlGn",
    "turbid": "YlOrBr",
    "curl": "PRGn",
    "delta": "BrBG",
    "tarn": "BrBG",
    "diff": "RdBu_r",
}

_LINE_STYLES = ("-", "--", "-.", ":", (0, (5, 1, 1, 1)), (0, (3, 1, 1, 1, 1, 1)), (0, (8, 2)), (0, (2, 1)))
_MARKERS = ("o", "s", "^", "D", "v", "P", "X", "*")

# Neutral UI helper shades (never used as data series)
_UI_COLORS = {
    "text": "#111111",
    "muted": "#555555",
    "white": "#ffffff",
    "black": "#000000",
    "light_fill": "#eeeeee",
    "border": "#cccccc",
}

# Active theme state for the current process
_ACTIVE_THEME: dict[str, Any] | None = None
_ACTIVE_ALLOW_UNSAFE: bool = False
_GIT_COMMIT_CACHE: str | None = None
_WARNED_CMOCEAN: bool = False
_WARNED_FONTS: set[str] = set()


class PaletteError(ValueError):
    """Raised when a theme fails colour-vision, contrast, or colormap checks."""


# ---------------------------------------------------------------------------
# Figure catalogue registry (docs/kb/figures.md and skills)
# ---------------------------------------------------------------------------
FIGURES: dict[str, dict[str, Any]] = {
    "A1": {"id": "A1", "file": "wave_rose_<pt>", "family": "statistics", "discipline": "metocean", "status": "E", "priority": "P1", "skill": "swan-wave-model", "inputs": ["era5_record", "swan_points"]},
    "A2": {"id": "A2", "file": "wind_rose_<pt>", "family": "statistics", "discipline": "metocean", "status": "E", "priority": "P1", "skill": "swan-wave-model", "inputs": ["era5_record"]},
    "A3": {"id": "A3", "file": "scatter_hs_tp", "family": "statistics", "discipline": "metocean", "status": "E", "priority": "P1", "skill": "swan-design-waves", "inputs": ["era5_record"]},
    "A4": {"id": "A4", "file": "env_contours_hs_tp", "family": "statistics", "discipline": "metocean", "status": "E", "priority": "P1", "skill": "swan-design-waves", "inputs": ["era5_record"]},
    "A5": {"id": "A5", "file": "monthly_hs_box", "family": "statistics", "discipline": "metocean", "status": "E", "priority": "P1", "skill": "swan-design-waves", "inputs": ["era5_record"]},
    "A7": {"id": "A7", "file": "return_levels_<pt>", "family": "statistics", "discipline": "metocean", "status": "E", "priority": "P1", "skill": "swan-design-waves", "inputs": ["extremes"]},
    "A10": {"id": "A10", "file": "exceedance", "family": "statistics", "discipline": "metocean", "status": "E", "priority": "P1", "skill": "swan-wave-energy", "inputs": ["era5_record"]},
    "A15": {"id": "A15", "file": "altimetry_scatter", "family": "validation", "discipline": "metocean", "status": "E", "priority": "P1", "skill": "swan-validate", "inputs": ["altimetry", "swan_maps"]},
    "B1": {"id": "B1", "file": "setup_domain", "family": "map", "discipline": "coastal", "status": "E", "priority": "P1", "skill": "swan-wave-model", "inputs": ["request", "bathymetry"]},
    "B2": {"id": "B2", "file": "hs_map_peak", "family": "map", "discipline": "coastal", "status": "E", "priority": "P1", "skill": "swan-wave-model", "inputs": ["swan_maps"]},
    "B2_max": {"id": "B2_max", "file": "hs_map_max", "family": "map", "discipline": "coastal", "status": "E", "priority": "P1", "skill": "swan-wave-model", "inputs": ["swan_maps"]},
    "B2_nested": {"id": "B2_nested", "file": "hs_map_nested", "family": "map", "discipline": "coastal", "status": "E", "priority": "P1", "skill": "swan-wave-model", "inputs": ["swan_maps"]},
    "B2_anim": {"id": "B2_anim", "file": "hs_animation", "family": "map", "discipline": "coastal", "status": "E", "priority": "P2", "skill": "swan-wave-model", "inputs": ["swan_maps"]},
    "B2_3d": {"id": "B2_3d", "file": "hs_3d", "family": "map", "discipline": "coastal", "status": "E", "priority": "P2", "skill": "swan-wave-model", "inputs": ["swan_maps", "bathymetry"]},
    "B3": {"id": "B3", "file": "tp_map", "family": "map", "discipline": "coastal", "status": "E", "priority": "P1", "skill": "swan-wave-model", "inputs": ["swan_maps"]},
    "B3_dir": {"id": "B3_dir", "file": "dir_map", "family": "map", "discipline": "coastal", "status": "E", "priority": "P1", "skill": "swan-wave-model", "inputs": ["swan_maps"]},
    "B4": {"id": "B4", "file": "hs_ratio_map", "family": "map", "discipline": "coastal", "status": "E", "priority": "P1", "skill": "swan-wave-model", "inputs": ["swan_maps"]},
    "B6": {"id": "B6", "file": "setup_map", "family": "map", "discipline": "coastal", "status": "E", "priority": "P2", "skill": "swan-wave-model", "inputs": ["swan_maps"]},
    "B7": {"id": "B7", "file": "transect_<n>", "family": "profile", "discipline": "coastal", "status": "E", "priority": "P1", "skill": "swan-wave-model", "inputs": ["swan_curves"]},
    "B8": {"id": "B8", "file": "timeseries", "family": "timeseries", "discipline": "coastal", "status": "E", "priority": "P1", "skill": "swan-wave-model", "inputs": ["swan_points"]},
    "B9": {"id": "B9", "file": "transfer_fit", "family": "statistics", "discipline": "coastal", "status": "E", "priority": "P1", "skill": "swan-design-waves", "inputs": ["design_waves"]},
    "B10": {"id": "B10", "file": "tide_dhs_maps", "family": "map", "discipline": "coastal", "status": "E", "priority": "P2", "skill": "swan-validate", "inputs": ["swan_maps"]},
    "C1": {"id": "C1", "file": "longshore_map", "family": "map", "discipline": "sediment", "status": "E", "priority": "P1", "skill": "swan-coastal-impact", "inputs": ["coastal_impact"]},
    "C2": {"id": "C2", "file": "longshore_profile", "family": "profile", "discipline": "sediment", "status": "E", "priority": "P1", "skill": "swan-coastal-impact", "inputs": ["coastal_impact"]},
    "C3": {"id": "C3", "file": "longshore_monthly", "family": "timeseries", "discipline": "sediment", "status": "E", "priority": "P1", "skill": "swan-coastal-impact", "inputs": ["coastal_impact"]},
    "D1": {"id": "D1", "file": "agitation_map", "family": "map", "discipline": "port", "status": "E", "priority": "P1", "skill": "swan-wave-model", "inputs": ["swan_maps"]},
    "D3": {"id": "D3", "file": "coastal_validation", "family": "validation", "discipline": "port", "status": "E", "priority": "P2", "skill": "swan-validate", "inputs": ["validate_coastal"]},
    "D4": {"id": "D4", "file": "berth_operability", "family": "statistics", "discipline": "port", "status": "E", "priority": "P1", "skill": "swan-operations", "inputs": ["operations"]},
    "D5": {"id": "D5", "file": "overtopping_<tag>", "family": "profile", "discipline": "port", "status": "E", "priority": "P1", "skill": "swan-coastal-impact", "inputs": ["overtopping"]},
    "D6": {"id": "D6", "file": "crest_design", "family": "profile", "discipline": "port", "status": "E", "priority": "P1", "skill": "swan-coastal-impact", "inputs": ["overtopping"]},
    "D10": {"id": "D10", "file": "obstacles_transmission", "family": "spectra", "discipline": "port", "status": "E", "priority": "P2", "skill": "swan-wave-model", "inputs": ["swan_obstacles"]},
    "E3": {"id": "E3", "file": "design_spectrum", "family": "spectra", "discipline": "offshore", "status": "E", "priority": "P1", "skill": "swan-design-waves", "inputs": ["design_waves"]},
    "E5": {"id": "E5", "file": "waiting_time", "family": "statistics", "discipline": "offshore", "status": "E", "priority": "P1", "skill": "swan-operations", "inputs": ["operations"]},
    "E5_win": {"id": "E5_win", "file": "window_lengths", "family": "statistics", "discipline": "offshore", "status": "E", "priority": "P1", "skill": "swan-operations", "inputs": ["operations"]},
    "E5_mon": {"id": "E5_mon", "file": "monthly_operability", "family": "timeseries", "discipline": "offshore", "status": "E", "priority": "P1", "skill": "swan-operations", "inputs": ["operations"]},
    "E6": {"id": "E6", "file": "operability_heatmap", "family": "statistics", "discipline": "offshore", "status": "E", "priority": "P1", "skill": "swan-operations", "inputs": ["operations"]},
    "F1": {"id": "F1", "file": "power_map_year_<tag>", "family": "map", "discipline": "energy", "status": "E", "priority": "P1", "skill": "swan-wave-energy", "inputs": ["wave_energy"]},
    "F2": {"id": "F2", "file": "power_map_seasons_<tag>", "family": "map", "discipline": "energy", "status": "E", "priority": "P1", "skill": "swan-wave-energy", "inputs": ["wave_energy"]},
    "F3": {"id": "F3", "file": "occurrence_hs_te", "family": "statistics", "discipline": "energy", "status": "E", "priority": "P1", "skill": "swan-wave-energy", "inputs": ["energy"]},
    "F4": {"id": "F4", "file": "monthly_power", "family": "timeseries", "discipline": "energy", "status": "E", "priority": "P1", "skill": "swan-wave-energy", "inputs": ["energy"]},
    "F5": {"id": "F5", "file": "exceedance", "family": "statistics", "discipline": "energy", "status": "E", "priority": "P1", "skill": "swan-wave-energy", "inputs": ["energy"]},
    "F6": {"id": "F6", "file": "power_rose", "family": "statistics", "discipline": "energy", "status": "E", "priority": "P1", "skill": "swan-wave-energy", "inputs": ["energy"]},
    "G1": {"id": "G1", "file": "altimetry_scatter", "family": "validation", "discipline": "validation", "status": "E", "priority": "P1", "skill": "swan-validate", "inputs": ["validate"]},
    "G2": {"id": "G2", "file": "qq_hs", "family": "validation", "discipline": "validation", "status": "E", "priority": "P1", "skill": "swan-validate", "inputs": ["validate"]},
    "G3": {"id": "G3", "file": "validation_timeseries", "family": "validation", "discipline": "validation", "status": "E", "priority": "P1", "skill": "swan-validate", "inputs": ["validate"]},
    "G5": {"id": "G5", "file": "altimetry_tracks", "family": "map", "discipline": "validation", "status": "E", "priority": "P1", "skill": "swan-validate", "inputs": ["validate"]},
    "G8": {"id": "G8", "file": "bench_analytic", "family": "validation", "discipline": "validation", "status": "E", "priority": "P1", "skill": "swan-validate", "inputs": ["bench"]},
    "H1": {"id": "H1", "file": "tide_timeseries", "family": "timeseries", "discipline": "water_levels", "status": "E", "priority": "P1", "skill": "swan-validate", "inputs": ["tide"]},
    "H2": {"id": "H2", "file": "still_water_level_return_levels", "family": "statistics", "discipline": "water_levels", "status": "E", "priority": "P1", "skill": "swan-design-waves", "inputs": ["extremes"]},
    "H4": {"id": "H4", "file": "twl_timeseries", "family": "timeseries", "discipline": "water_levels", "status": "E", "priority": "P1", "skill": "swan-coastal-impact", "inputs": ["overtopping", "water_levels"]},
    "H5": {"id": "H5", "file": "runup_<tag>", "family": "profile", "discipline": "water_levels", "status": "E", "priority": "P1", "skill": "swan-coastal-impact", "inputs": ["overtopping"]},
    "I2": {"id": "I2", "file": "<mesh>_mesh", "family": "map", "discipline": "qa", "status": "E", "priority": "P2", "skill": "swan-wave-model", "inputs": ["mesh"]},
    "I3": {"id": "I3", "file": "boundary_spectrum", "family": "spectra", "discipline": "qa", "status": "E", "priority": "P2", "skill": "swan-validate", "inputs": ["compare_spectra"]},
    "I4": {"id": "I4", "file": "<mesh>_mesh_diag", "family": "map", "discipline": "qa", "status": "E", "priority": "P2", "skill": "swan-wave-model", "inputs": ["mesh"]},
}


# ---------------------------------------------------------------------------
# Theme discovery, inheritance, and resolution
# ---------------------------------------------------------------------------
def list_themes() -> list[dict[str, str]]:
    """Return built-in theme names and descriptions."""
    out = []
    if not THEMES_DIR.exists():
        return out
    for p in sorted(THEMES_DIR.glob("*.yaml")):
        raw = yaml.safe_load(p.read_text(encoding="utf-8-sig")) or {}
        out.append({
            "name": str(raw.get("name", p.stem)),
            "description": str(raw.get("description", "")),
            "path": str(p),
        })
    return out


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _deep_merge(merged[k], v)
        else:
            merged[k] = copy.deepcopy(v)
    return merged


def _find_project_context_style(start_dir: Path | None = None) -> str | None:
    """Look for a ``Figure style:`` line in ``project-context.md`` (cwd or parents)."""
    cur = (start_dir or Path.cwd()).resolve()
    for folder in (cur, *cur.parents):
        cand = folder / "project-context.md"
        if cand.is_file():
            try:
                text = cand.read_text(encoding="utf-8-sig")
            except OSError:
                return None
            m = re.search(r"^\s*(?:-\s*)?Figure\s+style\s*:\s*(.+?)\s*$", text, re.IGNORECASE | re.MULTILINE)
            if m:
                val = m.group(1).strip().strip("`\"'")
                # Ignore template placeholders like "(theme name or path)"
                if val and not val.startswith("(") and val.lower() not in ("unknown", "none", "tbd"):
                    return val.split()[0]
            return None
    return None


def resolve_theme_name(theme: str | Path | dict[str, Any] | None = None) -> str | Path | dict[str, Any]:
    """Resolve theme according to precedence: arg > SWANAGENT_STYLE > project-context.md > swan."""
    if theme is not None:
        return theme
    env = os.environ.get(ENV_STYLE, "").strip()
    if env:
        return env
    ctx = _find_project_context_style()
    if ctx:
        return ctx
    return DEFAULT_THEME


def _load_raw_theme(ref: str | Path) -> tuple[dict[str, Any], Path | None]:
    p = Path(ref)
    if p.is_file():
        data = yaml.safe_load(p.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError(f"theme file {p} must contain a YAML mapping")
        return data, p.resolve()
    builtin = THEMES_DIR / f"{ref}.yaml"
    if builtin.is_file():
        data = yaml.safe_load(builtin.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError(f"built-in theme {builtin} must contain a YAML mapping")
        return data, builtin.resolve()
    names = ", ".join(t["name"] for t in list_themes())
    raise FileNotFoundError(f"unknown style {ref!r} (built-in themes: {names}; or pass a .yaml path)")


def load_theme(
    theme: str | Path | dict[str, Any] | None = None,
    *,
    _seen: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Load and merge a theme with its ``base`` theme (default ``swan``)."""
    ref = resolve_theme_name(theme)
    if isinstance(ref, dict):
        raw = copy.deepcopy(ref)
        src_path = None
    else:
        raw, src_path = _load_raw_theme(ref)

    name = str(raw.get("name") or (src_path.stem if src_path else "custom"))
    if name in _seen:
        raise ValueError(f"cyclic theme inheritance: {' -> '.join((*_seen, name))}")

    base_name = raw.get("base")
    if base_name is None and name != DEFAULT_THEME:
        base_name = DEFAULT_THEME

    if base_name:
        base_ref: str | Path = base_name
        if src_path is not None and not (THEMES_DIR / f"{base_name}.yaml").is_file():
            rel = src_path.parent / base_name
            if rel.is_file():
                base_ref = rel
        base = load_theme(base_ref, _seen=(*_seen, name))
        merged = _deep_merge(base, raw)
    else:
        merged = raw

    merged["name"] = name
    if src_path is not None:
        merged["_source"] = str(src_path)
    return merged


def show_theme(theme: str | Path | None = None) -> str:
    """Return a clean YAML representation of a resolved theme."""
    t = load_theme(theme)
    clean = {k: v for k, v in t.items() if not str(k).startswith("_")}
    return yaml.safe_dump(clean, sort_keys=False)


def get_theme(theme: str | Path | dict[str, Any] | None = None) -> dict[str, Any]:
    """Return the active theme (or load ``theme`` if explicitly given)."""
    if theme is not None:
        return load_theme(theme)
    if _ACTIVE_THEME is not None:
        return _ACTIVE_THEME
    return load_theme(None)


def is_user_theme(theme: dict[str, Any]) -> bool:
    src = theme.get("_source")
    if not src:
        return True
    try:
        return Path(src).resolve().parent != THEMES_DIR.resolve()
    except OSError:
        return True


# ---------------------------------------------------------------------------
# Colour math, CVD simulation, WCAG contrast, and colormap checks
# ---------------------------------------------------------------------------
def _hex_to_rgb(c: str) -> np.ndarray:
    s = str(c).strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6 or not re.fullmatch(r"[0-9a-fA-F]{6}", s):
        raise ValueError(f"invalid hex colour: {c!r}")
    return np.array([int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)], dtype=float) / 255.0


def _srgb_to_linear(rgb: np.ndarray) -> np.ndarray:
    rgb = np.asarray(rgb, dtype=float)
    return np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)


def _linear_to_srgb(lin: np.ndarray) -> np.ndarray:
    lin = np.clip(np.asarray(lin, dtype=float), 0.0, 1.0)
    return np.where(lin <= 0.0031308, 12.92 * lin, 1.055 * (lin ** (1.0 / 2.4)) - 0.055)


def _relative_luminance(rgb: np.ndarray) -> float:
    lin = _srgb_to_linear(rgb)
    return float(0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2])


def contrast_ratio(color_a: str, color_b: str) -> float:
    """WCAG 2.1 contrast ratio between two hex colours (1.0 to 21.0)."""
    la = _relative_luminance(_hex_to_rgb(color_a))
    lb = _relative_luminance(_hex_to_rgb(color_b))
    hi, lo = (la, lb) if la >= lb else (lb, la)
    return (hi + 0.05) / (lo + 0.05)


# Machado, Oliveira & Fernandes (2009) severity=100 linear-RGB matrices
_MACHADO_100 = {
    "deuteranomaly": np.array([
        [0.367322, 0.860646, -0.227968],
        [0.280085, 0.672501, 0.047413],
        [-0.011820, 0.042940, 0.968881],
    ]),
    "protanomaly": np.array([
        [0.152286, 1.052583, -0.204868],
        [0.114503, 0.786281, 0.099216],
        [-0.003882, -0.048116, 1.051998],
    ]),
    "tritanomaly": np.array([
        [1.255528, -0.076749, -0.178779],
        [-0.078411, 0.930809, 0.147602],
        [0.004733, 0.691367, 0.303900],
    ]),
}


def _simulate_cvd(rgbs: np.ndarray, cvd_type: str, severity: int = 100) -> np.ndarray:
    """Simulate colour-vision deficiency on sRGB array of shape (N, 3)."""
    rgbs = np.asarray(rgbs, dtype=float)
    try:
        from colorspacious import cspace_convert  # type: ignore

        sim = cspace_convert(
            rgbs,
            {"name": "sRGB1+CVD", "cvd_type": cvd_type, "severity": severity},
            "sRGB1",
        )
        return np.clip(np.asarray(sim, dtype=float), 0.0, 1.0)
    except ImportError:
        M = _MACHADO_100[cvd_type]
        lin = _srgb_to_linear(rgbs)
        sim_lin = lin @ M.T
        return _linear_to_srgb(sim_lin)


def _rgb_to_lab(rgbs: np.ndarray) -> np.ndarray:
    """Convert sRGB (N, 3) in [0, 1] to CIE L*a*b* (D65)."""
    lin = _srgb_to_linear(rgbs)
    X = 0.4124564 * lin[..., 0] + 0.3575761 * lin[..., 1] + 0.1804375 * lin[..., 2]
    Y = 0.2126729 * lin[..., 0] + 0.7151522 * lin[..., 1] + 0.0721750 * lin[..., 2]
    Z = 0.0193339 * lin[..., 0] + 0.1191920 * lin[..., 1] + 0.9503041 * lin[..., 2]
    xyz = np.stack([X / 0.95047, Y / 1.00000, Z / 1.08883], axis=-1)
    eps = 216.0 / 24389.0
    kap = 24389.0 / 27.0
    f = np.where(xyz > eps, np.cbrt(np.maximum(xyz, 0.0)), (kap * xyz + 16.0) / 116.0)
    L = 116.0 * f[..., 1] - 16.0
    a = 500.0 * (f[..., 0] - f[..., 1])
    b = 200.0 * (f[..., 1] - f[..., 2])
    return np.stack([L, a, b], axis=-1)


def ciede2000(lab1: np.ndarray, lab2: np.ndarray) -> float:
    """Exact CIEDE2000 perceptual colour difference between two CIE Lab triples."""
    L1, a1, b1 = float(lab1[0]), float(lab1[1]), float(lab1[2])
    L2, a2, b2 = float(lab2[0]), float(lab2[1]), float(lab2[2])

    C1 = math.hypot(a1, b1)
    C2 = math.hypot(a2, b2)
    C_bar = 0.5 * (C1 + C2)
    C_bar7 = C_bar ** 7
    G = 0.5 * (1.0 - math.sqrt(C_bar7 / (C_bar7 + 25.0 ** 7)))

    a1p = (1.0 + G) * a1
    a2p = (1.0 + G) * a2
    C1p = math.hypot(a1p, b1)
    C2p = math.hypot(a2p, b2)

    def _hp(ap: float, bp: float) -> float:
        if ap == 0.0 and bp == 0.0:
            return 0.0
        h = math.degrees(math.atan2(bp, ap))
        return h + 360.0 if h < 0.0 else h

    h1p = _hp(a1p, b1)
    h2p = _hp(a2p, b2)

    dLp = L2 - L1
    dCp = C2p - C1p
    if C1p * C2p == 0.0:
        dhp = 0.0
    else:
        dh = h2p - h1p
        if abs(dh) <= 180.0:
            dhp = dh
        elif dh > 180.0:
            dhp = dh - 360.0
        else:
            dhp = dh + 360.0
    dHp = 2.0 * math.sqrt(C1p * C2p) * math.sin(math.radians(dhp / 2.0))

    L_bar_p = 0.5 * (L1 + L2)
    C_bar_p = 0.5 * (C1p + C2p)
    if C1p * C2p == 0.0:
        h_bar_p = h1p + h2p
    else:
        if abs(h1p - h2p) <= 180.0:
            h_bar_p = 0.5 * (h1p + h2p)
        elif h1p + h2p < 360.0:
            h_bar_p = 0.5 * (h1p + h2p + 360.0)
        else:
            h_bar_p = 0.5 * (h1p + h2p - 360.0)

    T = (
        1.0
        - 0.17 * math.cos(math.radians(h_bar_p - 30.0))
        + 0.24 * math.cos(math.radians(2.0 * h_bar_p))
        + 0.32 * math.cos(math.radians(3.0 * h_bar_p + 6.0))
        - 0.20 * math.cos(math.radians(4.0 * h_bar_p - 63.0))
    )
    d_theta = 30.0 * math.exp(-(((h_bar_p - 275.0) / 25.0) ** 2))
    C_bar_p7 = C_bar_p ** 7
    R_C = 2.0 * math.sqrt(C_bar_p7 / (C_bar_p7 + 25.0 ** 7))
    Lm50 = (L_bar_p - 50.0) ** 2
    S_L = 1.0 + (0.015 * Lm50) / math.sqrt(20.0 + Lm50)
    S_C = 1.0 + 0.045 * C_bar_p
    S_H = 1.0 + 0.015 * C_bar_p * T
    R_T = -math.sin(math.radians(2.0 * d_theta)) * R_C

    return math.sqrt(
        (dLp / S_L) ** 2
        + (dCp / S_C) ** 2
        + (dHp / S_H) ** 2
        + R_T * (dCp / S_C) * (dHp / S_H)
    )


def _cmap_lightness(cmap_obj, n: int = 64) -> np.ndarray:
    """Return perceptual lightness J' (CAM02-UCS if colorspacious installed, else CIE L*)."""
    rgbs = np.asarray(cmap_obj(np.linspace(0.0, 1.0, n))[:, :3], dtype=float)
    try:
        from colorspacious import cspace_convert  # type: ignore

        return np.asarray(cspace_convert(rgbs, "sRGB1", "CAM02-UCS")[:, 0], dtype=float)
    except ImportError:
        return _rgb_to_lab(rgbs)[:, 0]


def _resolve_cmap_obj(name: str):
    """Resolve a colormap name (cmocean or matplotlib) to a matplotlib Colormap."""
    global _WARNED_CMOCEAN
    import matplotlib as mpl

    # 1. Try cmocean first if it looks like a cmocean map name (or explicit cmo.<name>)
    raw = str(name).strip()
    cmo_key = raw[4:] if raw.startswith("cmo.") else raw
    try:
        import cmocean  # type: ignore

        if hasattr(cmocean.cm, cmo_key):
            return getattr(cmocean.cm, cmo_key)
    except ImportError:
        if cmo_key in _CMOCEAN_FALLBACKS:
            fb = _CMOCEAN_FALLBACKS[cmo_key]
            if not _WARNED_CMOCEAN:
                warnings.warn(
                    f"cmocean is not installed; falling back to matplotlib colormaps (e.g. {cmo_key!r} -> {fb!r}). "
                    'Install with: pip install "swan-agent[plot]"',
                    RuntimeWarning,
                    stacklevel=3,
                )
                _WARNED_CMOCEAN = True
            return mpl.colormaps[fb]

    # 2. Try matplotlib registry directly
    try:
        return mpl.colormaps[raw]
    except KeyError:
        if cmo_key in _CMOCEAN_FALLBACKS:
            return mpl.colormaps[_CMOCEAN_FALLBACKS[cmo_key]]
        raise ValueError(f"unknown colormap {name!r}")


def check_theme(
    theme: str | Path | dict[str, Any] | None = None,
    *,
    n_series: int = 4,
    allow_unsafe: bool = False,
) -> dict[str, Any]:
    """Validate theme schema, CVD separation, contrast, colormaps, and greyscale.

    Returns a dict ``{"ok": bool, "errors": [...], "warnings": [...], "metrics": {...}}``.
    """
    t = load_theme(theme)
    errors: list[str] = []
    warns: list[str] = []
    metrics: dict[str, Any] = {"name": t.get("name", "custom")}

    # 1. Schema presence
    for key in ("font", "size_mm", "frame", "lines", "dpi", "formats", "background", "series", "cmaps", "colors"):
        if key not in t:
            errors.append(f"missing required theme key: {key!r}")
    if errors:
        return {"ok": False, "errors": errors, "warnings": warns, "metrics": metrics}

    series = list(t.get("series") or [])
    if len(series) < 4:
        errors.append(f"series must define at least 4 colours (got {len(series)})")
    bg = str(t.get("background", "#ffffff"))
    try:
        _hex_to_rgb(bg)
    except ValueError as e:
        errors.append(f"invalid background colour: {e}")

    # Validate colour roles
    colors = t.get("colors") or {}
    for role in REQUIRED_COLOR_ROLES:
        if role not in colors:
            errors.append(f"missing colors.{role}")
        else:
            try:
                _hex_to_rgb(colors[role])
            except ValueError as e:
                errors.append(f"invalid colors.{role}: {e}")

    # Validate series hex codes
    series_rgbs = []
    for idx, col in enumerate(series):
        try:
            series_rgbs.append(_hex_to_rgb(col))
        except ValueError as e:
            errors.append(f"invalid series[{idx}]: {e}")

    # 2. Contrast check (WCAG non-text)
    if series_rgbs and not errors:
        crs = [contrast_ratio(c, bg) for c in series]
        metrics["min_contrast"] = round(min(crs), 2)
        for idx, (col, cr) in enumerate(zip(series, crs)):
            if cr < 2.0:
                errors.append(
                    f"series[{idx}] ({col}) contrast against {bg} is {cr:.2f}:1 (< 2.0:1; WCAG non-text requires 3.0:1)"
                )
            elif cr < 3.0:
                warns.append(
                    f"series[{idx}] ({col}) contrast against {bg} is {cr:.2f}:1 (< 3.0:1 WCAG non-text target)"
                )

    # 3. CVD separation on first N used series colours
    if len(series_rgbs) >= 2 and not errors:
        n_check = min(max(2, n_series), len(series_rgbs))
        sub_rgbs = np.asarray(series_rgbs[:n_check], dtype=float)
        cvd_mins: dict[str, float] = {}
        for cvd_name in ("deuteranomaly", "protanomaly", "tritanomaly"):
            sim = _simulate_cvd(sub_rgbs, cvd_name, severity=100)
            labs = _rgb_to_lab(sim)
            worst_de = float("inf")
            worst_pair = (0, 1)
            for i in range(n_check):
                for j in range(i + 1, n_check):
                    de = ciede2000(labs[i], labs[j])
                    if de < worst_de:
                        worst_de = de
                        worst_pair = (i, j)
                    if de < 10.0:
                        errors.append(
                            f"CVD ({cvd_name}): series[{i}] ({series[i]}) and series[{j}] ({series[j]}) "
                            f"have CIEDE2000={de:.1f} (< 10.0)"
                        )
                    elif de < 15.0:
                        warns.append(
                            f"CVD ({cvd_name}): series[{i}] ({series[i]}) and series[{j}] ({series[j]}) "
                            f"have CIEDE2000={de:.1f} (< 15.0 warning threshold)"
                        )
            cvd_mins[cvd_name] = round(worst_de, 2)
        metrics["cvd_min_de2000"] = cvd_mins

        # 4. Greyscale distinctness (convert linear luminance back to sRGB before Lab)
        lums = np.array([_relative_luminance(r) for r in sub_rgbs], dtype=float)
        grey_srgb = _linear_to_srgb(np.column_stack([lums, lums, lums]))
        grey_labs = _rgb_to_lab(grey_srgb)
        min_grey_de = min(
            ciede2000(grey_labs[i], grey_labs[j])
            for i in range(n_check)
            for j in range(i + 1, n_check)
        )
        metrics["greyscale_min_de2000"] = round(min_grey_de, 2)
        if min_grey_de < 8.0:
            msg = f"greyscale print: first {n_check} series have min luminance dE={min_grey_de:.1f} (< 8.0)"
            if t.get("name") == "mono":
                errors.append(msg)
            else:
                warns.append(msg)

    # 5. Colormap checks
    cmaps = t.get("cmaps") or {}
    for role in REQUIRED_CMAP_ROLES:
        if role not in cmaps:
            errors.append(f"missing cmaps.{role}")
            continue
        cname = str(cmaps[role]).strip()
        if cname.lower() in BANNED_CMAPS:
            errors.append(f"cmaps.{role}={cname!r} is banned (non-monotonic / not CVD-safe)")
            continue
        try:
            cm_obj = _resolve_cmap_obj(cname)
        except Exception as e:
            errors.append(f"cmaps.{role}={cname!r}: {e}")
            continue

        light = _cmap_lightness(cm_obj, n=64)
        diffs = np.diff(light)

        if role in SEQUENTIAL_ROLES:
            inc = bool(np.all(diffs >= -1.5))
            dec = bool(np.all(diffs <= 1.5))
            span = float(abs(light[-1] - light[0]))
            if not (inc or dec) or span < 15.0:
                errors.append(
                    f"cmaps.{role}={cname!r} is not perceptually monotonic sequential "
                    f"(lightness span={span:.1f}, min_step={diffs.min():.2f}, max_step={diffs.max():.2f})"
                )
        elif role in DIVERGING_ROLES:
            mid = len(light) // 2
            left_end = float(light[0])
            right_end = float(light[-1])
            centre = float(0.5 * (light[mid - 1] + light[mid]))
            asym = abs(left_end - right_end)
            peak_contrast = abs(centre - 0.5 * (left_end + right_end))
            if asym > 18.0 or peak_contrast < 10.0:
                errors.append(
                    f"cmaps.{role}={cname!r} is not a balanced diverging colormap "
                    f"(end lightness {left_end:.1f} vs {right_end:.1f}, centre {centre:.1f})"
                )
        elif role in CYCLIC_ROLES:
            first_lab = _rgb_to_lab(np.asarray(cm_obj(0.0)[:3], dtype=float))
            last_lab = _rgb_to_lab(np.asarray(cm_obj(1.0)[:3], dtype=float))
            wrap_de = ciede2000(first_lab, last_lab)
            if wrap_de > 8.0:
                errors.append(
                    f"cmaps.{role}={cname!r} is not cyclic (start-to-end CIEDE2000={wrap_de:.1f} > 8.0)"
                )

    ok = len(errors) == 0
    if not ok and allow_unsafe:
        warns.extend([f"[allow-unsafe-palette] {e}" for e in errors])
        metrics["unsafe_palette"] = True
        ok = True

    return {"ok": ok, "errors": errors, "warnings": warns, "metrics": metrics}


# ---------------------------------------------------------------------------
# Applying a theme and drawing helpers
# ---------------------------------------------------------------------------
def _pick_font_family(families: list[str] | str) -> list[str]:
    """Ensure requested fonts degrade gracefully with a warning if unavailable."""
    if isinstance(families, str):
        families = [families]
    from matplotlib import font_manager

    generic = {"serif", "sans-serif", "monospace", "cursive", "fantasy"}
    available = {f.name.lower() for f in font_manager.fontManager.ttflist}
    resolved = []
    for fam in families:
        if fam.lower() in generic or fam.lower() in available:
            resolved.append(fam)
        else:
            if fam not in _WARNED_FONTS:
                warnings.warn(
                    f"font {fam!r} not found on this machine; falling back to available system/DejaVu fonts",
                    RuntimeWarning,
                    stacklevel=3,
                )
                _WARNED_FONTS.add(fam)
    if not resolved:
        resolved = ["DejaVu Sans", "sans-serif"]
    return resolved


def use(
    theme: str | Path | dict[str, Any] | None = None,
    *,
    allow_unsafe: bool | None = None,
):
    """Apply ``theme`` to matplotlib rcParams and return ``matplotlib.pyplot``."""
    global _ACTIVE_THEME, _ACTIVE_ALLOW_UNSAFE
    try:
        import matplotlib
    except ImportError as e:  # pragma: no cover - exercised when matplotlib is missing
        raise ImportError('plots need matplotlib: pip install "swan-agent[plot]"') from e
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    t = _ACTIVE_THEME if (theme is None and _ACTIVE_THEME is not None) else load_theme(theme)
    unsafe = (
        allow_unsafe
        if allow_unsafe is not None
        else os.environ.get(ENV_ALLOW_UNSAFE, "").strip().lower() in ("1", "true", "yes")
    )
    if is_user_theme(t):
        chk = check_theme(t, allow_unsafe=unsafe)
        if not chk["ok"]:
            raise PaletteError(
                f"theme {t.get('name', 'custom')!r} failed palette checks:\n  - "
                + "\n  - ".join(chk["errors"])
                + "\nPass --allow-unsafe-palette to override (logged in figure sidecar)."
            )
        if chk["metrics"].get("unsafe_palette"):
            t = copy.deepcopy(t)
            t["_unsafe_palette"] = True
            t["_unsafe_reasons"] = list(chk["errors"])

    _ACTIVE_THEME = t
    _ACTIVE_ALLOW_UNSAFE = bool(unsafe)

    font = t["font"]
    fams = _pick_font_family(font.get("family", ["DejaVu Sans", "sans-serif"]))
    frame = t["frame"]
    spines = set(frame.get("spines", ["left", "bottom"]))
    grid_mode = str(frame.get("grid", "none")).lower()
    lines = t["lines"]
    dpi = t["dpi"]
    bg = t.get("background", "#ffffff")

    plt.rcParams.update({
        "figure.dpi": int(dpi.get("screen", 110)),
        "savefig.dpi": int(dpi.get("raster", 150)),
        "savefig.bbox": "tight",
        "figure.facecolor": bg,
        "savefig.facecolor": bg,
        "axes.facecolor": bg,
        "font.family": fams,
        "font.size": float(font.get("size", 9)),
        "axes.titlesize": float(font.get("title", 10)),
        "axes.labelsize": float(font.get("label", 9)),
        "xtick.labelsize": float(font.get("tick", 8)),
        "ytick.labelsize": float(font.get("tick", 8)),
        "legend.fontsize": float(font.get("legend", 8)),
        "axes.spines.top": "top" in spines,
        "axes.spines.right": "right" in spines,
        "axes.spines.left": "left" in spines,
        "axes.spines.bottom": "bottom" in spines,
        "axes.grid": grid_mode not in ("none", "false", "off", ""),
        "axes.grid.which": "both" if grid_mode == "both" else "major",
        "grid.color": frame.get("grid_color", "#dddddd"),
        "grid.linewidth": 0.6,
        "xtick.direction": frame.get("tick_dir", "out"),
        "ytick.direction": frame.get("tick_dir", "out"),
        "lines.linewidth": float(lines.get("width", 1.4)),
        "lines.markersize": float(lines.get("marker_size", 4)),
        "legend.frameon": False,
        "svg.fonttype": "none",
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
    })
    return plt


def size_inches(
    size: str | float = "1col",
    aspect: float = 0.8,
    *,
    theme: str | Path | dict[str, Any] | None = None,
) -> tuple[float, float]:
    """Return ``(width_in, height_in)`` from a theme size key (e.g. ``1col``, ``2col``) or mm."""
    t = get_theme(theme)
    if isinstance(size, (int, float)):
        w_mm = float(size)
    else:
        sizes = t.get("size_mm") or {}
        if size not in sizes:
            raise KeyError(f"unknown size {size!r} (available: {', '.join(sizes)})")
        w_mm = float(sizes[size])
    w_in = w_mm / 25.4
    return (w_in, w_in * float(aspect))


def figure(
    size: str | float = "1col",
    aspect: float = 0.8,
    *,
    nrows: int = 1,
    ncols: int = 1,
    theme: str | Path | dict[str, Any] | None = None,
    figsize: tuple[float, float] | None = None,
    **kwargs,
):
    """Create a themed ``(fig, ax)`` with width taken from the theme."""
    plt = use(theme) if theme is not None else use(get_theme())
    fs = figsize if figsize is not None else size_inches(size, aspect, theme=get_theme())
    return plt.subplots(nrows, ncols, figsize=fs, **kwargs)


def cmap(role: str, theme: str | Path | dict[str, Any] | None = None):
    """Return the matplotlib Colormap for a semantic ``role``."""
    t = get_theme(theme)
    cmaps = t.get("cmaps") or {}
    if role not in cmaps:
        raise KeyError(f"unknown semantic cmap role {role!r} (expected one of {', '.join(REQUIRED_CMAP_ROLES)})")
    return _resolve_cmap_obj(cmaps[role])


def color(role: str, theme: str | Path | dict[str, Any] | None = None) -> str:
    """Return the hex colour for a semantic role or validation series alias."""
    t = get_theme(theme)
    if role in VALIDATION_COLOR_INDEX:
        return series(VALIDATION_COLOR_INDEX[role], theme=t)
    if role == "background":
        return str(t.get("background", "#ffffff"))
    if role == "grid":
        return str(t.get("frame", {}).get("grid_color", "#dddddd"))
    colors = t.get("colors") or {}
    if role in colors:
        return str(colors[role])
    if role in _UI_COLORS:
        return _UI_COLORS[role]
    raise KeyError(f"unknown semantic colour role {role!r}")


def series(i: int, theme: str | Path | dict[str, Any] | None = None) -> str:
    """Return the i-th categorical series colour (8 colours max; warns if cycled)."""
    t = get_theme(theme)
    cols = t["series"]
    if i >= len(cols):
        warnings.warn(
            f"series index {i} exceeds {len(cols)} categorical colours; consider using small multiples",
            RuntimeWarning,
            stacklevel=2,
        )
    return str(cols[i % len(cols)])


def line_style(i: int, theme: str | Path | dict[str, Any] | None = None):
    """Return a line style for series ``i`` (solid in colour themes, varied in ``mono``)."""
    t = get_theme(theme)
    if t.get("name") == "mono":
        return _LINE_STYLES[i % len(_LINE_STYLES)]
    return "-"


def marker(i: int, theme: str | Path | dict[str, Any] | None = None) -> str:
    """Return a distinct marker for series ``i``."""
    return _MARKERS[i % len(_MARKERS)]


def norm(role: str, vmin: float | None = None, vmax: float | None = None, **kwargs):
    """Return a semantic matplotlib Normalize object for ``role``."""
    from matplotlib.colors import LogNorm, Normalize, TwoSlopeNorm

    if role == "difference":
        lo = -1.0 if vmin is None else float(vmin)
        hi = 1.0 if vmax is None else float(vmax)
        lim = max(abs(lo), abs(hi), 1e-12)
        vcenter = float(kwargs.pop("vcenter", 0.0))
        lo = min(lo, vcenter - 1e-12) if vmin is not None else -lim
        hi = max(hi, vcenter + 1e-12) if vmax is not None else lim
        return TwoSlopeNorm(vcenter=vcenter, vmin=lo, vmax=hi)
    if role in ("spectrum", "occurrence"):
        lo = 1e-3 if vmin is None or vmin <= 0 else float(vmin)
        hi = max(lo * 10.0, float(vmax)) if vmax is not None else lo * 1e4
        return LogNorm(vmin=lo, vmax=hi)
    return Normalize(vmin=vmin, vmax=vmax)


def annotate_guessed(ax_or_fig, items: list[str] | tuple[str, ...] | None, *, theme=None):
    """Add a compact corner note naming guessed or defaulted inputs (rule 3.8.7)."""
    if not items:
        return None
    txt = "guessed: " + ", ".join(str(x) for x in items)
    col = color("guessed", theme=theme)
    if hasattr(ax_or_fig, "transAxes"):
        return ax_or_fig.text(
            0.99, 0.01, txt,
            transform=ax_or_fig.transAxes,
            ha="right", va="bottom",
            fontsize=6.5, color=col,
            bbox=dict(facecolor=color("background", theme=theme), alpha=0.85, edgecolor="none", pad=1.5),
            zorder=20,
        )
    return ax_or_fig.text(0.99, 0.005, txt, ha="right", va="bottom", fontsize=6.5, color=col)


def add_source_footer(fig, text: str, *, theme=None):
    """Add a small source footer when enabled by ``theme.caption.footer_source``."""
    t = get_theme(theme)
    if not t.get("caption", {}).get("footer_source", False):
        return None
    return fig.text(0.01, 0.005, text, ha="left", va="bottom", fontsize=6.5, color=color("muted", theme=t))


def add_north_arrow(ax, *, x: float = 0.94, y: float = 0.90, theme=None):
    """Draw a minimal north arrow when enabled by ``theme.map.north_arrow``."""
    t = get_theme(theme)
    if not t.get("map", {}).get("north_arrow", False):
        return None
    col = color("coast", theme=t)
    ax.annotate(
        "N",
        xy=(x, y + 0.06),
        xytext=(x, y - 0.02),
        xycoords="axes fraction",
        textcoords="axes fraction",
        ha="center",
        va="center",
        fontsize=7,
        fontweight="bold",
        color=col,
        arrowprops=dict(arrowstyle="-|>", color=col, lw=1.0),
        zorder=15,
    )


def add_scale_bar(ax, length_km: float | None = None, *, spherical: bool = True, theme=None):
    """Draw a minimal horizontal scale bar in the lower-left when enabled by ``theme.map.scale_bar``."""
    t = get_theme(theme)
    if not t.get("map", {}).get("scale_bar", False):
        return None
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    dx = abs(x1 - x0)
    if dx <= 0:
        return None
    if spherical:
        mid_lat = 0.5 * (y0 + y1)
        km_per_unit = 111.32 * max(math.cos(math.radians(mid_lat)), 0.1)
    else:
        km_per_unit = 1e-3
    span_km = dx * km_per_unit
    if length_km is None:
        raw = span_km * 0.2
        exp = 10 ** math.floor(math.log10(max(raw, 1e-6)))
        for mult in (1, 2, 5, 10):
            if mult * exp >= raw:
                length_km = mult * exp
                break
        else:
            length_km = raw
    bar_units = length_km / km_per_unit
    bx0 = x0 + 0.05 * dx
    by = y0 + 0.06 * (y1 - y0)
    col = color("coast", theme=t)
    ax.plot([bx0, bx0 + bar_units], [by, by], color=col, lw=2.0, zorder=15)
    lbl = f"{length_km:g} km" if length_km >= 1 else f"{length_km * 1000:g} m"
    ax.text(
        bx0 + 0.5 * bar_units,
        by + 0.015 * (y1 - y0),
        lbl,
        ha="center",
        va="bottom",
        fontsize=6.5,
        color=col,
        zorder=15,
    )


# ---------------------------------------------------------------------------
# Metadata, sidecar JSON, and saving
# ---------------------------------------------------------------------------
def _git_commit() -> str:
    global _GIT_COMMIT_CACHE
    if _GIT_COMMIT_CACHE is not None:
        return _GIT_COMMIT_CACHE
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(Path(__file__).resolve().parent),
            stderr=subprocess.DEVNULL,
            timeout=2,
        )
        _GIT_COMMIT_CACHE = out.decode().strip()
    except Exception:
        _GIT_COMMIT_CACHE = ""
    return _GIT_COMMIT_CACHE


def _pkg_version() -> str:
    try:
        from importlib.metadata import version

        return version("swan-agent")
    except Exception:
        return "0.1.0"


def save(
    fig,
    out: str | Path,
    *,
    meta: dict[str, Any] | None = None,
    theme: str | Path | dict[str, Any] | None = None,
    formats: list[str] | tuple[str, ...] | None = None,
    close: bool = False,
    **kwargs,
) -> Path:
    """Save ``fig`` in every format required by the theme, with metadata and JSON sidecar.

    Returns the primary saved path (matching ``out``'s suffix when present in ``formats``,
    otherwise the first format in ``formats``).
    """
    t = get_theme(theme)
    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    stem = out_path.with_suffix("") if out_path.suffix.lower() in (".png", ".pdf", ".svg", ".eps", ".jpg") else out_path

    fmts = [str(f).lower().lstrip(".") for f in (formats or t.get("formats") or ["png"])]
    dpi = int(kwargs.pop("dpi", t.get("dpi", {}).get("raster", 150)))
    bbox = kwargs.pop("bbox_inches", "tight")

    m = dict(meta or {})
    now_utc = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ver = _pkg_version()
    commit = _git_commit()
    cmd = " ".join(sys.argv) if sys.argv else ""
    guessed = list(m.get("guessed_inputs") or [])
    defaulted = list(m.get("defaulted_inputs") or [])
    extrapolated = list(m.get("extrapolated") or [])

    if guessed and m.get("annotate_guessed", True):
        annotate_guessed(fig, guessed, theme=t)
    if m.get("source_footer"):
        add_source_footer(fig, str(m["source_footer"]), theme=t)

    sources_str = ", ".join(str(s) for s in (m.get("sources") or []))
    png_meta = {
        "Software": f"swan-agent {ver}" + (f" ({commit})" if commit else ""),
        "Theme": str(t.get("name", DEFAULT_THEME)),
        "Creation Time": now_utc,
        "Command": cmd,
        "Sources": sources_str,
    }
    pdf_meta = {
        "Creator": f"swan-agent {ver}" + (f" ({commit})" if commit else ""),
        "Title": str(m.get("caption") or stem.name),
        "Subject": f"theme={t.get('name', DEFAULT_THEME)}; sources={sources_str}",
        "Keywords": cmd,
    }

    written: list[Path] = []
    for fmt in fmts:
        target = stem.with_suffix(f".{fmt}")
        save_kw = dict(kwargs)
        save_kw["bbox_inches"] = bbox
        if fmt == "png":
            save_kw["dpi"] = dpi
            save_kw["metadata"] = png_meta
        elif fmt == "pdf":
            save_kw["metadata"] = pdf_meta
        fig.savefig(target, **save_kw)
        written.append(target)

    if t.get("caption", {}).get("sidecar", True):
        sidecar = {
            "figure": stem.name,
            "figure_id": m.get("figure_id"),
            "files": [p.name for p in written],
            "theme": str(t.get("name", DEFAULT_THEME)),
            "created_utc": now_utc,
            "swanagent_version": ver,
            "git_commit": commit,
            "command": cmd,
            "caption": str(m.get("caption") or ""),
            "units": dict(m.get("units") or {}),
            "direction_convention": m.get("direction_convention"),
            "vertical_datum": m.get("vertical_datum"),
            "time_range": m.get("time_range"),
            "sources": list(m.get("sources") or []),
            "guessed_inputs": guessed,
            "defaulted_inputs": defaulted,
            "extrapolated": extrapolated,
            "unsafe_palette": bool(t.get("_unsafe_palette", False)),
        }
        if t.get("_unsafe_reasons"):
            sidecar["unsafe_reasons"] = list(t["_unsafe_reasons"])
        _sidecar_path(stem).write_text(json.dumps(sidecar, indent=2), encoding="utf-8")

    if close:
        import matplotlib.pyplot as plt

        plt.close(fig)

    # Preserve caller's expected extension if it was generated; else primary format
    if out_path.suffix.lower().lstrip(".") in fmts:
        return stem.with_suffix(out_path.suffix.lower())
    return written[0]


def _load_sidecar(path: Path) -> dict[str, Any] | None:
    """The sidecar in ``path``, or None when the file is absent or holds something else."""
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and {"figure", "files", "theme"} <= d.keys() else None


def _sidecar_path(stem: Path) -> Path:
    """``<stem>.json``, or ``<stem>.figure.json`` when ``<stem>.json`` is a data file.

    Results and figures share stems (``stations.json`` / ``stations.png``): a sidecar must
    never replace results.
    """
    plain, beside = stem.with_suffix(".json"), stem.with_suffix(".figure.json")
    if beside.exists() or (plain.exists() and _load_sidecar(plain) is None):
        return beside
    return plain


def read_sidecar(fig_path: str | Path) -> dict[str, Any] | None:
    """Read the JSON sidecar next to a figure, or return None if absent."""
    p = Path(fig_path)
    return _load_sidecar(p.with_suffix(".figure.json")) or _load_sidecar(p.with_suffix(".json"))


# ---------------------------------------------------------------------------
# Preview sheet (one figure per family from a bundled synthetic fixture)
# ---------------------------------------------------------------------------
def preview_theme(
    theme: str | Path | None,
    out: str | Path,
    *,
    allow_unsafe: bool = False,
) -> Path:
    """Render a 6-panel preview sheet (Map, Time series, Spectra, Statistics, Validation, Profile)."""
    plt = use(theme, allow_unsafe=allow_unsafe)
    t = get_theme()
    fig, axs = figure("2col", aspect=0.72, nrows=2, ncols=3, theme=t)

    # 1. Map (Hs field + land mask + going-to arrows)
    ax = axs[0, 0]
    x = np.linspace(106.4, 106.6, 25)
    y = np.linspace(-7.1, -6.9, 25)
    X, Y = np.meshgrid(x, y)
    hs_map = 2.6 * np.exp(-((X - 106.45) ** 2 + (Y + 7.05) ** 2) / 0.02) + 0.4
    land = (X > 106.56) & (Y > -6.98)
    hs_m = np.ma.masked_where(land, hs_map)
    pc = ax.pcolormesh(X, Y, hs_m, cmap=cmap("hs", t), shading="nearest")
    ax.contourf(X, Y, land.astype(float), levels=[0.5, 1.5], colors=[color("land", t)], zorder=2)
    ax.contour(X, Y, land.astype(float), levels=[0.5], colors=[color("coast", t)],
               linewidths=float(t.get("map", {}).get("coast_width", 0.7)), zorder=3)
    ax.quiver(X[::5, ::5], Y[::5, ::5], np.full((5, 5), 0.7), np.full((5, 5), 0.7),
              color=color("coast", t), scale=12, width=0.005, zorder=4)
    fig.colorbar(pc, ax=ax, label="Hs (m)", shrink=0.85)
    ax.set_title("1. Map (Hs)")
    ax.set_xlabel("Lon (deg E)")
    ax.set_ylabel("Lat (deg N)")

    # 2. Time series (3 stations)
    ax = axs[0, 1]
    hrs = np.linspace(0, 72, 73)
    for i, lbl in enumerate(("Offshore", "Shelf", "Nearshore")):
        amp = 2.5 - 0.5 * i
        y_ts = 0.6 + amp * np.exp(-((hrs - 36 - 2 * i) / 14.0) ** 2)
        ax.plot(hrs, y_ts, color=series(i, t), ls=line_style(i, t), label=lbl)
    ax.set_title("2. Time series")
    ax.set_xlabel("Time (h UTC)")
    ax.set_ylabel("Hs (m)")
    ax.legend(loc="upper right")

    # 3. 1D/2D Spectrum proxy (E(f, t) spectrogram with log spectrum cmap)
    ax = axs[0, 2]
    f = np.linspace(0.05, 0.4, 30)
    tt = np.linspace(0, 48, 30)
    TT, FF = np.meshgrid(tt, f)
    E = 2.0 * np.exp(-((FF - 0.11) / 0.03) ** 2) * np.exp(-((TT - 24) / 12) ** 2) + 1e-3
    pc3 = ax.pcolormesh(TT, FF, E, cmap=cmap("spectrum", t), norm=norm("spectrum", 1e-3, 2.0), shading="nearest")
    fig.colorbar(pc3, ax=ax, label="E (m2/Hz)", shrink=0.85)
    ax.set_title("3. Spectrogram")
    ax.set_xlabel("Time (h UTC)")
    ax.set_ylabel("Frequency (Hz)")

    # 4. Statistics (Return level curve + 95% CI)
    ax = axs[1, 0]
    rp = np.array([1, 2, 5, 10, 25, 50, 100], dtype=float)
    rl = 3.2 + 0.55 * np.log(rp)
    lo = rl - 0.12 * np.sqrt(np.log(rp + 1))
    hi = rl + 0.15 * np.sqrt(np.log(rp + 1))
    ax.fill_between(rp, lo, hi, color=series(0, t), alpha=0.2, label="95% CI")
    ax.plot(rp, rl, color=series(0, t), ls=line_style(0, t), label="GPD fit")
    ax.scatter([1.5, 4, 12, 35], [3.4, 4.0, 4.5, 5.1], color=color("observed", t), s=16, zorder=5, label="Empirical")
    ax.set_xscale("log")
    ax.set_title("4. Return levels (n=47 yr)")
    ax.set_xlabel("Return period T (yr)")
    ax.set_ylabel("Hs (m)")
    ax.legend(loc="upper left")

    # 5. Validation scatter
    ax = axs[1, 1]
    rng = np.random.default_rng(42)
    obs = rng.uniform(0.5, 4.0, 60)
    mod = obs + rng.normal(0.05, 0.22, 60)
    ax.scatter(obs, mod, color=color("model", t), alpha=0.7, s=14, label="SWAN")
    ax.plot([0, 4.5], [0, 4.5], color=color("reference", t), ls="--", lw=1.0, label="1:1")
    ax.set_title("5. Validation (n=60)")
    ax.set_xlabel("Observed Hs (m)")
    ax.set_ylabel("Modelled Hs (m)")
    ax.legend(loc="upper left")

    # 6. Cross-shore profile (Hs + seabed)
    ax = axs[1, 2]
    dist = np.linspace(0, 1500, 60)
    hs_p = np.where(dist < 1100, 1.8 + 0.3 * (dist / 1100), 2.1 * np.maximum(0.05, (1500 - dist) / 400))
    ax.plot(dist, hs_p, color=series(0, t), ls=line_style(0, t), label="Hs (peak)")
    ax.plot(dist, hs_p * 1.15, color=series(1, t), ls=line_style(1, t), label="Hs (max)")
    ax.set_title("6. Cross-shore profile")
    ax.set_xlabel("Distance (m)")
    ax.set_ylabel("Hs (m)")
    ax.legend(loc="lower left")

    fig.suptitle(f"swan-agent style preview: {t.get('name', 'custom')}", fontweight="bold")
    fig.tight_layout()
    saved = save(
        fig,
        out,
        meta={
            "caption": f"Style preview sheet for theme '{t.get('name', 'custom')}' across all six figure families.",
            "units": {"Hs": "m", "T": "yr", "E": "m2/Hz"},
            "sources": ["synthetic preview fixture"],
            "source_footer": "Source: swan-agent style preview fixture",
        },
        theme=t,
        close=True,
    )
    return saved
