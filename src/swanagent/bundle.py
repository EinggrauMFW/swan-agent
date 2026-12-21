"""Reproducibility bundle exporter and verifier for swan-agent analyses.

Packages requests, generated SWAN specs/command files, reproduction commands,
software/SWAN/git versions, figure sidecars, standards_meta summaries, and
SHA-256 hashes of all inputs and outputs into one portable folder or zip.

Large binary/grid files (.nc, .mat, .hot, .bot, .wnd, .spc, .gif, or files
exceeding ``max_copy_mb``) are hashed (SHA-256) and recorded in ``manifest.json``
without being copied unless ``include_large_data=True``.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from . import __version__ as SWANAGENT_VERSION
from .standards import standards_meta

BUNDLE_VERSION = "1.0"
SUPPORTED_BUNDLE_VERSIONS = frozenset({"1.0"})
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
RUNNABLE_ROLES = frozenset({"swn", "request", "spec"})
OPTIONAL_ROLES = frozenset({"figure", "sidecar", "report", "document", "log", "result_json", "bibliography"})


class RestoredInputError(RuntimeError):
    """Raised when pre-flight verification of a restored bundle fails before launch."""

    def __init__(self, message: str, *, report: dict):
        super().__init__(message)
        self.report = report

# Never packaged: credential files a user might keep next to a run (CDS key, env files)
SKIP_FILE_NAMES = {".cdsapirc", ".env", ".netrc", "credentials.json"}

# Extensions treated as large data/binary by default (hashed in manifest, not copied unless requested)
LARGE_DATA_EXTS = {
    ".nc", ".nc4", ".cdf", ".grib", ".grib2", ".grb", ".zarr",
    ".mat", ".hot", ".bot", ".wnd", ".cur", ".wlv", ".spc", ".spc2d",
    ".gif", ".mp4", ".avi", ".tif", ".tiff", ".h5", ".hdf5",
    ".node", ".ele", ".14", ".msh", ".npz", ".npy",
}

FIGURE_EXTS = {".png", ".pdf", ".svg", ".jpg", ".jpeg", ".eps"}

SKIP_DIR_NAMES = {"__pycache__", ".git", ".pytest_cache", ".venv", "venv"}

KEY_PACKAGES = (
    "numpy",
    "scipy",
    "PyYAML",
    "matplotlib",
    "xarray",
    "pandas",
    "netCDF4",
    "cmocean",
    "colorspacious",
    "shapely",
    "triangle",
)


def _sha256_file(path: Path, chunk_size: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


# run files that can name a folder of the computer they were made on (outcome.json, report.txt, ...)
TEXT_SUFFIXES = {".json", ".txt", ".md", ".yaml", ".yml", ".csv", ".swn", ".prt", ".log"}


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _home_relative(path: str | None) -> str | None:
    """Replace the user's home folder with ``~`` so a shared bundle does not carry a username."""
    if not path:
        return path
    home = str(Path.home())
    rest = path[len(home):]
    return "~" + rest if len(home) > 3 and path.startswith(home) and rest[:1] in ("", "/", "\\") else path


def _holds_home_path(path: Path) -> bool:
    """True if a text file names the user's home folder (plain, JSON-escaped or with / on Windows)."""
    home = str(Path.home())
    if len(home) <= 3 or path.suffix.lower() not in TEXT_SUFFIXES:
        return False
    forms = {home, home.replace("\\", "\\\\"), home.replace("\\", "/")}
    return any(f.encode("utf-8") in path.read_bytes() for f in forms)


def _git_info(cwd: Path | None = None) -> dict:
    """Best-effort git commit, branch, and dirty flag of the swan-agent checkout (not the caller's cwd)."""
    here = str(cwd or Path(__file__).resolve().parent)
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=here, stderr=subprocess.DEVNULL, text=True, timeout=5
        ).strip()
        short = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=here, stderr=subprocess.DEVNULL, text=True, timeout=5
        ).strip()
        branch = subprocess.check_output(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=here, stderr=subprocess.DEVNULL, text=True, timeout=5
        ).strip()
        status = subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=here, stderr=subprocess.DEVNULL, text=True, timeout=5
        ).strip()
        return {"commit": commit, "short_commit": short, "branch": branch, "dirty": bool(status)}
    except Exception:
        return {"commit": None, "short_commit": None, "branch": None, "dirty": None}


def _swan_info() -> dict:
    """Best-effort SWAN executable path and version string."""
    exe = None
    try:
        from swan_runner import find_swan
        found = find_swan()
        exe = str(found) if found else None
    except Exception:
        exe = os.environ.get("SWAN_EXE") or shutil.which("swan") or shutil.which("swan.exe")
    return {"executable": _home_relative(exe)}


def _environment_info() -> dict:
    pkgs: dict[str, str] = {}
    for pkg in KEY_PACKAGES:
        try:
            pkgs[pkg] = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            continue
    return {
        "swanagent_version": SWANAGENT_VERSION,
        "python_version": platform.python_version(),
        "python_executable": _home_relative(sys.executable),
        "platform": platform.platform(),
        "swan": _swan_info(),
        "packages": pkgs,
    }


def _classify_role(path: Path) -> str:
    name = path.name.lower()
    ext = path.suffix.lower()
    if "project-context" in name or "project_context" in name:
        return "context"
    if ext == ".swn":
        return "swn"
    if ext in {".yaml", ".yml"}:
        if "spec" in name:
            return "spec"
        return "request"
    if ext in FIGURE_EXTS:
        return "figure"
    if ext == ".json":
        # Sidecar vs result_json checked later when reading JSON
        return "json"
    if ext in {".md", ".html"}:
        if "report" in name or "summary" in name:
            return "report"
        return "document"
    if ext in {".csv", ".tsv", ".tab"}:
        return "table"
    if ext in {".txt", ".log", ".prt", ".erf"}:
        return "log"
    if ext in {".bib"}:
        return "bibliography"
    if ext in LARGE_DATA_EXTS:
        return "data"
    return "other"


