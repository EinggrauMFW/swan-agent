"""Parsers for SWAN input/output files.

Formats follow the SWAN user manual (v41.51), chapter 4 (TABLE, SPECOUT)
and appendix D (spectral files). Only numpy is required.
"""
from __future__ import annotations

import math
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np


def ffloat(tok: str) -> float:
    """Fortran-friendly float: handles D exponents and '****' overflow fields."""
    t = tok.strip().replace("D", "E").replace("d", "e")
    if not t or set(t) <= {"*"}:
        return math.nan
    try:
        return float(t)
    except ValueError:
        return math.nan


# --------------------------------------------------------------------------
# .swn command file
# --------------------------------------------------------------------------
@dataclass
class TableCmd:
    sname: str
    header: bool          # HEADER / NOHEADER / INDEXED
    fname: str | None     # None -> written to the PRINT file
    quantities: list[str]


@dataclass
class SpecCmd:
    sname: str
    kind: str             # SPEC1D or SPEC2D
    fname: str


@dataclass
class SwnInput:
    path: Path
    project: str | None = None
    run_id: str | None = None
    tables: list[TableCmd] = field(default_factory=list)
    specs: list[SpecCmd] = field(default_factory=list)
    points: dict[str, dict] = field(default_factory=dict)   # sname -> {"type","args"}
    n_compute: int = 0
    nonstationary: bool = False
    nonstat_steps: int | None = None   # time steps the COMPUTE NONSTAT lines ask for (None: unknown)
    obstacles: list[dict] = field(default_factory=list)   # {"line": [(x, y)...], "trans", "refl", "args"}
    setup: bool = False
    diffraction: bool = False
    cgrid: dict | None = None
    nautical: bool = False
    nor: float = 90.0
    readgrid: dict | None = None
    blocks: list[TableCmd] = field(default_factory=list)
    pwtail: float = 4.0   # power of SWAN's high-frequency tail (SET pwtail, or set by GEN1/2/3)

    def table_for_file(self, fname: str) -> TableCmd | None:
        for t in self.tables:
            if t.fname and Path(t.fname).name.lower() == Path(fname).name.lower():
                return t
        return None


_TABLE_OPTS = {"HEAD", "HEADER", "NOHEAD", "NOHEADER", "IND", "INDEXED"}
_TABLE_TAIL = {"OUT", "OUTPUT"}


def _logical_lines(text: str) -> list[str]:
    """Strip $-comments and join '&'/'_' continuation lines."""
    out, buf = [], ""
    for raw in text.splitlines():
        line = raw.split("$", 1)[0].rstrip()   # $ starts a comment
        if not line.strip():
            continue
        if line.endswith("&") or line.endswith(" _"):
            buf += line[:-1] + " "
            continue
        out.append((buf + line).strip())
        buf = ""
    if buf.strip():
        out.append(buf.strip())
    return out


def _cmd(word: str, name: str, minlen: int = 4) -> bool:
    """SWAN keywords may be abbreviated (usually to 4 chars)."""
    w = word.upper()
    return len(w) >= min(minlen, len(name)) and name.startswith(w)


_DT_UNIT = {"SEC": 1.0, "MIN": 60.0, "HR": 3600.0, "DAY": 86400.0}


def _swan_time(tok: str):
    """SWAN time ``yyyymmdd.hhmmss`` (ISO-notation 1 of SET TIMEFMT) as a datetime, else None."""
    import datetime as dt
    try:
        d, _, t = tok.partition(".")
        t = (t + "000000")[:6]
        return dt.datetime(int(d[:4]), int(d[4:6]), int(d[6:8]), int(t[:2]), int(t[2:4]), int(t[4:6]))
    except (ValueError, IndexError):
        return None


def _nonstat_steps(args: list[str]) -> int | None:
    """Time steps of ``COMPUTE NONSTAT tbeg delt unit tend`` (SWAN computes at tbeg + k*delt,
    k = 1..n), or None when the line has another form."""
    i = next((k for k, a in enumerate(args) if a.upper().startswith("NONST")), None)
    if i is None or len(args) < i + 5:
        return None
    t0, t1 = _swan_time(args[i + 1]), _swan_time(args[i + 4])
    unit = next((v for k, v in _DT_UNIT.items() if args[i + 3].upper().startswith(k[:2])), None)
    try:
        dt_s = float(args[i + 2]) * unit if unit else None
    except ValueError:
        dt_s = None
    if t0 is None or t1 is None or not dt_s or t1 <= t0:
        return None
    return int(round((t1 - t0).total_seconds() / dt_s))


