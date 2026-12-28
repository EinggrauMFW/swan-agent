"""Run many requests on this machine, one after the other (or a few at a time), with resume.

  swanagent batch runs/requests.txt -o runs/out [--jobs 2] [--threads 6] [--mpi 16]
  swanagent batch runs/requests.txt -o runs/out --shard 2/4    # this server: requests 2, 6, 10, ...

Each request goes to OUT/<file stem>. Two requests with the same stem (two `storm.yaml` in
different folders) would share a folder, so the batch stops before running anything and
names both files.

Resume. When a run (nested grids included) has finished, OUT/<stem>/run_record.json holds
what it used (request physics digest, every input by full SHA-256, the solver identity) and
OUT/<stem>/batch_done.json (marker v3) points at that record by attempt id and SHA-256. On the
next call a case is reused only if marker, record and outcome.json agree, the status is PASS
(or WARN, unless `--rerun-warn`), and `runcompat.decide` finds today's request, inputs (also
the ones the runner picks itself) and solver identical (see `batchrecord`). Anything else
(FAIL, edited physics, changed input, unknown solver mode, missing output, truncated record, a
v1/v2 marker) is run again, and the reason is logged. A request whose inputs cannot be
resolved (e.g. two keys giving one input id) is an error and is not run. Before a case reruns, its old folder is moved to OUT/_previous/<stem>/<time>/,
so a rerun that is stopped half way never destroys the last result. Nothing is deleted.

One line per run is printed and appended to OUT/batch.log; OUT/batch_summary.json lists every
requested case (reused, ran, error or unresolved) with its status, and the command exits 1
unless every case ended PASS or WARN. OUT/batch.pid holds the process id. Stop the whole tree,
SWAN included, with `taskkill /T /F /PID <pid>` (Windows) or `pkill -P <pid>; kill <pid>`
(Linux, macOS).

Several servers, one list: give each server the same list and `--shard K/N` (K = 1..N). Each
runs requests K, K+N, K+2N, ... of the list, so the N servers share the work without talking
to each other; the log, summary and pid files are then batch-K-of-N.*. With `--mpi P` each
run uses P MPI processes (and `--jobs` runs that many at once: jobs x P processes in all).
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path


def read_list(paths) -> list[Path]:
    """Request files from YAML paths and/or list files (one path per line, # comments)."""
    out = []
    for p in map(Path, paths):
        if p.suffix.lower() in (".yaml", ".yml"):
            out.append(p)
            continue
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                out.append(Path(line))
    return out


import swan_runner as SR

from . import batchrecord as BR

DONE = BR.DONE                # written last, after run_record.json (nested grids included)
MARKER_VERSION = BR.MARKER_VERSION   # v1/v2 (before 0.3): no run record; rerun once to migrate
PREVIOUS = "_previous"        # OUT/_previous/<stem>/<time>/: earlier attempts, kept
REQUIRED = BR.REQUIRED        # outputs a finished case must hold besides the marker
FULL_HASH_MAX = 512 * 2**20   # legacy v2 fingerprint only (size + mtime above this); no longer decides reuse
ACCEPT = ("PASS", "WARN")


# ------------------------------------------------------------------ case identity
def case_key(req: Path) -> str:
    """Output folder name of a request. Lower-cased for the collision check (Windows and macOS
    file systems ignore case)."""
    return req.stem


def find_collisions(reqs: list[Path]) -> list[str]:
    """Requests that would write to the same OUT/<stem> folder, one message per clash."""
    seen: dict[str, list[Path]] = {}
    for r in reqs:
        seen.setdefault(case_key(r).lower(), []).append(r)
    msgs = []
    for key, rs in seen.items():
        if key == PREVIOUS:
            msgs.append(f"{rs[0]}: the name '{PREVIOUS}' is reserved for earlier attempts; rename the file")
        elif len(rs) > 1:
            same = len({str(r.resolve()) for r in rs}) == 1
            msgs.append(f"OUT/{case_key(rs[0])} would be used by " + ", ".join(str(r) for r in rs)
                        + (" (the same file listed twice)" if same else ""))
    return msgs


def _file_digest(p: Path) -> str:
    st = p.stat()
    if st.st_size > FULL_HASH_MAX:
        return f"size={st.st_size};mtime_ns={st.st_mtime_ns}"
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for block in iter(lambda: f.read(2**20), b""):
            h.update(block)
    return "sha256:" + h.hexdigest()


def _strings(x):
    if isinstance(x, (str, Path)):
        yield str(x)
    elif isinstance(x, dict):
        for v in x.values():
            yield from _strings(v)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from _strings(v)


def fingerprint(req: Path) -> dict | None:
    """Legacy v2 marker identity, kept for reading old folders; it never authorises reuse
    (it misses inputs the pipeline picks itself and large same-size files). What it saw: the request file's bytes and the
    contents of every existing data file it names (relative paths as the pipeline resolves them,
    against the request's folder). None if the request cannot be read; it then always runs."""
    try:
        req = Path(req)
        data = req.read_bytes()
        from . import pipeline as PL, request as RQ
        spec = RQ.resolve_paths(PL.load_spec(str(req)), req.resolve().parent)
    except Exception:
        return None
    inputs = {}
    for s in _strings(spec):
        if not s or len(s) > 1024 or "\n" in s:
            continue
        p = Path(s)
        try:
            if p.is_file():
                inputs[str(p.resolve())] = _file_digest(p)
        except OSError:
            continue
    h = hashlib.sha256(data)
    for k in sorted(inputs):
        h.update(f"\n{k}={inputs[k]}".encode())
    return {"request_sha256": hashlib.sha256(data).hexdigest(), "inputs": inputs,
            "fingerprint": h.hexdigest()}


# ------------------------------------------------------------------ completion record
def read_marker(rundir: Path) -> dict | None:
    try:
        m = json.loads((Path(rundir) / DONE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return m if isinstance(m, dict) else None


write_marker = BR.write_marker


def is_done(rundir: Path) -> bool:
    """A completion record exists (any version, any status). Use reuse_check to decide reuse."""
    return (Path(rundir) / DONE).is_file()


def _set_aside(rundir: Path, out_root: Path) -> Path | None:
    """Move an existing case folder to OUT/_previous/<stem>/<time>/ before it reruns."""
    if not rundir.exists():
        return None
    base = out_root / PREVIOUS / rundir.name
    base.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest, n = base / stamp, 1
    while dest.exists():
        dest, n = base / f"{stamp}-{n}", n + 1
    os.replace(rundir, dest)
    return dest


# ------------------------------------------------------------------ one case (worker)
def _run_pipeline(req: str, rundir: str, threads, timeout, plot, theme=None) -> dict:
    """The real run: request -> SWAN -> checks (-> figures). Status PASS | WARN | FAIL and the
    solver identity that was dispatched."""
    from . import pipeline as PL
    out = PL.run_request(req, rundir, omp_threads=threads, timeout=timeout)
    if plot:
        PL.make_figures(out, animate=False, three_d=False, theme=theme)
    run = getattr(out, "run", None) or {}
    # R07-01B producer evidence: the solver tables as hashed when each stage's SWAN run ended,
    # plus the files written after it (outcome.json at its final write, results files)
    # (R07-01C: kept apart, and a late scan never covers a file a stage was due to capture)
    root = Path(rundir).resolve()
    solver = run.get("solver") if isinstance(run, dict) else None
    files = {}
    for k, v in (getattr(out, "_produced", None) or {}).items():
        try:
            files[Path(k).relative_to(root).as_posix()] = v
        except ValueError:      # a capture that cannot be tied to this case: no evidence at all
            return {"status": out.status, "solver": solver, "produced": None}
    try:
        names = [e["path"] for e in BR.inventory(root)["files"]
                 if e["role"] == "required" and e["path"] not in files]
    except RuntimeError:
        names = []
    return {"status": out.status, "solver": solver,
            "produced": {"schema": BR.PRODUCED, "files": files, "late": BR.produced(root, names)["files"]}}


def _plan_bindings(req):
    from . import pipeline as PL
    return PL.plan_bindings(req)


_run_pipeline.bindings = _plan_bindings     # staged files + generated decks, planned in scratch


def _case(runner, req: str, rundir: str, threads, timeout, plot, theme=None, key=None, attempt=None,
          cur=None, compat=None, mpi=1) -> tuple[str, float]:
    """Run one case; only if its outputs exist and its inputs did not change while it ran,
    publish run_record.json and then the v3 completion marker."""
    t0 = time.time()
    planned = {str(Path(rundir, e["locator"][len("generated/"):])): e["sha256"] for e in cur["inputs"]
               if str(e.get("locator") or "").startswith("generated/") and e.get("sha256")} if cur else {}
    with SR.expected_inputs(planned):            # R01C-03: run_swan launches only the planned bytes
        res = runner(req, rundir, threads, timeout, plot, theme)
    dt = time.time() - t0
    status, solver = (res.get("status"), res.get("solver")) if isinstance(res, dict) else (res, None)
    if solver is None and getattr(runner, "solver", None):
        solver = runner.solver(threads, mpi)
    missing = [f for f in REQUIRED if not Path(rundir, f).is_file()]
    if missing:
        raise RuntimeError(f"run ended without {', '.join(missing)}")
    BR.check_consumed(rundir, cur)
    after = BR.current(req, runner, threads, mpi, key)
    digest = lambda c: sorted((e["id"], e["state"], e["sha256"]) for e in c["inputs"])  # noqa: E731
    if digest(after) != digest(cur) or after["request"] != cur["request"]:
        raise RuntimeError("inputs changed while the case ran; result not recorded as reusable")
    BR.publish(rundir, key, attempt, cur, compat, status, solver, round(dt / 60, 2), req,
               produced=res.get("produced") if isinstance(res, dict) else None)
    return status, dt


def parse_shard(shard) -> tuple[int, int] | None:
    """'K/N' -> (K, N) with 1 <= K <= N; None for no sharding."""
    if not shard:
        return None
    try:
        k, n = (int(x) for x in str(shard).split("/"))
    except ValueError:
        raise ValueError(f"--shard {shard!r}: give K/N, e.g. 1/4") from None
    if not 1 <= k <= n:
        raise ValueError(f"--shard {shard!r}: K must be between 1 and N")
    return k, n


def failed(ledger: dict) -> list[str]:
    """Cases that did not end PASS or WARN (FAIL, error, unresolved)."""
    return [k for k, c in ledger.items() if c.get("status") not in ACCEPT]


def run_batch(paths, out_root, jobs: int = 1, threads: int | None = None, timeout: float = 21600,
              redo: bool = False, plot: bool = True, theme=None, log=print,
              shard: str | None = None, rerun_warn: bool = False, runner=None) -> dict:
    """Run the requests; return the case ledger {stem: {request, action, status, reason, ...}}
    for every requested case (action: reused | ran | error | unresolved). Raises ValueError on
    clashing output folders before anything is written."""
    out_root = Path(out_root)
    reqs = read_list(paths)
    clash = find_collisions(reqs)             # whole list: shards share one OUT folder
    if clash:
        raise ValueError("requests share an output folder (rename one of each pair, or use a "
                         "separate -o):\n  " + "\n  ".join(clash))
    sh = parse_shard(shard)
    if sh:
        k, n = sh
        reqs = reqs[k - 1::n]
    out_root.mkdir(parents=True, exist_ok=True)
    runner = runner or _run_pipeline
    accept = ("PASS",) if rerun_warn else ACCEPT
    mpi = int(os.environ.get("SWAN_MPI") or 1)
    if mpi > 1 and not threads:
        threads = 1                 # MPI processes, not OpenMP threads
    elif jobs > 1 and not threads:
        threads = max(1, (os.cpu_count() or jobs) // jobs)
    tag = f"batch-{sh[0]}-of-{sh[1]}" if sh else "batch"

    def note(msg):
        log(msg, flush=True)
        with open(out_root / f"{tag}.log", "a", encoding="utf-8") as fh:
            fh.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")

    (out_root / f"{tag}.pid").write_text(str(os.getpid()), encoding="utf-8")     # to stop it: kill this process tree
    ledger: dict[str, dict] = {}
    todo, why = [], {}
    for r in reqs:
        key = case_key(r)
        rd = out_root / key
        c = {"request": str(r), "folder": str(rd), "action": "unresolved", "status": None}
        ledger[key] = c
        try:
            cur = BR.current(r, runner, threads, mpi, key)
        except Exception as e:                      # noqa: BLE001  ambiguous ids, YAML/schema errors
            # R01C-04: one unreadable or malformed request is its own error; siblings go on
            c.update(action="error", reason=f"inputs could not be resolved ({type(e).__name__}: "
                                            f"{str(e)[:300]}); not run")
            note(f"  {key}: {c['reason']}")
            continue
        gone = [Path(str(e.get("locator") or e["id"])).name[:80] for e in cur["inputs"]
                if e.get("required", True) and e.get("state") in ("missing", "unresolved")]
        if gone:                                    # C06/C07: block before SWAN, keep old folder
            c.update(action="error", reasons=["input_missing"],
                     reason=f"required input missing or unreadable: {', '.join(gone[:5])}; not run")
            note(f"  {key}: {c['reason']}")
            continue
        ok, reason, compat, m = BR.decide(rd, key, cur, accept, redo)
        if redo:
            reason = "--redo"
        c["reason"] = reason
        c["reasons"] = [r_["code"] for r_ in compat["reasons"]]
        if ok:
            c.update(action="reused", status=m["status"], attempt=m["attempt"])
        else:
            first = reason == "new"
            todo.append((r, cur, None if first else compat))
            why[key] = reason
    nreuse = sum(c["action"] == "reused" for c in ledger.values())
    note(f"batch: {len(reqs)} requests" + (f" (shard {sh[0]}/{sh[1]})" if sh else "")
         + f", {nreuse} already done, {len(todo)} to run "
         f"({jobs} at a time, " + (f"{mpi} MPI processes each)" if mpi > 1
                                   else f"{threads or 'all'} threads each)"))
    for r, *_ in todo:
        if why[case_key(r)] != "new":
            note(f"  rerun {case_key(r)}: {why[case_key(r)]}")
    summary_file = out_root / f"{tag}_summary.json"
    try:
        with ProcessPoolExecutor(max_workers=max(1, jobs)) as ex:
            fut = {}
            for r, cur, compat in todo:
                rd = out_root / case_key(r)
                c = ledger[case_key(r)]
                try:
                    prev = _set_aside(rd, out_root)
                except OSError as e:                # e.g. a file in it is open in another program
                    c.update(action="error", status=None,
                             reason=f"could not move the old folder aside ({e}); not run")
                    note(f"  {case_key(r)}: {c['reason']}")
                    continue
                if prev:
                    c["previous"] = str(prev)
                attempt = BR.new_attempt()
                c["attempt"] = attempt
                fut[ex.submit(_case, runner, str(r), str(rd), threads, timeout, plot, theme,
                              case_key(r), attempt, cur, compat, mpi)] = r
            for k, f in enumerate(as_completed(fut), 1):
                r = fut[f]
                c = ledger[case_key(r)]
                try:
                    st, dt = f.result()
                    c.update(action="ran", status=st, minutes=round(dt / 60, 2))
                    msg = st
                except Exception as e:              # one broken request must not stop the rest
                    dt = 0.0
                    c.update(action="error", status=None, error=f"{type(e).__name__}: {e}")
                    msg = f"FAIL ({type(e).__name__}: {e})"
                note(f"[{k}/{len(fut)}] {case_key(r)}: {msg} in {dt / 60:.1f} min")
    finally:
        counts = {a: sum(c["action"] == a for c in ledger.values())
                  for a in ("reused", "ran", "error", "unresolved")}
        bad = failed(ledger)
        tmp = summary_file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"requests": len(reqs), "counts": counts, "not_ok": bad,
                                   "cases": ledger}, indent=1), encoding="utf-8")
        os.replace(tmp, summary_file)
        note(f"batch: finished: {len(reqs)} requests = {counts['reused']} reused + {counts['ran']} ran"
             f" + {counts['error']} error + {counts['unresolved']} unresolved; "
             + (f"{len(bad)} not PASS/WARN: {', '.join(bad[:10])}" + (" ..." if len(bad) > 10 else "")
                if bad else "all PASS/WARN") + f" (see {summary_file.name})")
    return ledger
