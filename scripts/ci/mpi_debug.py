"""CI helper: rerun a failed MPI spin-up folder by hand and print what SWAN and mpiexec say.

Usage: python scripts/ci/mpi_debug.py BASETEMP
"""
import shutil
import subprocess
import sys
from pathlib import Path

import swan_runner as SR

base = Path(sys.argv[1])
exe = SR.find_mpi_swan_exe()
mpiexec = SR.find_mpiexec()
print("exe", exe, SR.mpi_build_kind(exe) if exe else None, "mpiexec", mpiexec)
for spin in sorted(base.rglob("spinup")):
    if not (spin / "swaninit").exists():
        continue
    swn = next(spin.glob("*.swn"))
    for n in (1, 2):
        d = spin.parent / f"debug_np{n}"
        shutil.rmtree(d, ignore_errors=True)
        shutil.copytree(spin, d)
        shutil.copy(swn, d / "INPUT")
        cmd = [str(mpiexec), "-n", str(n), str(exe)]
        print(f"\n=== {d} : {' '.join(cmd)}", flush=True)
        try:
            p = subprocess.run(cmd, cwd=d, capture_output=True, text=True, timeout=300)
            print("returncode", p.returncode, hex(p.returncode & 0xFFFFFFFF))
            print("stdout:", p.stdout[-3000:])
            print("stderr:", p.stderr[-3000:])
        except subprocess.TimeoutExpired:
            print("timeout")
        for f in sorted(d.iterdir()):
            if f.name.upper().startswith(("PRINT", "ERRFILE", "ERRPTS")):
                print(f"--- {f.name} ({f.stat().st_size} B)")
                print(f.read_text(errors="replace")[-2000:])
