"""Generate the deterministic synthetic bay bathymetry for ``examples/flexible_bay.yaml``.

Writes ``examples/flexible_bay/bay_bathy.asc`` (ESRI ASCII elevation grid, positive up
on land, negative in water, so ``ElevationGrid.from_esri_ascii`` produces positive depth
in water and negative depth on land, enabling ``coastline: {source: contour}``).

Geometry (Cartesian metres, 6000 m x 4000 m domain + 50 m collar on each side so cell
centres strictly bracket ``[0, 6000] x [0, 4000]`` for bilinear interpolation; 25 m cells
-> 244 x 164 grid, < 300 KB):
  - Open sea along the western boundary (x = 0) at ~30 m depth, shoaling smoothly to a
    crescent beach along the east side (x ~ 5.1-5.4 km).
  - A prominent rocky headland in the north-east (y ~ 2.8-3.9 km, protruding west to
    x ~ 3.9 km, rising above +10 m elevation).
  - A dredged 400 m x 300 m harbour basin (5 m deep, x in [4950, 5350], y in [500, 800])
    in the south-east with a 300 m wet approach (sheltered by the breakwater obstacle
    line in ``examples/flexible_bay.yaml``).

Usage::

    python scripts/make_flexible_bay.py
    python scripts/make_flexible_bay.py -o path/to/bay_bathy.asc
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

DEFAULT_OUT = Path(__file__).resolve().parents[1] / "examples" / "flexible_bay" / "bay_bathy.asc"

LX = 6000.0
LY = 4000.0
CELLSIZE = 25.0
PAD_CELLS = 2       # 50 m collar so cell centres cover [0, LX] x [0, LY] without NaN edges
NODATA = -9999


def build_bay_elevation(
    lx: float = LX,
    ly: float = LY,
    cellsize: float = CELLSIZE,
    pad_cells: int = PAD_CELLS,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, float, float]:
    """Return ``(x, y, elev, xll, yll)`` cell-centre arrays; ``y`` ascending (south -> north).

    ``elev`` is positive above datum (land) and negative below datum (sea), matching
    :func:`swanagent.providers.read_esri_ascii` / :class:`swanagent.providers.ElevationGrid`.
    """
    pad = pad_cells * cellsize
    xll = -pad
    yll = -pad
    ncols = int(round((lx + 2.0 * pad) / cellsize))
    nrows = int(round((ly + 2.0 * pad) / cellsize))
    x = xll + (np.arange(ncols) + 0.5) * cellsize
    y = yll + (np.arange(nrows) + 0.5) * cellsize
    X, Y = np.meshgrid(x, y)

    # 1. Base crescent beach shoreline in the east + prominent NE rocky headland
    y_clamped = np.clip(Y, 0.0, ly)
    x_beach = 5120.0 + 260.0 * np.sin(np.pi * y_clamped / ly)
    headland_bump = 1350.0 * np.exp(-((Y - 3400.0) / 480.0) ** 2)
    # South-east coastal shoulder framing the harbour from the south
    se_shoulder = 420.0 * np.exp(-((Y - 220.0) / 220.0) ** 2)
    x_coast = x_beach - headland_bump - se_shoulder

    # Distance seaward from natural shoreline (positive in water, negative on land)
    d_sea = x_coast - X
    s = np.clip(d_sea / np.maximum(x_coast, 1.0), 0.0, 1.0)

    # Steeper nearshore slope around the NE rocky headland, gentler along the sandy beach
    steepness = 0.75 - 0.14 * np.exp(-((Y - 3400.0) / 600.0) ** 2)
    water_depth = 30.0 * (s ** steepness)

    # Land elevation rises smoothly inland, higher over the rocky headland
    land_dist = np.maximum(-d_sea, 0.0)
    headland_height = 5.0 * np.exp(-((Y - 3400.0) / 450.0) ** 2) * np.clip(land_dist / 250.0, 0.0, 1.0)
    land_elev = np.minimum(9.0, 0.012 * land_dist + 0.4) + headland_height

    # Elevation: negative in water (depth = -elev), positive on land
    elev = np.where(d_sea >= 0.0, -water_depth, land_elev)

    # 2. Carve the SE harbour basin (400 m x 300 m, 5 m deep) and its approach channel
    # Basin interior: x in [4950, 5350], y in [500, 800]
    # Approach: x in [4450, 4950], y in [500, 800] (deepened to at least 5 m)
    basin_x0, basin_x1 = 4950.0, 5350.0
    basin_y0, basin_y1 = 500.0, 800.0
    in_basin = (X >= basin_x0) & (X <= basin_x1) & (Y >= basin_y0) & (Y <= basin_y1)
    elev = np.where(in_basin, -5.0, elev)

    in_approach = (X >= 4450.0) & (X < basin_x0) & (Y >= basin_y0) & (Y <= basin_y1)
    elev = np.where(in_approach, np.minimum(elev, -5.0), elev)

    # Ensure solid land immediately south (y < 460, x >= 4780) and east (x > 5375) of the basin
    # so the breakwater root and harbour quays sit cleanly on dry land
    se_quay_s = (Y < 460.0) & (X >= 4780.0)
    se_quay_e = (X > 5375.0) & (Y < 1050.0)
    elev = np.where(se_quay_s | se_quay_e, np.maximum(elev, 3.0), elev)

    return x, y, elev, xll, yll


def write_esri_ascii(path: str | Path, elev: np.ndarray, cellsize: float = CELLSIZE,
                     xll: float = 0.0, yll: float = 0.0, nodata: int = NODATA) -> Path:
    """Write an ESRI ASCII grid (north-to-south rows, 0.1 m precision)."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    nrows, ncols = elev.shape
    lines = [
        f"ncols         {ncols}",
        f"nrows         {nrows}",
        f"xllcorner     {xll:.1f}",
        f"yllcorner     {yll:.1f}",
        f"cellsize      {cellsize:.1f}",
        f"NODATA_value  {nodata}",
    ]
    # ESRI ASCII stores northmost row first; read_esri_ascii reverses [::-1]
    for row in elev[::-1]:
        lines.append(" ".join(f"{v:.1f}" for v in row))
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Generate synthetic bay ESRI ASCII bathymetry.")
    ap.add_argument("-o", "--out", type=Path, default=DEFAULT_OUT,
                    help=f"Output .asc path (default: {DEFAULT_OUT})")
    args = ap.parse_args(argv)
    _, _, elev, xll, yll = build_bay_elevation()
    out = write_esri_ascii(args.out, elev, CELLSIZE, xll=xll, yll=yll)
    size_kb = out.stat().st_size / 1024.0
    print(f"Wrote {out} ({elev.shape[1]}x{elev.shape[0]} cells, {CELLSIZE:g} m, {size_kb:.1f} KB)")
    print(f"  depth (-elev): wet max {(-elev[elev < 0]).max():.1f} m, land max elev {elev[elev >= 0].max():.1f} m")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
