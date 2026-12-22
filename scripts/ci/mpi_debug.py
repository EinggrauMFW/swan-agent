"""CI helper: rerun a failed MPI spin-up folder by hand and print what SWAN and mpiexec say.

Usage: python scripts/ci/mpi_debug.py BASETEMP
"""
import os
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
        # unbuffered Fortran I/O: SWAN's message survives the MPI_ABORT that follows it
        env = dict(os.environ, GFORTRAN_UNBUFFERED_ALL="1")
        print(f"\n=== {d} : {' '.join(cmd)}", flush=True)
        try:
            p = subprocess.run(cmd, cwd=d, capture_output=True, text=True, timeout=300, env=env)
            print("returncode", p.returncode, hex(p.returncode & 0xFFFFFFFF))
            print("stdout:", p.stdout[-3000:])
            print("stderr:", p.stderr[-3000:])
        except subprocess.TimeoutExpired:
            print("timeout")
        for f in sorted(d.iterdir()):
            print("file", f.name, f.stat().st_size if f.is_file() else "dir")
            if f.name.upper().startswith(("PRINT", "ERRFILE", "ERRPTS")):
                print(f"--- {f.name} ({f.stat().st_size} B)")
                print(f.read_text(errors="replace", encoding="utf-8")[-4000:])
