"""spec -> .swn -> SWAN -> checks -> summary, in one call.

    from swanagent import run_spec
    out = run_spec("specs/a11refr.yaml", workdir="runs/a11", input_dir="cases/refrac")
    print(out.report_text())

Every stage writes into the run folder:
  <name>.swn        generated command file
  <name>.prt ...    SWAN outputs
  outcome.json      everything below, machine readable
  report.txt        the short human summary
"""
from __future__ import annotations

import json
import os
import sys
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .names import unsafe_name
from .paths import swan_exe

import swan_runner as SR
from swangen import generate, SpecError
from swancheck import checks as C
from swancheck.cases import CASES, RunSpec

from . import summary as S
from .quality import build_quality_record, format_quality_summary
from .standards import swan_run_meta

OUTPUT_SUFFIXES = {".prt", ".erf"}


@dataclass
class RunOutcome:
    name: str
    workdir: Path
    status: str = "FAIL"                  # PASS | WARN | FAIL
    stage: str = "generate"               # last stage reached
    swn_source: str = "generated"         # generated | given
    gen_warnings: list[str] = field(default_factory=list)
    error: str | None = None
    run: dict | None = None
    checks: list[dict] = field(default_factory=list)
    check_status: str | None = None
    summary: list = field(default_factory=list)
    convention: str = "cartesian"
    notes: list[str] = field(default_factory=list)
    coordinates: str = "cartesian"
    nests: list["RunOutcome"] = field(default_factory=list)     # nested runs fed by this one
    figures: list[str] = field(default_factory=list)            # PNG/GIF files in <workdir>/figures
    # SWAN defaults used instead of site values (friction, breaking, datum); request runs only
    standards_meta: dict | None = None
    # Split quality record (RUN-03): execution, numerical, physical, input, validation, qualification
    quality: dict[str, str] | None = None

    def to_dict(self) -> dict:
        d = dict(self.__dict__)
        d["workdir"] = str(self.workdir)
        d["summary"] = S.to_dict(self.summary)
        d["nests"] = [n.to_dict() for n in self.nests]
        return d

    def report_text(self, verbose: bool = False) -> str:
        L = [f"== {self.name}: {self.status} ({self.swn_source} .swn; folder {self.workdir})"]
        if self.error:
            L.append(f"  error at {self.stage}: {self.error}")
        for w in self.gen_warnings:
            L.append(f"  spec warning: {w}")
        if self.run:
            r = self.run
            L.append(f"  SWAN {r.get('version')}: {'normal end' if r.get('completed') else 'NO normal end'}, "
                     f"{r.get('elapsed_s')} s, final accuracy {r.get('final_accuracy_pct')}%, "
                     f"{len(r.get('errors') or [])} errors, {len(set(r.get('warnings') or []))} distinct warnings")
        for c in self.checks:
            if verbose or c["status"] != "PASS" or c["name"].split(":")[0] in ("analytic", "measured", "reference", "nest_boundary", "obstacle", "setup"):
                L.append(f"  [{c['status']:<4}] {c['name']}: {c['detail']}")
        if self.summary:
            L.append("  -- waves --")
            L += ["  " + l for l in S.to_text(self.summary, self.convention, self.coordinates).splitlines()]
        if self.figures:
            L.append(f"  figures: {len(self.figures)} in {Path(self.figures[0]).parent} "
                     f"({', '.join(Path(f).name for f in self.figures)})")
        for n in self.notes:
            L.append(f"  note: {n}")
        for d in (self.standards_meta or {}).get("defaulted_inputs") or []:
            L.append(f"  default: {d}")
        if self.quality:
            L.append("  -- quality --")
            L.extend(format_quality_summary(self.quality).splitlines())
        for n in self.nests:
            L.append("")
            L.append(n.report_text(verbose))
        return "\n".join(L)


def load_spec(spec) -> dict:
    if isinstance(spec, dict):
        return spec
    # utf-8-sig: Windows tools (PowerShell 5.1 Set-Content -Encoding utf8, Notepad) write a BOM,
    # which otherwise becomes part of the first key; also avoids the cp1252 default on Windows
    with open(spec, encoding="utf-8-sig") as f:
        return yaml.safe_load(f)