def _is_figure_sidecar(data: object, json_path: Path) -> bool:
    if not isinstance(data, dict):
        return False
    # Written by swanagent.style.write_sidecar
    if {"caption", "theme", "direction_convention"}.issubset(data.keys()):
        return True
    if "figure" in data and "theme" in data:
        return True
    # Also check sibling image with same stem
    for ext in FIGURE_EXTS:
        if json_path.with_suffix(ext).exists():
            if "caption" in data or "theme" in data:
                return True
    return False


def _extract_commands_from_markdown(text: str) -> list[str]:
    """Pull swanagent / python scripts/... commands from fenced code blocks."""
    found: list[str] = []
    in_fence = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence and (
            line.startswith("swanagent ")
            or line.startswith("python -m swanagent")
            or line.startswith("python scripts/")
            or line.startswith("python3 scripts/")
        ):
            if line not in found:
                found.append(line)
    return found


def _safe_label(path: Path, used: set[str]) -> str:
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", path.name).strip("_") or "source"
    label = base
    idx = 2
    while label in used:
        label = f"{base}_{idx}"
        idx += 1
    used.add(label)
    return label


def _should_skip_file(fname: str) -> bool:
    """Exclude credential files and unfinished atomic run_record / batch marker temp files."""
    if fname in SKIP_FILE_NAMES:
        return True
    return fname.startswith((".run_record.json.", ".batch_done.json.")) and fname.endswith(".tmp")


def _iter_source_files(src: Path) -> list[tuple[Path, str]]:
    """Return list of (abs_path, rel_posix_path_inside_source)."""
    if src.is_file():
        return [] if _should_skip_file(src.name) else [(src, src.name)]
    out: list[tuple[Path, str]] = []
    for root, dirs, files in os.walk(src):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIR_NAMES)
        for fname in sorted(files):
            if _should_skip_file(fname):
                continue
            p = Path(root) / fname
            rel = p.relative_to(src).as_posix()
            out.append((p, rel))
    return out


def _should_copy(path: Path, role: str, size_bytes: int, *, include_large_data: bool,
                 max_copy_bytes: int, include_figures: bool) -> bool:
    if role == "figure" and not include_figures:
        return False
    if include_large_data:
        return True
    if path.suffix.lower() in LARGE_DATA_EXTS:
        return False
    if size_bytes > max_copy_bytes:
        return False
    return True


def _render_bundle_readme(manifest: dict) -> str:
    lines: list[str] = [
        f"# Reproducibility Bundle: {manifest['name']}",
        "",
        f"- **Bundle version:** `{manifest['bundle_version']}`",
        f"- **Created (UTC):** `{manifest['created_utc']}`",
        f"- **swan-agent version:** `{manifest['environment']['swanagent_version']}`",
        f"- **Python:** `{manifest['environment']['python_version']}` ({manifest['environment']['platform']})",
    ]
    git = manifest.get("git") or {}
    if git.get("short_commit"):
        dirty = " (dirty working tree)" if git.get("dirty") else ""
        lines.append(f"- **Git:** `{git['short_commit']}` on `{git.get('branch')}`{dirty}")
    swan_exe = (manifest["environment"].get("swan") or {}).get("executable")
    if swan_exe:
        lines.append(f"- **SWAN executable:** `{swan_exe}`")
    if manifest.get("project_context"):
        lines.append(f"- **Project context:** `{manifest['project_context']}`")
    if manifest.get("notes"):
        lines.extend(["", "## Notes", "", str(manifest["notes"])])

    cmds = manifest.get("commands") or []
    if cmds:
        lines.extend(["", "## Reproduction commands", "", "```bash"])
        lines.extend(cmds)
        lines.append("```")

    sm = manifest.get("standards_meta") or {}
    if any(sm.get(k) for k in ("workflows", "guessed_inputs", "defaulted_inputs", "extrapolated", "not_assessed")):
        lines.extend(["", "## Disclosed assumptions & caveats (aggregated `standards_meta`)", ""])
        if sm.get("workflows"):
            lines.append(f"- **Workflows:** {', '.join(sm['workflows'])}")
        for key, label in (
            ("guessed_inputs", "Guessed inputs"),
            ("defaulted_inputs", "Defaulted inputs"),
            ("extrapolated", "Extrapolated"),
            ("not_assessed", "Not assessed"),
            ("caveats", "Caveats"),
        ):
            vals = sm.get(key) or []
            if vals:
                lines.append(f"- **{label}:**")
                for v in vals:
                    lines.append(f"  - {v}")

    figs = manifest.get("figures") or []
    if figs:
        lines.extend(["", f"## Figures ({len(figs)} sidecar(s))", ""])
        for f in figs:
            theme = f.get("theme") or "unknown"
            cap = (f.get("caption") or "").replace("\n", " ").strip()
            if len(cap) > 120:
                cap = cap[:117] + "..."
            lines.append(f"- `{f['bundle_path']}` (theme `{theme}`): {cap}")

    files = manifest.get("files") or []
    copied = [f for f in files if f["copied"]]
    hashed_only = [f for f in files if not f["copied"]]
    lines.extend([
        "",
        "## Inventory",
        "",
        f"- **Copied files:** {len(copied)} (verified via `checksums.sha256`)",
        f"- **Hashed-only files (large data / skipped):** {len(hashed_only)} (SHA-256 recorded in `manifest.json`)",
    ])
    if hashed_only:
        lines.extend([
            "",
            "## Recovery instructions for hashed-only / restricted files",
            "",
            "These files were not copied into the bundle. Restore them with exact SHA-256 verification "
            "via `--data-dir`; never silently substitute a newer or modified dataset.",
            "",
        ])
        for f in hashed_only:
            rel = f.get("source_rel") or f.get("original_path") or "unknown"
            sha = (f.get("sha256") or "")[:16]
            rec = f.get("recovery") or "Supply the exact original file matching the recorded SHA-256."
            lines.append(f"- `{rel}` (`sha256:{sha}...`, {f.get('size_bytes', 0)} bytes): {rec}")
    lines.extend([
        "",
        "Verify or restore this bundle on any machine with:",
        "",
        "```bash",
        "swanagent export --verify <bundle-dir-or-zip>",
        "swanagent export --restore <bundle-dir-or-zip> -o <dest-dir> [--data-dir <local-data-dir>]",
        "```",
        "",
    ])
    return "\n".join(lines)


