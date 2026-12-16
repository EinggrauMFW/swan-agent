"""Diagnostic figure (I4) for unstructured / flexible SWAN meshes.

Renders a main bathymetry + mesh wireframe map with land/open-side markers,
refinement zone boxes, output points, up to 4 zoomed inset panels, and a
mesh-quality summary box (nodes, triangles, edge lengths, angles, neighbour
size ratios, PASS/FAIL).

Matplotlib is imported only inside :func:`plot_mesh_diagnostic`, so this module
always imports cleanly without the ``plot`` extra.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np

from . import mesh as MS


def _base_stem(stem: str | Path) -> Path:
    p = Path(stem)
    if p.suffix.lower() in (".node", ".ele", ".bot"):
        return p.with_suffix("")
    return p


def _read_bot(base: Path, n_nodes: int) -> np.ndarray | None:
    """Read Triangle-order node depths from ``<stem>.bot`` if present and valid."""
    bot = base.with_suffix(".bot")
    if not bot.is_file():
        return None
    try:
        vals = np.loadtxt(bot, dtype=float).ravel()
    except (OSError, ValueError):
        return None
    if vals.size != n_nodes:
        return None
    return vals


def _is_spherical(nodes: np.ndarray) -> bool:
    """Heuristic matching ``mesh.check_file`` to detect lon/lat degree meshes."""
    return bool(
        np.all(np.abs(nodes[:, 0]) <= 360.0)
        and np.all(np.abs(nodes[:, 1]) <= 90.0)
        and np.ptp(nodes[:, 0]) < 20.0
        and np.ptp(nodes[:, 1]) < 20.0
    )


def _zone_bbox(z: dict[str, Any]) -> tuple[float, float, float, float] | None:
    """Extract (x0, y0, x1, y1) in mesh coordinates from a zone dict."""
    if "bbox" in z and z["bbox"] is not None and len(z["bbox"]) == 4:
        x0, y0, x1, y1 = (float(v) for v in z["bbox"])
        return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
    if "polygon" in z and z["polygon"]:
        pts = np.asarray(z["polygon"], float)
        if pts.ndim == 2 and pts.shape[1] >= 2 and len(pts) >= 3:
            return (float(pts[:, 0].min()), float(pts[:, 1].min()),
                    float(pts[:, 0].max()), float(pts[:, 1].max()))
    if "center" in z and "radius" in z:
        cx, cy = (float(v) for v in z["center"][:2])
        r = float(z["radius"])
        return (cx - r, cy - r, cx + r, cy + r)
    return None


def _point_xy(p: dict[str, Any]) -> tuple[float, float] | None:
    """Extract (x, y) in mesh coordinates from a point dict."""
    x = p.get("x", p.get("lon"))
    y = p.get("y", p.get("lat"))
    if x is None or y is None:
        return None
    return float(x), float(y)


def _edge_lengths(P: np.ndarray, tris: np.ndarray) -> np.ndarray:
    """Lengths (m) of all triangle edges in projected metric coordinates."""
    e = np.vstack([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    return np.hypot(*(P[e[:, 0]] - P[e[:, 1]]).T)


def _element_sizes(P: np.ndarray, tris: np.ndarray) -> np.ndarray:
    """Equilateral-equivalent element size (m) per triangle."""
    u = P[tris[:, 1]] - P[tris[:, 0]]
    w = P[tris[:, 2]] - P[tris[:, 0]]
    area = 0.5 * np.abs(u[:, 0] * w[:, 1] - u[:, 1] * w[:, 0])
    return np.sqrt(4.0 * area / math.sqrt(3.0))


def _build_insets(
    nodes: np.ndarray,
    tris: np.ndarray,
    P: np.ndarray,
    h_tri: np.ndarray,
    pr,
    sph: bool,
    zones: list[dict[str, Any]] | None,
    points: list[dict[str, Any]] | None,
    max_insets: int = 4,
) -> list[dict[str, Any]]:
    """Build up to 4 inset viewport specs: zones first, then points, else finest elements."""
    insets: list[dict[str, Any]] = []
    centroids_m = P[tris].mean(axis=1)
    kx = pr.kx if sph else 1.0
    ky = pr.ky if sph else 1.0

    for idx, z in enumerate(zones or []):
        if len(insets) >= max_insets:
            break
        bb = _zone_bbox(z)
        if bb is None:
            continue
        x0, y0, x1, y1 = bb
        dx = max(x1 - x0, 1e-9)
        dy = max(y1 - y0, 1e-9)
        pad_x = 0.10 * dx
        pad_y = 0.10 * dy
        name = str(z.get("name") or f"zone {idx + 1}")
        insets.append({
            "kind": "zone",
            "title": f"Zone: {name}",
            "xlim": (x0 - pad_x, x1 + pad_x),
            "ylim": (y0 - pad_y, y1 + pad_y),
            "bbox": bb,
        })

    for idx, p in enumerate(points or []):
        if len(insets) >= max_insets:
            break
        xy = _point_xy(p)
        if xy is None:
            continue
        px, py = xy
        px_m, py_m = pr.fwd(px, py)
        d2 = (centroids_m[:, 0] - float(px_m)) ** 2 + (centroids_m[:, 1] - float(py_m)) ** 2
        h_loc = float(h_tri[int(np.argmin(d2))])
        # 15 local element sizes across the inset (half-width = 7.5 * h_local)
        half_m = 7.5 * max(h_loc, 1e-3)
        rx = half_m / kx
        ry = half_m / ky
        name = str(p.get("name") or f"point {idx + 1}")
        insets.append({
            "kind": "point",
            "title": f"Point: {name}",
            "xlim": (px - rx, px + rx),
            "ylim": (py - ry, py + ry),
            "xy": (px, py),
            "name": name,
        })

    if not insets:
        i_min = int(np.argmin(h_tri))
        c = nodes[tris[i_min]].mean(axis=0)
        h_ref = max(float(np.percentile(h_tri, 5)), float(h_tri[i_min]), 1e-3)
        half_m = 7.5 * h_ref
        rx = half_m / kx
        ry = half_m / ky
        insets.append({
            "kind": "finest",
            "title": "Zoom: finest elements",
            "xlim": (float(c[0]) - rx, float(c[0]) + rx),
            "ylim": (float(c[1]) - ry, float(c[1]) + ry),
        })

    return insets


def plot_mesh_diagnostic(
    stem: str | Path,
    out: str | Path | None = None,
    zones: list[dict[str, Any]] | None = None,
    points: list[dict[str, Any]] | None = None,
    theme: str | Path | dict[str, Any] | None = None,
) -> Path:
    """Create the I4 diagnostic figure for an unstructured / flexible mesh.

    Parameters
    ----------
    stem:
        Path to ``<stem>`` (without suffix, or ``.node``/``.ele``/``.bot``).
        Reads geometry via :func:`swanagent.mesh.read_mesh_any` and node depths
        from ``<stem>.bot`` when present.
    out:
        Output figure path. Defaults to ``<stem>_mesh_diag.png``.
    zones:
        Optional list of ``{"name": str, "bbox": [x0, y0, x1, y1]}`` dicts in
        mesh coordinates.
    points:
        Optional list of ``{"name": str, "x": float, "y": float}`` (or ``lon``/``lat``)
        dicts in mesh coordinates.
    theme:
        Optional ``swanagent.style`` theme name, YAML path, or dict.

    Returns
    -------
    pathlib.Path
        Primary saved figure path returned by :func:`swanagent.style.save`.
    """
    from . import style
    from .coast import LocalProj

    plt = style.use(theme)
    from matplotlib import gridspec, patches

    base = _base_stem(stem)
    nodes, tris, markers = MS.read_mesh_any(stem)
    nodes = np.asarray(nodes, float)
    tris = np.asarray(tris, int)
    depth = _read_bot(base, len(nodes))

    sph = _is_spherical(nodes)
    pr = LocalProj(float(nodes[:, 0].mean()), float(nodes[:, 1].mean()), spherical=sph)
    P = np.column_stack(pr.fwd(nodes[:, 0], nodes[:, 1]))

    q = MS.quality(P, tris, markers)
    h_tri = _element_sizes(P, tris)
    edge_lens = _edge_lengths(P, tris)
    edge_min = float(edge_lens.min()) if len(edge_lens) else 0.0
    edge_max = float(edge_lens.max()) if len(edge_lens) else 0.0

    aspect = 1.0 / max(math.cos(math.radians(pr.lat0)), 1e-6) if sph else 1.0
    insets = _build_insets(nodes, tris, P, h_tri, pr, sph, zones, points, max_insets=4)

    # Colour field: depth at nodes if .bot exists, else element size per triangle
    has_depth = depth is not None and np.isfinite(depth).any()
    if has_depth:
        field_cmap = style.cmap("depth", theme)
        vmin = float(np.nanmin(depth))
        vmax = float(np.nanmax(depth))
        if math.isclose(vmin, vmax):
            vmax = vmin + 1.0
        cbar_label = "Depth (m)"
    else:
        field_cmap = style.cmap("hs", theme)
        vmin = float(np.nanmin(h_tri))
        vmax = float(np.nanmax(h_tri))
        if math.isclose(vmin, vmax):
            vmax = vmin + 1.0
        cbar_label = "Element size (m)"

    fig = plt.figure(figsize=(14.0, 7.0))
    outer = gridspec.GridSpec(1, 2, figure=fig, width_ratios=[1.35, 1.0], wspace=0.22)
    left = gridspec.GridSpecFromSubplotSpec(2, 1, subplot_spec=outer[0], height_ratios=[4.3, 1.0], hspace=0.26)
    ax_main = fig.add_subplot(left[0])
    ax_qa = fig.add_subplot(left[1])

    # Right column: 1, 2, or 2x2 inset panels
    n_in = len(insets)
    if n_in == 1:
        right = gridspec.GridSpecFromSubplotSpec(1, 1, subplot_spec=outer[1])
        inset_axes = [fig.add_subplot(right[0, 0])]
    elif n_in == 2:
        right = gridspec.GridSpecFromSubplotSpec(2, 1, subplot_spec=outer[1], hspace=0.30)
        inset_axes = [fig.add_subplot(right[0, 0]), fig.add_subplot(right[1, 0])]
    else:
        right = gridspec.GridSpecFromSubplotSpec(2, 2, subplot_spec=outer[1], hspace=0.32, wspace=0.25)
        inset_axes = [
            fig.add_subplot(right[0, 0]),
            fig.add_subplot(right[0, 1]),
            fig.add_subplot(right[1, 0]),
            fig.add_subplot(right[1, 1]),
        ]
        if n_in == 3:
            inset_axes[3].set_visible(False)

    wire_color = style.color("coast", theme)
    zone_color = style.color("nest", theme)
    pt_color = style.color("structure", theme)
    text_color = style.color("text", theme)
    bg_color = style.color("background", theme)

    def _draw_mesh_surface(ax, wire_lw: float, wire_alpha: float):
        if has_depth:
            pc = ax.tripcolor(
                nodes[:, 0], nodes[:, 1], tris, depth,
                shading="gouraud", cmap=field_cmap, vmin=vmin, vmax=vmax,
            )
        else:
            pc = ax.tripcolor(
                nodes[:, 0], nodes[:, 1], tris, facecolors=h_tri,
                cmap=field_cmap, vmin=vmin, vmax=vmax, edgecolors="none",
            )
        ax.triplot(
            nodes[:, 0], nodes[:, 1], tris,
            color=wire_color, lw=wire_lw, alpha=wire_alpha, zorder=3,
        )
        return pc

    def _draw_overlays(
        ax,
        *,
        show_legend_labels: bool = False,
        xlim: tuple[float, float] | None = None,
        ylim: tuple[float, float] | None = None,
    ):
        def _in_view(x: float, y: float) -> bool:
            if xlim is None or ylim is None:
                return True
            return xlim[0] <= x <= xlim[1] and ylim[0] <= y <= ylim[1]

        if markers is not None:
            mk = np.asarray(markers).ravel()
            for idx, k in enumerate(sorted(set(mk.tolist()) - {0})):
                sel = mk == k
                lbl = ("land" if k == MS.LAND_MARKER else f"side {k}") if show_legend_labels else None
                ax.plot(
                    nodes[sel, 0], nodes[sel, 1], ".", ms=2.0,
                    color=style.series(idx, theme), label=lbl, zorder=5,
                )
        for idx, z in enumerate(zones or []):
            bb = _zone_bbox(z)
            if bb is None:
                continue
            x0, y0, x1, y1 = bb
            if xlim is not None and ylim is not None:
                if x1 < xlim[0] or x0 > xlim[1] or y1 < ylim[0] or y0 > ylim[1]:
                    continue
            rect = patches.Rectangle(
                (x0, y0), x1 - x0, y1 - y0,
                fill=False, edgecolor=zone_color, lw=1.2, ls="--",
                label=("refinement zone" if (show_legend_labels and idx == 0) else None),
                zorder=6,
            )
            ax.add_patch(rect)
            zname = str(z.get("name") or f"zone {idx + 1}")
            lx_pos = max(x0, xlim[0]) if xlim is not None else x0
            ly_pos = min(y1, ylim[1]) if ylim is not None else y1
            if _in_view(lx_pos, ly_pos):
                ax.text(
                    lx_pos, ly_pos, f" {zname}", ha="left", va="bottom",
                    fontsize=7, fontweight="bold", color=zone_color,
                    bbox=dict(facecolor=bg_color, alpha=0.75, edgecolor="none", pad=0.8),
                    clip_on=True, zorder=8,
                )
        for idx, p in enumerate(points or []):
            xy = _point_xy(p)
            if xy is None:
                continue
            px, py = xy
            if not _in_view(px, py):
                continue
            ax.plot(
                px, py, marker=style.marker(idx, theme), ms=4.5, ls="none",
                color=pt_color, markeredgecolor=bg_color, markeredgewidth=0.6,
                label=("output point" if (show_legend_labels and idx == 0) else None),
                zorder=7,
            )
            pname = str(p.get("name") or f"P{idx + 1}")
            # Offset left if near right margin so labels stay inside axes
            x_hi = xlim[1] if xlim is not None else float(nodes[:, 0].max())
            x_lo = xlim[0] if xlim is not None else float(nodes[:, 0].min())
            near_right = (x_hi - px) < 0.18 * max(x_hi - x_lo, 1e-9)
            ax.annotate(
                pname, (px, py),
                xytext=(-4 if near_right else 4, 4),
                textcoords="offset points",
                ha="right" if near_right else "left",
                fontsize=7, fontweight="bold", color=text_color,
                bbox=dict(facecolor=bg_color, alpha=0.75, edgecolor="none", pad=0.8),
                annotation_clip=True, clip_on=True, zorder=8,
            )

    # Main panel
    pc_main = _draw_mesh_surface(ax_main, wire_lw=0.25, wire_alpha=0.45)
    _draw_overlays(ax_main, show_legend_labels=True)
    fig.colorbar(pc_main, ax=ax_main, shrink=0.88, pad=0.02, label=cbar_label)
    ax_main.set_aspect(aspect)
    ax_main.set_xlabel("Longitude (deg E)" if sph else "x (m)")
    ax_main.set_ylabel("Latitude (deg N)" if sph else "y (m)")
    ax_main.set_title(f"Mesh diagnostic: {base.name} ({q['nodes']:,} nodes, {q['triangles']:,} triangles)")
    handles, labels = ax_main.get_legend_handles_labels()
    if handles:
        ax_main.legend(loc="lower left", fontsize=7, markerscale=1.8, frameon=True,
                       facecolor=bg_color, framealpha=0.85, edgecolor=style.color("border", theme))

    # Inset panels
    for ax_in, spec in zip(inset_axes[:n_in], insets):
        _draw_mesh_surface(ax_in, wire_lw=0.45, wire_alpha=0.75)
        _draw_overlays(ax_in, show_legend_labels=False, xlim=spec["xlim"], ylim=spec["ylim"])
        ax_in.set_xlim(*spec["xlim"])
        ax_in.set_ylim(*spec["ylim"])
        ax_in.set_aspect(aspect)
        ax_in.set_title(spec["title"], fontsize=8.5)
        ax_in.tick_params(labelsize=7)

    # Quality summary box
    ax_qa.axis("off")
    status_str = "PASS" if q["ok"] else "FAIL"
    status_color = style.color("model", theme) if q["ok"] else style.color("guessed", theme)
    qa_lines = [
        f"Nodes: {q['nodes']:,}    Triangles: {q['triangles']:,}    "
        f"Coordinates: {'spherical (deg)' if sph else 'cartesian (m)'}",
        f"Edge length (m): min {edge_min:.1f}, max {edge_max:.1f}    "
        f"Angles (deg): min {q['min_angle']:.1f}, max {q['max_angle']:.1f} (SWAN max {MS.SWAN_MAX_ANGLE:g})",
        (f"Neighbour size ratio (node-based): p90 = {q['node_size_ratio']['p90']:.2f}, "
         f"max = {q['node_size_ratio']['max']:.2f}    " if "node_size_ratio" in q else
         f"Neighbour size ratio: p99 = {q['size_ratio_p99']:.3f}, max = {q['size_ratio_max']:.3f}    ") +
        f"Hard checks: {len(q['hard'])} failed, {len(q['warn'])} warnings",
    ]
    box_rect = patches.FancyBboxPatch(
        (0.0, 0.04), 1.0, 0.92,
        boxstyle="round,pad=0.02,rounding_size=0.03",
        transform=ax_qa.transAxes,
        facecolor=style.color("light_fill", theme),
        edgecolor=style.color("border", theme),
        linewidth=0.9,
    )
    ax_qa.add_patch(box_rect)
    ax_qa.text(
        0.02, 0.86, f"Mesh QA: {status_str}",
        transform=ax_qa.transAxes, ha="left", va="top",
        fontsize=9, fontweight="bold", color=status_color,
    )
    ax_qa.text(
        0.02, 0.62, "\n".join(qa_lines),
        transform=ax_qa.transAxes, ha="left", va="top",
        fontsize=7.8, color=text_color, linespacing=1.45,
    )

    out_path = Path(out) if out is not None else base.parent / f"{base.name}_mesh_diag.png"
    units = {"edge_length": "m", "element_size": "m", "angle": "deg"}
    if has_depth:
        units["depth"] = "m"
    sources = [str(base.with_suffix(".node"))]
    if has_depth:
        sources.append(str(base.with_suffix(".bot")))

    return style.save(
        fig,
        out_path,
        theme=theme,
        close=True,
        meta={
            "figure_id": "I4",
            "caption": (
                f"Diagnostic mesh figure for {base.name} ({q['nodes']:,} nodes, "
                f"{q['triangles']:,} triangles; QA {status_str}): "
                f"{'bathymetry' if has_depth else 'element size'} with mesh wireframe, "
                f"boundary markers, refinement insets, and quality metrics."
            ),
            "units": units,
            "sources": sources,
            "source_footer": "Source: swan-agent mesh QA",
        },
    )