def parse_swn(path: str | Path) -> SwnInput:
    path = Path(path)
    swn = SwnInput(path=path)
    text = path.read_text(errors="replace", encoding="utf-8")
    # names of obstacles from the generator's "$ obstacle NAME" comment just above each OBST
    obst_names, last = [], None
    for raw in text.splitlines():
        st = raw.strip()
        if st.startswith("$"):
            m = re.match(r"\$\s*obstacle\s+(\S+)(.*)", st, re.I)
            last = (m.group(1), "estimated" in m.group(2).lower()) if m else last
        elif st:
            toks_raw = st.split()
            if _cmd(toks_raw[0].upper(), "OBSTACLE") and not (len(toks_raw) > 1 and toks_raw[1].upper() == "FIG"):
                obst_names.append(last)
                last = None
            else:
                last = None
    for line in _logical_lines(text):
        try:
            raw = shlex.split(line.replace(",", " "), posix=False)
        except ValueError:
            raw = line.replace(",", " ").split()
        quoted = [t[:1] in "'\"" and len(t) > 1 for t in raw]
        toks = [t.strip("'\"") for t in raw]
        if not toks:
            continue
        kw, args, qargs = toks[0].upper(), toks[1:], quoted[1:]
        if _cmd(kw, "PROJECT"):
            swn.project = args[0] if args else None
            swn.run_id = args[1] if len(args) > 1 else None
        elif _cmd(kw, "GEN1") or _cmd(kw, "GEN2"):
            swn.pwtail = 5.0   # user manual, SET pwtail: GEN1/GEN2 set 5
        elif _cmd(kw, "GEN3"):
            # GEN3 KOMEN / WESTH set 4, GEN3 JANSSEN 5 (overrides an earlier SET pwtail)
            swn.pwtail = 5.0 if any(_cmd(a.upper(), "JANSSEN", 4) for a in args) else 4.0
        elif kw == "SET":
            up = [a.upper() for a in args]
            for j, a in enumerate(up):
                # keyword form only ("PWTAIL=5" or "PWTAIL 5"); swangen writes it that way
                k, _, v = a.partition("=")
                if _cmd(k, "PWTAIL", 5):
                    try:
                        swn.pwtail = float(v or args[j + 1])
                    except (ValueError, IndexError):
                        pass
            if any(_cmd(a, "NAUTICAL", 4) for a in up):
                swn.nautical = True
            if any(_cmd(a, "CARTESIAN", 4) for a in up):
                swn.nautical = False
            for j, a in enumerate(up):
                k, _, v = a.partition("=")            # "NOR 60" or "NOR=60"
                if k == "NOR":
                    try:
                        swn.nor = float(v or args[j + 1])
                    except (ValueError, IndexError):
                        pass
        elif _cmd(kw, "CGRID"):
            up = [a.upper() for a in args]

            def _num(tok: str) -> float | None:
                try:
                    return float(tok)
                except ValueError:
                    return None

            alpc = 0.0
            grid_info: dict = {}
            spec_idx = next(
                (j for j, a in enumerate(up) if _cmd(a, "CIRCLE", 4) or _cmd(a, "SECTOR", 4)),
                len(args),
            )
            pre = args[:spec_idx]
            pre_up = up[:spec_idx]
            if pre_up and pre_up[0].startswith("UNST"):
                grid_info = {"type": "unstructured"}
            elif pre_up and pre_up[0].startswith("CURV"):
                cnums = [v for v in (_num(a) for a in pre[1:]) if v is not None]
                grid_info = {"type": "curvilinear"}
                if len(cnums) >= 2:
                    grid_info["cells"] = [int(round(cnums[0])), int(round(cnums[1]))]
                if "EXCEPTION" in pre_up or "EXCE" in pre_up:
                    ei = next(i for i, a in enumerate(pre_up) if a.startswith("EXCE"))
                    enums = [v for v in (_num(a) for a in pre[ei + 1:]) if v is not None]
                    if enums:
                        grid_info["exception"] = enums[0] if len(enums) == 1 else enums[:2]
            else:
                rstart = 1 if (pre_up and pre_up[0].startswith("REG")) else 0
                rnums = [v for v in (_num(a) for a in pre[rstart:]) if v is not None]
                if len(rnums) >= 3:
                    alpc = float(rnums[2])
                if len(rnums) >= 7:
                    grid_info = {
                        "type": "regular",
                        "origin": [float(rnums[0]), float(rnums[1])],
                        "angle": alpc,
                        "length": [float(rnums[3]), float(rnums[4])],
                        "cells": [int(round(rnums[5])), int(round(rnums[6]))],
                    }

            for j, a in enumerate(up):
                is_circ = _cmd(a, "CIRCLE", 4)
                is_sect = _cmd(a, "SECTOR", 4)
                if not (is_circ or is_sect):
                    continue
                nums = []
                for x in args[j + 1:]:
                    v = _num(x)
                    if v is None:
                        break
                    nums.append(v)
                sp: dict = {}
                if is_circ and nums:
                    sp["mdc"] = int(round(nums[0]))
                    tail = nums[1:]
                elif is_sect and len(nums) >= 3:
                    sp["sector"] = [nums[0], nums[1]]
                    sp["mdc"] = int(round(nums[2]))
                    tail = nums[3:]
                else:
                    tail = []
                if sp:
                    if len(tail) >= 1:
                        sp["flow"] = tail[0]
                    if len(tail) >= 2:
                        sp["fhigh"] = tail[1]
                    if len(tail) >= 3:
                        sp["msc"] = int(round(tail[2]))
                    swn.cgrid = {**grid_info, "angle": alpc, "spectrum": sp}
                elif grid_info:
                    swn.cgrid = {**grid_info, "angle": alpc}
                break
        elif _cmd(kw, "READGRID", 5) or (kw == "READ" and args and args[0].upper()[:4] in ("COOR", "UNST")):
            up = [a.upper() for a in args]
            if up and up[0].startswith("UNST"):
                fmt = up[1].lower() if len(up) > 1 else "adcirc"
                fname = args[2] if len(args) > 2 else None
                swn.readgrid = {"type": "unstructured", "format": fmt, "file": fname}
            elif up and up[0].startswith("COOR"):
                fidx = next((i for i, q in enumerate(qargs[1:], 1) if q), None)
                if fidx is None:
                    fidx = next((i for i, a in enumerate(args[1:], 1)
                                 if "." in a and not re.fullmatch(r"[+-]?(\d+\.?\d*|\.\d+)([eEdD][+-]?\d+)?", a)), None)
                fname = args[fidx] if fidx is not None else None
                fac = 1.0
                if fidx and fidx > 1:
                    try:
                        fac = float(args[1])
                    except ValueError:
                        pass
                after = args[fidx + 1:] if fidx is not None else []
                inums = []
                for tok in after:
                    try:
                        inums.append(int(float(tok)))
                    except ValueError:
                        break
                swn.readgrid = {
                    "type": "curvilinear", "fac": fac, "file": fname,
                    "idla": inums[0] if len(inums) >= 1 else 1,
                    "nhedf": inums[1] if len(inums) >= 2 else 0,
                    "nhedvec": inums[2] if len(inums) >= 3 else 0,
                }
        elif _cmd(kw, "MODE") and any(a.upper().startswith("NONST") for a in args):
            swn.nonstationary = True
        elif _cmd(kw, "OBSTACLE"):
            up = [a.upper() for a in args]
            li = next((i for i, a in enumerate(up) if _cmd(a, "LINE", 3)), None)
            if li is not None and not (up and up[0] == "FIG"):
                nums = []
                for a in args[li + 1:]:
                    try:
                        nums.append(float(a))
                    except ValueError:
                        break
                ob = {"line": list(zip(nums[0::2], nums[1::2])), "args": args[:li],
                      "trans": None, "trans_mode": None, "trans_values": None, "refl": 0.0}
                for i, a in enumerate(up[:li]):
                    try:
                        if _cmd(a, "TRANSM", 5) and i + 1 < li:
                            ob["trans"] = float(args[i + 1])
                            ob["trans_mode"] = "trans"
                        elif a in ("TRANS1D", "TRANS2D"):
                            tvals = []
                            for tok in args[i + 1:li]:
                                try:
                                    tvals.append(float(tok))
                                except ValueError:
                                    break
                            ob["trans_mode"] = a.lower()
                            ob["trans_values"] = tvals
                        elif a == "DAM":
                            ob["trans_mode"] = "dam"
                        elif _cmd(a, "REFLECTION", 4):
                            ob["refl"] = float(args[i + 1]) if i + 1 < li else 1.0
                    except ValueError:
                        if _cmd(a, "REFLECTION", 4):
                            ob["refl"] = 1.0
                if not any(_cmd(a, "TRANSM", 5) or a in ("DAM", "TRANS1D", "TRANS2D") for a in up[:li]):
                    ob["trans"] = 0.0
                    ob["trans_mode"] = "trans"
                k = len(swn.obstacles)
                nm = obst_names[k] if k < len(obst_names) else None
                ob["name"], ob["estimated"] = (nm[0], nm[1]) if nm else (f"obstacle{k + 1}", False)
                swn.obstacles.append(ob)
        elif kw == "SETUP":
            swn.setup = True
        elif _cmd(kw, "DIFFRACTION", 4):
            swn.diffraction = not (args and args[0].strip() in ("0",))
        elif _cmd(kw, "COMPUTE"):
            swn.n_compute += 1
            if any(a.upper().startswith("NONST") for a in args):
                swn.nonstationary = True
                n = _nonstat_steps(args)
                if n is not None:
                    swn.nonstat_steps = (swn.nonstat_steps or 0) + n
        elif kw in ("POINTS", "POIN", "CURVE", "CURV", "RAY", "ISOLINE", "ISOL", "NGRID", "NGRI", "FRAME", "FRAM"):
            if args:
                swn.points[args[0]] = {"type": kw[:4], "args": args[1:]}
        elif _cmd(kw, "TABLE"):
            if not args:
                continue
            sname, rest, qrest = args[0], args[1:], qargs[1:]
            header, fname, quants = True, None, []
            i = 0
            if i < len(rest) and rest[i].upper() in _TABLE_OPTS:
                header = rest[i].upper().startswith(("HEAD", "IND"))
                i += 1
            # the output file name is the quoted token after HEAD/NOHEAD
            if i < len(rest) and (qrest[i] or "." in rest[i]):
                fname = rest[i]
                i += 1
            for tok in rest[i:]:
                if tok.upper() in _TABLE_TAIL:
                    break
                quants.append(tok.upper())
            swn.tables.append(TableCmd(sname, header, fname, quants))
        elif _cmd(kw, "BLOCK"):
            if not args:
                continue
            sname, rest, qrest = args[0], args[1:], qargs[1:]
            header, fname, quants = True, None, []
            i = 0
            if i < len(rest) and rest[i].upper() in _TABLE_OPTS:
                header = rest[i].upper().startswith(("HEAD", "IND"))
                i += 1
            if i < len(rest) and (qrest[i] or "." in rest[i]):
                fname = rest[i]
                i += 1
            while i < len(rest):
                tok_u = rest[i].upper()
                if tok_u in _TABLE_TAIL:
                    break
                if tok_u in ("LAY", "LAYOUT"):
                    i += 2
                    continue
                quants.append(tok_u)
                i += 1
            swn.blocks.append(TableCmd(sname, header, fname, quants))
        elif _cmd(kw, "SPECOUT") or kw == "SPEC":
            if len(args) >= 2:
                sname = args[0]
                kind = "SPEC2D"
                fname = None
                for a, q in zip(args[1:], qargs[1:]):
                    if a.upper() in ("SPEC1D", "SPEC2D"):
                        kind = a.upper()
                    elif q and fname is None:
                        fname = a
                if fname:
                    swn.specs.append(SpecCmd(sname, kind, fname))
    return swn


