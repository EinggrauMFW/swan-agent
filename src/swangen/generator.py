"""Generate a SWAN command file (.swn) from a structured spec.

The spec is a plain dict (usually loaded from YAML). Semantic content lives in
the top-level sections (project, grid, inputs, boundary, physics, numerics,
outputs, test, compute). Everything that only changes how the file looks
(comment banners, notes, keyword spellings, column alignment) lives under
`layout`, so it can be dropped without changing what SWAN computes.

Command order follows swanuse.pdf section 4.2:
  (a) start-up  (b) comp. grid  (c) input fields  (d) boundary/initial
  (e) physics   (f) numerics    (g)+(h) output     (i) TEST   (j) lock-up
Blocks (f) and (i) may go anywhere before (j); we put them in the place the
SWAN test bench uses.
"""
from __future__ import annotations

import hashlib
import math
import unicodedata
import numpy as np

from .keywords import COMMANDS, SUBWORDS, OFF_PROCESSES, is_abbrev, check_quantity


class SpecError(ValueError):
    pass


# --------------------------------------------------------------------------
# value formatting
# --------------------------------------------------------------------------

def R(x) -> str:
    """Real number, Fortran style: 20000.0 -> '20000.', 0.05 -> '0.05'.
    A number given as a string (e.g. "0.30") is checked and written as is."""
    if isinstance(x, str):
        try:
            float(x)
        except ValueError:
            raise SpecError(f"expected a number, got {x!r}")
        return x
    x = float(x)
    if x.is_integer() and abs(x) < 1e15:
        return f"{int(x)}."
    return repr(x)


def I(x) -> str:
    """Integer number."""
    if isinstance(x, float) and not x.is_integer():
        raise SpecError(f"expected an integer, got {x}")
    return str(int(x))


def Q(s, maxlen=None, what="string") -> str:
    s = str(s)
    if "'" in s:
        raise SpecError(f"{what} may not contain a quote: {s!r}")
    n = len(s.encode("utf-8"))            # SWAN counts bytes: "ẵ" is 3 of them in the UTF-8 deck
    if maxlen is not None and n > maxlen:
        raise SpecError(f"{what} {s!r} is longer than {maxlen} characters"
                        + ("" if s.isascii() else f" ({n} bytes: SWAN counts accented letters as 2 or 3)"))
    return f"'{s}'"


_NO_ACCENT = str.maketrans({"đ": "d", "Đ": "D", "ł": "l", "Ł": "L", "ø": "o", "Ø": "O", "ß": "ss",
                            "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "ı": "i", "ð": "d", "Ð": "D",
                            "þ": "th", "Þ": "Th"})


def ascii_name(s: str, maxlen: int, taken=(), tag: bool = False) -> str:
    """``s`` in ASCII, at most ``maxlen`` characters, for file and set names inside a deck. SWAN
    on Windows opens file names in the ANSI code page, so a UTF-8 "đà nẵng.bot" is not found.

    ASCII names only get cut to ``maxlen``. Others lose their accents ("Đà Nẵng" -> "Da Nang");
    a short hash is added when letters are lost (other scripts), when the result is in ``taken``
    (lower case), or always with ``tag``."""
    if s.isascii():
        return s[:maxlen]
    nfc = unicodedata.normalize("NFC", s)
    out, lost = "", False
    for ch in nfc.translate(_NO_ACCENT):
        for c in unicodedata.normalize("NFKD", ch):
            if c.isascii() and (c.isalnum() or c in " _.-" or c == ch):
                out += c
            elif not unicodedata.combining(c):
                lost = True
    out = out.strip()
    short = out[:maxlen].strip()
    if tag or lost or not short or short.lower() in taken:
        h = hashlib.sha256(nfc.encode("utf-8")).hexdigest()[:6]
        head = out[:max(maxlen - 7, 0)].strip()
        short = f"{head}_{h}" if head else f"n{h}"
    return short


def FNAME(s) -> str:
    return Q(s, 36, "file name")          # manual 4.3: max 36 characters


def SNAME(s) -> str:
    return Q(s, 8, "location name")       # manual 4.6.1: max 8 characters


# --------------------------------------------------------------------------
# the generator
# --------------------------------------------------------------------------

def comments(item) -> list:
    """Comment lines ('$ ...') to write just before a command."""
    c = (item or {}).get("comment") if isinstance(item, dict) else None
    if not c:
        return []
    return ["$ " + ln if ln else "$" for ln in ([c] if isinstance(c, str) else c)]


def _num_val(x, what: str) -> float:
    if isinstance(x, bool):
        raise SpecError(f"{what}: expected a number, got {x!r}")
    try:
        v = float(x)
    except (TypeError, ValueError):
        raise SpecError(f"{what}: expected a number, got {x!r}") from None
    if not math.isfinite(v):
        raise SpecError(f"{what}: expected a finite number, got {x!r}")
    return v


def _int_val(x, what: str) -> int:
    if isinstance(x, bool):
        raise SpecError(f"{what}: expected an integer, got {x!r}")
    v = _num_val(x, what)
    if not v.is_integer():
        raise SpecError(f"{what}: expected an integer, got {x!r}")
    return int(v)


def _wrap_cmd(line: str, width: int = 180) -> list[str]:
    """Wrap a SWAN command line with ' &' continuations only when it exceeds ``width``."""
    if len(line) <= width:
        return [line]
    import re
    tokens = re.findall(r"'[^']*'|\S+", line)
    out, cur = [], tokens[0]
    for tok in tokens[1:]:
        if len(cur) + 1 + len(tok) + 2 <= width:
            cur += " " + tok
        else:
            out.append(cur + " &")
            cur = "     " + tok
    out.append(cur)
    return out


def _kt_val(x, what: str) -> float:
    """Validate a transmission coefficient within [0, 1]."""
    v = _num_val(x, what)
    if not math.isfinite(v) or not 0.0 <= v <= 1.0:
        raise SpecError(f"{what}: transmission must be within 0..1 (got {v!r})")
    return v


def _wrap_tokens(first_line: str, tokens: list[str], width: int = 160, indent: str = "     ") -> list[str]:
    """Pack tokens onto continuation lines ending with ' &' so each line stays <= width."""
    lines: list[str] = []
    cur = first_line
    for tok in tokens:
        if len(cur) + 1 + len(tok) + 2 <= width:
            cur += " " + tok
        else:
            lines.append(cur + " &")
            cur = indent + tok
    lines.append(cur)
    return lines


def spectral_grid_bins(spec: dict) -> tuple[np.ndarray | None, np.ndarray, bool]:
    """Return (freqs_hz_or_None, dirs_deg, is_sector) for the CGRID spectral grid."""
    sp = (spec.get("grid") or {}).get("spectrum")
    if not isinstance(sp, dict) or "mdc" not in sp:
        raise SpecError("grid.spectrum with mdc is required for TRANS1D/TRANS2D")
    mdc = _int_val(sp["mdc"], "grid.spectrum.mdc")
    if mdc < 1:
        raise SpecError("grid.spectrum.mdc must be positive")
    is_sector = "sector" in sp
    flow = _num_val(sp["flow"], "grid.spectrum.flow") if "flow" in sp else None
    fhigh = _num_val(sp["fhigh"], "grid.spectrum.fhigh") if "fhigh" in sp else None
    msc = _int_val(sp["msc"], "grid.spectrum.msc") if "msc" in sp else None
    if flow is not None and flow <= 0:
        raise SpecError("grid.spectrum.flow must be positive")
    if fhigh is not None and fhigh <= 0:
        raise SpecError("grid.spectrum.fhigh must be positive")
    if msc is not None and msc < 1:
        raise SpecError("grid.spectrum.msc must be positive")
    if flow is not None and fhigh is not None and fhigh <= flow:
        raise SpecError("grid.spectrum.fhigh must be greater than flow")

    if flow is not None and fhigh is not None and msc is not None:
        freqs = flow * (fhigh / flow) ** (np.arange(msc + 1) / msc)
    elif flow is not None and msc is not None:
        freqs = flow * (1.1 ** np.arange(msc + 1))
    elif fhigh is not None and msc is not None:
        freqs = (fhigh / (1.1 ** msc)) * (1.1 ** np.arange(msc + 1))
    elif flow is not None and fhigh is not None:
        msc = max(1, int(round(math.log(fhigh / flow) / math.log(1.1))))
        freqs = flow * (fhigh / flow) ** (np.arange(msc + 1) / msc)
    else:
        freqs = None

    set_cfg = spec.get("set") or {}
    nautical = set_cfg.get("convention") == "nautical"
    nor = _num_val(set_cfg.get("nor", 90.0), "set.nor")
    alpc = _num_val((spec.get("grid") or {}).get("angle", 0.0), "grid.angle")
    if is_sector:
        sec = sp["sector"]
        if not isinstance(sec, (list, tuple)) or len(sec) != 2:
            raise SpecError("grid.spectrum.sector must be [dir1, dir2]")
        d1, d2 = _num_val(sec[0], "grid.spectrum.sector[0]"), _num_val(sec[1], "grid.spectrum.sector[1]")
        span = (d2 - d1) % 360.0
        if abs(span) < 1e-12:
            span = 360.0
        n_dir = mdc + 1
        step = span / mdc
        dirs = (d2 - np.arange(n_dir) * step) % 360.0 if nautical else (d1 + np.arange(n_dir) * step) % 360.0
    else:
        cdirs = alpc + (np.arange(mdc) + 0.5) * (360.0 / mdc)
        dirs = (180.0 + nor - cdirs) % 360.0 if nautical else cdirs % 360.0
    return freqs, dirs, is_sector


