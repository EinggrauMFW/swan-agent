---
workflow: setup
title: Machine setup and SWAN installation
skills: [swan-wave-model]
modules: [src/swanagent/setup.py, src/swanagent/mpi_setup.py, src/swanagent/doctor.py, src/swanagent/paths.py, src/swanagent/console.py]
scripts: [scripts/setup.py, scripts/build_swan.sh]
tests: [tests/test_setup.py, tests/test_local.py, tests/test_mpi.py]
related: [swan-runs, validation]
verified: 2026-12-25 Intel macOS runtime libraries
---

# Machine setup and SWAN installation

Installs `swan-agent` and SWAN 41.51 on a local Windows, Linux, or macOS machine, repairs missing Windows MinGW runtime DLLs, checks optional Python extras and Copernicus CDS credentials, and verifies the installation with a 2-second test run and an analytical shoaling benchmark. Use this page when preparing a new machine or diagnosing why `swan.exe` will not start; use [`swan-runs.md`](swan-runs.md) for running models and [`validation.md`](validation.md) for the full 12-run SWAN test bench.

## Scope

Answers:
- How do I install `swan-agent` and SWAN 41.51 on Windows, Linux, or macOS?
- Where does `swan-agent` look for the SWAN executable and test-bench tarballs?
- Why does `swan.exe` exit immediately on Windows with `0xC0000135` / `0xC0000139` / `0xC000007B`, and how do I fix it?
- How do I configure and test a Copernicus CDS API key (`~/.cdsapirc` or `CDSAPI_KEY`) safely?
- How do I build SWAN 41.51 from source or install it offline / via conda-forge?

Does not cover:
- Running site models or batch jobs (use [`swan-runs.md`](swan-runs.md) and [`../site-runs.md`](../site-runs.md)).
- Full 12-case SWAN test-bench validation and satellite altimetry checks (use [`validation.md`](validation.md)).
- CDS queue limits and ERA5/GTSM downloads (use [`forcing.md`](forcing.md) and [`water-levels.md`](water-levels.md)).

## Inputs and outputs

CLI entry points (see [`../cheatsheet.md`](../cheatsheet.md)):
- `python scripts/setup.py [--yes] [--spectra] [--mesh] [--no-pip] [--check] [--swan-from FILE|conda] [--bench full]`: installs the package with `BASE_EXTRAS` (`plot,era5,tide,validate,extremes,test`, plus `spectra` with `--spectra` and `mesh` with `--mesh`; `mesh` is optional because `triangle` has no Intel macOS wheel), then calls `python -m swanagent setup`. Requires Python >= 3.10.
- `python -m swanagent setup [--yes] [--check] [--swan-from FILE|conda] [--cds-key] [--bench small|full] [--threads N]`: runs the 5-step check/install sequence. Without a TTY (e.g. an assistant shell), nothing is installed unless `--yes` is passed.
- `python -m swanagent doctor [--fix-dlls] [--threads N] [--mpi N]`: checks `swan.exe`, optionally copies MSYS2 runtime DLLs on Windows, runs `doctor.TEST_REQUEST` (on N MPI processes with `--mpi`), and reports the MPI build and launcher (`doctor.mpi_status`).
- `python -m swanagent setup --mpi [--yes] [--swan-from swan4151.tar.gz]`: after the normal steps, builds SWAN with MPI (and Metis when found) into `$SWANAGENT_HOME/mpi/bin/swan.exe` and runs the shoaling benchmark on 2 MPI processes (`mpi_setup.setup_mpi`). See [Parallel runs](guides/parallel-runs.md).
- `scripts/build_swan.sh <swan4151.tar.gz> [ser|omp|mpi] [prefix]`: builds SWAN from the official source tarball and installs `swan.exe` (and `swanrun` if present) into `<prefix>/bin` (default `${SWANAGENT_HOME:-~/.local/share/swanagent}/bin`).