def _default_recovery_note(source_rel: str, digest: str) -> str:
    return (
        f"Provide the original file for '{source_rel}' matching exact SHA-256 {digest}; "
        "do not silently replace it with a newer dataset."
    )


def _lookup_recovery_note(
    recovery_notes: dict[str, str] | None,
    source_rel: str,
    rel_p: str,
    fname: str,
    digest: str,
) -> str:
    if recovery_notes:
        for key in (source_rel, rel_p, fname):
            if key in recovery_notes and recovery_notes[key]:
                return str(recovery_notes[key])
    return _default_recovery_note(source_rel, digest)


def export_bundle(
    sources: Iterable[str | Path],
    out: str | Path,
    *,
    zip_archive: bool = False,
    name: str | None = None,
    commands: Iterable[str] | None = None,
    project_context: str | Path | None = None,
    include_large_data: bool = False,
    max_copy_mb: float = 25.0,
    include_figures: bool = True,
    notes: str | None = None,
    recovery_notes: dict[str, str] | None = None,
) -> dict:
    """Export one or more swan-agent runs/outputs into a reproducibility bundle.

    Parameters
    ----------
    sources : iterable of path-like
        Run folders, workflow output directories, or individual files to package.
    out : path-like
        Destination folder or ``.zip`` file path. If ``out`` ends with ``.zip``,
        ``zip_archive`` is enabled automatically.
    zip_archive : bool
        When True, write a single ``.zip`` archive (adding ``.zip`` if needed).
    name : str, optional
        Human-readable bundle name (defaults to the output stem).
    commands : iterable of str, optional
        Explicit CLI commands to record in ``manifest.json`` and ``commands.txt``.
    project_context : path-like, optional
        Path to a ``project-context.md`` file to include at the bundle root.
    include_large_data : bool
        Copy large data/binary files too (default False: hash them in manifest only).
    max_copy_mb : float
        Files larger than this threshold (MB) are hashed only unless ``include_large_data``.
    include_figures : bool
        Include figure images (.png, .pdf, .svg, ...) in the bundle (default True).
    notes : str, optional
        Free-text note stored in ``manifest.json`` and ``README.md``.

    Returns
    -------
    dict
        Summary dict including ``bundle_path``, ``zip``, ``manifest``, ``copied_count``,
        and ``hashed_only_count``.
    """
    src_paths = [Path(s).resolve() for s in sources]
    if not src_paths:
        raise ValueError("At least one source file or directory is required.")
    for sp in src_paths:
        if not sp.exists():
            raise FileNotFoundError(f"Source path not found: {sp}")

    out_path = Path(out).resolve()
    if out_path.suffix.lower() == ".zip":
        zip_archive = True
    elif zip_archive:
        out_path = out_path.with_suffix(".zip")

    bundle_name = name or out_path.stem
    max_copy_bytes = int(max(0.0, float(max_copy_mb)) * 1024 * 1024)

    cmd_list: list[str] = []
    for c in (commands or []):
        c_clean = str(c).strip()
        if c_clean and c_clean not in cmd_list:
            cmd_list.append(c_clean)

    # Validate project_context and pre-select eligible files across all sources
    # BEFORE creating any destination or truncating an existing bundle (R04-110-01).
    ctx_src: Path | None = None
    if project_context is not None:
        ctx_src = Path(project_context).resolve()
        if not ctx_src.exists():
            raise FileNotFoundError(f"Project context file not found: {ctx_src}")

    used_labels: set[str] = set()
    selected_by_source: list[tuple[Path, str, list[tuple[Path, str, str]]]] = []
    has_qualifying_entry = False
    for sp in src_paths:
        label = _safe_label(sp, used_labels)
        picked = [(abs_p, rel_p, _classify_role(abs_p)) for abs_p, rel_p in _iter_source_files(sp)]
        if picked:
            selected_by_source.append((sp, label, picked))
            if any(role != "context" for _, _, role in picked):
                has_qualifying_entry = True
    if not has_qualifying_entry:
        raise ValueError("No eligible files to export after filtering")

    # Stage into a directory (temp dir if building a zip, target dir otherwise)
    tmp_ctx = tempfile.TemporaryDirectory(prefix="swanagent_bundle_") if zip_archive else None
    try:
        stage = Path(tmp_ctx.name) if tmp_ctx else out_path
        if not zip_archive:
            stage.mkdir(parents=True, exist_ok=True)

        file_entries: list[dict] = []
        figure_sidecars: list[dict] = []
        agg_workflows: set[str] = set()
        agg_guessed: set[str] = set()
        agg_defaulted: set[str] = set()
        agg_extrap: set[str] = set()
        agg_not_assessed: set[str] = set()
        agg_caveats: set[str] = set()
        context_bundle_rel: str | None = None

        # Copy explicit project-context.md if supplied
        if ctx_src is not None:
            ctx_rel = "project-context.md"
            ctx_dst = stage / ctx_rel
            shutil.copy2(ctx_src, ctx_dst)
            digest = _sha256_file(ctx_src)
            context_bundle_rel = ctx_rel
            file_entries.append({
                "bundle_path": ctx_rel,
                "original_path": _home_relative(str(ctx_src)),
                "role": "context",
                "size_bytes": ctx_src.stat().st_size,
                "sha256": digest,
                "copied": True,
            })

        # Process pre-selected eligible files (single enumeration)
        for sp, label, picked in selected_by_source:
            for abs_p, rel_p, role in picked:
                size_bytes = abs_p.stat().st_size
                digest = _sha256_file(abs_p)
                bundle_rel = f"artifacts/{label}/{rel_p}"

                # Inspect JSONs for sidecars & standards_meta
                if role == "json" and size_bytes <= 10 * 1024 * 1024:
                    try:
                        parsed = json.loads(abs_p.read_text(encoding="utf-8"))
                    except Exception:
                        parsed = None
                    if _is_figure_sidecar(parsed, abs_p):
                        role = "sidecar"
                        figure_sidecars.append({
                            "bundle_path": bundle_rel,
                            "theme": parsed.get("theme"),
                            "caption": parsed.get("caption"),
                            "units": parsed.get("units"),
                            "direction_convention": parsed.get("direction_convention"),
                            "vertical_datum": parsed.get("vertical_datum"),
                            "sources": parsed.get("sources") or [],
                            "guessed_inputs": parsed.get("guessed_inputs") or [],
                            "defaulted_inputs": parsed.get("defaulted_inputs") or [],
                            "extrapolated": parsed.get("extrapolated") or [],
                            "unsafe_palette": bool(parsed.get("unsafe_palette", False)),
                        })
                    elif isinstance(parsed, dict):
                        role = "result_json"
                        sm = parsed.get("standards_meta")
                        if isinstance(sm, dict):
                            if sm.get("workflow"):
                                agg_workflows.add(str(sm["workflow"]))
                            for item in sm.get("guessed_inputs") or []:
                                agg_guessed.add(str(item))
                            for item in sm.get("defaulted_inputs") or []:
                                agg_defaulted.add(str(item))
                            for item in sm.get("extrapolated") or []:
                                agg_extrap.add(str(item))
                            for item in sm.get("not_assessed") or []:
                                agg_not_assessed.add(str(item))
                            for item in sm.get("caveats") or []:
                                agg_caveats.add(str(item))

                # Auto-detect project-context.md inside sources if none given explicitly
                if role == "context" and context_bundle_rel is None:
                    context_bundle_rel = bundle_rel

                # Auto-extract reproduction commands from reports or commands.txt
                if role == "report" and abs_p.suffix.lower() == ".md" and size_bytes <= 5 * 1024 * 1024:
                    try:
                        for c in _extract_commands_from_markdown(abs_p.read_text(encoding="utf-8", errors="replace")):
                            if c not in cmd_list:
                                cmd_list.append(c)
                    except Exception:
                        pass
                elif abs_p.name.lower() == "commands.txt" and size_bytes <= 1024 * 1024:
                    try:
                        for raw in abs_p.read_text(encoding="utf-8", errors="replace").splitlines():
                            c = raw.strip()
                            if c and not c.startswith("#") and c not in cmd_list:
                                cmd_list.append(c)
                    except Exception:
                        pass

                copy_it = _should_copy(
                    abs_p, role, size_bytes,
                    include_large_data=include_large_data,
                    max_copy_bytes=max_copy_bytes,
                    include_figures=include_figures,
                )
                if copy_it:
                    dst = stage / bundle_rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(abs_p, dst)

                entry_obj = {
                    "bundle_path": bundle_rel if copy_it else None,
                    "source_rel": f"{label}/{rel_p}",
                    "original_path": _home_relative(str(abs_p)),
                    "role": role,
                    "size_bytes": size_bytes,
                    "sha256": digest,
                    "copied": copy_it,
                }
                if not copy_it:
                    entry_obj["recovery"] = _lookup_recovery_note(
                        recovery_notes, f"{label}/{rel_p}", rel_p, abs_p.name, digest
                    )
                file_entries.append(entry_obj)

        if not any(e.get("role") != "context" for e in file_entries):
            raise ValueError("No eligible files to export after filtering")

        # Write commands.txt if we have any
        if cmd_list:
            (stage / "commands.txt").write_text("\n".join(cmd_list) + "\n", encoding="utf-8")

        bundle_meta = standards_meta(
            workflow="reproducibility_bundle",
            standards=[],
            guessed_inputs=sorted(agg_guessed),
            defaulted_inputs=sorted(agg_defaulted),
            extrapolated=sorted(agg_extrap),
            not_assessed=sorted(agg_not_assessed),
            caveats=sorted(agg_caveats),
        )
        bundle_meta["workflows"] = sorted(agg_workflows)
        manifest = {
            "bundle_version": BUNDLE_VERSION,
            "name": bundle_name,
            "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "git": _git_info(),
            "environment": _environment_info(),
            "sources": [_home_relative(str(sp)) for sp in src_paths],
            "project_context": context_bundle_rel,
            "commands": cmd_list,
            "notes": notes,
            "options": {
                "include_large_data": include_large_data,
                "max_copy_mb": max_copy_mb,
                "include_figures": include_figures,
            },
            "standards_meta": bundle_meta,
            "figures": figure_sidecars,
            "files": file_entries,
        }

        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        (stage / "README.md").write_text(_render_bundle_readme(manifest), encoding="utf-8")

        # Write checksums.sha256 for every copied file + manifest.json + README.md (+ commands.txt)
        checksum_lines: list[str] = []
        for entry in file_entries:
            if entry["copied"] and entry["bundle_path"]:
                checksum_lines.append(f"{entry['sha256']}  {entry['bundle_path']}")
        for meta_name in ("manifest.json", "README.md", "commands.txt"):
            mp = stage / meta_name
            if mp.exists():
                checksum_lines.append(f"{_sha256_file(mp)}  {meta_name}")
        (stage / "checksums.sha256").write_text("\n".join(checksum_lines) + "\n", encoding="utf-8")

        if zip_archive:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for root, dirs, files in os.walk(stage):
                    dirs.sort()
                    for fname in sorted(files):
                        fp = Path(root) / fname
                        arcname = fp.relative_to(stage).as_posix()
                        zf.write(fp, arcname)

        # copied run files keep their exact bytes (their SHA-256 is the evidence), so name the ones
        # that still show the home folder; the user decides whether to share them
        home_paths = [e["bundle_path"] for e in file_entries
                      if e["copied"] and e["bundle_path"] and _holds_home_path(stage / e["bundle_path"])]
        copied_count = sum(1 for e in file_entries if e["copied"])
        hashed_only_count = sum(1 for e in file_entries if not e["copied"])
        return {
            "ok": True,
            "bundle_path": str(out_path),
            "zip": zip_archive,
            "name": bundle_name,
            "copied_count": copied_count,
            "hashed_only_count": hashed_only_count,
            "home_paths": home_paths,
            "figure_sidecars": len(figure_sidecars),
            "commands": len(cmd_list),
            "manifest": manifest,
        }
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()