def _sorted_freq_table(xs, ys, axis: str, what: str) -> tuple[np.ndarray, np.ndarray]:
    if not isinstance(xs, (list, tuple)) or not isinstance(ys, (list, tuple)) or not xs:
        raise SpecError(f"{what}: {axis}s and values must be non-empty lists")
    if len(xs) != len(ys):
        raise SpecError(f"{what}: {axis}s length ({len(xs)}) must match values length ({len(ys)})")
    pairs = []
    for k, (x, y) in enumerate(zip(xs, ys)):
        xv = _num_val(x, f"{what}.{axis}[{k}]")
        if not math.isfinite(xv) or xv <= 0:
            raise SpecError(f"{what}: {axis} must be positive (got {xv!r})")
        f = 1.0 / xv if axis == "period" else xv
        pairs.append((f, _kt_val(y, f"{what}.values[{k}]")))
    pairs.sort(key=lambda p: p[0])
    fs = np.array([p[0] for p in pairs], float)
    vs = np.array([p[1] for p in pairs], float)
    if fs.size > 1 and np.any(np.diff(fs) <= 1e-12):
        raise SpecError(f"{what}: duplicate frequency/{axis} entries")
    return fs, vs


def _interp_1d_table(xs, ys, axis: str, freqs: np.ndarray | None, what: str) -> list[float]:
    if freqs is None:
        raise SpecError(f"{what}: grid.spectrum needs msc (or flow and fhigh) to interpolate frequency table")
    fs, vs = _sorted_freq_table(xs, ys, axis, what)
    return [round(float(v), 6) for v in np.interp(freqs, fs, vs)]