Environment variables (`src/swanagent/paths.py`):
- `SWAN_EXE`: explicit path to `swan.exe` (highest priority).
- `SWAN_MPI_EXE`: an MPI build of SWAN (else `$SWANAGENT_HOME/mpi/bin/swan.exe`); `SWAN_MPIEXEC`: the MPI launcher (else `mpiexec`/`mpirun` on PATH, MS-MPI, Intel MPI); `SWAN_MPI`: default number of MPI processes; `SWAN_MACHINEFILE`: MPI host file. `MSYS2_ROOT`: MSYS2 folder on Windows (default `C:\msys64`).
- `SWANAGENT_HOME`: install prefix (default `~/.local/share/swanagent`).
- `SWANAGENT_CACHE`: unpacked benchmark reference cache (default `~/.cache/swanagent`).
- `SWAN_REPO`: folder holding SWAN test-case tarballs (`refrac.tar.gz`, `shoal.tar.gz`, etc.) for `--bench full`.
- `CDSAPI_KEY` / `CDSAPI_URL` / `CDSAPI_RC`: Copernicus CDS credentials (`CDSAPI_KEY` overrides `~/.cdsapirc`).

Outputs:
- Status lines (`OK`, `MISSING`, `FAIL`, `INFO`) for each step, returning exit code `0` when SWAN runs and the benchmark passes (missing optional Python extras or CDS key do not fail the exit code unless SWAN itself fails).
- `setup --cds-key` writes `~/.cdsapirc` (mode `0600` on POSIX) using hidden terminal input (`getpass.getpass`); the token is never accepted as a CLI argument, printed, or stored in the repo.

## Method

1. **Executable discovery (`paths.swan_exe`).** Checks in order: (a) `$SWAN_EXE` (must exist and be executable), (b) `swan.exe` or `swan` on `PATH`, (c) `$SWANAGENT_HOME/bin/swan.exe`, (d) Windows installer defaults `%LOCALAPPDATA%\Programs\swan\swan.exe` and `%ProgramFiles%\swan\swan.exe`.
2. **SWAN installation (`setup.install_swan`).**
   - Default: selects `official_build()` (`SWAN-41.51-Windows.exe` on Windows x86-64, `SWAN-41.51-Linux.tar.gz` on Linux x86-64, `SWAN-41.51-macOS-Silicon.tar.gz` on macOS arm64, `SWAN-41.51-macOS.tar.gz` on Intel macOS) and downloads from `SF_URLS` into `$SWANAGENT_HOME/downloads/`.
   - `file_kind()` inspects magic bytes (`MZ` = Windows installer, `\x1f\x8b` = gzip tarball, `<html`/`<!doctype` = error page rejected).
   - Windows installers are run silently when recognized: `/S` for NSIS/Nullsoft, `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CURRENTUSER` for Inno Setup (accepting exit codes `0` and `3010`).
   - Prebuilt tarballs unpack into `$SWANAGENT_HOME/<name>` and link/copy the binary to `$SWANAGENT_HOME/bin/swan.exe`.
   - Source tarballs (detected by `swanmain.ftn` inside the archive) invoke `scripts/build_swan.sh <tarball> omp`, which uses CMake + Ninja if `CMakeLists.txt` is present or `make config; make <mode>` otherwise [@swanteam2024manual].
   - `--swan-from conda` runs `mamba`/`conda install -y -c conda-forge swan` (Linux x86-64/aarch64 and Intel macOS only).
3. **Runtime library repair (`doctor.starts`, `doctor.fix_dlls`, `setup.start_error`).**
   - On Windows, `starts()` runs `swan.exe` in an empty temporary folder with `PATH` restricted to `<exe.parent>;%SystemRoot%;%SystemRoot%\System32` so accidental DLLs elsewhere on `PATH` do not mask missing libraries. Exit codes `0xC0000135` (missing DLL), `0xC0000139` (wrong version / entry point not found), or `0xC000007B` (wrong architecture) trigger `fix_dlls()`, which downloads `gcc-libgfortran`, `libgomp`, `libwinpthread` and their transitive `.PKGINFO` dependencies from MSYS2 `ucrt64`, extracts `.pkg.tar.zst` via `tar` (or `zstandard`), and copies `ucrt64/bin/*.dll` next to `swan.exe`.
   - On Apple Silicon, the official binary links Homebrew's `libgfortran`/`libgomp`; `setup` offers `brew install gcc`. On Intel Macs (`intel_mac()`) it never calls Homebrew: `fix_dylibs()` downloads the gfortran 12.1 installer image (`GFORTRAN_DMG`, checked against `GFORTRAN_DMG_SHA256`), unpacks it in a temporary folder with `hdiutil` and `pkgutil --expand-full`, and copies `GFORTRAN_DYLIBS` next to the real `swan.exe`. On Linux, it reports missing `libgfortran5`/`libgomp1`.
