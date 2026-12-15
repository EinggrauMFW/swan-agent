"""Integral wave parameters from a 1D variance density spectrum."""
from __future__ import annotations

import numpy as np


def moment(f: np.ndarray, e: np.ndarray, n: int, fmin: float | None = None, fmax: float | None = None) -> float:
    f = np.asarray(f, float)
    e = np.nan_to_num(np.asarray(e, float))
    m = np.ones_like(f, bool)
    if fmin is not None:
        m &= f >= fmin - 1e-9
    if fmax is not None:
        m &= f <= fmax + 1e-9
    return float(np.trapezoid(e[m] * f[m] ** n, f[m]))


def tail_moment(f: np.ndarray, e: np.ndarray, n: int, pwtail: float) -> float:
    """Moment n of the diagnostic tail SWAN adds above the top frequency.

    SWAN assumes E(f) ~ f**-pwtail above its highest frequency fh, so the tail adds
    E(fh) fh**(n+1) / (pwtail - n - 1) to moment n (Scientific/Technical manual 3.77,
    3.81; user manual, SET pwtail). Valid for pwtail > n + 1.
    """
    f = np.asarray(f, float)
    e = np.nan_to_num(np.asarray(e, float))
    if len(f) == 0 or pwtail <= n + 1:
        return 0.0
    return float(e[-1] * f[-1] ** (n + 1) / (pwtail - n - 1))


def hs_tm01(f: np.ndarray, e: np.ndarray, fmin: float | None = None, fmax: float | None = None,
            pwtail: float | None = None) -> tuple[float, float]:
    """Hm0 = 4 sqrt(m0), Tm01 = m0/m1.

    With ``pwtail`` (and no ``fmax``) the f**-pwtail tail above the top frequency is added,
    as SWAN does for its own integral parameters (TABLE/BLOCK Hs, Tm01). Without it only the
    discrete spectrum is integrated, which comes out lower when a lot of energy sits near
    the top frequency (short local wind sea on fine harbour grids).
    """
    m0 = moment(f, e, 0, fmin, fmax)
    m1 = moment(f, e, 1, fmin, fmax)
    if pwtail is not None and fmax is None:
        m0 += tail_moment(f, e, 0, pwtail)
        m1 += tail_moment(f, e, 1, pwtail)
    hs = 4.0 * np.sqrt(m0) if m0 > 0 else 0.0
    tm01 = m0 / m1 if m1 > 0 else np.nan
    return hs, tm01


def tail_share(f: np.ndarray, e: np.ndarray, pwtail: float) -> float:
    """Fraction of m0 (tail included) that lies in SWAN's diagnostic tail above the top frequency."""
    t = tail_moment(f, e, 0, pwtail)
    tot = moment(f, e, 0) + t
    return t / tot if tot > 0 else 0.0
