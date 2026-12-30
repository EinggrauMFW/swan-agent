"""swanagent command line.

  swanagent request REQUEST.yaml -o RUNDIR     plain site request -> spec -> SWAN -> check -> summary
  swanagent run SPEC.yaml -o RUNDIR [--inputs DIR]   swangen spec -> SWAN -> check -> summary
  swanagent swn FILE.swn -o RUNDIR [--inputs DIR]    existing command file -> SWAN -> check -> summary
  swanagent bench [-o ROOT] [--case refrac ...]      all benchmark runs, pass/fail table
  swanagent summary RUNDIR                           re-print the report of a finished run
  swanagent results RUNDIR [--format csv|parquet]    (re)build the run's tidy results file
  swanagent convert RUNDIR --to netcdf,geotiff,gpkg,xlsx,spectra [--epsg CODE] [-o OUTDIR]
                                                     finished run -> files for GIS, Excel, NetCDF readers
  swanagent spec REQUEST.yaml [-o DIR]               only build the spec + inputs (no run)
  swanagent plot RUNDIR [-o FIGDIR]                  (re)draw the figures of a finished run
  swanagent validate RUNDIR [RUNDIR ...] [--era5 FILE|auto]   score Hs against satellite altimetry
  swanagent doctor [--fix-dlls]                      check that SWAN runs here (Windows: add its DLLs)
  swanagent batch runs/requests.txt [-o runs/out]    many requests locally; rerun to resume
  swanagent sweep BASE.yaml --set PATH=V1,V2 -o OUT  sensitivity sweep: variants + comparison table
  swanagent setup [--yes] [--check]                  first-time setup: install SWAN (+ Windows DLLs),
                                                     run a benchmark, check the CDS key
  swanagent setup --cds-key                          type your CDS token (hidden), saved to ~/.cdsapirc
  swanagent setup --mpi                              also build SWAN with MPI (Linux, macOS, Windows+MSYS2)
  swanagent mesh build REQUEST.yaml -o DIR           only build the unstructured mesh of a request
  swanagent mesh check MESH [--json]                 SWAN rules + quality of any .node/.ele, .n/.e or fort.14
  swanagent mesh plot MESH [-o FILE.png]             draw a mesh coloured by element size
  swanagent style list|show|check|preview            list, inspect, validate or preview figure themes
  swanagent export SOURCE [SOURCE ...] -o OUT [--zip]   package requests, commands, versions, sidecars & SHA-256 hashes
  swanagent export --verify BUNDLE                   verify SHA-256 integrity of a bundle folder or .zip

Runs draw their figures into RUNDIR/figures when matplotlib is installed
(pip install "swan-agent[plot]"): Hs maps with direction arrows, point time series,
directional spectra, transects, an Hs animation and a 3D view; benchmark runs also get
model-vs-analytic or model-vs-buoy plots. --no-plot skips them, --no-animation and
--no-3d skip the slower ones.

Add --case NAME --ref DIR to `run`/`swn` to switch on benchmark checks.
Parallel runs: --threads N (OpenMP, one machine) or --mpi N (N MPI processes, needs the MPI
build from `setup --mpi`; --machinefile HOSTS spreads them over several machines) on
request/run/swn/bench/batch/sweep/doctor. `batch --shard K/N` runs every N-th request so
N servers can share one request list.
Exit code 1 when the run fails (generator error, SWAN error, or a failed check).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import yaml


def main(argv=None) -> int:
    from .console import safe_console
    safe_console()
    ap = argparse.ArgumentParser(prog="swanagent", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def mpiopts(p):
        p.add_argument("--mpi", type=int, default=None, metavar="N",
                       help="run SWAN as N MPI processes (needs SWAN built with MPI: setup --mpi; "
                            "default $SWAN_MPI)")
        p.add_argument("--mpiexec", default=None, help="MPI launcher (default mpiexec/mpirun on PATH, MS-MPI)")
        p.add_argument("--machinefile", default=None, metavar="HOSTS",
                       help="MPI host file to spread the processes over several machines")

    def runopts(p):
        p.add_argument("-o", "--out", required=True, help="run folder (emptied first)")
        p.add_argument("--threads", type=int, default=None, help="OMP threads (serial build ignores it)")
        mpiopts(p)
        p.add_argument("--timeout", type=float, default=21600, help="seconds (default 6 h, as batch)")
        p.add_argument("--json", action="store_true", help="print outcome.json instead of the text report")
        p.add_argument("-v", "--verbose", action="store_true")
        plotopts(p)

    def styleopts(p):
        p.add_argument("--style", default=None, metavar="NAME|PATH",
                       help="figure style theme name or YAML path (overrides SWANAGENT_STYLE)")
        p.add_argument("--allow-unsafe-palette", action="store_true",
                       help="override palette CVD/contrast checks and log the override in figure sidecars")

    def plotopts(p):
        p.add_argument("--no-plot", action="store_true", help="do not draw figures")
        p.add_argument("--no-animation", action="store_true", help="no Hs animation (GIF)")
        p.add_argument("--no-3d", action="store_true", help="no 3D view")
        styleopts(p)

    p = sub.add_parser("request"); p.add_argument("request"); runopts(p)
    for name in ("run", "swn"):
        p = sub.add_parser(name); p.add_argument("file"); runopts(p)
        p.add_argument("--inputs", help="folder with bottom/wind/boundary/location files")
        p.add_argument("--case", help="benchmark name for analytic/measured/reference checks")
        p.add_argument("--ref", help="reference run folder for --case")
    p = sub.add_parser("bench")
    p.add_argument("-o", "--out", default="swan-bench")
    p.add_argument("--case", action="append")
    p.add_argument("--threads", type=int)
    mpiopts(p)
    plotopts(p)
    p = sub.add_parser("plot")
    p.add_argument("rundir")
    p.add_argument("-o", "--out", help="figure folder (default RUNDIR/figures)")
    p.add_argument("--no-animation", action="store_true")
    p.add_argument("--no-3d", action="store_true")
    styleopts(p)
    p = sub.add_parser("validate", help="compare Hs maps with satellite altimetry (lon/lat runs)")
    p.add_argument("rundirs", nargs="+", help="run folder(s); several are scored together (e.g. months)")
    p.add_argument("-o", "--out", help="output folder (default RUNDIR/validation)")
    p.add_argument("--obs", help="altimetry CSV (from `python -m swanagent.fetch altimetry`) instead of downloading")
    p.add_argument("--era5", help="ERA5 netCDF (from `swanagent.fetch era5`) or 'auto' to score the forcing too")
    p.add_argument("--min-coast-km", type=float, default=15.0, help="skip altimeter points nearer the coast (default 15)")
    p.add_argument("--qc", default="1", help="accepted quality flags, comma separated (default 1 = good; 1,2 adds probably good)")
    p.add_argument("--spinup", type=float, default=12.0, help="hours at the start of each run not scored (default 12)")
    p.add_argument("--mission", action="append", help="only these missions (default: all that flew in the period)")
    p.add_argument("--title")
    p.add_argument("--no-plot", action="store_true")
    p.add_argument("--no-nested", action="store_true", help="use only the outer grid")
    p.add_argument("--insitu", default=None, metavar="FILE",
                   help="in-situ buoy/ADCP/AWAC observation file (CSV, NDBC .txt, or CMEMS NetCDF)")
    p.add_argument("--point", default=None, help="output point at the instrument, by its name in the request "
                                             "(needed when the run has several points)")
    p.add_argument("--max-dt-min", type=float, default=30.0, help="in-situ colocation time tolerance in min (default 30)")
    styleopts(p)
    p = sub.add_parser("doctor", help="check that SWAN runs here; --fix-dlls adds missing Windows DLLs")
    p.add_argument("--fix-dlls", action="store_true", help="Windows: copy the MSYS2 runtime DLLs next to swan.exe")
    p.add_argument("--threads", type=int)
    mpiopts(p)
    p = sub.add_parser("setup", help="first-time setup: SWAN, Windows DLLs, extras, benchmark, CDS key")
    p.add_argument("--yes", "-y", action="store_true", help="install what is missing without asking")
    p.add_argument("--check", action="store_true", help="only check and report; install and run nothing")
    p.add_argument("--swan-from", metavar="FILE|conda",
                   help="install SWAN from this file (Windows installer, prebuilt or source tarball) "
                        "or 'conda' instead of downloading the official build")
    p.add_argument("--bench", choices=("small", "full"), default="small",
                   help="full: also the 12 SWAN test-bench runs (needs SWAN_REPO, ~8 min)")
    p.add_argument("--keep", metavar="DIR", help="keep the benchmark run folders in DIR")
    p.add_argument("--cds-key", action="store_true",
                   help="type your CDS Personal Access Token (hidden), write ~/.cdsapirc, test it")
    p.add_argument("--no-cds-check", action="store_true", help="do not contact the CDS to test the key")
    p.add_argument("--threads", type=int)
    p.add_argument("--mpi", action="store_true",
                   help="also build SWAN with MPI from the source tarball into $SWANAGENT_HOME/mpi "
                        "and test a 2-process run (needs gfortran + Open MPI/MPICH; Windows: MSYS2 + MS-MPI)")
    p = sub.add_parser("batch", help="run many requests locally, skipping finished ones (resume)")
    p.add_argument("requests", nargs="+", help="request YAML files and/or lists of them (e.g. runs/requests.txt)")
    p.add_argument("-o", "--out", default="runs/out", help="one sub-folder per request (default runs/out)")
    p.add_argument("--jobs", type=int, default=1, help="runs at the same time (threads are split between them)")
    p.add_argument("--threads", type=int, help="OMP threads per run (default: all, or cores/jobs)")
    mpiopts(p)
    p.add_argument("--shard", default=None, metavar="K/N",
                   help="run only request K of every N (1-based), so N servers can split one list")
    p.add_argument("--timeout", type=float, default=21600, help="seconds per run (default 6 h)")
    p.add_argument("--redo", action="store_true", help="rerun finished requests too")
    p.add_argument("--rerun-warn", action="store_true",
                   help="rerun requests that finished with WARN (default: reuse them, status kept)")
    p.add_argument("--no-plot", action="store_true")
    styleopts(p)
    p = sub.add_parser("sweep", help="sensitivity sweep: run variants of one request, compare Hs")
    p.add_argument("request", help="base request YAML")
    p.add_argument("--set", dest="sets", action="append", required=True, metavar="PATH=V1,V2,...",
                   help="dotted path and values, e.g. obstacles.west_breakwater.crest=2,3,4 (repeat for more)")
    p.add_argument("--zip", action="store_true", help="pair the --set lists instead of all combinations")
    p.add_argument("-o", "--out", required=True, help="sweep folder (variants/, one run folder per variant)")
    p.add_argument("--jobs", type=int, default=1, help="variants run at the same time")
    p.add_argument("--threads", type=int, help="OMP threads per run")
    mpiopts(p)
    p.add_argument("--timeout", type=float, default=21600, help="seconds per run (default 6 h)")
    p.add_argument("--redo", action="store_true", help="rerun variants that already finished")
    p.add_argument("--dry-run", action="store_true", help="only write the variant requests")
    p.add_argument("--no-plot", action="store_true")
    p = sub.add_parser("results", help="(re)build the tidy results file of a finished run")
    p.add_argument("rundir")
    p.add_argument("--format", choices=["auto", "csv", "parquet"], default="auto",
                   help="auto: parquet when pyarrow is installed, else csv")
    p = sub.add_parser("convert", help="convert a finished run to NetCDF, GeoTIFF, GeoPackage or Excel")
    p.add_argument("rundir")
    p.add_argument("--to", required=True, metavar="FORMAT[,FORMAT...]", help="netcdf, geotiff, gpkg, xlsx, spectra")
    p.add_argument("--epsg", type=int, default=None, metavar="CODE",
                   help="projection of a run in metres (needed for geotiff and gpkg; never guessed)")
    p.add_argument("-o", "--out", default=None, help="output folder (default RUNDIR/converted)")
    p.add_argument("--overwrite", action="store_true", help="replace files an earlier convert wrote")
    p.add_argument("--spectra-all-times", action="store_true", help="include every UTC time in spectral CSVs")
    p.add_argument("--spectra-csv-only", action="store_true", help="skip spectral NetCDF (no netCDF4 needed)")
    p.add_argument("--allow-fail", action="store_true", help="convert a run whose status is FAIL, marked FAIL")
    p = sub.add_parser("summary"); p.add_argument("rundir"); p.add_argument("-v", "--verbose", action="store_true")
    p = sub.add_parser("spec"); p.add_argument("request"); p.add_argument("-o", "--out", default=".")
    p = sub.add_parser("mesh", help="unstructured meshes: build from a request, check, plot")
    p.add_argument("action", choices=["build", "check", "plot"])
    p.add_argument("target", help="request YAML (build) or mesh basename / file (check, plot)")
    p.add_argument("-o", "--out", default=None, help="build: output folder; plot: PNG file")
    p.add_argument("--json", action="store_true", help="check: print the full JSON report")
    styleopts(p)

    p = sub.add_parser("style", help="figure styles: list, show, check, preview")
    p.add_argument("action", choices=["list", "show", "check", "preview"])
    p.add_argument("target", nargs="?", default=None, help="theme name or path to YAML")
    p.add_argument("-o", "--out", default=None, help="preview: output image path (default style_preview.png)")
    p.add_argument("--allow-unsafe-palette", action="store_true",
                   help="override CVD/contrast check failures (logged in sidecar)")
    p.add_argument("--json", action="store_true", help="check: print JSON result")

    p = sub.add_parser("export", help="export a reproducibility bundle (folder or .zip) or verify one")
    p.add_argument("sources", nargs="*", help="run folders, result directories, or files to package")
    p.add_argument("-o", "--out", default=None, help="destination folder or .zip archive")
    p.add_argument("--zip", action="store_true", help="package as a single .zip archive")
    p.add_argument("--name", default=None, help="human-readable bundle name")
    p.add_argument("--command", action="append", default=None,
                   help="reproduction command to record (repeatable)")
    p.add_argument("--context", default=None, metavar="FILE",
                   help="project-context.md to include at bundle root")
    p.add_argument("--include-large-data", action="store_true",
                   help="copy large binary/grid data (.nc, .bot, .spc, ...) instead of hashing only")
    p.add_argument("--max-copy-mb", type=float, default=25.0,
                   help="copy size limit in MB when --include-large-data is not set (default 25)")
    p.add_argument("--no-figures", action="store_true", help="do not copy figure images into the bundle")
    p.add_argument("--notes", default=None, help="short note to record in manifest.json and README.md")
    p.add_argument("--verify", metavar="BUNDLE", default=None,
                   help="verify SHA-256 checksums of an existing bundle folder or .zip")
    p.add_argument("--restore", metavar="BUNDLE", default=None,
                   help="restore a bundle folder or .zip into -o DEST with exact SHA-256 input checks")
    p.add_argument("--data-dir", action="append", default=None, metavar="DIR",
                   help="directory to search for hashed-only/large inputs during --restore (repeatable)")
    p.add_argument("--json", action="store_true", help="print JSON output")

    a = ap.parse_args(argv)
    # MPI settings go through the environment so that every SWAN run of the command (nested
    # grids, batch workers, workflow runs) uses them; see swan_runner.run_swan
    if a.cmd != "setup" and getattr(a, "mpi", None):
        os.environ["SWAN_MPI"] = str(a.mpi)
    if getattr(a, "mpiexec", None):
        os.environ["SWAN_MPIEXEC"] = a.mpiexec
    if getattr(a, "machinefile", None):
        os.environ["SWAN_MACHINEFILE"] = str(Path(a.machinefile).resolve())
    if getattr(a, "allow_unsafe_palette", False):
        os.environ["SWANAGENT_ALLOW_UNSAFE_PALETTE"] = "1"
    from . import pipeline as PL

    if a.cmd == "export":
        from . import bundle as BN
        if a.verify:
            res = BN.verify_bundle(a.verify)
            if a.json:
                print(json.dumps(res, indent=2))
            else:
                status = "PASS" if res["ok"] else "FAIL"
                print(f"bundle verify ({res.get('name') or a.verify}): {status} "
                      f"({res['checked']} verified, {res['hashed_only']} hashed-only)")
                for m in res["missing"]:
                    print(f"  MISSING:  {m}")
                for m in res["mismatched"]:
                    print(f"  MISMATCH: {m}")
                for e in res["errors"]:
                    print(f"  ERROR:    {e}")
            return 0 if res["ok"] else 1
        if a.restore:
            if not a.out:
                print("export --restore requires -o/--out DEST", file=sys.stderr)
                return 2
            res = BN.restore_bundle(a.restore, a.out, data_dirs=a.data_dir)
            if a.json:
                print(json.dumps(res, indent=2))
            else:
                status = "READY" if res["ok"] else "INCOMPLETE"
                print(f"bundle restore ({res.get('name') or a.restore}) -> {res['dest']}: {status} "
                      f"({res['restored_copied']} copied, {len(res['restored_external'])} external matched, "
                      f"{len(res['missing_inputs'])} missing, {len(res['mismatched_inputs'])} mismatched)")
                for m in res["missing_inputs"]:
                    print(f"  MISSING:  {m['source_rel']} (sha256:{m['expected_sha256'][:16]}...) -- {m['recovery']}")
                for m in res["mismatched_inputs"]:
                    print(f"  MISMATCH: {m['source_rel']} ({m['candidate_path']}): {m['reason']}")
                for e in res["errors"]:
                    print(f"  ERROR:    {e}")
            return 0 if res["ok"] else 1
        if not a.sources:
            print("export requires one or more SOURCE paths (or --verify/--restore BUNDLE)", file=sys.stderr)
            return 2
        if not a.out:
            print("export requires -o/--out DEST", file=sys.stderr)
            return 2
        try:
            res = BN.export_bundle(
                a.sources, a.out, zip_archive=a.zip, name=a.name, commands=a.command,
                project_context=a.context, include_large_data=a.include_large_data,
                max_copy_mb=a.max_copy_mb, include_figures=not a.no_figures, notes=a.notes,
            )
        except (ValueError, FileNotFoundError) as e:
            print(f"export failed: {e}", file=sys.stderr)
            return 2
        if a.json:
            out_summary = {k: v for k, v in res.items() if k != "manifest"}
            print(json.dumps(out_summary, indent=2))
        else:
            print(f"wrote {res['bundle_path']} "
                  f"({res['copied_count']} copied, {res['hashed_only_count']} hashed-only, "
                  f"{res['figure_sidecars']} figure sidecar(s), {res['commands']} command(s))")
        if res["home_paths"]:
            print(f"note: {len(res['home_paths'])} copied file(s) name your home folder (with your user "
                  f"name), e.g. {res['home_paths'][0]}; check them before sharing", file=sys.stderr)
        return 0

    if a.cmd == "style":
        from . import style as ST
        if a.action == "list":
            for t in ST.list_themes():
                print(f"{t['name']:14s} {t['description']}")
            return 0
        if a.action == "show":
            print(ST.show_theme(a.target))
            return 0
        if a.action == "check":
            res = ST.check_theme(a.target, allow_unsafe=a.allow_unsafe_palette)
            if a.json:
                print(json.dumps(res, indent=2))
            else:
                status = "PASS" if res["ok"] else "FAIL"
                print(f"style check ({res['metrics'].get('name', a.target or 'default')}): {status}")
                for e in res["errors"]:
                    print(f"  ERROR: {e}")
                for w in res["warnings"]:
                    print(f"  WARN:  {w}")
            return 0 if res["ok"] else 1
        out = Path(a.out or f"preview_{Path(a.target or 'swan').stem}.png")
        saved = ST.preview_theme(a.target, out, allow_unsafe=a.allow_unsafe_palette)
        print(f"wrote {saved}")
        return 0

    if a.cmd == "mesh":
        from . import mesh as MS
        if a.action == "check":
            res = MS.check_file(a.target)
            if a.json:
                print(json.dumps(res, indent=1))
            else:
                print(MS.check_text(res))
            return 0 if res["ok"] else 1
        if a.action == "plot":
            out = MS.plot_mesh(a.target, a.out, theme=a.style)
            print(f"wrote {out}")
            return 0
        from . import request as RQ
        req = RQ.resolve_paths(PL.load_spec(a.target), Path(a.target).resolve().parent)
        out = Path(a.out or "mesh_out")
        try:
            g = RQ.build_mesh_only(req, out)
        except RQ.RequestError as e:
            print(f"mesh build failed: {e}", file=sys.stderr)
            return 1
        print((out / "mesh" / "mesh_report.md").read_text(encoding="utf-8"))
        try:
            print(f"wrote {MS.plot_mesh(out / g.mesh_file, out / 'mesh' / 'mesh.png', theme=a.style)}")
        except ImportError:
            pass
        return 0
    if a.cmd == "doctor":
        from .doctor import doctor
        return doctor(fix=a.fix_dlls, threads=a.threads, mpi=a.mpi)
    if a.cmd == "setup":
        from .setup import setup, write_cds_key
        if a.cds_key:
            return write_cds_key()
        return setup(yes=a.yes, check_only=a.check, swan_from=a.swan_from, bench=a.bench,
                     threads=a.threads, cds_online=not a.no_cds_check, workdir=a.keep, mpi=a.mpi)
    if a.cmd == "batch":
        from .batch import run_batch
        try:
            st = run_batch(a.requests, a.out, jobs=a.jobs, threads=a.threads, timeout=a.timeout,
                           redo=a.redo, plot=not a.no_plot, theme=a.style, shard=a.shard,
                           rerun_warn=a.rerun_warn)
        except ValueError as e:
            print(f"batch error: {e}", file=sys.stderr)
            return 2
        from .batch import failed
        return 1 if failed(st) else 0       # any FAIL, error or unresolved case
    if a.cmd == "sweep":
        from .sweep import SweepError, run_sweep
        try:
            res = run_sweep(a.request, a.sets, a.out, zip_=a.zip, jobs=a.jobs, threads=a.threads,
                            timeout=a.timeout, redo=a.redo, plot=not a.no_plot, dry_run=a.dry_run)
        except SweepError as e:
            print(f"sweep error: {e}", file=sys.stderr)
            return 1
        if a.dry_run:
            for v in res["variants"]:
                print(v["file"])
            return 0
        print((Path(a.out) / "sweep.md").read_text(encoding="utf-8"))
        return 1 if any((v["status"] or "FAIL") == "FAIL" for v in res["variants"]) else 0
    if a.cmd == "bench":
        from .bench import run_benchmarks
        rows = run_benchmarks(a.out, a.case, omp_threads=a.threads,
                              plots=None if a.no_plot else dict(animate=not a.no_animation, three_d=not a.no_3d, theme=a.style))
        print("\n" + (Path(a.out) / "bench.md").read_text(encoding="utf-8"))
        return 1 if any(r["status"] == "FAIL" for r in rows) else 0
    if a.cmd == "plot":
        from .plots import plot_run
        files = plot_run(a.rundir, a.out, animate=not a.no_animation, three_d=not a.no_3d,
                         theme=a.style, log=lambda m: print(m, file=sys.stderr))
        for f in files:
            print(f)
        return 0 if files else 1
    if a.cmd == "validate":
        if a.insitu:
            from .plots import load_run
            from .validate import insitu_series, validate_insitu
            try:
                pt = insitu_series(load_run(a.rundirs[0]), a.point)
            except (FileNotFoundError, ValueError) as e:
                print(f"validate: {e}", file=sys.stderr)
                return 1
            out = Path(a.out) if a.out else Path(a.rundirs[0]) / "validation_insitu"
            try:
                res = validate_insitu(
                    pt["time"], pt["hs"], a.insitu, model_tp=pt["tp"], model_dir=pt["dir"],
                    outdir=out, max_dt_min=a.max_dt_min, spinup_h=a.spinup,
                    title=a.title or f"{pt['name']} vs {Path(a.insitu).name}",
                    plots=not a.no_plot, theme=a.style,
                )
            except (FileNotFoundError, ValueError) as e:
                print(f"validate: {e}", file=sys.stderr)
                return 1
            print((out / "insitu.md").read_text(encoding="utf-8"))
            return 0 if res["hs"].get("n") else 1
        from .validate import validate_run
        res = validate_run(a.rundirs, obs=a.obs, outdir=a.out, min_coast_km=a.min_coast_km,
                           qc_ok=[int(q) for q in a.qc.split(",")], spinup_h=a.spinup, missions=a.mission,
                           era5=a.era5, plots=not a.no_plot, nested=not a.no_nested, title=a.title,
                           theme=a.style, log=lambda m: print(m, file=sys.stderr))
        out = Path(a.out) if a.out else Path(a.rundirs[0]) / "validation"
        print((out / "altimetry.md").read_text(encoding="utf-8"))
        return 0 if res["swan"].get("n") else 1
    if a.cmd == "results":
        from .results import write
        try:
            path = write(a.rundir, a.format)
        except (FileNotFoundError, ImportError, ValueError) as e:
            print(f"results: {e}", file=sys.stderr)
            return 1
        meta = json.loads((Path(a.rundir) / "results_meta.json").read_text(encoding="utf-8"))
        print(f"wrote {path} ({meta['rows']} rows, {len(meta['grids'])} grid(s)) and results_meta.json")
        return 0
    if a.cmd == "convert":
        from .convert import command
        return command(a)
    if a.cmd == "summary":
        d = json.loads((Path(a.rundir) / "outcome.json").read_text(encoding="utf-8"))
        print((Path(a.rundir) / "report.txt").read_text(encoding="utf-8") if not a.verbose else json.dumps(d, indent=1))
        return 0
    if a.cmd == "spec":
        from . import request as RQ
        req = RQ.resolve_paths(PL.load_spec(a.request), Path(a.request).resolve().parent)
        try:
            runs = RQ.build_runs(req, a.out)
        except (RQ.RequestError, ValueError, KeyError, FileNotFoundError) as e:
            print(f"request error: {type(e).__name__}: {e}", file=sys.stderr)
            return 1
        for r in runs:
            Path(r.folder, "spec.yaml").write_text(yaml.safe_dump(r.spec, sort_keys=False), encoding="utf-8")
            if r.spinup:
                Path(r.folder, "spec_spinup.yaml").write_text(yaml.safe_dump(r.spinup, sort_keys=False), encoding="utf-8")
                print(f"# ===== stationary spin-up of '{r.name}' (writes {r.hot_file})")
                print(yaml.safe_dump(r.spinup, sort_keys=False))
            if len(runs) > 1:
                print(f"# ===== run '{r.name}' (inputs in {r.folder})" + (f", nested in '{r.parent}'" if r.parent else ""))
            print(yaml.safe_dump(r.spec, sort_keys=False))
            for n in r.notes:
                print(f"# assumption: {n}")
        return 0

    kw = dict(timeout=a.timeout, omp_threads=a.threads)
    if a.cmd == "request":
        out = PL.run_request(a.request, a.out, **kw)
    else:
        data_dirs = None
        if a.case:
            from .bench import reference_root
            from swancheck.cli import case_dir
            from swancheck.cases import CASES
            rr = reference_root()
            data_dirs = {c: case_dir(rr, c) for c in CASES}
            a.ref = a.ref or case_dir(rr, a.case)
        src = dict(spec=a.file) if a.cmd == "run" else dict(swn=a.file)
        out = PL.run_spec(workdir=a.out, input_dir=a.inputs, case=a.case, ref_dir=a.ref,
                          data_dirs=data_dirs, **src, **kw)
        PL.write_results(out)
    if not a.no_plot:
        PL.make_figures(out, animate=not a.no_animation, three_d=not a.no_3d, theme=a.style)
    print(json.dumps(out.to_dict(), indent=1, default=PL._json_default) if a.json else out.report_text(a.verbose))
    return 1 if out.status == "FAIL" else 0


if __name__ == "__main__":
    sys.exit(main())