def verify_bundle(bundle_path: str | Path) -> dict:
    """Verify integrity of a reproducibility bundle folder or ``.zip`` archive.

    Checks that ``manifest.json`` exists, every copied file listed in the manifest
    is present with a matching SHA-256 hash, and ``checksums.sha256`` (if present)
    matches every listed file.
    """
    bp = Path(bundle_path).resolve()
    errors: list[str] = []
    missing: list[str] = []
    mismatched: list[str] = []

    if not bp.exists():
        return {
            "ok": False,
            "bundle_path": str(bp),
            "checked": 0,
            "hashed_only": 0,
            "missing": [],
            "mismatched": [],
            "errors": [f"Bundle not found: {bp}"],
        }

    is_zip = bp.is_file() and bp.suffix.lower() == ".zip"
    if not is_zip and not bp.is_dir():
        return {
            "ok": False,
            "bundle_path": str(bp),
            "checked": 0,
            "hashed_only": 0,
            "missing": [],
            "mismatched": [],
            "errors": [f"Bundle must be a directory or .zip file: {bp}"],
        }

    def _read_bytes(rel: str) -> bytes | None:
        if is_zip:
            with zipfile.ZipFile(bp, "r") as zf:
                try:
                    return zf.read(rel)
                except KeyError:
                    return None
        p = bp / rel
        if not p.exists():
            return None
        return p.read_bytes()

    def _hash_rel(rel: str) -> str | None:
        if is_zip:
            with zipfile.ZipFile(bp, "r") as zf:
                try:
                    with zf.open(rel, "r") as fh:
                        h = hashlib.sha256()
                        while True:
                            chunk = fh.read(1 << 20)
                            if not chunk:
                                break
                            h.update(chunk)
                        return h.hexdigest()
                except KeyError:
                    return None
        p = bp / rel
        if not p.exists():
            return None
        return _sha256_file(p)

    raw_manifest = _read_bytes("manifest.json")
    if raw_manifest is None:
        return {
            "ok": False,
            "bundle_path": str(bp),
            "checked": 0,
            "hashed_only": 0,
            "missing": ["manifest.json"],
            "mismatched": [],
            "errors": ["manifest.json is missing from bundle"],
        }

    try:
        manifest = json.loads(raw_manifest.decode("utf-8"))
    except Exception as exc:
        return {
            "ok": False,
            "bundle_path": str(bp),
            "checked": 0,
            "hashed_only": 0,
            "missing": [],
            "mismatched": [],
            "errors": [f"manifest.json is not valid JSON: {exc}"],
        }

    manifest_errors, _ = _validate_manifest(manifest, require_runnable=False)
    errors.extend(manifest_errors)

    checked = 0
    hashed_only = 0
    for entry in (manifest.get("files") or []) if isinstance(manifest, dict) and isinstance(manifest.get("files"), list) else []:
        if not isinstance(entry, dict):
            continue
        if not entry.get("copied"):
            hashed_only += 1
            continue
        rel = entry.get("bundle_path")
        expected = entry.get("sha256")
        if not rel or not expected or not _SHA256_RE.match(str(expected).strip().lower()):
            continue
        actual = _hash_rel(rel)
        if actual is None:
            missing.append(rel)
        elif actual != expected:
            mismatched.append(rel)
        else:
            checked += 1

    # Also verify checksums.sha256 if present
    raw_sums = _read_bytes("checksums.sha256")
    if raw_sums is not None:
        for raw_line in raw_sums.decode("utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            parts = line.split("  ", 1)
            if len(parts) != 2:
                errors.append(f"Malformed checksum line: {line}")
                continue
            expected, rel = parts
            actual = _hash_rel(rel)
            if actual is None:
                if rel not in missing:
                    missing.append(rel)
            elif actual != expected:
                if rel not in mismatched:
                    mismatched.append(rel)

    ok = not errors and not missing and not mismatched
    return {
        "ok": ok,
        "bundle_path": str(bp),
        "bundle_version": manifest.get("bundle_version"),
        "name": manifest.get("name"),
        "checked": checked,
        "hashed_only": hashed_only,
        "missing": missing,
        "mismatched": mismatched,
        "errors": errors,
    }


def _validate_manifest(manifest: object, *, require_runnable: bool = False) -> tuple[list[str], list[dict]]:
    """Shared manifest validation for verify_bundle, restore_bundle, and check_restored_inputs.

    Returns ``(errors, runnable_entries)``.
    """
    errors: list[str] = []
    runnable: list[dict] = []
    if not isinstance(manifest, dict):
        return ["manifest.json root must be a JSON object"], []
    ver = manifest.get("bundle_version")
    if not ver or str(ver) not in SUPPORTED_BUNDLE_VERSIONS:
        errors.append(f"Unsupported or missing bundle_version: {ver!r}")
    files = manifest.get("files")
    if not isinstance(files, list) or len(files) == 0:
        errors.append("manifest.json has no file entries ('files' must be a non-empty list)")
        return errors, []
    for idx, entry in enumerate(files):
        if not isinstance(entry, dict):
            errors.append(f"Malformed file entry at index {idx}: expected dict")
            continue
        sha = str(entry.get("sha256") or "").strip().lower()
        if not _SHA256_RE.match(sha):
            errors.append(f"Invalid or missing sha256 for entry {entry.get('source_rel') or idx!r}")
        if entry.get("copied") and not entry.get("bundle_path"):
            errors.append(f"Copied entry {entry.get('source_rel') or idx!r} is missing bundle_path")
        if not entry.get("copied") and not entry.get("source_rel"):
            errors.append(f"Hashed-only entry at index {idx} is missing source_rel")
        role = str(entry.get("role") or "").lower()
        if role in RUNNABLE_ROLES:
            runnable.append(entry)
    if require_runnable and not runnable:
        errors.append("No runnable entry point (.swn, request, or spec) found in manifest")
    return errors, runnable


_SPEC_KEYS = frozenset({"grid", "cgrid", "compute", "mode", "outputs", "inputs"})
_REQUEST_KEYS = frozenset({"domain", "bathymetry", "waves", "site", "coordinates", "points", "wind", "nests"})


def _classify_runnable_file(path: Path, role: str) -> str | None:
    """Return ``'swn'``, ``'spec'``, ``'request'``, or ``None`` if not a runnable SWAN entry."""
    ext = path.suffix.lower()
    if ext == ".swn" or role == "swn":
        return "swn" if ext == ".swn" and path.is_file() else None
    if ext in (".yaml", ".yml") and path.is_file():
        try:
            import yaml
            data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
        except Exception:
            return None
        if not isinstance(data, dict):
            return None
        if "project" in data and any(k in data for k in _SPEC_KEYS):
            return "spec"
        if any(k in data for k in _REQUEST_KEYS):
            return "request"
        if "project" in data and "spec" in path.name.lower():
            return "spec"
    return None


def _is_optional_omission(entry: dict) -> bool:
    return (not entry.get("copied")) and str(entry.get("role") or "").lower() in OPTIONAL_ROLES
def _safe_dest_path(root: Path, rel: str) -> Path:
    """Resolve ``rel`` under ``root`` while rejecting path traversal outside ``root``."""
    target = (root / rel).resolve()
    root_res = root.resolve()
    if root_res != target and root_res not in target.parents:
        raise ValueError(f"Unsafe path in bundle manifest: {rel!r}")
    return target


def _find_external_candidates(source_rel: str, data_dirs: list[Path]) -> list[Path]:
    rel_path = Path(source_rel)
    without_label = Path(*rel_path.parts[1:]) if len(rel_path.parts) > 1 else rel_path
    cands: list[Path] = []
    seen: set[Path] = set()
    for d in data_dirs:
        for sub in (Path("artifacts") / rel_path, rel_path, without_label, Path(rel_path.name)):
            p = (d / sub).resolve()
            if p not in seen and p.is_file():
                seen.add(p)
                cands.append(p)
    return cands


def restore_bundle(
    bundle_path: str | Path,
    dest: str | Path,
    *,
    data_dirs: Iterable[str | Path] | None = None,
    verify_first: bool = True,
) -> dict:
    """Restore a reproducibility bundle (folder or ``.zip``) into ``dest`` outside its original dir.

    Separates archive integrity (``archive_ok``) from runnable readiness (``ready_to_run``):
    - Validates manifest schema, version, entry hashes, and presence of a runnable entry point.
    - Excluded optional outputs (figures, sidecars, reports, logs) are listed in ``omitted_optional``
      rather than blocking ``ready_to_run``.
    - Resolves hashed-only required inputs strictly by exact SHA-256 from ``data_dirs``; never
      silently swaps in a newer or modified dataset.
    """
    bp = Path(bundle_path).resolve()
    dest_path = Path(dest).resolve()
    search_dirs = [Path(d).resolve() for d in (data_dirs or [])]

    errors: list[str] = []
    missing_inputs: list[dict] = []
    mismatched_inputs: list[dict] = []
    restored_external: list[dict] = []
    omitted_optional: list[dict] = []
    archive_ok = True

    if verify_first:
        ver = verify_bundle(bp)
        archive_ok = bool(ver["ok"])
        if not archive_ok:
            return {
                "ok": False,
                "archive_ok": False,
                "ready_to_run": False,
                "bundle_path": str(bp),
                "dest": str(dest_path),
                "restored_copied": 0,
                "restored_external": [],
                "missing_inputs": [],
                "mismatched_inputs": [],
                "omitted_optional": [],
                "entry_points": [],
                "errors": list(ver.get("errors") or [])
                + [f"missing in bundle: {m}" for m in ver.get("missing") or []]
                + [f"mismatched in bundle: {m}" for m in ver.get("mismatched") or []],
            }

    is_zip = bp.is_file() and bp.suffix.lower() == ".zip"
    if not is_zip and not bp.is_dir():
        return {
            "ok": False,
            "archive_ok": False,
            "ready_to_run": False,
            "bundle_path": str(bp),
            "dest": str(dest_path),
            "restored_copied": 0,
            "restored_external": [],
            "missing_inputs": [],
            "mismatched_inputs": [],
            "omitted_optional": [],
            "entry_points": [],
            "errors": [f"Bundle must be a directory or .zip file: {bp}"],
        }

    dest_path.mkdir(parents=True, exist_ok=True)

    # Extract/copy bundle contents
    if is_zip:
        with zipfile.ZipFile(bp, "r") as zf:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            for info in zf.infolist():
                if info.is_dir():
                    continue
                target = _safe_dest_path(dest_path, info.filename)
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src_f, target.open("wb") as dst_f:
                    shutil.copyfileobj(src_f, dst_f)
    else:
        manifest = json.loads((bp / "manifest.json").read_text(encoding="utf-8"))
        for root, dirs, files in os.walk(bp):
            dirs.sort()
            for fname in sorted(files):
                src_p = Path(root) / fname
                rel = src_p.relative_to(bp).as_posix()
                target = _safe_dest_path(dest_path, rel)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_p, target)

    manifest_errors, runnable_entries = _validate_manifest(manifest, require_runnable=True)
    errors.extend(manifest_errors)

    restored_copied = 0
    entry_points: list[str] = []
    for entry in (manifest.get("files") or []) if isinstance(manifest, dict) and isinstance(manifest.get("files"), list) else []:
        if not isinstance(entry, dict):
            continue
        if entry.get("copied"):
            restored_copied += 1
            if entry.get("bundle_path"):
                target_c = _safe_dest_path(dest_path, entry["bundle_path"])
                if _classify_runnable_file(target_c, str(entry.get("role") or "")) is not None:
                    entry_points.append(str(target_c))
            continue
        source_rel = entry.get("source_rel") or ""
        expected = entry.get("sha256") or ""
        if _is_optional_omission(entry):
            omitted_optional.append({
                "source_rel": source_rel,
                "role": entry.get("role"),
                "expected_sha256": expected,
            })
            continue

        recovery = entry.get("recovery") or _default_recovery_note(source_rel, expected)
        target = _safe_dest_path(dest_path, f"artifacts/{source_rel}")

        if target.is_file() and _sha256_file(target) == expected:
            restored_external.append({
                "source_rel": source_rel,
                "from_path": str(target),
                "dest_path": str(target),
                "sha256": expected,
            })
            if str(entry.get("role") or "").lower() in RUNNABLE_ROLES:
                entry_points.append(str(target))
            continue

        cands = _find_external_candidates(source_rel, search_dirs)
        matched = None
        mismatched_cand = None
        for cand in cands:
            actual = _sha256_file(cand)
            if actual == expected:
                matched = cand
                break
            if mismatched_cand is None:
                mismatched_cand = (cand, actual)

        if matched is not None:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(matched, target)
            restored_external.append({
                "source_rel": source_rel,
                "from_path": str(matched),
                "dest_path": str(target),
                "sha256": expected,
            })
            if str(entry.get("role") or "").lower() in RUNNABLE_ROLES:
                entry_points.append(str(target))
        elif mismatched_cand is not None:
            cand, actual = mismatched_cand
            mismatched_inputs.append({
                "source_rel": source_rel,
                "candidate_path": str(cand),
                "expected_sha256": expected,
                "actual_sha256": actual,
                "reason": "SHA-256 mismatch (refused to silently replace dataset with a different/newer copy)",
                "recovery": recovery,
            })
        else:
            missing_inputs.append({
                "source_rel": source_rel,
                "expected_sha256": expected,
                "size_bytes": entry.get("size_bytes"),
                "recovery": recovery,
            })

    ready_to_run = archive_ok and not errors and not missing_inputs and not mismatched_inputs and bool(entry_points)
    return {
        "ok": ready_to_run,
        "archive_ok": archive_ok,
        "ready_to_run": ready_to_run,
        "bundle_path": str(bp),
        "bundle_version": manifest.get("bundle_version") if isinstance(manifest, dict) else None,
        "name": manifest.get("name") if isinstance(manifest, dict) else None,
        "dest": str(dest_path),
        "restored_copied": restored_copied,
        "restored_external": restored_external,
        "missing_inputs": missing_inputs,
        "mismatched_inputs": mismatched_inputs,
        "omitted_optional": omitted_optional,
        "entry_points": entry_points,
        "errors": errors,
    }