# --------------------------------------------------------------------------
# PRINT file (.prt)
# --------------------------------------------------------------------------
_RE_ACC = re.compile(r"accuracy OK in\s+([\d.]+)\s*%\s+of wet grid points\s*\(\s*([\d.]+)\s*%\s*required\)", re.I)
_RE_ITER = re.compile(r"^\s*iteration\s+(\d+)", re.I)
_RE_ERR = re.compile(r"\*\*\s*(severe error|terminating error|error)\b\s*:?\s*(.*)", re.I)
_RE_WARN = re.compile(r"\*\*\s*warning\s*:?\s*(.*)", re.I)
_RE_VER = re.compile(r"VERSION NUMBER\s+([\d.A-Za-z]+)", re.I)
_RE_TIME = re.compile(r"Time of computation\s*->\s*(\S+)", re.I)


@dataclass
class ComputeBlock:
    """One stationary computation (or one non-stationary time step)."""
    iterations: int = 0
    accuracy: list[float] = field(default_factory=list)   # % per iteration
    required: float | None = None
    time: str | None = None

    @property
    def final_accuracy(self) -> float | None:
        return self.accuracy[-1] if self.accuracy else None


@dataclass
class PrtFile:
    path: Path
    version: str | None = None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    blocks: list[ComputeBlock] = field(default_factory=list)
    stopped: bool = False          # reached STOP
    nan_found: bool = False
    steps: list[str] = field(default_factory=list)   # every "Time of computation" stamp (non-stationary)