def _convention(swn_text: str) -> str:
    for line in SR._command_lines(swn_text):
        w = line.split()
        if w and w[0].upper() == "SET" and any(t.upper().startswith("NAUT") for t in w[1:]):
            return "nautical"
    return "cartesian"


def _stage_inputs(workdir: Path, swn_text: str, input_dir: Path | None, input_files, exclude=()) -> None:
    """Copy input files into the run folder.

    From ``input_dir`` everything is copied except files this run will write
    (so a benchmark folder with reference outputs can be used as is).
    """
    outputs = {f.lower() for f in SR.declared_outputs(swn_text)} | {f.lower() for f in exclude}
    if input_dir:
        for p in Path(input_dir).iterdir():
            if p.is_file() and p.name.lower() not in outputs and p.suffix.lower() not in OUTPUT_SUFFIXES \
                    and p.name not in ("norm_end", "PRINT", "INPUT") and p.suffix.lower() != ".swn":
                shutil.copy2(p, workdir / p.name)
            elif p.is_dir() and not (workdir / p.name).exists():
                shutil.copytree(p, workdir / p.name)
    for f in input_files or ():
        shutil.copy2(f, workdir / Path(f).name)


def _bench_runspec(case: str | None, swn_name: str) -> RunSpec | None:
    if not case or case not in CASES:
        return None
    return next((r for r in CASES[case].runs if r.swn.lower() == swn_name.lower()), None)


def _in_folder(p, folder: Path) -> bool:
    """Clearing ``folder`` (resolved) deletes ``p``: it is or lies in ``folder``, or is reached through a link there."""
    real = Path(p).resolve()
    return folder in (real, *real.parents) or any(q.resolve() == folder for q in Path(os.path.abspath(p)).parents)


def _inputs_inside(workdir: Path, *, swn=None, spec=None, input_dir=None, input_files=(),
                   ref_dir=None) -> str | None:
    """Describe the first input that lies in ``workdir`` (so clearing it would delete it), or None."""
    def inside(p) -> bool:
        return p is not None and not isinstance(p, dict) and _in_folder(p, workdir)
    checks = [("the command file", swn), ("the spec", spec), ("the --inputs folder", input_dir),
              ("the reference folder", ref_dir)]
    checks += [("an input file", f) for f in (input_files or ())]
    for what, p in checks:
        if inside(p):
            return f"{what} {Path(p)}"
    return None


def _request_files_inside(workdir: Path, request, req) -> str | None:
    """Describe the request file or the first file it names that lies in ``workdir``, or None.
    ``req`` has its paths resolved. An absolute path counts even if no such file exists: it can be
    the stem of a mesh (<stem>.node) or a download that build_runs would write there."""
    from .batch import _strings
    if not isinstance(request, dict) and _in_folder(request, workdir):
        return f"the request {Path(request)}"
    for s in _strings(req):
        try:
            p = Path(s)
            named = p.is_absolute() or any(q.is_file() for q in (p, p.with_suffix(".node"), p.with_suffix(".n")))
            if named and _in_folder(p, workdir):
                return f"a file the request names, {p}"
        except (OSError, ValueError):       # not a path: too long, empty, a line break, ...
            continue
    return None


