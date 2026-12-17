"""Run many requests on this machine, one after the other (or a few at a time), with resume.

  swanagent batch runs/requests.txt -o runs/out [--jobs 2] [--threads 6] [--mpi 16]
  swanagent batch runs/requests.txt -o runs/out --shard 2/4    # this server: requests 2, 6, 10, ...

Each request goes to OUT/<file stem>. Two requests with the same stem (two `storm.yaml` in
different folders) would share a folder, so the batch stops before running anything and
names both files.

Resume. When a run (nested grids included) has finished, OUT/<stem>/batch_done.json records
its status, a fingerprint of the request file and of every data file it names, and the outputs
it wrote. On the next call a case is reused only if that record is complete, the status is
PASS (or WARN, unless `--rerun-warn`), outcome.json is there with the same status, and the
request and its data files are unchanged. Anything else (FAIL, edited request, replaced data
file, missing output, truncated record, a record written before v0.2.1) is run again, and the
reason is logged. Before a case reruns, its old folder is moved to OUT/_previous/<stem>/<time>/,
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


DONE = "batch_done.json"      # written after the whole request (nested grids included) has finished
MARKER_VERSION = 2            # v1 (before 0.2.1): {"status", "minutes"} only, no input identity
PREVIOUS = "_previous"        # OUT/_previous/<stem>/<time>/: earlier attempts, kept
REQUIRED = ("outcome.json",)  # outputs a finished case must hold besides the marker
FULL_HASH_MAX = 512 * 2**20   # data files above this are fingerprinted by size + mtime only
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
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _strings(v)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from _strings(v)


def fingerprint(req: Path) -> dict | None:
    """What a case's result depends on that the batch can see: the request file's bytes and the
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


def write_marker(rundir: Path, data: dict) -> None:
    """Atomic: a reader sees either no marker or the whole one, never half a file."""
    rundir = Path(rundir)
    tmp = rundir / (DONE + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, rundir / DONE)


def is_done(rundir: Path) -> bool:
    """A completion record exists (any version, any status). Use reuse_check to decide reuse."""
    return (Path(rundir) / DONE).is_file()


def reuse_check(rundir: Path, fp: dict | None, accept=ACCEPT) -> tuple[bool, str]:
    """(reuse?, reason). Reuse only an intact, accepted, unchanged result."""
    rundir = Path(rundir)
    if not rundir.exists():
        return False, "new"
    if not (rundir / DONE).exists():
        return False, "no completion record (never finished or stopped mid-run)"
    m = read_marker(rundir)
    if m is None:
        return False, "completion record unreadable (truncated?)"
    if m.get("marker_version") != MARKER_VERSION or "fingerprint" not in m:
        return False, "completion record from before v0.2.1 has no input identity"
    st = m.get("status")
    if st not in accept:
        return False, f"previous status {st}"
    for f in m.get("outputs") or REQUIRED:
        if not (rundir / f).is_file():
            return False, f"output {f} missing"
    try:
        oc = json.loads((rundir / "outcome.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, "outcome.json unreadable"
    if oc.get("status") != st:
        return False, f"outcome.json says {oc.get('status')}, record says {st}"
    if fp is None:
        return False, "request could not be read to check it"
    if m["fingerprint"] != fp["fingerprint"]:
        if m.get("request_sha256") != fp["request_sha256"]:
            return False, "request file changed"
        old, new = m.get("inputs") or {}, fp["inputs"]
        changed = sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))
        return False, "data file changed: " + ", ".join(Path(k).name for k in changed[:3])
    return True, f"unchanged {st}"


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
def _run_pipeline(req: str, rundir: str, threads, timeout, plot, theme=None) -> str:
    """The real run: request -> SWAN -> checks (-> figures). Returns PASS | WARN | FAIL."""
    from . import pipeline as PL
    out = PL.run_request(req, rundir, omp_threads=threads, timeout=timeout)
    if plot:
        PL.make_figures(out, animate=False, three_d=False, theme=theme)
    return out.status


def _case(runner, req: str, rundir: str, threads, timeout, plot, theme=None, fp=None) -> tuple[str, float]:
    """Run one case, then (only if its outputs exist) write the completion record atomically."""
    from . import __version__
    t0 = time.time()
    status = runner(req, rundir, threads, timeout, plot, theme)
    dt = time.time() - t0
    missing = [f for f in REQUIRED if not Path(rundir, f).is_file()]
    if missing:
        raise RuntimeError(f"run ended without {', '.join(missing)}")
    marker = {"marker_version": MARKER_VERSION, "status": status, "minutes": round(dt / 60, 2),
              "request": str(Path(req).resolve()), "outputs": list(REQUIRED),
              "swanagent_version": __version__,
              "finished": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    if fp:
        marker.update(fp)
    else:
        marker["fingerprint"] = None         # never matches: such a case always reruns
    write_marker(Path(rundir), marker)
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

    (out_root / f"{tag}.pid").write_text(str(os.getpid()))     # to stop it: kill this process tree
    ledger: dict[str, dict] = {}
    todo, why = [], {}
    for r in reqs:
        rd = out_root / case_key(r)
        fp = fingerprint(r)
        c = {"request": str(r), "folder": str(rd), "action": "unresolved", "status": None}
        if redo:
            ok, reason = False, "--redo"
        else:
            ok, reason = reuse_check(rd, fp, accept)
        c["reason"] = reason
        if ok:
            c.update(action="reused", status=read_marker(rd)["status"])
        else:
            todo.append((r, fp))
            why[case_key(r)] = reason
        ledger[case_key(r)] = c
    nreuse = len(reqs) - len(todo)
    note(f"batch: {len(reqs)} requests" + (f" (shard {sh[0]}/{sh[1]})" if sh else "")
         + f", {nreuse} already done, {len(todo)} to run "
         f"({jobs} at a time, " + (f"{mpi} MPI processes each)" if mpi > 1
                                   else f"{threads or 'all'} threads each)"))
    for r, _ in todo:
        if why[case_key(r)] != "new":
            note(f"  rerun {case_key(r)}: {why[case_key(r)]}")
    summary_file = out_root / f"{tag}_summary.json"
    try:
        with ProcessPoolExecutor(max_workers=max(1, jobs)) as ex:
            fut = {}
            for r, fp in todo:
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
                fut[ex.submit(_case, runner, str(r), str(rd), threads, timeout, plot, theme, fp)] = r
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