def parse_prt(path: str | Path) -> PrtFile:
    path = Path(path)
    prt = PrtFile(path=path)
    cur: ComputeBlock | None = None
    last_iter = 0
    for line in path.read_text(errors="replace", encoding="utf-8").splitlines():
        if prt.version is None and (m := _RE_VER.search(line)):
            prt.version = m.group(1)
        if m := _RE_ERR.search(line):
            prt.errors.append(line.strip())
            continue
        if m := _RE_WARN.search(line):
            prt.warnings.append(line.strip())
            continue
        if m := _RE_TIME.search(line):
            prt.steps.append(m.group(1))
            cur = ComputeBlock(time=m.group(1))
            prt.blocks.append(cur)
            last_iter = 0
        if m := _RE_ITER.match(line):
            it = int(m.group(1))
            if cur is None or it < last_iter:      # iteration counter restarted -> new COMPUTE
                cur = ComputeBlock()
                prt.blocks.append(cur)
            last_iter = it
            cur.iterations = max(cur.iterations, it)
        if m := _RE_ACC.search(line):
            if cur is None:
                cur = ComputeBlock()
                prt.blocks.append(cur)
            cur.accuracy.append(float(m.group(1)))
            cur.required = float(m.group(2))
        if re.match(r"^\s*STOP\s*$", line):
            prt.stopped = True
        if re.search(r"\bNaN\b", line, re.I):
            prt.nan_found = True
    # drop empty blocks created by a time stamp without iterations
    prt.blocks = [b for b in prt.blocks if b.iterations or b.accuracy]
    return prt