def check_restored_inputs(restored_dir: str | Path) -> dict:
    """Pre-flight check on a restored bundle directory immediately before starting SWAN.

    Uses the shared manifest validator, verifies every packaged file and every required
    hashed-only input against its exact SHA-256 digest, and separates optional omissions
    (such as excluded figures) from missing required inputs.
    """
    rd = Path(restored_dir).resolve()
    mp = rd / "manifest.json"
    if not mp.is_file():
        return {
            "ok": False,
            "ready_to_run": False,
            "restored_dir": str(rd),
            "checked": 0,
            "missing": [],
            "mismatched": [],
            "omitted_optional": [],
            "entry_points": [],
            "errors": [f"manifest.json not found in {rd}"],
        }
    try:
        manifest = json.loads(mp.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "ok": False,
            "ready_to_run": False,
            "restored_dir": str(rd),
            "checked": 0,
            "missing": [],
            "mismatched": [],
            "omitted_optional": [],
            "entry_points": [],
            "errors": [f"manifest.json is not valid JSON: {exc}"],
        }
    errors, _ = _validate_manifest(manifest, require_runnable=True)
    checked = 0
    missing: list[dict] = []
    mismatched: list[dict] = []
    omitted_optional: list[dict] = []
    entry_points: list[str] = []
    for entry in (manifest.get("files") or []) if isinstance(manifest, dict) and isinstance(manifest.get("files"), list) else []:
        if not isinstance(entry, dict):
            continue
        expected = str(entry.get("sha256") or "").strip().lower()
        if not _SHA256_RE.match(expected):
            continue
        if _is_optional_omission(entry):
            omitted_optional.append({
                "source_rel": entry.get("source_rel") or "",
                "role": entry.get("role"),
                "expected_sha256": expected,
            })
            continue
        rel = entry.get("bundle_path") or f"artifacts/{entry.get('source_rel', '')}"
        source_rel = entry.get("source_rel") or rel
        target = _safe_dest_path(rd, rel)
        if not target.is_file():
            missing.append({
                "source_rel": source_rel,
                "expected_path": str(target),
                "expected_sha256": expected,
                "recovery": entry.get("recovery") or _default_recovery_note(source_rel, expected),
            })
            continue
        actual = _sha256_file(target)
        if actual != expected:
            mismatched.append({
                "source_rel": source_rel,
                "path": str(target),
                "expected_sha256": expected,
                "actual_sha256": actual,
                "reason": "SHA-256 mismatch (file altered or replaced with a different copy)",
            })
            continue
        checked += 1
        if _classify_runnable_file(target, str(entry.get("role") or "")) is not None:
            entry_points.append(str(target))
    if not entry_points and not any("runnable entry point" in e for e in errors):
        errors.append("No validated runnable entry point (.swn, swan request YAML, or swangen spec YAML) found")
    ready_to_run = not errors and not missing and not mismatched and bool(entry_points)
    return {
        "ok": ready_to_run,
        "ready_to_run": ready_to_run,
        "restored_dir": str(rd),
        "checked": checked,
        "missing": missing,
        "mismatched": mismatched,
        "omitted_optional": omitted_optional,
        "entry_points": entry_points,
        "errors": errors,
    }


