# Install

[Back to the README](../README.md)

Everything runs on your own computer (Windows, Linux or macOS): SWAN, data downloads,
figures and long jobs. Needs Python 3.10+ and git. One command after the clone sets up the rest:

```bash
git clone https://github.com/EinggrauMFW/swan-agent && cd swan-agent
python -m venv .venv               # optional but recommended: keeps the packages separate
#   then activate it: .venv\Scripts\activate (Windows) or source .venv/bin/activate (Linux/macOS)
python scripts/setup.py            # python3 on Linux/macOS; add --spectra for the CDS packages
```

Then try the demo, a 4 km sloping beach with a 2 m swell (about 10 seconds):

```bash
python -m swanagent request examples/sloping_beach.yaml -o runs/beach
```

It prints `PASS`, Hs, period and direction at three points and along a transect, the
assumptions it made, and draws five figures in `runs/beach/figures/`.

It pip-installs the package with its extras, then runs `python -m swanagent setup`, which

1. downloads and installs the official SWAN 41.51 build for your system when no working SWAN
   is found (asks first; `--yes` skips the question): the Windows installer
   (`SWAN-41.51-Windows.exe`, then the gfortran/OpenMP runtime DLLs it lacks, from MSYS2),
   or the prebuilt Linux x86-64 / macOS Intel / macOS Apple Silicon tarball, unpacked to
   `~/.local/share/swanagent` (where swanagent looks). macOS also needs the gfortran runtime:
   on Apple Silicon setup adds it with `brew install gcc`, on Intel Macs it copies four
   libraries next to `swan.exe` (see [Intel Macs](#intel-macs));
2. runs a 2-second test case and a small benchmark with a known answer (SWAN test A21:
   shoaling on a slope, Hs against linear wave theory, a few seconds);
3. checks your Copernicus CDS key if you have one (`~/.cdsapirc` or `CDSAPI_KEY`): that
   the CDS accepts it and that the ERA5 licence is accepted. The key is never printed or
   copied. Only ERA5 2D spectra and GTSM surge need it.

To add your key: make a free account at the [CDS](https://cds.climate.copernicus.eu),
copy the Personal Access Token from your profile page, accept the ERA5 licence once (the
Download tab of the ERA5 dataset page), then in your own terminal

```bash
python -m swanagent setup --cds-key      # asks for the token with hidden typing, writes ~/.cdsapirc, tests it
```

or write `~/.cdsapirc` (`%USERPROFILE%\.cdsapirc` on Windows) yourself with the two lines
`url: https://cds.climate.copernicus.eu/api` and `key: <your token>`, or set `CDSAPI_KEY`.

It ends with an OK / MISSING / FAIL line per step and what to do about each. Run it again any
time; it changes nothing that already works. Other forms:

```bash
python -m swanagent setup --check                  # report only, install and run nothing
python -m swanagent setup --swan-from FILE         # offline: a SWAN installer or tarball you downloaded
                                                   # (swan4151.tar.gz source is built with build_swan.sh)
python -m swanagent setup --swan-from conda        # conda-forge swan (Linux, Intel macOS)
SWAN_REPO=... python -m swanagent setup --bench full   # also the 12 SWAN test-bench runs (~8 min)
python -m swanagent doctor        # later: finds SWAN, runs the 2-second test case
```

Optional: `swanagent convert` (NetCDF, GeoTIFF, GeoPackage and Excel files of a run) needs a few
more packages. All have ready-made builds for Windows, Linux and macOS:

```bash
pip install "swan-agent[convert]"      # in a clone: pip install -e ".[convert]"
```

`python -m swanagent` works everywhere; the plain `swanagent` command needs pip's script
folder on `PATH`, which the Microsoft Store Python on Windows does not set up.

## SWAN itself

SWAN is not bundled; `swanagent setup` gets it from the [SWAN download page](https://swanmodel.sourceforge.io/download/download.htm)
for you. By hand:

- **Windows:** run the installer `SWAN-41.51-Windows.exe`. It installs an OpenMP `swan.exe`
  to `%LOCALAPPDATA%\Programs\swan` (where swanagent looks) but not the gfortran runtime DLLs
  it needs, so it stops at once with status 0xC0000135. `python -m swanagent doctor --fix-dlls`
  downloads the MSYS2 ucrt64 runtime packages (libgfortran, libgomp, libwinpthread and their
  dependencies, a few MB from [repo.msys2.org](https://repo.msys2.org/mingw/ucrt64/)) and
  copies their DLLs next to `swan.exe`. A `swan.exe` under Program Files needs an
  administrator shell for that.
- **Linux / macOS:** `swanagent setup` unpacks the official prebuilt tarball (Linux x86-64,
  macOS Intel or Apple Silicon). On other systems, or to build it yourself, build from the
  source `swan4151.tar.gz` with `gfortran`, `make` and `perl` (`apt install gfortran make
  perl`, or `brew install gcc` on Apple Silicon):

  ```bash
  scripts/build_swan.sh swan4151.tar.gz omp      # OpenMP; no 2nd argument = serial, 'mpi' = MPI
  ```

  This installs `swan.exe` to `~/.local/share/swanagent/bin/` (or `$SWANAGENT_HOME/bin`).
  The runtime libraries come with gfortran.
- Anywhere: a `swan.exe` on your `PATH`, or `SWAN_EXE=/path/to/swan.exe`.

### Intel Macs

The official Intel build of SWAN was compiled with gfortran 12.1 and does not start without that
compiler's runtime libraries (`Library not loaded: @rpath/libgfortran.5.dylib`). `python
scripts/setup.py --yes` downloads the matching
[gfortran 12.1 installer](https://github.com/fxcoudert/gfortran-for-macOS/releases/tag/12.1-monterey)
(189 MB, checked by SHA-256), copies `libgfortran`, `libgomp`, `libgcc_s` and `libquadmath` next to
`swan.exe` and deletes the download. It installs nothing system-wide and needs no administrator.

Do not run `brew install gcc` for this: Homebrew has no prebuilt gcc for Intel Macs any more, so it
compiles gcc for about two hours, and `swan.exe` does not look in Homebrew's folder anyway.

If the download is blocked, use the conda-forge build (needs conda or mamba):

```bash
conda create -n swan -c conda-forge swan
conda activate swan          # then run python -m swanagent from this shell, or set SWAN_EXE
```

It is an MPI build without OpenMP: `--threads` has no effect and a normal run uses one core.
Use `--mpi N` for more; the environment brings its own `mpiexec`.

Tested with SWAN 41.51AB built with gfortran 13 on Ubuntu 24.04, and with the official
Windows installer plus the MSYS2 gcc 16 runtime on Windows 11.

OpenMP uses every core by default; `--threads N` on `request`, `run`, `swn`, `batch` and
`doctor` sets the number.

**MPI** (big grids, many-core servers, clusters): `python -m swanagent setup --mpi --yes`
builds SWAN with MPI (none of the official downloads is) into
`~/.local/share/swanagent/mpi/bin/`, linked with Metis when found so unstructured meshes run in
parallel too, and tests it on 2 processes. Needs gfortran and Open MPI or MPICH on Linux
(`sudo apt install gfortran make perl openmpi-bin libopenmpi-dev libmetis-dev`), `brew install
gcc open-mpi metis` on macOS (Apple Silicon; Intel Macs use the conda-forge build above), MSYS2 + Microsoft MPI on Windows (setup installs the packages).
Then add `--mpi N` to any run command (`--machinefile HOSTS` for several machines). Many
separate runs over several servers: `swanagent batch LIST -o OUT --shard K/N` on server K.
See [kb/guides/parallel-runs.md](kb/guides/parallel-runs.md).
