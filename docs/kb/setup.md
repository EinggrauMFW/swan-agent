---
workflow: setup
title: Machine setup and SWAN installation
skills: [swan-wave-model]
modules: [src/swanagent/setup.py, src/swanagent/doctor.py, src/swanagent/paths.py]
scripts: [scripts/setup.py, scripts/build_swan.sh]
tests: [tests/test_setup.py, tests/test_local.py]
related: [swan-runs, validation]
verified: 2026-12-12 f204832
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
- `python -m swanagent doctor [--fix-dlls] [--threads N]`: checks `swan.exe`, optionally copies MSYS2 runtime DLLs on Windows, and runs `doctor.TEST_REQUEST`.
- `scripts/build_swan.sh <swan4151.tar.gz> [ser|omp|mpi] [prefix]`: builds SWAN from the official source tarball and installs `swan.exe` (and `swanrun` if present) into `<prefix>/bin` (default `${SWANAGENT_HOME:-~/.local/share/swanagent}/bin`).

Environment variables (`src/swanagent/paths.py`):
- `SWAN_EXE`: explicit path to `swan.exe` (highest priority).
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
   - On macOS, official prebuilt binaries link Homebrew's `libgfortran`/`libgomp`; `setup` offers `brew install gcc`. On Linux, it reports missing `libgfortran5`/`libgomp1`.
4. **CDS key check (`setup.check_cds`).** Rejects legacy `UID:KEY` tokens (pre-Sept 2024 CDS format). Calls `ecmwf.datastores.Client(..., timeout=30, maximum_tries=2, retry_after=5)` (overriding the client's default 500 retries 2 min apart) to verify authentication and confirm `licence-to-use-copernicus-products` is accepted.
5. **Smoke test and analytical shoaling check (`doctor.doctor`, `setup.run_shoaling`).**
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

## Data sources and access

- **Official SWAN 41.51 binaries and source:** `https://swanmodel.sourceforge.io/download/zip/<file>` (primary, tried first in `SF_URLS`; other SourceForge paths returned 404 for `swan4151.tar.gz`). Anonymous HTTPS download; SWAN is GPL software by TU Delft. Source tarball `swan4151.tar.gz` SHA-256 starts `325c229f`.
- **MSYS2 Windows runtime DLLs:** `https://repo.msys2.org/mingw/ucrt64/` (`mingw-w64-ucrt-x86_64-*` `.pkg.tar.zst` packages). Anonymous HTTPS.
- **conda-forge:** `conda install -y -c conda-forge swan` (Linux `linux-64`, `linux-aarch64`, and Intel macOS `osx-64` only; no Windows or Apple Silicon package).
- **Copernicus CDS:** `https://cds.climate.copernicus.eu/api`. Requires a free Personal Access Token (`~/.cdsapirc` or `CDSAPI_KEY`) and accepted `licence-to-use-copernicus-products`. Only needed for ERA5 2D spectra and GTSM reanalysis.

## SWAN quirks and workarounds

- **Windows installer omits MinGW runtime DLLs:** The official `SWAN-41.51-Windows.exe` links `libgfortran-5`, `libgomp-1`, and `libwinpthread-1` without bundling them, exiting with `0xC0000135` (or `0xC0000139` if an incompatible `libgfortran` is on `PATH`). `doctor.fix_dlls()` downloads the `ucrt64` DLLs next to `swan.exe`; `doctor.starts()` strips `PATH` to Windows system folders so the check is reliable. Guarded by `tests/test_setup.py` and `tests/test_local.py`.
- **macOS prebuilt binaries require Homebrew `gcc`:** Official macOS tarballs link `libgfortran` from `/opt/homebrew/opt/gcc/...` (Apple Silicon) or `/usr/local/...` (Intel). `setup` detects `Library not loaded` and offers `brew install gcc`.
- **GitHub `actions/checkout` fails on SHA-256 git repositories:** CI workflows fetch by hand; local users should clone with plain `git`.

## Checks and validation

- Offline unit tests: `tests/test_setup.py` and `tests/test_local.py` (installer argument detection, tarball unpacking, DLL index parsing, CDS key validation, `paths.swan_exe` precedence).
- Live setup verification: `swanagent setup` runs `doctor` (2-second sloping-beach smoke test) and A21 shoaling vs linear theory (0.07% max error measured on SWAN 41.51; A21 `.ana` agrees with linear theory within 0.1%).
- CI: `.github/workflows/setup.yml` exercises setup on clean Windows, Linux, and macOS runners whenever setup code changes.

## Limitations and open issues

- Installing DLLs into `%ProgramFiles%\swan` on Windows requires an administrator shell; prefer the default per-user `%LOCALAPPDATA%\Programs\swan` install.
- No official prebuilt SWAN 41.51 binary exists for Linux ARM64 or Windows ARM64 (`official_build()` returns `None`; use `--swan-from conda` on Linux ARM64 or build from source).
- Heuristic timeouts (30 s CDS check, 300 s doctor, 600 s shoaling) and 2% shoaling tolerance are project choices, not published standards.
- Optional `landcover` extra (for Overture Maps mangrove polygons) is not part of `BASE_EXTRAS` in `scripts/setup.py`; install separately when needed.

## Lessons from sites

None known.

## Decisions

- **2026-12-09 (Claude / Faris):** Added one-command `swanagent setup` and `scripts/setup.py` with interactive confirmation (non-interactive shells require `--yes`), hidden-input `--cds-key`, and a self-contained A21 shoaling check so new users do not need `SWAN_REPO` to verify their build.
- **2026-12-09 (Claude):** Restricted `ecmwf.datastores.Client` in `check_cds` to `maximum_tries=2, retry_after=5` because the library's default retries 500 times at 2-minute intervals on network errors.

## References

- [@swanteam2024manual]
