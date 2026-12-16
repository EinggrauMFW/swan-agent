"""Heuristic wall-clock runtime estimator for unstructured / flexible SWAN meshes.

Status: KB ``heuristic`` (calibrated from two measured Linux serial SWAN 41.51 runs
at Pelabuhan Ratu; actual wall-clock times vary with CPU, physics preset, convergence
rate, and output I/O).

Cost model
----------
::

    seconds = COST_PER_WORK * n_nodes * n_freq * n_dir * work / (threads ** THREAD_EXP)

where:

- ``work = n_steps`` for non-stationary (time-varying) runs (SWAN defaults to 1
  iteration per time step, ``mxitns = 1``), and
- ``work = STATIONARY_WORK`` (a fixed effective iteration count) for stationary runs.

Calibration cases (Linux, SWAN 41.51, serial ``threads = 1``)
-------------------------------------------------------------
Spectral bin counts read from ``examples/pelabuhanratu_mesh.yaml`` and
``swanagent.request._spectrum`` (no ``spectrum:`` override, ``min_cell_size > 20 m``):

- ``flow = min(0.03, round(0.5 / tp_max, 4)) = 0.03 Hz`` (``tp_max = 15 s`` for ERA5;
  ``tp = 14 s`` for the stationary peak test also gives ``0.03 Hz``),
- ``fhigh = 1.0 Hz``,
- ``msc = round(log(1.0 / 0.03) / log(1.1)) = 37`` -> ``n_freq = msc + 1 = 38`` bins,
- ``mdc = 36`` -> ``n_dir = 36`` full-circle directional bins.

1. **Non-stationary** (``examples/pelabuhanratu_mesh.yaml`` as written):
   5,529 nodes, 6 days (2024-03-08 00:00 to 2024-03-14 00:00) at 40 min steps ->
   ``n_steps = 6 * 24 * 60 / 40 = 216``, measured **16 min (960 s)** serial.
   Derived constant::

       COST_PER_WORK = 960.0 / (5529 * 38 * 36 * 216)  # ~ 5.8760e-7 s / (node*freq*dir*step)

2. **Stationary** (same site, Pelabuhan Ratu peak test, ``docs/kb/sites/pelabuhanratu.md``):
   9,926 nodes, ``n_freq = 38``, ``n_dir = 36``, one stationary run -> measured **41 s** serial.
   Derived effective stationary iteration count::

       STATIONARY_WORK = 41.0 / (COST_PER_WORK * 9926 * 38 * 36)  # ~ 5.1386

Assumptions / guesses
---------------------
- ``THREAD_EXP = 0.8`` (OpenMP thread-scaling exponent) is a **guess**, not fitted
  to a multi-thread scaling benchmark.
- Warning thresholds (``WARN_NODES = 50_000``, ``WARN_SECONDS = 3600.0``) are project
  heuristics signalling runs that are likely slow or memory-heavy on a desktop PC.
"""
from __future__ import annotations

# Calibration inputs (Pelabuhan Ratu, SWAN 41.51, Linux serial)
_CAL_NONSTAT_NODES = 5529
_CAL_NONSTAT_STEPS = 216       # 6 days at 40 min steps (examples/pelabuhanratu_mesh.yaml)
_CAL_NONSTAT_SECONDS = 960.0   # 16 min measured serial
_CAL_STAT_NODES = 9926
_CAL_STAT_SECONDS = 41.0       # 41 s measured serial
_CAL_N_FREQ = 38               # msc + 1, with msc = round(log(1.0 / 0.03) / log(1.1)) = 37
_CAL_N_DIR = 36                # mdc = 36 (full circle)

# Derived heuristic constants
COST_PER_WORK: float = _CAL_NONSTAT_SECONDS / (
    _CAL_NONSTAT_NODES * _CAL_N_FREQ * _CAL_N_DIR * _CAL_NONSTAT_STEPS
)
STATIONARY_WORK: float = _CAL_STAT_SECONDS / (
    COST_PER_WORK * _CAL_STAT_NODES * _CAL_N_FREQ * _CAL_N_DIR
)
THREAD_EXP: float = 0.8        # guess: OpenMP scaling exponent

# Warning thresholds (project heuristics)
WARN_NODES: int = 50_000
WARN_SECONDS: float = 3600.0   # 1 hour


def _format_duration(seconds: float) -> str:
    """Human-readable approximate duration string (e.g. 'about 16 min')."""
    if seconds < 1.0:
        return "under 1 s"
    if seconds < 60.0:
        return f"about {int(round(seconds))} s"
    if seconds < 3600.0:
        return f"about {int(round(seconds / 60.0))} min"
    hours = seconds / 3600.0
    if hours < 10.0:
        return f"about {hours:.1f} h"
    return f"about {int(round(hours))} h"


def estimate_runtime(
    n_nodes: int,
    n_freq: int,
    n_dir: int,
    n_steps: int = 1,
    stationary: bool = True,
    threads: int = 1,
) -> dict:
    """Estimate SWAN 41.51 wall-clock runtime on an unstructured / flexible mesh.

    Parameters
    ----------
    n_nodes:
        Number of mesh vertices.
    n_freq:
        Number of discrete spectral frequencies (SWAN ``msc + 1``).
    n_dir:
        Number of discrete spectral directions (SWAN ``mdc`` for full circle).
    n_steps:
        Number of non-stationary time steps (used when ``stationary=False``).
    stationary:
        ``True`` for a single stationary run (uses ``STATIONARY_WORK``);
        ``False`` for a non-stationary run of ``n_steps`` steps.
    threads:
        Number of OpenMP threads (>= 1). Scales as ``threads ** 0.8`` (guess).

    Returns
    -------
    dict
        ``{"seconds": float, "label": str, "basis": str, "warn": bool}``.
    """
    if n_nodes <= 0:
        raise ValueError(f"n_nodes must be positive, got {n_nodes}")
    if n_freq <= 0:
        raise ValueError(f"n_freq must be positive, got {n_freq}")
    if n_dir <= 0:
        raise ValueError(f"n_dir must be positive, got {n_dir}")
    if threads < 1:
        raise ValueError(f"threads must be >= 1, got {threads}")
    if not stationary and n_steps <= 0:
        raise ValueError(f"n_steps must be positive for non-stationary runs, got {n_steps}")

    work = STATIONARY_WORK if stationary else float(n_steps)
    seconds = COST_PER_WORK * float(n_nodes) * float(n_freq) * float(n_dir) * work / (float(threads) ** THREAD_EXP)
    warn = bool(n_nodes > WARN_NODES or seconds > WARN_SECONDS)
    basis = (
        f"heuristic (KB status: heuristic) calibrated from Pelabuhan Ratu SWAN 41.51 serial Linux runs "
        f"({_CAL_NONSTAT_NODES:,} nodes x {_CAL_NONSTAT_STEPS} steps = 16 min; "
        f"{_CAL_STAT_NODES:,} nodes stationary = 41 s; {_CAL_N_FREQ} freq x {_CAL_N_DIR} dir; "
        f"c={COST_PER_WORK:.3e} s, stat_work={STATIONARY_WORK:.2f}); "
        f"thread scaling threads^{THREAD_EXP:g} is a guess"
    )
    return {
        "seconds": round(float(seconds), 2),
        "label": _format_duration(seconds),
        "basis": basis,
        "warn": warn,
    }