def _select_entry_point(
    entry_points: list[str],
    *,
    entry_point: str | Path | None = None,
    report: dict | None = None,
) -> tuple[Path, str]:
    """Select one validated runnable entry point ``(path, kind)`` or raise ``RestoredInputError``.

    Never silently picks the first arbitrary YAML when multiple runnable entries of the same
    kind exist: callers must pass ``entry_point`` to disambiguate.
    """
    classified: list[tuple[Path, str]] = []
    for raw in entry_points:
        p = Path(raw)
        kind = _classify_runnable_file(p, "")
        if kind is not None:
            classified.append((p, kind))
    if not classified:
        raise RestoredInputError("No validated runnable entry point found in restored bundle", report=report or {})

    if entry_point is not None:
        want = str(entry_point).replace("\\", "/")
        hits = [
            (p, k)
            for p, k in classified
            if p.name == want or p.as_posix().endswith(want) or str(p) == str(entry_point)
        ]
        if len(hits) == 1:
            return hits[0]
        if not hits:
            raise RestoredInputError(
                f"Requested entry_point {entry_point!r} not found among runnable entries: "
                + ", ".join(p.name for p, _ in classified),
                report=report or {},
            )
        raise RestoredInputError(
            f"Ambiguous entry_point {entry_point!r} matched multiple files: "
            + ", ".join(str(p) for p, _ in hits),
            report=report or {},
        )

    for pref in ("request", "spec", "swn"):
        group = [(p, k) for p, k in classified if k == pref]
        if len(group) == 1:
            return group[0]
        if len(group) > 1:
            raise RestoredInputError(
                f"Ambiguous runnable {pref} entry points ("
                + ", ".join(p.name for p, _ in group)
                + "); pass entry_point= explicitly",
                report=report or {},
            )
    raise RestoredInputError("No validated runnable entry point found in restored bundle", report=report or {})


