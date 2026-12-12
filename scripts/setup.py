#!/usr/bin/env python3
"""One command for a new machine, run from a clone of swan-agent:

    python scripts/setup.py            # Windows, Linux, macOS (python3 on Linux/macOS)
    python scripts/setup.py --yes      # do not ask before installing SWAN / its DLLs
    python scripts/setup.py --spectra  # also the CDS packages for ERA5 2D spectra / GTSM surge
    python scripts/setup.py --mesh     # also Triangle + shapely for unstructured meshes

1. pip-installs this package with its extras into the Python that runs this script
   (`pip install -e ".[plot,era5,tide,validate,extremes,test]"`, plus `spectra` and `mesh` on request);
2. runs `python -m swanagent setup` with the other arguments: installs SWAN (and on Windows
   its runtime DLLs) when missing, runs a test case and a small benchmark with a known
   answer, and checks your Copernicus CDS key. See `python -m swanagent setup --help`.

Uses the Python you start it with; to keep things separate, make and activate a virtual
environment first (python -m venv .venv).
"""
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXTRAS = ["plot", "era5", "tide", "validate", "extremes", "test"]


def main(argv) -> int:
    if sys.version_info < (3, 10):
        print(f"swan-agent needs Python 3.10 or newer; this is {sys.version.split()[0]}")
        return 1
    if "-h" in argv or "--help" in argv:
        print(__doc__)
        if importlib.util.find_spec("swanagent") is None:
            print("Options of step 2: python -m swanagent setup --help (after step 1 has run).")
        else:
            print("Options of step 2 (python -m swanagent setup):\n", flush=True)
            subprocess.run([sys.executable, "-m", "swanagent", "setup", "--help"], cwd=ROOT)
        return 0
    extras = EXTRAS + [x for x in ("spectra", "mesh") if f"--{x}" in argv]
    rest = [a for a in argv if a not in ("--spectra", "--mesh", "--no-pip")]
    if "--no-pip" not in argv:
        cmd = [sys.executable, "-m", "pip", "install", "-e", f"{ROOT}[{','.join(extras)}]"]
        print("+", " ".join(cmd), flush=True)
        if subprocess.run(cmd).returncode:
            print("pip install failed; fix the error above and run this again")
            return 1
    cmd = [sys.executable, "-m", "swanagent", "setup", *rest]
    print("+", " ".join(cmd), flush=True)
    return subprocess.run(cmd, cwd=ROOT).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