# --------------------------------------------------------------------------
# TABLE output (.tab / .tbl / tables in the .prt)
# --------------------------------------------------------------------------
# SWAN header labels -> canonical quantity keywords (TABLE command names)
HEADER_ALIASES = {
    "HSIG": "HS", "HS": "HS", "HSWELL": "HSWELL", "RTPEAK": "RTP", "TPS": "TPS",
    "TM01": "TM01", "TM02": "TM02", "TMM10": "TMM10", "TM_10": "TMM10",
    "DIR": "DIR", "PDIR": "PDIR", "TDIR": "TDIR", "DSPR": "DSPR", "FSPR": "FSPR",
    "DIST": "DIST", "DEPTH": "DEP", "DEP": "DEP", "XP": "XP", "YP": "YP",
    "BOTLEV": "BOTLEV", "WATLEV": "WATLEV", "WLEN": "WLEN", "QB": "QB",
    "UBOT": "UBOT", "URMS": "URMS", "STEEPNESS": "STEEPNESS", "DISSIP": "DISSIP",
    "TIME": "TIME", "TSEC": "TSEC", "SETUP": "SETUP", "PER": "PER", "RPER": "RPER",
    "SVEG": "DISVEG", "SMUD": "DISMUD", "SICE": "DISICE", "NPLANT": "NPLANTS",
    # long HEAD labels written by SWAN 41.51
    "TPSMOO": "TPS", "PKDIR": "PDIR", "TM-10": "TMM10", "BOTLEV": "BOTLEV", "WATLEV": "WATLEV",
    "PERIOD": "PER", "RPERIOD": "RPER", "SETUP": "SETUP", "QB": "QB",
    # dissipation: SWAN 41.51 heads DISSURF 'Ssurf', DISWCAP 'Swcap', DISBOT 'Sfric' (swanmain.ftn)
    "SSURF": "DISSURF", "DISSURF": "DISSURF", "SWCAP": "DISWCAP", "SFRIC": "DISBOT",
}
# quantities that expand to two columns
VECTOR_QUANTS = {
    "TRANSP": ("TRANSP_X", "TRANSP_Y"), "FORCE": ("FORCE_X", "FORCE_Y"),
    "VEL": ("VEL_X", "VEL_Y"), "WIND": ("WIND_X", "WIND_Y"),
}
_HEADER_VECTOR = {"X-TRANSP": "TRANSP_X", "Y-TRANSP": "TRANSP_Y", "X-WFORCE": "FORCE_X",
                  "Y-WFORCE": "FORCE_Y", "X-VEL": "VEL_X", "Y-VEL": "VEL_Y",
                  "X-WINDV": "WIND_X", "Y-WINDV": "WIND_Y"}
