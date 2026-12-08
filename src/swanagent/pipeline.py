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
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .paths import swan_exe

import swan_runner as SR
from swangen import generate, SpecError
from swancheck import checks as C
from swancheck.cases import CASES, RunSpec

from . import summary as S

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

    def to_dict(self) -> dict:
        d = dict(self.__dict__)
        d["workdir"] = str(self.workdir)
        d["summary"] = S.to_dict(self.summary)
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
            if verbose or c["status"] != "PASS" or c["name"].split(":")[0] in ("analytic", "measured", "reference"):
                L.append(f"  [{c['status']:<4}] {c['name']}: {c['detail']}")
        if self.summary:
            L.append("  -- waves --")
            L += ["  " + l for l in S.to_text(self.summary, self.convention).splitlines()]
        for n in self.notes:
            L.append(f"  note: {n}")
        return "\n".join(L)


def load_spec(spec) -> dict:
    if isinstance(spec, dict):
        return spec
    with open(spec) as f:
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


def run_spec(spec=None, workdir=".", *, swn: str | Path | None = None, input_dir=None, input_files=(),
             case: str | None = None, ref_dir=None, data_dirs: dict | None = None,
             check_opts: C.Options | None = None, timeout: float | None = 3600,
             omp_threads: int | None = None, exe=None, clean: bool = True,
             name: str | None = None, exclude=()) -> RunOutcome:
    """Run the whole pipeline.

    spec      : swangen spec (dict or YAML path). Or pass ``swn`` to run an existing
                command file (for cases the generator can't write yet).
    input_dir : folder with bottom, current, wind, boundary and location files.
    case      : benchmark name (refrac, shoal, ...) to switch on the analytic,
                measured and reference checks; ``ref_dir`` holds the reference run.
    name      : run name (file stem of the .swn and .prt). Default: the spec file's
                stem, else project.name.
    exclude   : file names in input_dir not to copy (e.g. other runs' outputs).
    """
    workdir = Path(workdir).resolve()
    if clean and workdir.exists():
        shutil.rmtree(workdir)
    workdir.mkdir(parents=True, exist_ok=True)

    # 1. generate ----------------------------------------------------------
    if swn is not None:
        swn = Path(swn)
        text = swn.read_text(errors="replace")
        name = swn.stem
        out = RunOutcome(name=name, workdir=workdir, swn_source="given")
        (workdir / swn.name).write_text(text)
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
        swn.write_text(text)
        (workdir / "spec.yaml").write_text(yaml.safe_dump(sp, sort_keys=False))
    out.convention = _convention(text)
    swn_name = f"{name}.swn"
    out.name = name

    # 2. run -------------------------------------------------------------
    out.stage = "run"
    try:
        _stage_inputs(workdir, text, Path(input_dir) if input_dir else None, input_files, exclude)
        res = SR.run_swan(workdir / swn_name, workdir=workdir, exe=exe or swan_exe(),
                          timeout=timeout, omp_threads=omp_threads)
    except Exception as e:  # noqa: BLE001
        out.error = f"{type(e).__name__}: {e}"
        _finish(out)
        return out
    out.run = res.summary()
    if not res.completed:
        out.error = (res.errors[:3] or [res.stderr.strip()[-500:] or f"exit code {res.returncode}"])
        out.error = " | ".join(out.error) if isinstance(out.error, list) else out.error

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
    out.stage = "done"
    _finish(out)
    return out


def _finish(out: RunOutcome) -> None:
    if out.error or out.check_status == "FAIL":
        out.status = "FAIL"
    elif out.check_status == "WARN" or not out.summary:
        out.status = "WARN"
    else:
        out.status = "PASS"
    out.workdir.mkdir(parents=True, exist_ok=True)
    (out.workdir / "outcome.json").write_text(json.dumps(out.to_dict(), indent=1, default=_json_default))
    (out.workdir / "report.txt").write_text(out.report_text() + "\n")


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


def run_request(request, workdir=".", **kw) -> RunOutcome:
    """Plain request (dict or YAML path, see request.py) -> spec + inputs -> run_spec."""
    import tempfile
    from . import request as RQ
    req = load_spec(request)
    workdir = Path(workdir).resolve()
    with tempfile.TemporaryDirectory(prefix="swanreq_") as tmp:
        try:
            spec, notes = RQ.build(req, tmp)
        except (RQ.RequestError, KeyError, NotImplementedError) as e:
            out = RunOutcome(name=str(req.get("name", "site")), workdir=workdir, stage="request",
                             error=f"{type(e).__name__}: {e}")
            if workdir.exists():
                shutil.rmtree(workdir)
            _finish(out)
            return out
        out = run_spec(spec, workdir, input_dir=tmp, **kw)
    (workdir / "request.yaml").write_text(yaml.safe_dump(req, sort_keys=False))
    out.notes = [f"assumption: {n}" for n in notes] + out.notes
    _finish(out)
    return out
