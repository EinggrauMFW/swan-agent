"""Run many requests on this machine, one after the other (or a few at a time), with resume.

  swanagent batch runs/requests.txt -o runs/out [--jobs 2] [--threads 6] [--mpi 16]
  swanagent batch runs/requests.txt -o runs/out --shard 2/4    # this server: requests 2, 6, 10, ...

Each request goes to OUT/<file stem>. A request whose folder already holds batch_done.json
(written once the run and all its nested runs have finished) is skipped, so after a crash, a reboot or a stop the same
command carries on where it was. One line per run is printed and appended to OUT/batch.log;
OUT/batch.pid holds the process id. Stop the whole tree, SWAN included, with
`taskkill /T /F /PID <pid>` (Windows) or `pkill -P <pid>; kill <pid>` (Linux, macOS).

Several servers, one list: give each server the same list and `--shard K/N` (K = 1..N). Each
runs requests K, K+N, K+2N, ... of the list, so the N servers share the work without talking
to each other; the log and pid files are then batch-K-of-N.log / .pid. With `--mpi P` each
run uses P MPI processes (and `--jobs` runs that many at once: jobs x P processes in all).
"""
from __future__ import annotations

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


def is_done(rundir: Path) -> bool:
    return (rundir / DONE).is_file()


def _one(req: str, rundir: str, threads, timeout, plot, theme=None) -> tuple[str, float]:
    from . import pipeline as PL
    t0 = time.time()
    out = PL.run_request(req, rundir, omp_threads=threads, timeout=timeout)
    if plot:
        PL.make_figures(out, animate=False, three_d=False, theme=theme)
    dt = time.time() - t0
    Path(rundir, DONE).write_text(json.dumps({"status": out.status, "minutes": round(dt / 60, 2)}))
    return out.status, dt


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


def run_batch(paths, out_root, jobs: int = 1, threads: int | None = None, timeout: float = 21600,
              redo: bool = False, plot: bool = True, theme=None, log=print,
              shard: str | None = None) -> dict:
    out_root = Path(out_root)
    out_root.mkdir(parents=True, exist_ok=True)
    reqs = read_list(paths)
    sh = parse_shard(shard)
    if sh:
        k, n = sh
        reqs = reqs[k - 1::n]
    todo = [r for r in reqs if redo or not is_done(out_root / r.stem)]
    mpi = int(os.environ.get("SWAN_MPI") or 1)
    if mpi > 1 and not threads:
        threads = 1                 # MPI processes, not OpenMP threads
    elif jobs > 1 and not threads:
        threads = max(1, (os.cpu_count() or jobs) // jobs)
    tag = f"batch-{sh[0]}-of-{sh[1]}" if sh else "batch"

    def note(msg):
        log(msg, flush=True)
        with open(out_root / f"{tag}.log", "a") as fh:
            fh.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")

    (out_root / f"{tag}.pid").write_text(str(os.getpid()))     # to stop it: kill this process tree
    note(f"batch: {len(reqs)} requests" + (f" (shard {sh[0]}/{sh[1]})" if sh else "")
         + f", {len(reqs) - len(todo)} already done, {len(todo)} to run "
         f"({jobs} at a time, " + (f"{mpi} MPI processes each)" if mpi > 1
                                   else f"{threads or 'all'} threads each)"))
    status = {}
    with ProcessPoolExecutor(max_workers=max(1, jobs)) as ex:
        fut = {ex.submit(_one, str(r), str(out_root / r.stem), threads, timeout, plot, theme): r for r in todo}
        for k, f in enumerate(as_completed(fut), 1):
            r = fut[f]
            try:
                st, dt = f.result()
            except Exception as e:                      # one broken request must not stop the rest
                st, dt = f"FAIL ({type(e).__name__}: {e})", 0.0
            status[r.stem] = st
            note(f"[{k}/{len(todo)}] {r.stem}: {st} in {dt / 60:.1f} min")
    note("batch: finished")
    return status