# SWAN exception values written for dry/undefined points (manual, QUANTITY defaults)
EXCEPTION_VALUES = {-9.0, -99.0, -999.0, -9999.0}
# quantities whose exception value is not in the list above (swanmain.ftn OVEXCV): QB is -1
COLUMN_EXCEPTIONS = {"QB": -1.0}


@dataclass
class Table:
    columns: list[str]
    data: np.ndarray           # shape (nrows, ncols), exceptions -> NaN
    run: str | None = None
    name: str | None = None
    version: str | None = None
    source: Path | None = None

    def __getitem__(self, key: str) -> np.ndarray:
        key = key.upper()
        if key not in self.columns:
            raise KeyError(f"{key} not in table columns {self.columns}")
        return self.data[:, self.columns.index(key)]

    def has(self, key: str) -> bool:
        return key.upper() in self.columns


def expand_quantities(quants: list[str]) -> list[str]:
    cols = []
    for q in quants:
        q = q.upper()
        cols.extend(VECTOR_QUANTS.get(q, (q,)))
    return cols


def _canon_header(label: str) -> str:
    u = label.upper()
    if u in _HEADER_VECTOR:
        return _HEADER_VECTOR[u]
    return HEADER_ALIASES.get(u, u)


def _rows_to_array(rows: list[list[str]], ncol: int) -> np.ndarray:
    arr = np.array([[ffloat(t) for t in r[:ncol]] for r in rows if len(r) >= ncol], dtype=float)
    if arr.size == 0:
        return np.empty((0, ncol))
    for ev in EXCEPTION_VALUES:
        arr[np.isclose(arr, ev)] = np.nan
    return arr


def parse_table_lines(lines: list[str], columns: list[str] | None = None, source: Path | None = None) -> Table:
    """Parse a SWAN table given as lines. Header (% lines) wins over `columns`."""
    run = name = version = None
    header_cols: list[str] | None = None
    comment = [l for l in lines if l.startswith("%")]
    for l in comment:
        if m := re.search(r"Run:\s*(\S+)\s+Table:\s*(\S+)\s+SWAN version:\s*(\S+)", l):
            run, name, version = m.groups()
    # the column-name line is the first % line after the Run line that has words but no '['
    seen_run = False
    for l in comment:
        if "Run:" in l:
            seen_run = True
            continue
        body = l.lstrip("%").strip()
        if seen_run and body and "[" not in body:
            header_cols = [_canon_header(t) for t in body.split()]
            break
    cols = header_cols or (expand_quantities(columns) if columns else None)
    rows = [l.split() for l in lines if l.strip() and not l.startswith("%")]
    if cols is None:
        ncol = max((len(r) for r in rows), default=0)
        cols = [f"C{i}" for i in range(ncol)]
    data = _rows_to_array(rows, len(cols))
    for c, ev in COLUMN_EXCEPTIONS.items():
        if c in cols and data.size:
            col = data[:, cols.index(c)]
            col[np.isclose(col, ev)] = np.nan
    return Table(columns=cols, data=data, run=run, name=name, version=version, source=source)


