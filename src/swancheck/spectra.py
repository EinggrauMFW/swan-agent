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


def hs_tm01(f: np.ndarray, e: np.ndarray, fmin: float | None = None, fmax: float | None = None) -> tuple[float, float]:
    """Hm0 = 4 sqrt(m0), Tm01 = m0/m1 (no high-frequency tail added)."""
    m0 = moment(f, e, 0, fmin, fmax)
    m1 = moment(f, e, 1, fmin, fmax)
    hs = 4.0 * np.sqrt(m0) if m0 > 0 else 0.0
    tm01 = m0 / m1 if m1 > 0 else np.nan
    return hs, tm01