4. **CDS key check (`setup.check_cds`).** Rejects legacy `UID:KEY` tokens (pre-Sept 2024 CDS format). Calls `ecmwf.datastores.Client(..., timeout=30, maximum_tries=2, retry_after=5)` (overriding the client's default 500 retries 2 min apart) to verify authentication and confirm `licence-to-use-copernicus-products` is accepted.
5. **MPI build (`mpi_setup.setup_mpi`, only with `--mpi`).** No official SWAN 41.51 download is built with MPI (the Windows `swan.exe` imports `libgomp-1.dll` but no MPI library), so the source tarball `swan4151.tar.gz` is downloaded from `SF_URLS` (or `--swan-from`) and built with `build_swan.sh SRC mpi $SWANAGENT_HOME/mpi` (SWAN implementation manual 41.51, sections 3.2.4-3.2.5, `SWAN-Repo/swanimp.pdf`). Linux/macOS need gfortran, make, perl and an MPI Fortran wrapper (`mpifort`/`mpif90`, Open MPI or MPICH); the Makefile route (`make config; make mpi`) is used and `METISROOT` is filled in when `metis.h` (32-bit) is found, so MPI also works on unstructured meshes. Windows uses MSYS2 UCRT64 (pacman packages `make perl gcc-fortran msmpi [metis]`, installed by setup when MSYS2 is present) plus the Microsoft MPI runtime (`msmpisetup.exe -unattend`, Microsoft's GitHub release v10.1.1); `platform.pl` does not recognise MSYS2's `uname`, so the script writes `macros.inc` (gfortran, `-I$MINGW_PREFIX/include` for MSYS2's prebuilt `mpi.mod`, `-lmsmpifec -lmsmpi`, `-fno-range-check`; `libmsmpifec` holds the gfortran-layout MPI sentinels and the replacement routines such as `mpi_allreduce_`, without it the link fails) and copies the UCRT64 DLLs the build loads (from `ldd`) next to it; MS-MPI has only an import library, so a static link fails. Then `run_shoaling(mpi=2)`. `swan_runner.mpi_build_kind` tells MPI and Metis builds apart by the library names or symbols in the executable.
6. **Smoke test and analytical shoaling check (`doctor.doctor`, `setup.run_shoaling`).**
   - `doctor` runs `TEST_REQUEST` (2 km x 1 km sloping beach, 20 m to 2 m, $H_s = 1.5\ \text{m}$, $T_p = 9\ \text{s}$).
   - `run_shoaling` runs SWAN test A21 (`a21sho01.yaml`, 10 s swell shoaling on a 20 m to 0 m slope, no dissipation) [@swanteam2024manual] and compares $H_s$ for $d \ge 0.5\ \text{m}$ and $\text{DIST} \le 3800\ \text{m}$ against linear wave theory $H_s / H_{s0} = \sqrt{c_{g0} / c_g}$ (tolerance 2%).

## Parameters and defaults

| Parameter | Value | Code | Source | Status |
|---|---|---|---|---|
| Target SWAN version | v41.51 | `swanagent.setup.VERSION` | `swanteam2024manual` | published |
| Shoaling benchmark tolerance | 0.02 | - | this project | heuristic |
| Shoaling benchmark initial depth (m) | 20.0 | - | `swanteam2024manual` | published |
| Shoaling benchmark period (s) | 10.0 | - | `swanteam2024manual` | published |
| CDS client timeout (s) | 30 | - | this project | heuristic |
| CDS client max retries | 2 | - | this project | heuristic |
| Doctor test run timeout (s) | 300 | - | this project | heuristic |
| Shoaling benchmark timeout (s) | 600 | - | this project | heuristic |
| MPI benchmark processes | 2 | - | this project | heuristic |
| MS-MPI runtime version | 10.1.1 | - | this project | heuristic |

## Data sources and access

- **Official SWAN 41.51 binaries and source:** `https://swanmodel.sourceforge.io/download/zip/<file>` (primary, tried first in `SF_URLS`; other SourceForge paths returned 404 for `swan4151.tar.gz`). Anonymous HTTPS download; SWAN is GPL software by TU Delft. Source tarball `swan4151.tar.gz` SHA-256 starts `325c229f`.
- **MSYS2 Windows runtime DLLs:** `https://repo.msys2.org/mingw/ucrt64/` (`mingw-w64-ucrt-x86_64-*` `.pkg.tar.zst` packages). Anonymous HTTPS.
- **conda-forge:** `conda install -y -c conda-forge swan` (Linux `linux-64`, `linux-aarch64`, and Intel macOS `osx-64` only; no Windows or Apple Silicon package).
- **gfortran 12.1 for Intel macOS:** `gfortran-Intel-12.1-Monterey.dmg` (189 MB) from the GitHub releases of `fxcoudert/gfortran-for-macOS`. Anonymous HTTPS; deleted after the four libraries are copied.
- **Copernicus CDS:** `https://cds.climate.copernicus.eu/api`. Requires a free Personal Access Token (`~/.cdsapirc` or `CDSAPI_KEY`) and accepted `licence-to-use-copernicus-products`. Only needed for ERA5 2D spectra and GTSM reanalysis.

## SWAN quirks and workarounds

- **Windows installer omits MinGW runtime DLLs:** The official `SWAN-41.51-Windows.exe` links `libgfortran-5`, `libgomp-1`, and `libwinpthread-1` without bundling them, exiting with `0xC0000135` (or `0xC0000139` if an incompatible `libgfortran` is on `PATH`). `doctor.fix_dlls()` downloads the `ucrt64` DLLs next to `swan.exe`; `doctor.starts()` strips `PATH` to Windows system folders so the check is reliable. Guarded by `tests/test_setup.py` and `tests/test_local.py`.
- **Apple Silicon binary requires Homebrew `gcc`:** the official tarball links `libgfortran` from `/opt/homebrew/opt/gcc/...`. `setup` detects `Library not loaded` and offers `brew install gcc`.
- **Intel macOS binary requires the runtime of gfortran 12.1:** it loads `@rpath/libgfortran.5`, `libgomp.1`, `libgcc_s.1.1` and `libquadmath.0`, and its rpaths are `@loader_path` and `/usr/local/gfortran/lib/...`, not Homebrew's folder. Homebrew has no prebuilt gcc for Intel Macs any more (Tier 3), so `brew install gcc` compiled for two hours and SWAN still did not start. The conda-forge runtime does not fit either: its `libgomp.1.dylib` is LLVM's `libomp`, and SWAN stops with `Symbol not found: ___emutls_get_address`. The libraries of gfortran 12.1 refer to each other through `@rpath`, so copies next to `swan.exe` are enough.
- **conda-forge `swan` is an MPI build without OpenMP:** `--threads` has no effect and a run without `--mpi` uses one core.
- **No official MPI build; SWAN's Makefile does not know MSYS2:** every official 41.51 download is serial/OpenMP, so `setup --mpi` compiles one. `platform.pl` only recognises Windows through `uname` = `WindowsNT`/`MSWin32`/`CYGWIN` (Strawberry Perl + native gfortran) and dies under MSYS2 (`MINGW64_NT`/`UCRT64_NT`), so `build_swan.sh` writes `macros.inc` there itself. SWAN's own `-impi` switch (`MODULE MPI` around `mpif.h`) does not link against MSYS2's MS-MPI (the sentinels come out as `__imp___mpi_MOD_*`), so the script uses MSYS2's `mpi.mod` instead.
- **A serial build under `mpiexec` runs N independent copies** that all write `PRINT` and the same output files. `run_swan` checks the executable first (`mpi_build_kind`) and fails a run that wrote `PRINT` instead of `PRINT-001..`.
- **GitHub `actions/checkout` fails on SHA-256 git repositories:** CI workflows fetch by hand; local users should clone with plain `git`.

- **Windows console code pages:** when output goes to a pipe or file, Python on Windows writes with the ANSI code page (often cp1252), and one arrow or Greek letter in a printed table ends the command with `UnicodeEncodeError` after its files are written (Sumba, `design_waves.py metocean`). Every CLI (`swanagent`, `swanagent.fetch/numcheck/refcheck/tide`, `scripts/*` workflows) now calls `swanagent.console.safe_console()` first, which keeps the console encoding but replaces such characters, so `PYTHONUTF8` / `PYTHONIOENCODING` are no longer needed. Text files are read and written as UTF-8 regardless: every `open`, `read_text` and `write_text` names its encoding (`tests/test_text_encoding.py`); before 2026-12-22 the run files did not, and a point or site name outside the code page ("Đà Nẵng" on cp1252) stopped the run.

## Checks and validation

- Offline unit tests: `tests/test_setup.py` and `tests/test_local.py` (installer argument detection, tarball unpacking, DLL index parsing, CDS key validation, `paths.swan_exe` precedence).
- Live setup verification: `swanagent setup` runs `doctor` (2-second sloping-beach smoke test) and A21 shoaling vs linear theory (0.07% max error measured on SWAN 41.51; A21 `.ana` agrees with linear theory within 0.1%).
- CI: `.github/workflows/setup.yml` exercises setup on clean Windows, Linux, and macOS runners whenever setup code changes; `.github/workflows/mpi.yml` builds the MPI version (Linux Open MPI + Metis, macOS Homebrew Open MPI, Windows MSYS2 + MS-MPI) and runs the 2-process benchmark and `tests/test_mpi.py`.
- MPI (2026-12-16, 4-core Linux, Open MPI 4.1.6, gfortran 13): A21 shoaling on 2 processes identical to serial (0.07% vs linear theory); `examples/storm_nested.yaml` on 2 and 4 processes identical to serial in every table and map; A21 unstructured (`a21sho04`, Metis 5.1) on 3 processes identical to serial. `tests/test_mpi.py` covers the file handling with a fake launcher and runs live when an MPI build is found.

## Limitations and open issues

- Installing DLLs into `%ProgramFiles%\swan` on Windows requires an administrator shell; prefer the default per-user `%LOCALAPPDATA%\Programs\swan` install.
- No official prebuilt SWAN 41.51 binary exists for Linux ARM64 or Windows ARM64 (`official_build()` returns `None`; use `--swan-from conda` on Linux ARM64 or build from source).
- Heuristic timeouts (30 s CDS check, 300 s doctor, 600 s shoaling) and 2% shoaling tolerance are project choices, not published standards.
- The Windows MPI build path (MSYS2 + MS-MPI) is tested on GitHub's Windows runner only, not yet on a user PC. Intel MPI (`mpiifx`) builds are not scripted; build them by hand per the implementation manual and point `SWAN_MPI_EXE` at the result.
- Optional `landcover` extra (for Overture Maps mangrove polygons) is not part of `BASE_EXTRAS` in `scripts/setup.py`; install separately when needed.

## Lessons from sites

None known.

## Decisions

- **2026-12-09 (Claude / Faris):** Added one-command `swanagent setup` and `scripts/setup.py` with interactive confirmation (non-interactive shells require `--yes`), hidden-input `--cds-key`, and a self-contained A21 shoaling check so new users do not need `SWAN_REPO` to verify their build.
- **2026-12-09 (Claude):** Restricted `ecmwf.datastores.Client` in `check_cds` to `maximum_tries=2, retry_after=5` because the library's default retries 500 times at 2-minute intervals on network errors.

## References

- [@swanteam2024manual]