def parse_table(path: str | Path, columns: list[str] | None = None) -> Table:
    """Parse a .tab/.tbl file. For NOHEAD files pass the quantity list from the .swn."""
    path = Path(path)
    return parse_table_lines(path.read_text(errors="replace", encoding="utf-8").splitlines(), columns, source=path)


def tables_in_prt(path: str | Path) -> list[Table]:
    """Tables written to the PRINT file (TABLE without a file name, always with header)."""
    lines = Path(path).read_text(errors="replace", encoding="utf-8").splitlines()
    out, i = [], 0
    while i < len(lines):
        if lines[i].startswith("% Run:"):
            j = i
            while j > 0 and lines[j - 1].startswith("%"):
                j -= 1
            k = i
            while k < len(lines) and lines[k].startswith("%"):
                k += 1
            while k < len(lines) and lines[k].strip() and not lines[k].startswith("%") and re.match(r"^\s*[-\d.]", lines[k]):
                k += 1
            out.append(parse_table_lines(lines[j:k], source=Path(path)))
            i = k
        else:
            i += 1
    return out


# --------------------------------------------------------------------------
# Spectral output (.spc), SWAN standard spectral file (manual appendix D)
# --------------------------------------------------------------------------
@dataclass
class Spectra:
    locations: np.ndarray                  # (nloc, 2)
    freqs: np.ndarray                      # (nf,) Hz
    freq_type: str                         # AFREQ or RFREQ
    dirs: np.ndarray | None                # (nd,) degrees for 2D spectra
    quantities: list[str]
    exceptions: list[float]
    times: list[str | None]
    # 1D: data[t][loc] -> (nf, nq) array or None (NODATA)
    # 2D: data[t][loc] -> (nf, nd) variance density array or None
    data: list[list[np.ndarray | None]]
    version: str | None = None
    lonlat: bool = False
    dir_key: str | None = None             # NDIR (nautical, coming from) or CDIR (cartesian, going to)

    @property
    def is_2d(self) -> bool:
        return self.dirs is not None

    def energy_1d(self, t: int, loc: int) -> np.ndarray | None:
        """Variance density E(f) [m2/Hz] for one location."""
        d = self.data[t][loc]
        if d is None:
            return None
        if self.is_2d:
            # 2D files store m2/Hz/degr: integrate over direction bins in degrees
            return (d * _dir_widths(self.dirs)[None, :]).sum(axis=1)
        iq = next((i for i, q in enumerate(self.quantities) if q.upper().startswith(("VADENS", "ENDENS"))), 0)
        e = d[:, iq].astype(float).copy()
        e[np.isclose(e, self.exceptions[iq])] = np.nan
        return e


def _dir_widths(dirs: np.ndarray) -> np.ndarray:
    d = np.asarray(dirs, float)
    if len(d) < 2:
        return np.ones_like(d)
    step = np.abs(np.diff(d))
    step = np.minimum(step, 360 - step)
    w = np.empty_like(d)
    w[1:-1] = 0.5 * (step[:-1] + step[1:])
    w[0], w[-1] = step[0], step[-1]
    # full circle: uniform spacing
    if abs(abs(step).sum() + step[0] - 360) < 1e-3:
        w[:] = step.mean()
    return w


