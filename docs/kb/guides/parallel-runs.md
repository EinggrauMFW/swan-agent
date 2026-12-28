# Parallel runs: OpenMP, MPI, clusters and many servers

How to make SWAN runs faster with swan-agent: more threads on one machine (OpenMP), more
processes on one or several machines (MPI), or many separate runs spread over several servers
(`batch --shard`). The code is in `src/swan_runner/__init__.py` (`run_swan`, `mpi=`),
`src/swanagent/mpi_setup.py` (`setup --mpi`), `src/swanagent/batch.py` (`--shard`) and
`scripts/build_swan.sh` (`mpi` mode). Method details are in [SWAN runs](../swan-runs.md) and
[Machine setup](../setup.md).

## Which one to use

| Situation | Use | Command |
|---|---|---|
| One machine, normal run | OpenMP (the official build) | `--threads N` (default: all cores) |
| One machine, big grid or long time-varying run | MPI | `--mpi N` |
| One run over several machines (cluster with a fast network) | MPI + host file | `--mpi N --machinefile hosts` |
| Many independent runs (design storms, months, sweeps) | `batch`, one share per server | `batch LIST --shard K/N` |
| Unstructured mesh | MPI with a Metis build, or OpenMP | `--mpi N` |

OpenMP needs nothing extra and is the default. MPI needs a SWAN executable built with MPI;
none of the official SWAN 41.51 downloads is (the Windows installer, Linux and macOS
tarballs are serial/OpenMP), so `swanagent setup --mpi` builds one from the source tarball.

Measured on a 4-core cloud machine, `examples/storm_nested.yaml` (12-hour storm, coarse
40 x 20 grid plus a 40 x 40 nest, time-varying): serial 105 s, OpenMP 4 threads 32 s,
MPI 2 processes 62 s, MPI 4 processes 36 s. Tables and maps of the MPI runs were identical
to the serial run to every printed digit. On one machine of this size OpenMP and MPI are about
as fast. MPI pays off on bigger grids, on machines with many cores (OpenMP gains less beyond
roughly 8 to 16 threads) and across machines. Check this on your own grid: run the same
request with `--threads 32` and with `--mpi 32` and compare the times in `outcome.json`
(`run.elapsed_s`).

## Setting up MPI

`python -m swanagent setup --mpi --yes` downloads `swan4151.tar.gz` from SourceForge (or
takes `--swan-from PATH/swan4151.tar.gz`), builds it with `scripts/build_swan.sh SRC mpi
$SWANAGENT_HOME/mpi` and runs SWAN test A21 (shoaling) on 2 processes against linear theory.
The MPI build goes to `$SWANAGENT_HOME/mpi/bin/swan.exe` (default
`~/.local/share/swanagent/mpi/bin/swan.exe`). The normal `swan.exe` stays the default for runs
without `--mpi`. `SWAN_MPI_EXE` points at another MPI build.

What each system needs first (setup says which piece is missing):

- **Linux** (Ubuntu/Debian): `sudo apt install gfortran make perl openmpi-bin libopenmpi-dev
  libmetis-dev`. Fedora/RHEL: `sudo dnf install gcc-gfortran make perl openmpi-devel
  metis-devel`, then `module load mpi`. MPICH works too. On an HPC cluster, load the site's
  compiler and MPI modules instead (`module load gcc openmpi`); build with the cluster's own MPI,
  not a packaged one, so that its fast network is used.
- **macOS**: `brew install gcc open-mpi metis` on Apple Silicon. On Intel Macs Homebrew compiles
  gcc for hours; use the conda-forge SWAN, which is an MPI build (without Metis): `conda create -n
  swan-mpi -c conda-forge swan`, then set `SWAN_MPI_EXE` and `SWAN_MPIEXEC` to `bin/swan.exe` and
  `bin/mpiexec` of that environment.
