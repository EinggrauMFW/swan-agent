"""Minimal Python runner for SWAN (Cycle III, 41.x).

Writes a .swn command file, runs swan.exe in a work directory the same way the
official ``swanrun`` script does (copy <name>.swn to INPUT, run, rename PRINT to
<name>.prt, look for norm_end), then collects and parses the outputs:

* print file (.prt)        -> errors, warnings, convergence lines, SWAN version
* TABLE output (.tab/.tbl) -> columns as lists of floats (HEAD or NOHEAD)
* SPEC output (.spc)       -> SPEC1D / SPEC2D spectra per location
* norm_end                 -> run finished normally

Only the standard library is needed. Pass the executable with ``exe=`` or the
``SWAN_EXE`` environment variable, or put ``swan.exe`` on PATH.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

__all__ = [
    "SwanResult", "find_swan_exe", "write_swn", "run_swan",
    "parse_prt", "parse_table", "parse_spec", "declared_outputs",
]

EXCEPTION_ABS = 1e-6  # tolerance when matching exception values


# --------------------------------------------------------------------------
# command file
# --------------------------------------------------------------------------
def write_swn(path, commands, project: str | None = None, run_id: str = "1") -> Path:
    """Write a SWAN command file.

    ``commands`` is either one string (written as is) or a list of command
    lines. With a list, a ``PROJ`` line is added when ``project`` is given and
    none is present, and ``COMPUTE``/``STOP`` are appended when missing.
    """
    path = Path(path)
    if isinstance(commands, str):
        text = commands if commands.endswith("\n") else commands + "\n"
    else:
        lines = [str(c).rstrip() for c in commands]
        upper = [l.strip().upper() for l in lines]
        if project and not any(u.startswith("PROJ") for u in upper):
            lines.insert(0, f"PROJ '{project[:16]}' '{run_id[:4]}'")
        if not any(u.startswith("COMP") for u in upper):
            lines.append("COMPUTE")
        if not any(u == "STOP" for u in upper):
            lines.append("STOP")
        text = "\n".join(lines) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


_QUOTED = re.compile(r"'([^']*)'")
_OUTPUT_CMDS = ("TAB", "SPEC", "BLOCK", "NEST")
_INPUT_CMDS = ("READ", "BOUNDSPEC", "BOUN", "BOUNDNEST", "POINTS", "CURVE")


def _command_lines(swn_text: str):
    """Yield SWAN command lines with comments removed and & / _ continuation
    lines joined."""
    buf = ""
    for raw in swn_text.splitlines():
        line = raw.split("$", 1)[0]
        # text between paired '!' marks is also a comment; keep it simple
        line = line.rstrip()
        if not line.strip():
            if buf:
                yield buf
                buf = ""
            continue
        if line.endswith("&") or line.endswith("_"):
            buf += " " + line[:-1]
            continue
        yield (buf + " " + line).strip()
        buf = ""
    if buf:
        yield buf.strip()


def declared_outputs(swn_text: str) -> list[str]:
    """File names named in TABLE / SPEC / BLOCK / NEST output requests."""
    files = []
    for line in _command_lines(swn_text):
        key = line.split()[0].upper() if line.split() else ""
        if key.startswith(_OUTPUT_CMDS):
            q = _QUOTED.findall(line)
            # first quoted string is the point-set name, second the file name
            if len(q) >= 2 and q[1]:
                files.append(q[1])
    return list(dict.fromkeys(files))


def declared_inputs(swn_text: str) -> list[str]:
    """File names that the command file reads (READINP, POINTS FILE, ...)."""
    files = []
    for line in _command_lines(swn_text):
        parts = line.split()
        if not parts:
            continue
        key = parts[0].upper()
        q = _QUOTED.findall(line)
        if key.startswith("READ") and q:
            files.extend(s for s in q if s and not s.startswith("("))  # skip '(fmt)'
        elif key.startswith(("POI", "CURVE")) and "FILE" in line.upper() and len(q) >= 2:
            files.append(q[1])
        elif key.startswith("BOU") and ("FILE" in line.upper() or " NE" in line.upper()):
            files.extend(s for s in q if "." in s)
    return list(dict.fromkeys(files))


# --------------------------------------------------------------------------
# running
# --------------------------------------------------------------------------
def find_swan_exe(exe: str | os.PathLike | None = None) -> Path:
    for cand in (exe, os.environ.get("SWAN_EXE")):
        if cand and Path(cand).is_file():
            return Path(cand).resolve()
    for name in ("swan.exe", "swan"):
        hit = shutil.which(name)
        if hit:
            return Path(hit).resolve()
    raise FileNotFoundError(
        "SWAN executable not found: pass exe=, set SWAN_EXE, or put swan.exe on PATH")


@dataclass
class SwanResult:
    name: str
    workdir: Path
    returncode: int
    elapsed_s: float
    completed: bool                      # norm_end present
    prt: Path | None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    accuracy: list[float] = field(default_factory=list)  # % wet points OK per iteration
    version: str | None = None
    iterations: int = 0                   # stationary iterations (or 0)
    outputs: dict[str, Path] = field(default_factory=dict)
    stdout: str = ""
    stderr: str = ""

    @property
    def ok(self) -> bool:
        return self.completed and self.returncode == 0 and not self.errors

    def tables(self) -> dict[str, dict]:
        return {k: parse_table(p) for k, p in self.outputs.items()
                if p.suffix.lower() in (".tab", ".tbl")}

    def spectra(self) -> dict[str, dict]:
        return {k: parse_spec(p) for k, p in self.outputs.items()
                if p.suffix.lower() in (".spc", ".sp1", ".sp2")}

    def summary(self) -> dict:
        return {
            "name": self.name, "workdir": str(self.workdir), "ok": self.ok,
            "completed": self.completed, "returncode": self.returncode,
            "elapsed_s": round(self.elapsed_s, 2), "version": self.version,
            "errors": self.errors, "warnings": self.warnings,
            "final_accuracy_pct": self.accuracy[-1] if self.accuracy else None,
            "iterations": self.iterations,
            "outputs": {k: str(v) for k, v in self.outputs.items()},
        }


def run_swan(swn, workdir=None, exe=None, inputs=(), timeout: float | None = None,
             omp_threads: int | None = None, clean: bool = True) -> SwanResult:
    """Run SWAN on a command file.

    swn      : path to <name>.swn
    workdir  : directory to run in (default: the .swn's own directory). The
               .swn and the files in ``inputs`` are copied there if needed.
    inputs   : extra input files (bottom, locations, boundary spectra...).
               Files the .swn reads from its own directory are copied too.
    """
    swn = Path(swn).resolve()
    name = swn.stem
    workdir = Path(workdir).resolve() if workdir else swn.parent
    workdir.mkdir(parents=True, exist_ok=True)
    exe = find_swan_exe(exe)
    text = swn.read_text(errors="replace")

    # stage inputs
    if swn.parent != workdir:
        shutil.copy2(swn, workdir / swn.name)
        for f in declared_inputs(text):
            src = swn.parent / f
            if src.is_file() and not (workdir / f).exists():
                (workdir / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, workdir / f)
    for f in inputs:
        f = Path(f)
        if f.resolve().parent != workdir:
            shutil.copy2(f, workdir / f.name)

    # same housekeeping as swanrun
    if clean:
        for f in ("INPUT", "PRINT", "norm_end", "Errfile", "ERRFILE", "swaninit"):
            (workdir / f).unlink(missing_ok=True)
        (workdir / f"{name}.prt").unlink(missing_ok=True)
        (workdir / f"{name}.erf").unlink(missing_ok=True)
    shutil.copy2(workdir / swn.name, workdir / "INPUT")

    env = os.environ.copy()
    if omp_threads:
        env["OMP_NUM_THREADS"] = str(omp_threads)
    before = {p: p.stat().st_mtime for p in workdir.iterdir() if p.is_file()}
    t0 = time.time()
    try:
        proc = subprocess.run([str(exe)], cwd=workdir, env=env, capture_output=True,
                              text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        rc, out, err = proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired as e:
        rc = -9
        out = e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        err = f"timeout after {timeout}s"
    elapsed = time.time() - t0

    prt = None
    if (workdir / "PRINT").exists():
        prt = workdir / f"{name}.prt"
        shutil.move(workdir / "PRINT", prt)
    for ef in ("Errfile", "ERRFILE"):
        if (workdir / ef).exists():
            shutil.move(workdir / ef, workdir / f"{name}.erf")
    (workdir / "INPUT").unlink(missing_ok=True)

    res = SwanResult(name=name, workdir=workdir, returncode=rc, elapsed_s=elapsed,
                     completed=(workdir / "norm_end").exists(), prt=prt,
                     stdout=out, stderr=err)
    if prt:
        info = parse_prt(prt)
        res.errors, res.warnings = info["errors"], info["warnings"]
        res.accuracy, res.version = info["accuracy"], info["version"]
        res.iterations = info["iterations"]
    if (workdir / f"{name}.erf").exists():
        res.errors.append((workdir / f"{name}.erf").read_text(errors="replace").strip())

    # outputs: what the .swn asked for, plus anything new or changed
    for f in declared_outputs(text):
        p = workdir / f
        if p.exists() and p.stat().st_mtime >= t0 - 1:
            res.outputs[f] = p
    skip = {swn.name, "norm_end", "swaninit"}
    for p in workdir.iterdir():
        if p.is_file() and p.name not in skip and p.name not in res.outputs \
                and p != prt and (p not in before or p.stat().st_mtime > before[p]):
            res.outputs[p.name] = p
    return res


# --------------------------------------------------------------------------
# parsers
# --------------------------------------------------------------------------
_ITER = re.compile(r"^iteration\s+(\d+)")
_ACC = re.compile(r"accuracy OK in\s+([\d.]+)\s*%")
_VER = re.compile(r"(?:SWAN\s+version[:\s]+|VERSION NUMBER\s+)([\d.A-Z]+)", re.I)


def parse_prt(path) -> dict:
    """Errors, warnings, accuracy per iteration and version from a print file."""
    errors, warnings, acc, version, nit = [], [], [], None, 0
    for line in Path(path).read_text(errors="replace").splitlines():
        s = line.strip()
        low = s.lower()
        if "** error" in low or "** severe error" in low or "terminating error" in low:
            errors.append(s)
        elif "** warning" in low:
            warnings.append(s)
        m = _ACC.search(s)
        if m:
            acc.append(float(m.group(1)))
        m = _ITER.match(s)
        if m:
            nit = max(nit, int(m.group(1)))
        if version is None:
            m = _VER.search(s)
            if m:
                version = m.group(1)
    return {"errors": errors, "warnings": warnings, "accuracy": acc, "version": version,
            "iterations": nit}


def _num(tok: str) -> float:
    try:
        return float(tok)
    except ValueError:
        return float(tok.replace("D", "E").replace("d", "e"))


def parse_table(path, columns: list[str] | None = None) -> dict:
    """Parse a SWAN TABLE file.

    HEAD tables carry column names and units in '%' lines. For NOHEAD tables
    pass ``columns`` (e.g. the quantities from the TABLE command), else the
    columns are named c0, c1, ...
    Returns {"columns": [...], "units": [...], "data": {name: [floats]}}.
    """
    header, rows = [], []
    for line in Path(path).read_text(errors="replace").splitlines():
        if line.startswith("%"):
            header.append(line[1:].rstrip())
        elif line.strip():
            rows.append([_num(t) for t in line.split()])
    names, units = None, None
    content = [h for h in header if h.strip()]
    for i, h in enumerate(content):
        if "[" in h and i > 0:
            names = content[i - 1].split()
            units = re.findall(r"\[([^\]]*)\]", h)
            break
    ncol = len(rows[0]) if rows else 0
    if columns:
        names = list(columns)
    if not names or len(names) != ncol:
        names = names if names and len(names) == ncol else [f"c{i}" for i in range(ncol)]
    data = {n: [r[i] for r in rows] for i, n in enumerate(names)}
    return {"columns": names, "units": units or [], "data": data,
            "meta": [h.strip() for h in content if ":" in h]}


def parse_spec(path) -> dict:
    """Parse a SWAN standard spectral file (SPEC1D or SPEC2D, one time level
    or many). Returns locations, frequencies, directions, quantities and, per
    output time, a list with one spectrum per location (None for NODATA)."""
    lines = [l.rstrip("\n") for l in Path(path).read_text(errors="replace").splitlines()]
    lines = [l for l in lines if not l.startswith("$")]
    i = 0
    out = {"locations": [], "freq": [], "freq_type": None, "dirs": [],
           "quantities": [], "times": [], "spectra": [], "kind": None}

    def tok(k):
        return lines[k].split()

    def count(k):
        return int(tok(k)[0])

    while i < len(lines):
        key = tok(i)[0] if tok(i) else ""
        ku = key.upper()
        if ku in ("LOCATIONS", "LONLAT"):
            n = count(i + 1)
            out["locations"] = [tuple(map(_num, tok(i + 2 + k)[:2])) for k in range(n)]
            i += 2 + n
        elif ku in ("AFREQ", "RFREQ"):
            n = count(i + 1)
            out["freq_type"] = ku
            out["freq"] = [_num(tok(i + 2 + k)[0]) for k in range(n)]
            i += 2 + n
        elif ku in ("CDIR", "NDIR"):
            n = count(i + 1)
            out["dirs"] = [_num(tok(i + 2 + k)[0]) for k in range(n)]
            i += 2 + n
        elif ku == "QUANT":
            n = count(i + 1)
            i += 2
            for _ in range(n):
                out["quantities"].append({"name": tok(i)[0], "unit": tok(i + 1)[0],
                                          "exception": _num(tok(i + 2)[0])})
                i += 3
            out["kind"] = "SPEC2D" if out["dirs"] else "SPEC1D"
        elif re.fullmatch(r"\d{8}\.\d{6}", key):
            out["times"].append(key)
            out["spectra"].append([])
            i += 1
        elif ku in ("LOCATION", "FACTOR", "NODATA", "ZERO") and out["kind"]:
            if not out["times"] or (out["spectra"] and len(out["spectra"][-1]) == len(out["locations"])):
                out["times"].append(None)
                out["spectra"].append([])
            cur = out["spectra"][-1]
            nf, nd = len(out["freq"]), len(out["dirs"])
            if ku == "LOCATION":
                i += 1
                block = []
                for k in range(nf):
                    block.append([_num(t) for t in tok(i + k)])
                i += nf
                names = [q["name"] for q in out["quantities"]]
                cur.append({n: [row[j] for row in block] for j, n in enumerate(names)})
            elif ku == "FACTOR":
                fac = _num(tok(i + 1)[0])
                i += 2
                mat = []
                while len(mat) < nf:
                    vals = [int(t) for t in tok(i)]
                    i += 1
                    # rows may wrap; gather nd values per frequency
                    while len(vals) < nd:
                        vals += [int(t) for t in tok(i)]
                        i += 1
                    mat.append([v * fac for v in vals])
                cur.append({"density": mat})
            elif ku == "ZERO":
                cur.append({"density": [[0.0] * nd for _ in range(nf)]} if nd else
                           {q["name"]: [0.0] * nf for q in out["quantities"]})
                i += 1
            else:  # NODATA
                cur.append(None)
                i += 1
        else:
            i += 1
    if out["times"] == [None]:
        out["times"] = []
    return out


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def _main(argv=None):
    ap = argparse.ArgumentParser(description="Run SWAN on a .swn file and summarise the results")
    ap.add_argument("swn")
    ap.add_argument("--exe", help="path to swan.exe (else $SWAN_EXE or PATH)")
    ap.add_argument("--workdir", help="run directory (default: the .swn's directory)")
    ap.add_argument("--input", action="append", default=[], help="extra input file to copy")
    ap.add_argument("--threads", type=int, help="OMP_NUM_THREADS")
    ap.add_argument("--timeout", type=float)
    a = ap.parse_args(argv)
    res = run_swan(a.swn, workdir=a.workdir, exe=a.exe, inputs=a.input,
                   timeout=a.timeout, omp_threads=a.threads)
    print(json.dumps(res.summary(), indent=2))
    return 0 if res.ok else 1


if __name__ == "__main__":
    sys.exit(_main())