def parse_spc(path: str | Path) -> Spectra:
    path = Path(path)
    lines = [l for l in path.read_text(errors="replace", encoding="utf-8").splitlines()]
    version = None
    it = iter(lines)

    def nxt() -> str:
        nonlocal version
        while True:
            l = next(it)
            if l.startswith("$"):
                if m := re.search(r"SWAN version\s+([\d.A-Za-z]+)", l):
                    version = m.group(1)
                continue
            return l

    def first_tok() -> str:
        return nxt().split()[0]

    l = nxt()
    if not l.upper().startswith("SWAN"):
        raise ValueError(f"{path}: not a SWAN spectral file")
    has_time = False
    lonlat = False
    locs = freqs = dirs = None
    freq_type = "AFREQ"
    dir_key = None
    quants: list[str] = []
    excs: list[float] = []
    data: list[list] = []
    times: list[str | None] = []
    while True:
        try:
            l = nxt()
        except StopIteration:
            break
        key = l.split()[0].upper() if l.split() else ""
        if key == "TIME":
            has_time = True
            nxt()    # time-coding option
        elif key in ("LOCATIONS", "LONLAT"):
            lonlat = key == "LONLAT"
            n = int(first_tok())
            locs = np.array([[ffloat(x) for x in nxt().split()[:2]] for _ in range(n)])
        elif key in ("AFREQ", "RFREQ"):
            freq_type = key
            n = int(first_tok())
            freqs = np.array([ffloat(first_tok()) for _ in range(n)])
        elif key in ("NDIR", "CDIR"):
            dir_key = key
            n = int(first_tok())
            dirs = np.array([ffloat(first_tok()) for _ in range(n)])
        elif key == "QUANT":
            n = int(first_tok())
            for _ in range(n):
                quants.append(first_tok())
                nxt()                                  # unit
                excs.append(ffloat(first_tok()))
            break
    assert locs is not None and freqs is not None, f"{path}: incomplete header"
    nloc, nf = len(locs), len(freqs)
    nd = len(dirs) if dirs is not None else 0

    def read_block() -> list:
        blk = []
        for _ in range(nloc):
            l = nxt()
            k = l.split()[0].upper()
            if k in ("NODATA",):
                blk.append(None)
            elif k == "ZERO":
                blk.append(np.zeros((nf, nd if nd else len(quants))))
            elif k == "FACTOR":
                fac = ffloat(first_tok())
                rows = []
                while len(rows) < nf:
                    rows.append([ffloat(x) for x in nxt().split()])
                arr = np.array([r[:nd] for r in rows], float) * fac
                blk.append(arr)
            elif k == "LOCATION":
                arr = np.array([[ffloat(x) for x in nxt().split()[:len(quants)]] for _ in range(nf)])
                blk.append(arr)
            else:
                raise ValueError(f"{path}: unexpected line in spectra: {l!r}")
        return blk

    try:
        while True:
            t = None
            if has_time:
                t = nxt().split()[0]
            blk = read_block()
            times.append(t)
            data.append(blk)
            if not has_time:
                break
    except StopIteration:
        pass
    return Spectra(locations=locs, freqs=freqs, freq_type=freq_type, dirs=dirs, quantities=quants,
                   exceptions=excs, times=times, data=data, version=version, lonlat=lonlat,
                   dir_key=dir_key)


# --------------------------------------------------------------------------
# Benchmark files: analytical solutions (.ana) and measurements
# --------------------------------------------------------------------------
@dataclass
class Analytic:
    columns: list[str]
    data: np.ndarray

    def __getitem__(self, key: str) -> np.ndarray:
        return self.data[:, self.columns.index(key.upper())]


def parse_ana(path: str | Path) -> Analytic:
    """Text preamble, a column-name line (YP Hs Dir ...), then numeric rows."""
    cols, rows = None, []
    for l in Path(path).read_text(errors="replace", encoding="utf-8").splitlines():
        toks = l.split()
        if not toks:
            continue
        vals = [ffloat(t) for t in toks]
        if all(not math.isnan(v) for v in vals):
            if cols and len(vals) >= len(cols):
                rows.append(vals[:len(cols)])
        elif toks[0].upper() in ("YP", "XP", "DIST"):
            cols = [t.upper() for t in toks]
    if cols is None:
        raise ValueError(f"{path}: no column header found")
    return Analytic(columns=cols, data=np.array(rows, float))


def read_measured_spectrum(path: str | Path) -> tuple[np.ndarray, np.ndarray]:
    """Two-column (f [Hz], E [m2/Hz]) buoy spectrum as in haringvliet/data."""
    d = np.loadtxt(path)
    return d[:, 0], d[:, 1]


def read_measured_params(path: str | Path) -> dict[int, dict[str, float]]:
    """haringvliet/data/hvl2300?.dat: first line '23:00 hs tm01', then 'buoy hs tm01'."""
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    names = [n.upper() for n in lines[0].split()[1:]]
    out = {}
    for l in lines[1:]:
        t = l.split()
        if len(t) >= 1 + len(names):
            out[int(t[0])] = {("HS" if n == "HS" else n): ffloat(v) for n, v in zip(names, t[1:])}
    return out