def _interp_2d_table(dirs_in, xs, values_2d, axis: str, dirs_out: np.ndarray, freqs_out: np.ndarray | None,
                     is_sector: bool, what: str) -> list[list[float]]:
    if freqs_out is None:
        raise SpecError(f"{what}: grid.spectrum needs msc (or flow and fhigh) to interpolate 2D table")
    if not isinstance(dirs_in, (list, tuple)) or not dirs_in:
        raise SpecError(f"{what}: dirs must be a non-empty list")
    if not isinstance(xs, (list, tuple)) or not xs:
        raise SpecError(f"{what}: {axis}s must be a non-empty list")
    if not isinstance(values_2d, (list, tuple)) or len(values_2d) != len(dirs_in):
        raise SpecError(f"{what}: values must have {len(dirs_in)} row(s) matching dirs")
    fs, _ = _sorted_freq_table(xs, [0.0] * len(xs), axis, what)
    raw_f = [1.0 / _num_val(x, f"{what}.{axis}") if axis == "period" else _num_val(x, f"{what}.{axis}") for x in xs]
    order_f = np.argsort(raw_f)
    d_vals = np.array([_num_val(d, f"{what}.dirs[{j}]") for j, d in enumerate(dirs_in)], float)
    mat_f = np.empty((len(dirs_in), len(freqs_out)), float)
    for j, row in enumerate(values_2d):
        if not isinstance(row, (list, tuple)) or len(row) != len(xs):
            raise SpecError(f"{what}: row {j} must have {len(xs)} value(s) matching {axis}s")
        vals = np.array([_kt_val(v, f"{what}.values[{j}][{k}]") for k, v in enumerate(row)], float)
        mat_f[j] = np.interp(freqs_out, fs, vals[order_f])

    if d_vals.size == 1:
        out = np.repeat(mat_f, len(dirs_out), axis=0)
    else:
        d_mod = np.mod(d_vals, 360.0)
        order_d = np.argsort(d_mod)
        d_sorted = d_mod[order_d]
        if np.any(np.diff(d_sorted) < 1e-9) or (360.0 - (d_sorted[-1] - d_sorted[0]) < 1e-9):
            raise SpecError(f"{what}: duplicate direction angles (mod 360)")
        m_sorted = mat_f[order_d]
        use_periodic = not is_sector
        if is_sector:
            mid = float(dirs_out[len(dirs_out) // 2])
            d_rel = ((d_vals - mid + 180.0) % 360.0) - 180.0
            if float(d_rel.max() - d_rel.min()) > 180.0:
                use_periodic = True
            else:
                od = np.argsort(d_rel)
                d_out_rel = ((dirs_out - mid + 180.0) % 360.0) - 180.0
                out = np.column_stack([np.interp(d_out_rel, d_rel[od], mat_f[od, k])
                                       for k in range(len(freqs_out))])
        if use_periodic:
            d_ext = np.r_[d_sorted[-1] - 360.0, d_sorted, d_sorted[0] + 360.0]
            d_out_mod = np.mod(dirs_out, 360.0)
            out = np.column_stack([
                np.interp(d_out_mod, d_ext, np.r_[m_sorted[-1, k], m_sorted[:, k], m_sorted[0, k]])
                for k in range(len(freqs_out))
            ])
    return [[round(float(v), 6) for v in row] for row in out]


def resolve_obstacle_transmission(tr, spec: dict, what: str = "physics.obstacles[0]") -> tuple[str, object, float | None]:
    """Validate and resolve obstacle transmission into (kind, payload, max_kt).

    Returns:
      ("trans", scalar_or_str, float_kt)
      ("goda" | "dangremond", dict, None)
      ("trans1d", list_of_nfreq_values, max_kt)
      ("trans2d", list_of_ndir_rows_of_nfreq_values, max_kt)
    """
    if not isinstance(tr, dict):
        return "trans", tr, _kt_val(tr, what)
    if len(tr) != 1:
        raise SpecError(f"{what}.transmission: give one of trans, trans1d, trans2d, goda, dangremond")
    (kind, a), = tr.items()
    kind = str(kind).lower()
    if kind == "trans":
        return "trans", a, _kt_val(a, f"{what}.transmission.trans")
    if kind in ("goda", "dangremond"):
        return kind, a, None
    if kind not in ("trans1d", "trans2d"):
        raise SpecError(f"{what}.transmission: unknown kind {kind!r}")

    freqs, dirs, is_sector = spectral_grid_bins(spec)
    n_freq = len(freqs) if freqs is not None else None
    n_dir = len(dirs)
    w = f"{what}.transmission.{kind}"

    if kind == "trans1d":
        if isinstance(a, (list, tuple)):
            if not a:
                raise SpecError(f"{w}: coefficient list must not be empty")
            if all(isinstance(el, (list, tuple)) for el in a):
                if any(len(el) != 2 for el in a):
                    raise SpecError(f"{w}: table entries must be [freq, kt] pairs")
                vals = _interp_1d_table([el[0] for el in a], [el[1] for el in a], "freq", freqs, w)
                return "trans1d", vals, max(vals)
            if any(isinstance(el, (list, tuple, dict)) for el in a):
                raise SpecError(f"{w}: mix of scalar coefficients and nested items")
            raw_vals = list(a)
            fvals = [_kt_val(v, f"{w}[{j}]") for j, v in enumerate(raw_vals)]
            if n_freq is not None and len(fvals) != n_freq:
                raise SpecError(f"{w}: expected {n_freq} coefficients (msc + 1), got {len(fvals)}")
            return "trans1d", raw_vals, max(fvals)
        if not isinstance(a, dict):
            raise SpecError(f"{w}: expected a coefficient list or mapping")
        allowed = {"freqs", "periods", "values", "coefs", "kt", "table", "axis"}
        bad = set(a) - allowed
        if bad:
            raise SpecError(f"{w}: unknown keys {sorted(bad)}")
        if "freqs" in a and "periods" in a:
            raise SpecError(f"{w}: specify freqs or periods, not both")
        val_keys = [k for k in ("values", "coefs", "kt") if k in a]
        if len(val_keys) > 1 or ("table" in a and (val_keys or "freqs" in a or "periods" in a)):
            raise SpecError(f"{w}: give either table or values/coefs/kt")
        if "table" in a:
            tbl = a["table"]
            if not isinstance(tbl, (list, tuple)) or not tbl:
                raise SpecError(f"{w}.table must be a non-empty list")
            axis = str(a.get("axis", "freq")).lower().rstrip("s")
            if axis not in ("freq", "period"):
                raise SpecError(f"{w}.axis must be freq or period")
            xs, ys = [], []
            for j, row in enumerate(tbl):
                if isinstance(row, dict):
                    if "freq" in row and "period" in row:
                        raise SpecError(f"{w}.table[{j}]: give freq or period, not both")
                    if "freq" in row:
                        if j == 0:
                            axis = "freq"
                        xs.append(row["freq"])
                    elif "period" in row:
                        if j == 0:
                            axis = "period"
                        xs.append(row["period"])
                    else:
                        raise SpecError(f"{w}.table[{j}]: needs freq or period")
                    vk = next((k for k in ("kt", "trans", "value", "coef") if k in row), None)
                    if vk is None:
                        raise SpecError(f"{w}.table[{j}]: needs kt/value/coef")
                    ys.append(row[vk])
                elif isinstance(row, (list, tuple)) and len(row) == 2:
                    xs.append(row[0]); ys.append(row[1])
                else:
                    raise SpecError(f"{w}.table[{j}]: expected [x, kt] pair")
            vals = _interp_1d_table(xs, ys, axis, freqs, w)
            return "trans1d", vals, max(vals)
        if not val_keys:
            raise SpecError(f"{w}: specify values, coefs, kt, or table")
        raw = a[val_keys[0]]
        if "freqs" in a or "periods" in a:
            axis = "period" if "periods" in a else "freq"
            vals = _interp_1d_table(a[f"{axis}s"], raw, axis, freqs, w)
            return "trans1d", vals, max(vals)
        if not isinstance(raw, (list, tuple)) or not raw:
            raise SpecError(f"{w}.{val_keys[0]} must be a non-empty list")
        fvals = [_kt_val(v, f"{w}[{j}]") for j, v in enumerate(raw)]
        if n_freq is not None and len(fvals) != n_freq:
            raise SpecError(f"{w}: expected {n_freq} coefficients (msc + 1), got {len(fvals)}")
        return "trans1d", list(raw), max(fvals)

    # trans2d
    if n_freq is None:
        raise SpecError(f"{w}: grid.spectrum needs msc (or flow and fhigh)")

    def _check_2d_direct(raw) -> tuple[list[list], float]:
        if not isinstance(raw, (list, tuple)) or not raw:
            raise SpecError(f"{w}: expected a non-empty 2D matrix or flat list")
        if all(isinstance(r, (list, tuple)) for r in raw):
            if len(raw) != n_dir:
                raise SpecError(f"{w}: expected {n_dir} direction rows, got {len(raw)}")
            rows_out, mx = [], 0.0
            for j, r in enumerate(raw):
                if len(r) != n_freq:
                    raise SpecError(f"{w}: row {j} must have {n_freq} frequencies (msc + 1), got {len(r)}")
                fvals = [_kt_val(v, f"{w}[{j}][{k}]") for k, v in enumerate(r)]
                mx = max(mx, max(fvals))
                rows_out.append(list(r))
            return rows_out, mx
        if any(isinstance(r, (list, tuple, dict)) for r in raw):
            raise SpecError(f"{w}: inconsistent nesting in coefficient matrix")
        if len(raw) != n_dir * n_freq:
            raise SpecError(f"{w}: expected {n_dir * n_freq} coefficients ({n_dir} dirs x {n_freq} freqs), got {len(raw)}")
        fvals = [_kt_val(v, f"{w}[{j}]") for j, v in enumerate(raw)]
        rows_out = [list(raw[j * n_freq:(j + 1) * n_freq]) for j in range(n_dir)]
        return rows_out, max(fvals)

    if isinstance(a, (list, tuple)):
        rows_out, mx = _check_2d_direct(a)
        return "trans2d", rows_out, mx
    if not isinstance(a, dict):
        raise SpecError(f"{w}: expected a 2D coefficient matrix, flat list, or mapping")
    allowed = {"dirs", "freqs", "periods", "values", "coefs", "kt", "matrix", "table"}
    bad = set(a) - allowed
    if bad:
        raise SpecError(f"{w}: unknown keys {sorted(bad)}")
    if "freqs" in a and "periods" in a:
        raise SpecError(f"{w}: specify freqs or periods, not both")
    val_keys = [k for k in ("values", "coefs", "kt", "matrix", "table") if k in a]
    if len(val_keys) != 1:
        raise SpecError(f"{w}: specify exactly one of values, coefs, kt, matrix, or table")
    raw = a[val_keys[0]]
    if "dirs" in a or "freqs" in a or "periods" in a:
        if "dirs" not in a or ("freqs" not in a and "periods" not in a):
            raise SpecError(f"{w}: 2D table needs both dirs and freqs (or periods)")
        axis = "period" if "periods" in a else "freq"
        rows_out = _interp_2d_table(a["dirs"], a[f"{axis}s"], raw, axis, dirs, freqs, is_sector, w)
        return "trans2d", rows_out, max(v for r in rows_out for v in r)
    rows_out, mx = _check_2d_direct(raw)
    return "trans2d", rows_out, mx


class Generator:
    def __init__(self, spec: dict):
        self.spec = spec
        self.layout = spec.get("layout", {}) or {}
        self.kw_over = self.layout.get("keywords", {}) or {}
        self.warnings: list[str] = []
        self.names: set[str] = set()
        self.grid_type = None
        top = {"project", "set", "mode", "coordinates", "grid", "inputs", "wind", "ice",
               "boundary", "physics", "numerics", "outputs", "test", "compute", "layout"}
        bad = [k for k in spec if k not in top]
        if bad:
            raise SpecError(f"unknown top-level keys {bad} (note: YAML reads a bare "
                            f"off/on/no/yes as a boolean)")
        phys = {"gen", "breaking", "friction", "triad", "vegetation", "mud", "sice",
                "scattering", "obstacles", "setup", "diffraction", "switch_off"}
        bad = [k for k in (spec.get("physics") or {}) if k not in phys]
        if bad:
            raise SpecError(f"unknown physics keys {bad}; allowed {sorted(phys)}")
        for cmd, word in self.kw_over.items():
            table = COMMANDS if cmd in COMMANDS else SUBWORDS if cmd in SUBWORDS else None
            if table is None:
                raise SpecError(f"layout.keywords: unknown keyword {cmd}")
            if not is_abbrev(word, table[cmd][0]):
                raise SpecError(f"layout.keywords: {word!r} is not a valid "
                                f"spelling of {table[cmd][0]}")

    def kw(self, cmd: str) -> str:
        return self.kw_over.get(cmd, COMMANDS[cmd][1])

    def sub(self, word: str) -> str:
        """Spelling of an option keyword (e.g. CONSTANT -> CON)."""
        return self.kw_over.get(word, SUBWORDS[word][1])

    # -- (a) start-up ------------------------------------------------------
    def project(self):
        p = self.spec.get("project")
        if not p or "nr" not in p:
            raise SpecError("project.nr is required (PROJECT command)")
        parts = [self.kw("PROJECT"), Q(p.get("name", ""), 16, "project name"),
                 Q(p["nr"], 4, "project nr")]
        lines = [" ".join(parts)]
        for t in p.get("titles", [])[:3]:
            lines.append(f"        {Q(t, 72, 'title')}")
        if len(p.get("titles", [])) > 3:
            raise SpecError("at most 3 project titles")
        return lines

    def startup(self):
        out = []
        s = self.spec.get("set")
        if s:
            words = [self.kw("SET")]
            for key in ("level", "nor", "depmin", "maxmes", "maxerr", "grav",
                        "rho", "cdcap", "inrhog", "hsrerr"):
                if key in s:
                    fmt = I if key in ("maxmes", "maxerr", "inrhog") else R
                    words += [key.upper(), fmt(s[key])]
            conv = s.get("convention")
            if conv:
                if conv not in ("nautical", "cartesian"):
                    raise SpecError("set.convention must be nautical|cartesian")
                words.append("NAUTICAL" if conv == "nautical" else "CARTESIAN")
            if "icewind" in s and s["icewind"] is not None:
                iw = _int_val(s["icewind"], "set.icewind")
                if iw not in (0, 1):
                    raise SpecError("set.icewind must be 0 or 1")
                words += ["ICEWIND", str(iw)]
            out.append(" ".join(words))
        m = self.spec.get("mode")
        if m:
            words = [self.kw("MODE")]
            words.append("NONSTATIONARY" if m.get("nonstationary") else "STATIONARY")
            words.append("ONEDIMENSIONAL" if m.get("dim", 2) == 1 else "TWODIMENSIONAL")
            out.append(" ".join(words))
        c = self.spec.get("coordinates")
        if c:
            if c not in ("cartesian", "spherical"):
                raise SpecError("coordinates must be cartesian|spherical")
            out.append(f"{self.kw('COORD')} {c.upper()}")
        return out

    # -- (b) computational grid ---------------------------------------------
    def grid(self):
        g = self.spec.get("grid")
        if not g:
            raise SpecError("grid is required (CGRID command)")
        typ = g.get("type", "regular")
        words = [self.kw("CGRID")]
        if typ == "regular":
            ox, oy = g.get("origin", [0, 0])
            lx, ly = g["length"]
            mx, my = g["cells"]
            words += [R(ox), R(oy), R(g.get("angle", 0)), R(lx), R(ly), I(mx), I(my)]
            self.grid_type = "regular"
        elif typ == "unstructured":
            words.append("UNSTRUCTURED")
            self.grid_type = "unstructured"
        elif typ == "curvilinear":
            mx, my = g["cells"]
            words += ["CURVILINEAR", I(mx), I(my)]
            if "exception" in g:
                exc = g["exception"]
                if isinstance(exc, (list, tuple)):
                    words += [self.sub("EXCEPTION")] + [R(v) for v in exc]
                else:
                    words += [self.sub("EXCEPTION"), R(exc)]
            self.grid_type = "curvilinear"
        else:
            raise SpecError(f"grid.type {typ!r} unknown")
        sp = g["spectrum"]
        if "sector" in sp:
            d1, d2 = sp["sector"]
            words += ["SECTOR", R(d1), R(d2)]
        else:
            words.append("CIRCLE")
        words.append(I(sp["mdc"]))
        if "flow" in sp:
            words.append(R(sp["flow"]))
        if "fhigh" in sp:
            words.append(R(sp["fhigh"]))
        if "msc" in sp:
            words.append(I(sp["msc"]))
        if "flow" not in sp and not ("fhigh" in sp and "msc" in sp):
            raise SpecError("spectrum needs flow, or fhigh and msc")
        lines = [" ".join(words)]
        rd = g.get("read")
        if typ == "unstructured":
            if not rd:
                raise SpecError("unstructured grid needs grid.read (READGRID UNSTRUC)")
            fmt = rd.get("format", "adcirc")
            if fmt.upper() not in ("ADCIRC", "TRIANGLE", "EASYMESH"):
                raise SpecError("grid.read.format must be adcirc|triangle|easymesh")
            w = [self.kw("READGRID"), "UNSTRUCTURED", fmt]
            if fmt.upper() != "ADCIRC" or rd.get("file"):
                w.append(FNAME(rd["file"]))
            lines.append(" ".join(w))
        elif typ == "curvilinear":
            if not rd:
                raise SpecError("curvilinear grid needs grid.read (READGRID COOR)")
            tail = [I(rd.get("idla", 1)), I(rd.get("nhedf", 0))]
            if "nhedvec" in rd:
                tail.append(I(rd["nhedvec"]))
            tail.append(rd.get("format", "free").upper())
            lines.append(" ".join([self.kw("READGRID"), "COORDINATES",
                                   R(rd.get("fac", 1)), FNAME(rd["file"])] + tail))
        elif rd:
            raise SpecError("grid.read is only for unstructured/curvilinear grids")
        return lines

    # -- (c) input fields ---------------------------------------------------
    INPUT_QUANTITIES = {"bottom": "BOTTOM", "wlevel": "WLEVEL", "current": "CURRENT",
                        "friction": "FRICTION", "wind": "WIND", "vx": "VX", "vy": "VY",
                        "wx": "WX", "wy": "WY", "nplants": "NPLANTS",
                        "mudlayer": "MUDLAYER", "mudlay": "MUDLAYER",
                        "aice": "AICE", "hice": "HICE"}

    def _input_quantities(self) -> set[str]:
        quants: set[str] = set()
        for inp in self.spec.get("inputs", []):
            if isinstance(inp, dict) and "quantity" in inp:
                q = str(inp["quantity"]).lower()
                quants.add("mudlayer" if q == "mudlay" else q)
        return quants

    def _ice_input(self, seen_quants: set[str]) -> list[str]:
        """ICE [aice] [hice] command (manual 4.5.2, p. 46)."""
        ice = self.spec.get("ice")
        if not isinstance(ice, dict):
            raise SpecError("ice must be a mapping with aice and/or hice")
        bad = set(ice) - {"aice", "hice", "comment"}
        if bad:
            raise SpecError(f"ice: unknown keys {sorted(bad)}; allowed ['aice', 'comment', 'hice']")
        aice = ice.get("aice")
        hice = ice.get("hice")
        if aice is not None:
            av = _num_val(aice, "ice.aice")
            if not 0.0 <= av <= 1.0:
                raise SpecError(f"ice.aice must be within 0..1, got {aice!r}")
        elif "aice" not in seen_quants:
            raise SpecError("ice.aice is required unless an aice input grid is provided")
        if hice is not None:
            hv = _num_val(hice, "ice.hice")
            if hv < 0.0:
                raise SpecError(f"ice.hice must be non-negative, got {hice!r}")
        elif "hice" not in seen_quants:
            sice = (self.spec.get("physics") or {}).get("sice")
            method = ""
            if isinstance(sice, str):
                method = sice.strip().upper()
            elif isinstance(sice, dict):
                method = str(sice.get("method", "R19")).strip().upper()
            if method in ("D15", "M18", "R21B"):
                raise SpecError(f"ice.hice is required for SICE {method} unless an hice input grid is provided")
        return comments(ice) + [f"{self.kw('ICE')} {R(0.0 if aice is None else aice)} {R(0.0 if hice is None else hice)}"]

    def inputs(self):
        groups = []
        grids, reads, cmts = [], [], []
        seen_bottom = False
        gap = " " * int(self.layout.get("readinp_gap", 2))
        for inp in self.spec.get("inputs", []):
            q = inp["quantity"]
            if q not in self.INPUT_QUANTITIES:
                raise SpecError(f"inputs: unknown quantity {q!r}")
            kwq = self.INPUT_QUANTITIES[q]
            seen_bottom |= q == "bottom"
            ig = inp["grid"]
            w = [self.kw("INPGRID"), kwq]
            if ig.get("type", "regular") == "regular":
                ox, oy = ig.get("origin", [0, 0])
                mx, my = ig["cells"]
                dx, dy = ig["spacing"]
                w += [R(ox), R(oy), R(ig.get("angle", 0)), I(mx), I(my), R(dx), R(dy)]
            elif ig["type"] == "curvilinear":
                stx, sty = ig.get("stagger", [0, 0])
                mx, my = ig["cells"]
                w += ["CURVILINEAR", R(stx), R(sty), I(mx), I(my)]
            elif ig["type"] == "unstructured":
                w.append("UNSTRUCTURED")
            else:
                raise SpecError(f"inputs: grid type {ig['type']!r} not supported")
            if "exception" in ig:
                w += [self.sub("EXCEPTION"), R(ig["exception"])]
            ns = inp.get("nonstat")
            if ns:
                w += ["NONSTAT", ns["start"], R(ns["step"]), ns.get("unit", "HR").upper(),
                      ns["end"]]
            rd = inp["read"]
            qw = int(self.layout.get("readinp_quantity_width", 0))
            r = [self.kw("READINP"), kwq.ljust(qw), R(rd.get("fac", 1)), FNAME(rd["file"])]
            tail = [I(rd.get("idla", 1)), I(rd.get("nhedf", 0))]
            if "nhedt" in rd:
                tail.append(I(rd["nhedt"]))
            if "nhedvec" in rd:
                tail.append(I(rd["nhedvec"]))
            tail.append(rd.get("format", "free").upper())
            # test-bench convention: two spaces between file name and idla
            grids.append(" ".join(w))
            reads.append(" ".join(r) + gap + " ".join(tail))
            cmts.append(comments(inp))
        if not seen_bottom:
            raise SpecError("inputs: a bottom grid is required")
        if self.layout.get("inputs_order", "pairs") == "pairs":
            for c, g_, r_ in zip(cmts, grids, reads):
                groups.append(c + [g_, r_])
        else:      # all INPGRIDs, then all READINPs (still READINP after INPGRID)
            groups.append(sum(cmts, []) + grids + reads)
        wind = self.spec.get("wind")
        if wind:
            groups.append(comments(wind) +
                          [f"{self.kw('WIND')} {R(wind['speed'])} {R(wind['dir'])}"])
        seen_quants = self._input_quantities()
        ice = self.spec.get("ice")
        if ice is not None:
            groups.append(self._ice_input(seen_quants))
        if (ice is not None or "aice" in seen_quants or "hice" in seen_quants) \
                and (self.spec.get("physics") or {}).get("sice") in (None, False):
            self.warnings.append("sea ice field given without physics.sice: SWAN will not compute sea-ice wave dissipation")
        return groups

    # -- (d) boundary & initial ---------------------------------------------
    def _initial(self, init) -> list[str]:
        """INITIAL command (manual 4.5.3, p. 56): DEFAULT, ZERO, PAR, HOTSTART."""
        if isinstance(init, str):
            m = init.lower()
            if m == "default":
                return [f"{self.kw('INITIAL')} DEFAULT"]
            if m == "zero":
                return [f"{self.kw('INITIAL')} ZERO"]
            raise SpecError(f"boundary.initial: unknown mode {init!r}; "
                            f"use default, zero, par, or hotstart")
        if not isinstance(init, dict):
            raise SpecError(f"boundary.initial: expected a string or mapping, "
                            f"got {type(init).__name__}")
        cmts = comments(init)
        items = [(k, v) for k, v in init.items() if k != "comment"]
        if len(items) != 1:
            raise SpecError("boundary.initial: specify exactly one of "
                            "default, zero, par, hotstart")
        raw_mode, val = items[0]
        if not isinstance(raw_mode, str):
            raise SpecError(f"boundary.initial: unknown mode {raw_mode!r}; "
                            f"use default, zero, par, or hotstart")
        mode = raw_mode.lower()
        if mode == "default":
            return cmts + [f"{self.kw('INITIAL')} DEFAULT"]
        if mode == "zero":
            return cmts + [f"{self.kw('INITIAL')} ZERO"]
        if mode == "par":
            if not isinstance(val, dict):
                raise SpecError("boundary.initial.par must be a mapping with hs, per, dir, dd")
            req = ("hs", "per", "dir", "dd")
            bad = set(val) - set(req)
            if bad:
                raise SpecError(f"boundary.initial.par: unknown keys {sorted(bad)}")
            missing = [k for k in req if k not in val or val[k] is None]
            if missing:
                raise SpecError(f"boundary.initial.par: missing required keys {missing}")
            return cmts + [" ".join([self.kw("INITIAL"), "PAR",
                                     R(val["hs"]), R(val["per"]),
                                     R(val["dir"]), R(val["dd"])])]
        if mode == "hotstart":
            if isinstance(val, str):
                if not val.strip():
                    raise SpecError("boundary.initial.hotstart: file name is required")
                return cmts + [f"{self.kw('INITIAL')} HOTSTART {FNAME(val)}"]
            if not isinstance(val, dict):
                raise SpecError("boundary.initial.hotstart must be a file name or mapping")
            bad = set(val) - {"file", "multiple", "format"}
            if bad:
                raise SpecError(f"boundary.initial.hotstart: unknown keys {sorted(bad)}")
            fname = val.get("file")
            if not isinstance(fname, str) or not fname.strip():
                raise SpecError("boundary.initial.hotstart: file name is required")
            w = [self.kw("INITIAL"), "HOTSTART"]
            if "multiple" in val and val["multiple"] is not None:
                if not isinstance(val["multiple"], bool):
                    raise SpecError("boundary.initial.hotstart.multiple must be a boolean")
                if not val["multiple"] and self.grid_type == "unstructured":
                    self.warnings.append("INIT HOTSTART SINGLE is only meant for structured grids")
                w.append("MULTIPLE" if val["multiple"] else "SINGLE")
            w.append(FNAME(fname))
            if "format" in val and val["format"] is not None:
                fmt = str(val["format"]).upper()
                if fmt not in ("FREE", "UNFORMATTED"):
                    raise SpecError(f"boundary.initial.hotstart.format {val['format']!r} "
                                    f"must be free or unformatted")
                w.append(fmt)
            return cmts + [" ".join(w)]
        raise SpecError(f"boundary.initial: unknown mode {raw_mode!r}; "
                        f"use default, zero, par, or hotstart")

    def boundary(self):
        b = self.spec.get("boundary")
        if not b:
            return []
        lines = []
        nest = b.get("nest")
        if nest:
            # BOUNDNEST1 NEST 'fname' CLOSED|OPEN: boundary spectra from a coarse run's NESTOUT
            if b.get("conditions"):
                raise SpecError("boundary.nest and boundary.conditions cannot be combined")
            lines.append(" ".join([self.kw("BOUNDNEST1"), "NEST", FNAME(nest["file"]),
                                   "CLOSED" if nest.get("closed", True) else "OPEN"]))
        else:
            sh = b.get("shape")
            if sh:
                w = [self.kw("BOUND"), "SHAPE"]
                s = sh.get("spectrum", "jonswap").lower()
                if s == "jonswap":
                    w += ["JONSWAP", R(sh.get("gamma", 3.3))]
                elif s == "pm":
                    w.append("PM")
                elif s == "gauss":
                    w += ["GAUSS", R(sh["sigfr"])]
                elif s == "bin":
                    w.append("BIN")
                elif s == "tma":
                    w += ["TMA", R(sh.get("gamma", 3.3)), R(sh["d"])]
                else:
                    raise SpecError(f"boundary.shape.spectrum {s!r} unknown")
                w.append(sh.get("period", "peak").upper())
                w += ["DSPR", sh.get("dspr", "power").upper()]
                lines.append(" ".join(w))
            for c in b.get("conditions", []):
                lines += comments(c)
                w = [self.kw("BOUNDSPEC")]
                if "side" in c:
                    side = c["side"]
                    if isinstance(side, int):
                        if self.grid_type != "unstructured":
                            raise SpecError("numeric boundary side is for unstructured grids")
                        w += ["SIDE", I(side)]
                    else:
                        if str(side).upper() not in ("N", "NW", "W", "SW", "S", "SE", "E", "NE",
                                                     "NORTH", "WEST", "SOUTH", "EAST"):
                            raise SpecError(f"boundary side {side!r} unknown")
                        w += ["SIDE", str(side).upper()]
                    w.append(c.get("direction", "ccw").upper())
                elif "segment" in c:
                    seg = c["segment"]
                    w += ["SEGMENT", "XY"] + [f"{R(x)} {R(y)}" for x, y in seg]
                else:
                    raise SpecError("boundary condition needs side or segment")
                if "constant" in c:
                    p = c["constant"]
                    if "file" in p:
                        w += [self.sub("CONSTANT"), "FILE", FNAME(p["file"])]
                        if "seq" in p:
                            w.append(I(p["seq"]))
                    else:
                        w += [self.sub("CONSTANT"), "PAR", R(p["hs"]), R(p["per"]), R(p["dir"]), R(p["dd"])]
                elif "variable" in c and c["variable"] and "file" in c["variable"][0]:
                    # VARIABLE FILE len 'fname' seq ... (TPAR or spectral files per point)
                    w += [self.sub("VARIABLE"), "FILE"]
                    for p in c["variable"]:
                        w += [R(p["len"]), FNAME(p["file"]), I(p.get("seq", 1))]
                elif "variable" in c:
                    w += [self.sub("VARIABLE"), "PAR"]
                    for p in c["variable"]:
                        w += [R(p["len"]), R(p["hs"]), R(p["per"]), R(p["dir"]), R(p["dd"])]
                else:
                    raise SpecError("boundary condition needs constant or variable")
                lines.extend(_wrap_cmd(" ".join(w)))
            if b.get("conditions") and not sh:
                self.warnings.append("no BOUND SHAPE given: SWAN uses JONSWAP 3.3, PEAK, "
                                     "DSPR POWER")
        if "initial" in b and b["initial"] is not None:
            init_lines = self._initial(b["initial"])
            lines += init_lines
            # manual 4.5.3: INITIAL is for nonstationary runs; a stationary run only uses
            # INITIAL HOTSTART (as a first guess). SWAN accepts the others and ignores them.
            nonstat = bool((self.spec.get("mode") or {}).get("nonstationary")
                           or (self.spec.get("compute") or {}).get("nonstationary"))
            if not nonstat and not any(" HOTSTART" in ln for ln in init_lines):
                self.warnings.append("INITIAL DEFAULT/ZERO/PAR has no effect in a stationary run "
                                     "(only INITIAL HOTSTART is used there)")
        return [lines] if lines else []

    # -- (e) physics --------------------------------------------------------
    def physics(self):
        ph = self.spec.get("physics") or {}
        lines = []
        keyed = []          # (key, lines) so layout.physics_order can reorder them
        gen = ph.get("gen")
        if gen:
            if not isinstance(gen, dict):
                gen = {"generation": gen}
            g = int(gen.get("generation", 3))
            if g not in (1, 2, 3):
                raise SpecError("physics.gen.generation must be 1, 2 or 3")
            w = [f"GEN{g}"]
            f = gen.get("formulation")
            if f:
                if g != 3 or f.upper() not in ("KOMEN", "JANSSEN", "WESTHUYSEN", "ST6"):
                    raise SpecError(f"physics.gen.formulation {f!r} not supported")
                w.append(f.upper())
            if gen.get("drag"):
                if gen["drag"].upper() not in ("WU", "FIT"):
                    raise SpecError("physics.gen.drag must be wu or fit")
                w += ["DRAG", gen["drag"].upper()]
            lines.append(" ".join(w))
        br = ph.get("breaking")
        if br:
            w = [self.kw("BREAKING")]
            if isinstance(br, dict) and ("alpha" in br or "gamma" in br):
                w += ["CONSTANT", R(br.get("alpha", 1.0)), R(br.get("gamma", 0.73))]
            lines.append(" ".join(w))
        fr = ph.get("friction")
        if fr:
            fr = fr if isinstance(fr, dict) else {}
            t = fr.get("type", "").upper()
            if t not in ("", "JONSWAP", "COLLINS", "MADSEN", "RIPPLES"):
                raise SpecError(f"physics.friction.type {t!r} unknown")
            w = [self.kw("FRICTION")] + ([t] if t else [])
            if t == "JONSWAP" and "cfjon" in fr:
                w += ["CONSTANT", R(fr["cfjon"])]
            elif t == "COLLINS" and "cfw" in fr:
                w.append(R(fr["cfw"]))
            elif t == "MADSEN" and "kn" in fr:
                w.append(R(fr["kn"]))
            lines.append(" ".join(w))
        triad = ph.get("triad")
        if isinstance(triad, dict):
            bad = set(triad) - {"method"}
            if bad:
                raise SpecError(f"physics.triad: unknown keys {sorted(bad)}")
            method = str(triad.get("method", "")).upper()
            if method not in ("LTA", "DCTA"):
                raise SpecError(f"physics.triad.method {method!r} unknown; use LTA or DCTA")
            lines.append(f"{self.kw('TRIAD')} {method}")
        elif triad is True:
            lines.append(self.kw("TRIAD"))
        elif triad is not False and triad is not None:
            raise SpecError("physics.triad: use true, false or a method mapping")
        def _key(ln):
            w = ln.split()[0].upper()
            return ("gen" if w.startswith("GEN") else "breaking" if w.startswith("BRE")
                    else "friction" if w.startswith("FRI") else "triad")
        keyed = [(_key(ln), [ln]) for ln in lines]
        seen_quants = self._input_quantities()
        veg = ph.get("vegetation")
        if veg is not None and veg is not False:
            keyed.append(("vegetation", self._vegetation(veg)))
        mud = ph.get("mud")
        if mud is not None and mud is not False:
            keyed.append(("mud", self._mud(mud, seen_quants)))
        sice = ph.get("sice")
        if sice is not None and sice is not False:
            keyed.append(("sice", self._sice(sice, seen_quants)))
        sc = ph.get("scattering")
        if sc:
            sc = sc if isinstance(sc, dict) else {}
            w = [self.kw("SCAT")]
            if "iqcm" in sc:
                w.append(I(sc["iqcm"]))
            if "rfac" in sc:
                w += ["GRID", R(sc["rfac"])]
            if "alpha" in sc or "qmax" in sc:
                w.append("TRUNC")
                w += [R(sc[k]) for k in ("alpha", "qmax") if k in sc]
            keyed.append(("scattering", comments(sc) + [" ".join(w)]))
        for i, ob in enumerate(ph.get("obstacles") or []):
            keyed.append((f"obstacle:{i}", self.obstacle(ob, i)))
        su = ph.get("setup")
        if su:
            su = su if isinstance(su, dict) else {}
            keyed.append(("setup", [" ".join([self.kw("SETUP")] + ([R(su["supcor"])] if "supcor" in su else []))]))
        df = ph.get("diffraction")
        if df:
            df = df if isinstance(df, dict) else {}
            bad = set(df) - {"idiffr", "smpar", "smnum", "cgmod"}
            if bad:
                raise SpecError(f"physics.diffraction: unknown keys {sorted(bad)}")
            w = [self.kw("DIFFRACTION")]
            vals = [df.get("idiffr", 1), df.get("smpar"), df.get("smnum"), df.get("cgmod")]
            while vals and vals[-1] is None:
                vals.pop()
            if any(v is None for v in vals):
                raise SpecError("physics.diffraction: give idiffr, smpar, smnum, cgmod in order "
                                "(a later one needs the earlier ones)")
            fmt = [I, R, I, I]
            if len(vals) > 1 or vals[0] != 1:
                w += [f(v) for f, v in zip(fmt, vals)]
            keyed.append(("diffraction", [" ".join(w)]))
        for proc in ph.get("switch_off", []):
            if proc not in OFF_PROCESSES:
                raise SpecError(f"physics.switch_off: unknown process {proc!r}; "
                                f"use one of {sorted(OFF_PROCESSES)}")
            keyed.append((f"off:{proc}", [f"{self.kw('OFF')} {OFF_PROCESSES[proc][1]}"]))
        order = self.layout.get("physics_order")
        if order:
            rank = {k: i for i, k in enumerate(order)}
            keyed.sort(key=lambda kv: rank.get(kv[0], len(rank)))
        # layout.physics_breaks: keys that start a new $-separated group
        breaks = set(self.layout.get("physics_breaks", []))
        groups, cur = [], []
        for k, ls in keyed:
            if k in breaks and cur:
                groups.append(cur)
                cur = []
            cur += ls
        if cur:
            groups.append(cur)
        lines = None
        if ph.get("switch_off") and ph.get("gen") is None:
            pass  # GEN3 is default; OFF after implicit GEN3 is what the test bench does
        return groups

    def _vegetation(self, veg) -> list[str]:
        """VEGETATION [iveg] < [height] [diamtr] [nstems] [drag] > (manual 4.5.4, p. 68-69)."""
        if not isinstance(veg, dict):
            raise SpecError("physics.vegetation must be a mapping")
        allowed = {"iveg", "method", "layers", "height", "diamtr", "diameter", "nstems", "drag", "comment"}
        bad = set(veg) - allowed
        if bad:
            raise SpecError(f"physics.vegetation: unknown keys {sorted(bad)}")
        if "iveg" in veg and "method" in veg:
            raise SpecError("physics.vegetation: specify iveg or method, not both")
        raw_m = veg.get("iveg", veg.get("method", 1))
        if isinstance(raw_m, bool):
            raise SpecError("physics.vegetation.iveg must be 1 (suzuki) or 2 (jacobsen)")
        if isinstance(raw_m, str):
            iveg = {"suzuki": 1, "1": 1, "jacobsen": 2, "2": 2}.get(raw_m.strip().lower())
            if iveg is None:
                raise SpecError(f"physics.vegetation: unknown method {raw_m!r}; use 1/suzuki or 2/jacobsen")
        else:
            iveg = _int_val(raw_m, "physics.vegetation.iveg")
            if iveg not in (1, 2):
                raise SpecError("physics.vegetation.iveg must be 1 (suzuki) or 2 (jacobsen)")
        single_keys = ("height", "diamtr", "diameter", "nstems", "drag")
        if "layers" in veg:
            if any(k in veg for k in single_keys):
                raise SpecError("physics.vegetation: specify either layers or single-layer height/diamtr/drag, not both")
            layers = veg["layers"]
            if not isinstance(layers, list) or not layers:
                raise SpecError("physics.vegetation.layers must be a non-empty list")
        else:
            layers = [{k: v for k, v in veg.items() if k in single_keys}]
        if iveg == 2 and len(layers) > 1:
            raise SpecError("physics.vegetation: iveg=2 (Jacobsen) does not support multiple vertical layers")
        layer_strs = []
        for idx, lay in enumerate(layers):
            if not isinstance(lay, dict):
                raise SpecError(f"physics.vegetation.layers[{idx}] must be a mapping")
            bad_l = set(lay) - set(single_keys)
            if bad_l:
                raise SpecError(f"physics.vegetation.layers[{idx}]: unknown keys {sorted(bad_l)}")
            if "diamtr" in lay and "diameter" in lay:
                raise SpecError(f"physics.vegetation.layers[{idx}]: specify diamtr or diameter, not both")
            h = lay.get("height")
            d = lay.get("diamtr", lay.get("diameter"))
            cd = lay.get("drag")
            if h is None or d is None or cd is None:
                raise SpecError(f"physics.vegetation.layers[{idx}] requires height, diamtr, and drag")
            if _num_val(h, "physics.vegetation.height") <= 0:
                raise SpecError("physics.vegetation.height must be positive")
            if _num_val(d, "physics.vegetation.diamtr") <= 0:
                raise SpecError("physics.vegetation.diamtr must be positive")
            if _num_val(cd, "physics.vegetation.drag") < 0:
                raise SpecError("physics.vegetation.drag must be non-negative")
            ns = _int_val(lay.get("nstems", 1), "physics.vegetation.nstems")
            if ns < 0:
                raise SpecError("physics.vegetation.nstems must be non-negative")
            # SWAN 41.51 requires integer IVEG and integer NSTEMS
            layer_strs.append(f"{R(h)} {R(d)} {ns} {R(cd)}")
        head = f"{self.kw('VEGETATION')} {iveg}"
        single = head + " " + " ".join(layer_strs)
        if len(single) <= 180 or len(layer_strs) <= 1:
            body = [single]
        else:
            body = [head + " " + layer_strs[0] + " &"]
            body += [f"     {it} &" for it in layer_strs[1:-1]] + [f"     {layer_strs[-1]}"]
        return comments(veg) + body

    def _mud(self, mud, seen_quants: set[str]) -> list[str]:
        """MUD [layer] [rhom] [viscm] [rhow] [viscw] (manual 4.5.4, p. 69)."""
        has_grid = "mudlayer" in seen_quants
        if mud is True:
            if not has_grid:
                raise SpecError("physics.mud: layer thickness is required unless a mudlayer input grid is provided")
            return [self.kw("MUD")]
        if not isinstance(mud, dict):
            raise SpecError("physics.mud must be true or a mapping")
        keys = ("layer", "rhom", "viscm", "rhow", "viscw")
        bad = set(mud) - (set(keys) | {"comment"})
        if bad:
            raise SpecError(f"physics.mud: unknown keys {sorted(bad)}")
        if mud.get("layer") is None and not has_grid:
            raise SpecError("physics.mud: layer thickness is required unless a mudlayer input grid is provided")
        present = [k for k in keys if mud.get(k) is not None]
        for k in present:
            v = _num_val(mud[k], f"physics.mud.{k}")
            if (k == "layer" and v < 0) or (k != "layer" and v <= 0):
                raise SpecError(f"physics.mud.{k} must be {'non-negative' if k == 'layer' else 'positive'}")
        if not present:
            return comments(mud) + [self.kw("MUD")]
        if present == list(keys[:len(present)]):
            args = [R(mud[k]) for k in present]
        else:
            args = [tok for k in present for tok in (k.upper(), R(mud[k]))]
        return comments(mud) + [" ".join([self.kw("MUD")] + args)]

    def _sice(self, sice, seen_quants: set[str]) -> list[str]:
        """SICE R19|D15|M18|R21B ... (manual 4.5.4, p. 70-71)."""
        ice_spec = self.spec.get("ice") or {}
        has_aice = ("aice" in seen_quants) or (isinstance(ice_spec, dict) and ice_spec.get("aice") is not None)
        has_hice = ("hice" in seen_quants) or (isinstance(ice_spec, dict) and ice_spec.get("hice") is not None)
        cmts: list[str] = []
        if sice is True:
            method, params, explicit_method = "R19", [], False
        elif isinstance(sice, str):
            method = sice.strip().upper()
            if method not in ("R19", "D15", "M18", "R21B"):
                raise SpecError(f"physics.sice: unknown method {sice!r}; use R19, D15, M18, or R21B")
            params, explicit_method = [], True
        elif isinstance(sice, dict):
            ckeys = [f"c{i}" for i in range(7)]
            allowed = {"method", "coeffs", "chf", "npf", "comment", *ckeys}
            bad = set(sice) - allowed
            if bad:
                raise SpecError(f"physics.sice: unknown keys {sorted(bad)}")
            cmts = comments(sice)
            method = str(sice.get("method", "R19")).strip().upper()
            if method not in ("R19", "D15", "M18", "R21B"):
                raise SpecError(f"physics.sice: unknown method {sice.get('method')!r}; use R19, D15, M18, or R21B")
            explicit_method = True
            params = []
            if method == "R19":
                if "chf" in sice or "npf" in sice:
                    raise SpecError("physics.sice: chf/npf are only for D15, M18, or R21B")
                if "coeffs" in sice and any(k in sice for k in ckeys):
                    raise SpecError("physics.sice: specify either coeffs or c0..c6, not both")
                if "coeffs" in sice:
                    arr = sice["coeffs"]
                    if not isinstance(arr, (list, tuple)) or not 1 <= len(arr) <= 7:
                        raise SpecError("physics.sice.coeffs must be a list of 1 to 7 numbers")
                    vals = [_num_val(x, f"physics.sice.coeffs[{i}]") for i, x in enumerate(arr)]
                    vals += [0.0] * (7 - len(vals))
                    params = [R(x) for x in vals]
                elif any(k in sice for k in ckeys):
                    params = [R(_num_val(sice.get(k, 0.0), f"physics.sice.{k}")) for k in ckeys]
            elif method in ("D15", "M18"):
                if "coeffs" in sice or any(k in sice for k in ckeys) or "npf" in sice:
                    raise SpecError(f"physics.sice: {method} only accepts chf")
                if sice.get("chf") is not None:
                    if _num_val(sice["chf"], "physics.sice.chf") < 0:
                        raise SpecError("physics.sice.chf must be non-negative")
                    params = [R(sice["chf"])]
            else:  # R21B
                if "coeffs" in sice or any(k in sice for k in ckeys):
                    raise SpecError("physics.sice: R21B only accepts chf and npf")
                chf = sice.get("chf")
                npf = sice.get("npf")
                if npf is not None and chf is None:
                    chf = 2.9
                if chf is not None:
                    if _num_val(chf, "physics.sice.chf") < 0:
                        raise SpecError("physics.sice.chf must be non-negative")
                    params.append(R(chf))
                if npf is not None:
                    _num_val(npf, "physics.sice.npf")
                    params.append(R(npf))
        else:
            raise SpecError("physics.sice must be true, a method name, or a mapping")
        if not has_aice:
            self.warnings.append("physics.sice has no ice concentration (ice or aice input grid); SWAN assumes no sea ice")
        if method in ("D15", "M18", "R21B") and not has_hice:
            self.warnings.append(f"physics.sice {method} depends on ice thickness (hice), which is not set")
        words = [self.kw("SICE")] + ([method] if explicit_method else []) + params
        return cmts + [" ".join(words)]

    def obstacle(self, ob: dict, i: int) -> list:
        """OBSTACLE command (manual 4.5.4): transmission (TRANSM/TRANS1D/TRANS2D/DAM),
        reflection, freeboard, LINE."""
        if not isinstance(ob, dict):
            raise SpecError(f"physics.obstacles[{i}] must be a mapping")
        bad = set(ob) - {"transmission", "reflection", "freeboard", "line", "comment"}
        if bad:
            raise SpecError(f"physics.obstacles[{i}]: unknown keys {sorted(bad)}")
        line = ob.get("line") or []
        if len(line) < 2 or any(len(p) != 2 for p in line):
            raise SpecError(f"physics.obstacles[{i}].line needs at least two [x, y] corner points")
        tr = ob.get("transmission", 0.0)
        kind, payload, trc = resolve_obstacle_transmission(tr, self.spec, f"physics.obstacles[{i}]")
        w = [self.kw("OBSTACLE")]
        trans2d_rows = None
        if kind == "trans":
            w += ["TRANSM", R(payload)]
        elif kind == "goda":
            a = payload if isinstance(payload, dict) else {"hgt": payload}
            w += ["DAM", "GODA", R(a["hgt"])]
            if "alpha" in a or "beta" in a:
                w += [R(a.get("alpha", 2.6)), R(a.get("beta", 0.15))]
        elif kind == "dangremond":
            a = payload
            try:
                w += ["DAM", "DANGREMOND", R(a["hgt"]), R(a["slope"]), R(a["bk"])]
            except (KeyError, TypeError):
                raise SpecError("transmission.dangremond needs hgt, slope (deg) and bk (crest width)") from None
        elif kind == "trans1d":
            w += ["TRANS1D"] + [R(v) for v in payload]
        else:  # trans2d
            trans2d_rows = [[R(v) for v in row] for row in payload]

        tail: list[str] = []
        rf = ob.get("reflection")
        if rf not in (None, 0, 0.0, False):
            rf = rf if isinstance(rf, dict) else {"coef": rf}
            c = _num_val(rf.get("coef", 1.0), f"physics.obstacles[{i}].reflection")
            if not 0 <= c <= 1:
                raise SpecError(f"physics.obstacles[{i}]: reflection must be within 0..1")
            if trc is not None and c ** 2 + trc ** 2 > 1 + 1e-9:
                raise SpecError(f"physics.obstacles[{i}]: reflection^2 + transmission^2 must be <= 1")
            sp = (self.spec.get("grid") or {}).get("spectrum") or {}
            if sp and ("sector" in sp or ("circle" in sp and not sp["circle"])):
                raise SpecError("obstacle reflection needs a full-circle spectrum (CIRCLE)")
            tail += ["REFL", R(c)]
            if rf.get("diffuse") not in (None, False):
                tail += ["RDIFF", R(1 if rf["diffuse"] is True else rf["diffuse"])]
        fb = ob.get("freeboard")
        if fb:
            if kind in ("trans1d", "trans2d"):
                self.warnings.append(
                    f"physics.obstacles[{i}]: freeboard dependent factors cannot be applied to "
                    f"nonconstant ({kind.upper()}) transmission"
                )
            tail += ["FREEBOARD", R(fb["hgt"]), R(fb.get("gammat", 1.0)), R(fb.get("gammar", 1.0))]
            if fb.get("quay"):
                tail.append("QUAY")

        lines = comments(ob)
        pts = [f"{R(x)} {R(y)}" for x, y in line]
        if kind == "trans1d":
            all_toks = w[1:] + tail + ["LINE"] + [tok for p in pts for tok in p.split()]
            lines.extend(_wrap_tokens(w[0], all_toks, width=160))
        elif kind == "trans2d":
            lines.append(f"{self.kw('OBSTACLE')} TRANS2D &")
            for row_toks in trans2d_rows:
                wrapped = _wrap_tokens("     " + row_toks[0], row_toks[1:], width=160)
                lines.extend(wrapped[:-1] + [wrapped[-1] + " &"])
            tail_toks = tail + ["LINE"] + [tok for p in pts for tok in p.split()]
            lines.extend(_wrap_tokens("     " + tail_toks[0], tail_toks[1:], width=160))
        else:
            head = " ".join(w + tail + ["LINE"])
            # one corner per continuation line keeps long polylines under SWAN's line length
            if len(pts) <= 3:
                lines.append(head + " " + " ".join(pts))
            else:
                lines.append(head + " " + pts[0] + " &")
                lines += [f"     {p} &" for p in pts[1:-1]] + [f"     {pts[-1]}"]
        return lines

    # -- (f) numerics -------------------------------------------------------
    def numerics(self):
        nm = self.spec.get("numerics")
        if not nm:
            return []
        pre = []
        if "prop" in nm:     # PROP BSBT | GSE | default higher-order (S&L / SORDUP)
            pr = str(nm["prop"]).upper()
            if pr not in ("BSBT",):
                raise SpecError("numerics.prop: only BSBT is supported")
            pre.append(f"PROP {pr}")
        if set(nm) <= {"prop"}:
            return [pre]
        w = [self.kw("NUMERIC")]
        if "accur" in nm:
            self.warnings.append("NUMERIC ACCUR is the legacy stopping criterion; "
                                 "41.51 defaults to STOPC")
            w.append("ACCUR")
            for k in ("drel", "dhoval", "dtoval"):
                if k in (nm["accur"] or {}):
                    w.append(R(nm["accur"][k]))
            if "npnts" in (nm["accur"] or {}):
                w.append(R(nm["accur"]["npnts"]))
        if "stopc" in nm:
            w.append("STOPC")
            for k in ("dabs", "drel", "curvat", "npnts"):
                if k in (nm["stopc"] or {}):
                    w.append(R(nm["stopc"][k]))
        if ("stat" in nm or "nonstat" in nm) and "accur" not in nm and "stopc" not in nm:
            w.append("STOPC")      # SWAN reads STAT/NONSTAT only after STOPC or ACCUR
        if "stat" in nm:
            w += ["STAT", I(nm["stat"]["mxitst"])]
            if "alfa" in nm["stat"]:
                w.append(R(nm["stat"]["alfa"]))
        if "nonstat" in nm:
            w += ["NONSTAT", I(nm["nonstat"]["mxitns"])]
        return [pre + [" ".join(w)]]

    # -- (g)+(h) output -----------------------------------------------------
    def location(self, loc):
        """Return slot lists for the location command."""
        if "curve" in loc:
            c = loc["curve"]
            name = c["name"]
            parts = [f"{R(c['start'][0])} {R(c['start'][1])}"]
            for n, x, y in c["segments"]:
                parts += [I(n), f"{R(x)} {R(y)}"]
            # test-bench convention: two spaces between curve segments
            return name, [self.kw("CURVE"), SNAME(name), None, None, "  ".join(parts)]
        if "points" in loc:
            p = loc["points"]
            name = p["name"]
            if "file" in p:
                return name, [self.kw("POINTS"), SNAME(name), "FILE", FNAME(p["file"]), ""]
            xy = " ".join(f"{R(x)} {R(y)}" for x, y in p["xy"])
            return name, [self.kw("POINTS"), SNAME(name), None, None, xy]
        if "frame" in loc:
            f = loc["frame"]
            name = f["name"]
            ox, oy = f.get("origin", [0, 0])
            lx, ly = f["length"]
            mx, my = f["cells"]
            body = " ".join([R(ox), R(oy), R(f.get("angle", 0)), R(lx), R(ly), I(mx), I(my)])
            return name, [self.kw("FRAME"), SNAME(name), None, None, body]
        if "ngrid" in loc:                 # nest boundary for a following nested run
            n = loc["ngrid"]
            name = n["name"]
            if self.grid_type not in (None, "regular"):
                self.warnings.append("NGRID on a non-regular grid: the manual advises POINTS + SPECOUT")
            ox, oy = n.get("origin", [0, 0])
            lx, ly = n["length"]
            body = [R(ox), R(oy), R(n.get("angle", 0)), R(lx), R(ly)]
            if "cells" in n:
                body += [I(n["cells"][0]), I(n["cells"][1])]
            return name, [self.kw("NGRID"), SNAME(name), None, None, " ".join(body)]
        if "predefined" in loc:            # 'BOTTGRID' / 'COMPGRID'
            name = loc["predefined"]
            if name not in ("BOTTGRID", "COMPGRID"):
                raise SpecError("predefined location must be BOTTGRID or COMPGRID")
            self.names.add(name)
            return name, None
        raise SpecError(f"output location needs curve/points/frame/ngrid: {loc}")

    @staticmethod
    def _outtimes(r):
        """OUTPUT tbeg delt unit for non-stationary runs."""
        o = r.get("output")
        if not o:
            return []
        return ["OUTPUT", str(o["start"]), R(o["step"]), o.get("unit", "HR").upper()]

    def request(self, name, req):
        if "table" in req:
            t = req["table"]
            hdr = t.get("header", True)
            opt = {True: "HEAD", False: "NOHEAD", "indexed": "INDEXED", None: None}[hdr]
            if hdr is False and "file" not in t:
                raise SpecError("TABLE NOHEADER needs a file")
            for q in t["quantities"]:
                if not check_quantity(q):
                    raise SpecError(f"unknown output quantity {q!r}")
            return [self.kw("TABLE"), SNAME(name), opt,
                    FNAME(t["file"]) if "file" in t else "", " ".join(t["quantities"] + self._outtimes(t))]
        if "block" in req:
            t = req["block"]
            if self.grid_type == "unstructured" and name not in ("BOTTGRID", "COMPGRID") \
                    and not t["file"].endswith(".mat"):
                self.warnings.append("BLOCK output on an unstructured grid is normally .mat")
            opt = "HEAD" if t.get("header", True) else "NOHEAD"
            for q in t["quantities"]:
                if not check_quantity(q):
                    raise SpecError(f"unknown output quantity {q!r}")
            rest = []
            if "idla" in t:
                rest += [self.sub("LAYOUT"), I(t["idla"])]
            return [self.kw("BLOCK"), SNAME(name), opt, FNAME(t["file"]),
                    " ".join(rest + t["quantities"] + self._outtimes(t))]
        if "nestout" in req:
            n = req["nestout"]
            return [self.kw("NESTOUT"), SNAME(name), None, FNAME(n["file"]), " ".join(self._outtimes(n))]
        if "specout" in req:
            s = req["specout"]
            dim = {"1d": "SPEC1D", "2d": "SPEC2D"}[str(s.get("dim", "2d")).lower()]
            rest = []
            if s.get("relative"):
                rest.append("REL")
            rest += self._outtimes(s)
            return [self.kw("SPECOUT"), SNAME(name), dim, FNAME(s["file"]), " ".join(rest)]
        raise SpecError(f"unknown output request {req}")

    def outputs(self):
        groups = []
        aligned = []
        for loc in self.spec.get("outputs", []):
            name, slots = self.location(loc)
            self.names.add(name)
            lay = loc.get("layout") or {}
            al = bool(lay.get("align"))
            rows = []     # (comment lines, slots, aligned?)
            if slots:
                rows.append((comments(loc), slots, al and lay.get("align_location", True)))
            for i, r in enumerate(loc.get("requests", [])):
                cm = comments(r) if slots or i else comments(loc) + comments(r)
                rows.append((cm, self.request(name, r), al))
            groups.append((bool(slots), rows))
            aligned += [row for _, row, a in rows if a]
        if self.layout.get("outputs_order") == "locations_first":
            # all location commands, then all their requests (ring test style);
            # predefined (COMPGRID/BOTTGRID) groups follow unchanged
            located = [rows for has, rows in groups if has]
            merged = [r[0] for r in located] + [x for r in located for x in r[1:]]
            groups = ([merged] if merged else []) + [rows for has, rows in groups if not has]
        else:
            groups = [rows for _, rows in groups]
        # column widths shared by all aligned groups
        # command column is at least 6 wide (POINTS); names are not padded
        width = [6 if aligned else 0, 0, 0, 0]
        for row in aligned:
            for i in (0, 2, 3):
                if row[i] is not None:
                    width[i] = max(width[i], len(row[i]))
        out = []
        for rows in groups:
            lines = []
            for cmt, row, al in rows:
                lines += cmt
                cells = []
                if row[2] is None and row[3] == "":     # e.g. TABLE without HEAD/file
                    row = row[:3] + [None] + row[4:]
                for i, cell in enumerate(row):
                    if cell is None:
                        continue
                    if al and i in (0, 2, 3) and not (i == 3 and cell == "" and row[4] == ""):
                        cells.append(cell.ljust(width[i]))
                    elif cell != "":
                        cells.append(cell)
                lines.extend(_wrap_cmd(" ".join(cells).rstrip()))
            out.append(lines)
        return out

    # -- (i) test, (j) lock-up ---------------------------------------------
    def lockup(self):
        lines = []
        t = self.spec.get("test")
        lines += comments(t)
        if t:
            lines.append(f"TEST {I(t.get('itest', 1))},{I(t.get('itrace', 0))}")
        c = self.spec.get("compute", {}) or {}
        if c.get("nonstationary") and (c.get("stationary_start") or c.get("stationary_only")):
            # stationary spin-up at the start time, then the time loop
            lines.append(f"{self.kw('COMPUTE')} STAT {c['start']}")
        if c.get("stationary_only"):
            pass        # spin-up run only (it writes a HOTFILE for the time loop's INITIAL HOTSTART)
        elif c.get("nonstationary"):
            lines.append(" ".join([self.kw("COMPUTE"), "NONSTAT", c["start"],
                                   R(c["step"]), c.get("unit", "HR").upper(), c["end"]]))
        else:
            lines.append(self.kw("COMPUTE"))
        if c.get("hotfile"):
            lines.append(f"HOTFILE {FNAME(c['hotfile'])}")
        lines.append(self.kw("STOP"))
        return lines

    # -- assembly -----------------------------------------------------------
    def render(self) -> str:
        L = self.layout
        banners = L.get("banners", {}) or {}
        heading = [self.project()]
        for note in L.get("notes", []):
            heading.append(["$" + line for line in note])
        model = []
        su = self.startup()
        if su:
            model.append(su)
        model.append(self.grid())
        model += self.inputs()
        model += self.boundary()
        model += self.physics()
        model += self.numerics()
        output = self.outputs() + [self.lockup()]
        for _ in range(int(L.get("blank_lines_before_output", 0))):
            model.append([])

        sections = [
            (banners.get("heading", "*************HEADING****************************************"), heading),
            (banners.get("input", "***********MODEL INPUT**************************************"), model),
            (banners.get("output", "************ OUTPUT REQUESTS *************************"), output),
        ]
        lines = []
        for i, (banner, groups) in enumerate(sections):
            if i:
                lines.append("$")
            lines += ["$" + banner, "$"]
            for j, g in enumerate(groups):
                if j:
                    lines.append("$")
                lines += g
        if L.get("trailing_blank", False):
            lines.append("$")
        for ln in lines:
            if len(ln) > 180:
                raise SpecError(f"line longer than 180 characters: {ln[:60]}...")
        return "\n".join(lines) + "\n"


def generate(spec: dict) -> tuple[str, list[str]]:
    g = Generator(spec)
    text = g.render()
    return text, g.warnings