def run_spec(spec=None, workdir=".", *, swn: str | Path | None = None, input_dir=None, input_files=(),
             case: str | None = None, ref_dir=None, data_dirs: dict | None = None,
             check_opts: C.Options | None = None, timeout: float | None = 3600,
             omp_threads: int | None = None, exe=None, clean: bool = True,
             name: str | None = None, exclude=(), mpi: int | None = None,
             inside: str | Path | None = None) -> RunOutcome:
    """Run the whole pipeline.

    spec      : swangen spec (dict or YAML path). Or pass ``swn`` to run an existing
                command file (for cases the generator can't write yet).
    input_dir : folder with bottom, current, wind, boundary and location files.
    case      : benchmark name (refrac, shoal, ...) to switch on the analytic,
                measured and reference checks; ``ref_dir`` holds the reference run.
    name      : run name (file stem of the .swn and .prt). Default: the spec file's
                stem, else project.name.
    exclude   : file names in input_dir not to copy (e.g. other runs' outputs).
    mpi       : MPI processes for SWAN (default $SWAN_MPI, else 1); see swan_runner.run_swan.
    inside    : the output folder this run belongs to (a nest, a spin-up): stop unless workdir is
                a folder directly in it, so that clearing workdir cannot reach anything else.
    """
    workdir = Path(workdir).resolve()       # links are followed: a link in the output folder is outside

    def refuse(why: str) -> RunOutcome:
        stem = Path(swn).stem if swn is not None else (name or "swanrun")
        return RunOutcome(name=stem, workdir=workdir, stage="setup", status="FAIL",
                          swn_source="given" if swn is not None else "generated",
                          error=f"{why} (nothing was deleted)")

    if inside is not None and workdir.parent != Path(inside).resolve():
        return refuse(f"the run folder {workdir} is not a folder directly in the output folder {inside}")
    if swn is None and isinstance(spec, dict) and not name:
        project = (spec.get("project") or {}).get("name")
        why = unsafe_name(project) if project else None
        if why:
            return refuse(f"project name {project!r} {why}; rename it in the spec")
    if clean and workdir.exists():
        # The run folder is wiped first, so it must not hold anything the run reads (the .swn,
        # --inputs, extra input files, the reference run). Pointing -o and --inputs at the same
        # folder used to delete the inputs before they were read (Demak, Dec 2026).
        clash = _inputs_inside(workdir, swn=swn, spec=spec, input_dir=input_dir,
                               input_files=input_files, ref_dir=ref_dir)
        if clash:
            return refuse(f"the run folder {workdir} would be cleared before the run, but it "
                          f"holds {clash}; give -o a new folder")
        shutil.rmtree(workdir)
    workdir.mkdir(parents=True, exist_ok=True)

    # 1. generate ----------------------------------------------------------
    if swn is not None:
        swn = Path(swn)
        text = swn.read_text(errors="replace", encoding="utf-8")
        name = swn.stem
        out = RunOutcome(name=name, workdir=workdir, swn_source="given")
        # byte for byte (latin-1 maps every byte): a given deck may not be UTF-8
        (workdir / swn.name).write_text(swn.read_text(encoding="latin-1"), encoding="latin-1")
    else:
        sp = load_spec(spec)
        name = name or (Path(spec).stem if not isinstance(spec, dict) else None) \
            or (sp.get("project") or {}).get("name") or "swanrun"
        out = RunOutcome(name=name, workdir=workdir)
        try:
            text, warns = generate(sp)
        except (SpecError, KeyError, TypeError, ValueError) as e:
            out.error = f"{type(e).__name__}: {e}"
            _finish(out)
            return out
        out.gen_warnings = list(warns)
        swn = workdir / f"{name}.swn"
        swn.write_text(text, encoding="utf-8")
        (workdir / "spec.yaml").write_text(yaml.safe_dump(sp, sort_keys=False), encoding="utf-8")
    out.convention = _convention(text)
    out.coordinates = "spherical" if re.search(r"^\s*COORD\w*\s+SPHE", text, re.I | re.M) else "cartesian"
    swn_name = f"{name}.swn"
    out.name = name

    # 2. run -------------------------------------------------------------
    out.stage = "run"
    try:
        _stage_inputs(workdir, text, Path(input_dir) if input_dir else None, input_files, exclude)
        if exe is None:
            try:
                exe = swan_exe()
            except FileNotFoundError:
                # an MPI run only needs the MPI build (found by swan_runner.find_mpi_swan_exe)
                if (mpi if mpi is not None else SR._mpi_from_env() or 1) <= 1:
                    raise
        res = SR.run_swan(workdir / swn_name, workdir=workdir, exe=exe,
                          timeout=timeout, omp_threads=omp_threads, mpi=mpi)
    except Exception as e:  # noqa: BLE001
        out.error = f"{type(e).__name__}: {e}"
        _finish(out)
        return out
    out.run = res.summary()
    note = SR.setup_threads_note(text, res.solver["mode"]["effective"]["omp_threads"])
    if note:
        out.notes.append(note)
    from . import batchrecord as BR      # R07-01B: hash the solver's files while this run owns them
    # R07-01C: a declared file not captured now stays None, so no later scan can stand in for it
    names = SR.declared_outputs(text)
    got = BR.produced(workdir, names)["files"]
    out._produced = {str(workdir / BR.out_rel(f)): got.get(BR.out_rel(f)) for f in names}
    if not res.completed:
        out.error = (res.errors[:3] or [res.stderr.strip()[-500:] or f"exit code {res.returncode}"])
        out.error = " | ".join(out.error) if isinstance(out.error, list) else out.error
    elif not res.ok:
        # SWAN wrote norm_end, but the runner saw an error (input or executable changed during the
        # run, separate serial copies instead of MPI, ...) or a non-zero exit code: never PASS
        out.error = "result not trusted although SWAN ended normally: " + (
            " | ".join(res.errors[:3]) or f"SWAN exit code {res.returncode}")

    # 3. check ------------------------------------------------------------
    out.stage = "check"
    rs = _bench_runspec(case, swn_name)
    try:
        rep = C.check_run(workdir, swn_name, case or "", ref_dir, rs,
                          bench_dir=ref_dir or workdir, opts=check_opts, data_dirs=data_dirs)
        out.checks = [c.__dict__ | {} for c in rep.checks]
        out.check_status = rep.status
    except Exception as e:  # noqa: BLE001
        out.checks = [{"name": "checker", "status": "FAIL", "detail": f"{type(e).__name__}: {e}", "metrics": {}}]
        out.check_status = "FAIL"
    if case and rs is None:
        out.notes.append(f"{swn_name} is not a registered run of benchmark {case!r}; only generic checks ran")

    # 4. summary -----------------------------------------------------------
    out.stage = "summary"
    try:
        out.summary = S.summarize(workdir, swn_name)
    except Exception as e:  # noqa: BLE001
        out.notes.append(f"summary failed: {type(e).__name__}: {e}")
    if not out.summary:
        out.notes.append("no table output with HS: add a TABLE request on points or a curve to get a wave summary")
    nan_hit = _nan_in_tables(workdir, out.summary) if out.summary else None
    if nan_hit:
        # Seen at Demak: the mud model went NaN mid-run, SWAN carried on and wrote Hs = 0 with NaN
        # in the other columns on every cell it reached. A healthy run writes no NaN at all.
        n, first = nan_hit
        out.checks.append({"name": "nan_output", "status": "FAIL", "metrics": {"nan_values": n},
                           "detail": f"{n} NaN values in the output tables, first at {first}: the computation "
                                     "blew up (Hs = 0 from there on); see the troubleshooting notes on mud and "
                                     "input files"})
        out.check_status = "FAIL"
    elif out.run and _all_hs_zero(out.summary):
        # Seen at Demak: one 'nan' in an ERA5 TPAR file and SWAN ends normally with Hs = 0 everywhere.
        out.checks.append({"name": "no_waves", "status": "FAIL", "metrics": {},
                           "detail": "Hs is 0 at every output point and map cell for the whole run; check the "
                                     "boundary files (SWAN reads 'nan' without an error and then zeroes the run) "
                                     "and the wind input"})
        out.check_status = "FAIL"
    out.stage = "done"
    _finish(out)
    return out