- **Windows**: install MSYS2 (https://www.msys2.org, `C:\msys64`, or set `MSYS2_ROOT`). Setup
  installs the packages with pacman (`make perl mingw-w64-ucrt-x86_64-gcc-fortran
  mingw-w64-ucrt-x86_64-msmpi`, add `mingw-w64-ucrt-x86_64-metis` for meshes) and the
  Microsoft MPI runtime (`msmpisetup.exe` from github.com/microsoft/Microsoft-MPI, needs an
  administrator). The MSYS2 DLLs the build loads (gfortran runtime, Metis) are copied next to
  it; `msmpi.dll` comes from the runtime. SWAN's own Makefile does not know MSYS2, so `build_swan.sh` writes `macros.inc`
  itself (gfortran, MSYS2's `mpi.mod`, `-lmsmpifec -lmsmpi`).

`python -m swanagent doctor --mpi 2` re-checks later: it names the MPI build and the
launcher and runs the doctor test case on 2 processes.

## Running

Every command that runs SWAN takes `--mpi N` (`request`, `run`, `swn`, `bench`, `batch`,
`sweep`, `doctor`). It sets `SWAN_MPI=N` for the whole command, so nested grids, spin-ups and
batch workers all use it. In Python: `run_request(req, out, mpi=N)` or
`swan_runner.run_swan(swn, mpi=N)`.

- The launcher is `mpiexec`/`mpirun` on PATH, else MS-MPI or Intel MPI in their default
  folders on Windows, or `--mpiexec PATH` / `SWAN_MPIEXEC`. swan-agent runs
  `mpiexec -n N swan.exe` like SWAN's own `swanrun -mpi N` and `swanrun.bat name N`.
  With Open MPI it adds `--oversubscribe` when N is more than the cores, and allows root in
  containers.
- Each MPI process runs one thread (`OMP_NUM_THREADS=1`) unless `--threads` is given.
- SWAN writes one print file per process: `<name>.prt` is process 1 (the master), the others
  are `<name>.prt-002`, `<name>.prt-003`, ... (and `<name>.erf-00k`, `<name>.erp-00k`).
  Errors and warnings are read from all of them. Tables, spectra, maps and nest boundaries
  are gathered by SWAN into the usual single files, so plots, checks and results work as
  before. `outcome.json` records `run.mpi` and `run.exe`.
- If the executable is not an MPI build (SWAN then writes one `PRINT` instead of
  `PRINT-001..`), the run fails with a message saying so instead of running N copies.

## SWAN limits under MPI (and what swan-agent does)

From the SWAN 41.51 user and implementation manuals:

- **Wave set-up (`SETUP`)** is not supported in parallel runs. A run whose `.swn` has `SETUP`
  runs as 1 process with a warning in the report. The manual says the same for OpenMP, but
  four set-up cases gave identical results on 1 to 8 threads, so OpenMP runs keep their threads
  and the report says so ([coastal structures](../coastal-structures.md); rerun the check with
  `scripts/check_setup_openmp.py`). Use `--threads 1` to stay within the manual.
- **Unstructured meshes** need SWAN built with Metis (41.45A and later split the mesh
  themselves; ADCIRC's `adcprep` is no longer needed). `build_swan.sh` links Metis when it finds
  `metis.h` (32-bit Metis, as packaged). Without Metis an MPI run on a mesh stops with a clear
  message; use `--threads` instead. On a mesh, `BOUNDSPEC SEGMENT` and `VARIABLE` are not
  supported in parallel: such runs fall back to 1 process with a warning.
  On coarse meshes (a few hundred vertices) Metis can cut a part that touches itself at one
  vertex; SWAN then stops with `SwanBpntlist: list of boundary vertices could not be
  completed`. Found in CI on Windows with a 261-vertex mesh (Linux split it cleanly); the run
  report says so. Use another process count, a finer mesh or `--threads`.
- **Hot files**: an MPI run writes one per process (`NAME-001`, `NAME-002`, ...). The mesh
  spin-up of a time-varying run (`spinup/`) does this, and the main run then reads them with
  `INITIAL HOTSTART MULTIPLE` on the same number of processes. To restart on another number of
  processes, join them into one file with SWAN's `hcat.exe` (built and installed next to the
  MPI `swan.exe`).
- **Load balance**: SWAN splits a regular grid into strips of equal size. The manual asks
  for a bottom exception value on land (`INPGRID BOTTOM ... EXCEPTION`) so that land cells are
  left out of the split. swan-agent requests do not write one yet (open item in
  `docs/notes.md`), so on a grid that is mostly land some processes have little to do; a grid
  that is mostly water is not affected.

## One run over several machines

Give the machines in an MPI host file, one per line with the number of processes to start
there (Open MPI and MPICH: `node1 slots=16` or `node1:16`; MS-MPI: `node1 16`):

    python -m swanagent request big.yaml -o runs/big --mpi 64 --machinefile hosts.txt

All machines need the same MPI build of SWAN at the same path and the run folder on a shared
disk (NFS), with password-less SSH between them (the usual cluster setup). On a cluster with a
scheduler, start swan-agent inside the job script (Slurm: `#SBATCH --ntasks=64`, then
`--mpi $SLURM_NTASKS`; Open MPI picks the hosts up from Slurm, so no host file is needed).
Plain cloud servers without a fast private network gain little from this: run separate cases
on separate servers instead.

## Many runs over several servers

`batch` already skips finished, unchanged requests (see `docs/usage.md`). With `--shard K/N` server K of N runs requests K,
K+N, K+2N, ... of the same list, so N servers share the work without talking to each other:

    # on server 1 of 3          # on server 2 of 3          # on server 3 of 3
    swanagent batch storms.txt -o runs/storms --shard 1/3   (2/3, 3/3)

Each server writes `batch-K-of-N.log` and `.pid`. With a shared disk all results land in one
`runs/storms`; without one, copy the run folders together afterwards (each request has its
own folder, so nothing clashes). The completion record names data files by absolute
path, so a case copied from a server with other paths reruns once on the next resume. `--mpi P` and `--jobs J` combine: each server then uses
J x P processes.