def launch_restored_bundle(
    restored_dir: str | Path,
    *,
    entry_point: str | Path | None = None,
    runner=None,
    workdir: str | Path | None = None,
):
    """Recheck all restored inputs immediately before launching SWAN on a restored bundle.

    Uses ``pipeline.run_spec(swn=entry, workdir=..., input_dir=entry.parent)`` for ``.swn``
    decks, ``pipeline.run_spec(spec=entry, workdir=..., input_dir=entry.parent)`` for swangen
    specs, and ``pipeline.run_request(entry, workdir=...)`` for request YAMLs. Keeps the run
    output directory disjoint from the restored input directory (since ``pipeline.run_spec``
    cleans its workdir). Raises ``RestoredInputError`` with zero solver calls if preflight fails.
    """
    rd = Path(restored_dir).resolve()
    chk = check_restored_inputs(rd)
    if not chk["ok"] or not chk["ready_to_run"] or not chk["entry_points"]:
        reasons = list(chk["errors"])
        reasons += [f"missing: {m['source_rel']}" for m in chk["missing"]]
        reasons += [f"mismatched: {m['source_rel']}" for m in chk["mismatched"]]
        raise RestoredInputError(
            "Refused to launch restored bundle: " + ("; ".join(reasons) or "not ready to run"),
            report=chk,
        )
    entry, kind = _select_entry_point(chk["entry_points"], entry_point=entry_point, report=chk)
    if runner is not None:
        return runner(entry)
    from . import pipeline as PL

    out_dir = Path(workdir).resolve() if workdir is not None else (rd / "rerun")
    inp_dir = entry.parent.resolve()
    if out_dir == inp_dir or inp_dir in out_dir.parents or out_dir in inp_dir.parents:
        raise RestoredInputError(
            f"Run workdir {out_dir} overlaps restored input folder {inp_dir}; choose a separate workdir",
            report=chk,
        )
    if kind == "swn":
        return PL.run_spec(swn=entry, workdir=out_dir, input_dir=inp_dir)
    if kind == "spec":
        return PL.run_spec(spec=entry, workdir=out_dir, input_dir=inp_dir)
    return PL.run_request(entry, workdir=out_dir)