def _nan_in_tables(workdir, summary):
    """(count, first time or row) of NaN values in the summary's table files, or None."""
    import dataclasses
    import re
    pat = re.compile(r"(?<![A-Za-z])nan(?![A-Za-z])", re.I)
    total, first = 0, None
    for t in summary or []:
        if dataclasses.is_dataclass(t):
            t = dataclasses.asdict(t)
        f = Path(workdir) / str(t.get("file", ""))
        if not f.is_file():
            continue
        with open(f, errors="replace", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("%"):
                    continue
                k = len(pat.findall(line))
                if k:
                    total += k
                    if first is None:
                        first = f"{f.name} {line.split()[0]}"
    return (total, first) if total else None


def _all_hs_zero(summary) -> bool:
    """True when every table in the summary has Hs 0 (or none) at every row and map cell."""
    import dataclasses
    seen = False
    for t in summary or []:
        if dataclasses.is_dataclass(t):
            t = dataclasses.asdict(t)
        vals = [r.get("hs") for r in t.get("rows", [])] + [(r.get("peak") or {}).get("hs") for r in t.get("rows", [])]
        st = t.get("stats") or {}
        # the last output time only for maps and curves: a nest whose waves die after the
        # stationary start (Demak, NaN from the mud model) still shows Hs > 0 at the first time
        vals += [st.get("hs_max")]
        for v in vals:
            if v is None:
                continue
            try:
                v = float(v)
            except (TypeError, ValueError):
                continue
            if v == v:
                seen = True
                if v > 0:
                    return False
    return seen


def _finish(out: RunOutcome) -> None:
    if out.error or out.check_status == "FAIL" or any(n.status == "FAIL" for n in out.nests):
        out.status = "FAIL"
    elif out.check_status == "WARN" or not out.summary or any(n.status == "WARN" for n in out.nests):
        out.status = "WARN"
    else:
        out.status = "PASS"
    out.quality = build_quality_record(out)
    out.workdir.mkdir(parents=True, exist_ok=True)
    (out.workdir / "outcome.json").write_text(json.dumps(out.to_dict(), indent=1, default=_json_default), encoding="utf-8")
    (out.workdir / "report.txt").write_text(out.report_text() + "\n", encoding="utf-8")


def make_figures(out: RunOutcome, animate: bool = True, three_d: bool = True, theme=None) -> RunOutcome:
    """Draw the run's figures into <workdir>/figures (and each nested run's own folder),
    record them in the outcome and rewrite outcome.json / report.txt. A missing matplotlib
    or a figure that fails only adds a note; the run's status does not change."""
    if not out.run or not out.run.get("completed"):
        return out                  # first: a refused run must not write into the folder it left alone
    try:
        import matplotlib  # noqa: F401
    except ImportError:
        out.notes.append('no figures: matplotlib is not installed (pip install "swan-agent[plot]")')
        _finish(out)
        return out
    from .plots import plot_run
    msgs: list[str] = []
    files = plot_run(out.workdir, animate=animate, three_d=three_d, nested=True, theme=theme, log=msgs.append)

    def assign(o: RunOutcome):
        o.figures = [str(f) for f in files if Path(f).parent.parent == o.workdir]
        for n in o.nests:
            assign(n)
            _finish(n)
    assign(out)
    out.notes += msgs
    _finish(out)
    return out


def _json_default(o):
    try:
        import numpy as np
        if isinstance(o, np.generic):
            return o.item()
        if isinstance(o, np.ndarray):
            return o.tolist()
    except ImportError:
        pass
    if isinstance(o, Path):
        return str(o)
    return str(o)


def _map_file(spec: dict) -> str | None:
    for o in spec.get("outputs", []):
        if "frame" in o or o.get("predefined") in ("COMPGRID", "BOTTGRID"):
            for r in o.get("requests", []):
                if "table" in r:
                    return r["table"]["file"]
    return None


def nest_consistency(parent_tab: Path, child_tab: Path, tol: float = 0.10) -> dict:
    """Compare Hs on the nested grid's outer ring with the coarse grid's Hs there
    (interpolated across unrotated regular, rotated regular, or curvilinear grids)
    at every output time both maps share."""
    from swancheck import checks as C
    return C.nest_consistency(parent_tab, child_tab, tol=tol)


def plan_bindings(request) -> list[dict]:
    """RUN-01: what ``run_request`` would hand SWAN, without running it. ``request.build_runs``
    runs in a scratch folder (provider and cache picks happen there, as in a real run); every
    staged file and each generated command file becomes a ``runinputs`` binding whose locator
    is ``generated/<path of the consumed copy in the run folder>``, so the batch can check
    afterwards that SWAN was given exactly these bytes. The caller hashes them and then removes ``binding["scratch"]``.
    Raises on a request the builder rejects."""
    import tempfile
    from . import request as RQ
    req = load_spec(request)
    if not isinstance(request, dict):
        req = RQ.resolve_paths(req, Path(request).resolve().parent)
    tmp = Path(tempfile.mkdtemp(prefix="swanplan_"))
    out = []
    try:
        plan = RQ.build_runs(req, tmp / "build")
        decks = tmp / "decks"
        decks.mkdir()
        for k, run in enumerate(plan):
            folder = Path(run.folder)
            # where run_request places this run's copies: main in the run folder, nests in
            # <staged folder name>/, a spin-up in spinup/ -> the locator names that consumed copy
            stages = [("", run.spec, run.name)] if k == 0 else [(f"{folder.name}/", run.spec, run.name)]
            if run.spinup is not None:
                stages.append(("spinup/", run.spinup, f"{run.name}_spin"))
            for where, spec, stem in stages:
                tag = "spinup" if where == "spinup/" else "run"
                for f in sorted(x for x in folder.rglob("*") if x.is_file()):
                    rel = f.relative_to(folder).as_posix()
                    if rel.startswith("figures/"):      # builder diagnostics, never read by SWAN
                        continue
                    out.append({"id": f"plan.{run.name}.{tag}.files.{rel}", "role": "other", "origin": "generated",
                                "path": f, "locator": f"generated/{where}{rel}", "scratch": str(tmp)})
                text, _ = generate(spec)
                d = decks / f"{run.name}.{tag}.swn"
                d.write_text(text, encoding="utf-8")          # exactly as run_spec writes it (platform newlines)
                out.append({"id": f"plan.{run.name}.{tag}.deck", "role": "deck", "origin": "generated",
                            "path": d, "locator": f"generated/{where}{stem}.swn", "scratch": str(tmp)})
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return out


def run_request(request, workdir=".", **kw) -> RunOutcome:
    """Plain request (dict or YAML path, see request.py) -> spec(s) + inputs -> run_spec.

    With ``nests`` in the request the main (coarse) run goes to ``workdir`` and each nested
    run to ``workdir/<nest name>``, after the run that writes its boundary file. The nested
    outcomes are in ``outcome.nests``; the overall status is the worst of all runs.

    ``workdir`` is cleared only for a request that can run: a request error, or a request file or
    a file it names inside ``workdir``, leaves a folder that holds anything as it is."""
    import tempfile
    from . import request as RQ
    req = load_spec(request)
    if not isinstance(request, dict):
        req = RQ.resolve_paths(req, Path(request).resolve().parent)
    workdir = Path(workdir).resolve()

    def refuse(why: str) -> RunOutcome:
        return RunOutcome(name=str(req.get("name", "site")), workdir=workdir, stage="request",
                          error=f"{why} (nothing was written or deleted)")

    clash = _request_files_inside(workdir, request, req)
    if clash:
        return refuse(f"the run folder {workdir} would be cleared before the run, but it holds {clash}; "
                      "give -o a new folder")
    with tempfile.TemporaryDirectory(prefix="swanreq_") as tmp:
        try:
            plan = RQ.build_runs(req, tmp)
        except RQ.UnsafeNameError as e:         # leave the output folder as it is
            return refuse(f"{type(e).__name__}: {e}")
        except (RQ.RequestError, KeyError, NotImplementedError, ValueError, FileNotFoundError) as e:
            if workdir.exists() and (not workdir.is_dir() or any(workdir.iterdir())):
                return refuse(f"{type(e).__name__}: {e}")       # an earlier result or the user's files
            out = RunOutcome(name=str(req.get("name", "site")), workdir=workdir, stage="request",
                             error=f"{type(e).__name__}: {e}")
            _finish(out)
            return out
        main = plan[0]
        spin = None
        if main.spinup:
            spin = run_spec(main.spinup, workdir / "spinup", input_dir=main.folder, name=f"{main.name}_spin",
                            inside=workdir, **kw)
        hot = (workdir / "spinup" / main.hot_file) if main.hot_file else None
        hot_parts: list[Path] = []
        if hot is not None and not hot.exists():
            # an MPI spin-up writes one hot file per process (NAME-001, NAME-002, ...); the main
            # run then reads them with INITIAL HOTSTART MULTIPLE on the same number of processes
            hot_parts = sorted(hot.parent.glob(hot.name + "-[0-9]*"))
            if hot_parts:
                main.spec.setdefault("boundary", {})["initial"] = {
                    "hotstart": {"file": main.hot_file, "multiple": True}}
        if hot is not None and not hot.exists() and not hot_parts:
            why = ""
            if spin is not None:
                errs = ([spin.error] if spin.error else []) + list((spin.run or {}).get("errors") or [])
                if errs:
                    why = ": " + "; ".join(str(e) for e in errs[:3])
            out = RunOutcome(name=main.name, workdir=workdir, stage="run",
                             error=f"stationary spin-up did not write {main.hot_file} "
                                   f"(see {workdir / 'spinup'}){why}")
            _finish(out)
            return out
        if hot is not None:
            # run_spec clears workdir: keep the spin-up outside it until the main run is done
            keep = Path(tempfile.mkdtemp(prefix="swanspin_")) / "spinup"
            shutil.copytree(workdir / "spinup", keep)
            hot = keep / main.hot_file
        hot_inputs = ([keep / p.name for p in hot_parts] if hot_parts else [hot]) if hot is not None else ()
        out = run_spec(main.spec, workdir, input_dir=main.folder, name=main.name,
                       input_files=hot_inputs, **kw)
        if spin is not None and spin.error:      # started from a hot file that is not trusted
            out.error = f"stationary spin-up failed: {spin.error}" + (f" | {out.error}" if out.error else "")
            _finish(out)                         # FAIL now, so no nested grid runs from it
        if hot is not None:
            if not (workdir / "spinup").exists():
                shutil.copytree(keep, workdir / "spinup")
            shutil.rmtree(keep.parent, ignore_errors=True)
            out.notes.append(f"stationary spin-up: {spin.status} ({workdir / 'spinup'})")
        out._produced = {**(getattr(spin, "_produced", None) or {}), **(getattr(out, "_produced", None) or {})}
        out.notes = [f"assumption: {n}" for n in main.notes] + out.notes
        out.standards_meta = swan_run_meta(main.spec, req)
        done = {main.name: out}
        plan_by_name = {p.name: p for p in plan}
        for p in plan[1:]:
            parent = done[p.parent]
            nest_src = parent.workdir / p.nest_file
            sub = workdir / p.folder.name
            if parent.status == "FAIL" or not nest_src.exists():
                n = RunOutcome(name=p.name, workdir=sub, stage="run",
                               error=f"not run: {p.parent} did not write {p.nest_file}")
                _finish(n)
            else:
                n = run_spec(p.spec, sub, input_dir=p.folder, input_files=[nest_src], name=p.name,
                             inside=workdir, **kw)
                n.notes = [f"assumption: {x}" for x in p.notes] + n.notes
                n.standards_meta = swan_run_meta(p.spec, req)
                pm, cm = _map_file(plan_by_name[p.parent].spec), _map_file(p.spec)
                if n.run and n.run.get("completed") and pm and cm \
                        and (parent.workdir / pm).exists() and (sub / cm).exists():
                    try:
                        c = nest_consistency(parent.workdir / pm, sub / cm)
                    except Exception as e:  # noqa: BLE001
                        c = {"status": "WARN", "detail": f"not compared: {type(e).__name__}: {e}", "metrics": {}}
                    n.checks.append({"name": "nest_boundary", **c})
                    if c["status"] == "WARN" and n.check_status == "PASS":
                        n.check_status = "WARN"
                elif not (pm and cm):
                    n.notes.append("nest boundary not compared with the coarse run (needs map: true on both grids)")
                _finish(n)
            out.nests.append(n)
            out._produced.update(getattr(n, "_produced", None) or {})
            done[p.name] = n
    (workdir / "request.yaml").write_text(yaml.safe_dump(req, sort_keys=False, default_flow_style=None), encoding="utf-8")
    _finish(out)
    write_results(out)
    return out


def write_results(out: RunOutcome) -> Path | None:
    """Tidy results file (results.parquet or results.csv + results_meta.json) for a finished
    run; a failure here never fails the run."""
    if out.stage == "request" or not (out.workdir / "outcome.json").exists():
        return None
    try:
        from .results import write
        return write(out.workdir)
    except Exception as e:  # noqa: BLE001
        print(f"results file not written: {type(e).__name__}: {e}", file=sys.stderr)
        return None
