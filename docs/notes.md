# Project notes

Project-wide decisions, cross-cutting open work, and the Claude/Antigravity handoff log.
Workflow-specific methods, SWAN 41.51 quirks, data sources, site results, and workflow open
issues live in the per-workflow knowledge base: [`docs/kb/README.md`](kb/README.md).

Other docs: [README](../README.md) (install, request format), [docs/kb/](kb/README.md)
(per-workflow knowledge base), [cheatsheet](cheatsheet.md) (every workflow),
[high-resolution-checklist](high-resolution-checklist.md) (fine-scale coastal & harbour QA
checklist), [site-runs](site-runs.md), and the assistant skills in
[.agents/skills/](../.agents/skills/).

## 1. Decisions

Project-wide decisions (workflow-specific decisions live in `## Decisions` on each page in
[`docs/kb/`](kb/README.md)):

| Decision | Why / consequence |
|---|---|
| The agent is used through an AI assistant (CLI + skill), not as a standalone API app. | All features are CLI commands plus a skill file; there is no server or web UI. |
| One set of skills for every assistant, in `.agents/skills/` (Dec 2026, when Antigravity was added next to Claude). | Antigravity reads `.agents/skills/` in the workspace; Claude and others get copies via `scripts/install_skills.py` (which also bundles each skill's `docs/kb/` pages into `kb/`). The former `skill/swan-wave-model/` (Claude) was merged into `.agents/skills/swan-wave-model/` so the two could not drift apart. |
| Everything runs on the user's own computer (Windows, Linux, macOS) by default. | Supersedes the earlier "long runs on GitHub Actions" choice. Code must stay portable: no user-specific paths, SWAN found via `SWAN_EXE`, `PATH`, `~/.local/share/swanagent/bin` or `%LOCALAPPDATA%\Programs\swan`. Long runs use `swanagent batch` (resumable). GitHub Actions (`site-run.yml`) is optional, only when asked. |
| Repository is public. Licence GPL-3.0-or-later (assumed to match SWAN's GPL; not yet confirmed by the owner). | No SWAN binary, source tarball, test-case tarballs or site data are committed. |
| CDS keys are never stored in the repo or in notes. | Users keep them in `~/.cdsapirc` or the `CDSAPI_KEY` environment variable (or a GitHub repo secret for Actions). |
| GitHub `actions/checkout` fails on this repository (SHA-256 git objects). | CI workflows fetch by hand; clone locally with plain `git`. |

## 2. SWAN 41.51 quirks and gotchas

Moved to `## SWAN quirks and workarounds` on each workflow page in [`docs/kb/`](kb/README.md)
(primarily [`swan-runs.md`](kb/swan-runs.md), [`vegetation-mud-ice.md`](kb/vegetation-mud-ice.md),
[`coastal-structures.md`](kb/coastal-structures.md), [`forcing.md`](kb/forcing.md),
[`water-levels.md`](kb/water-levels.md), [`validation.md`](kb/validation.md), and
[`setup.md`](kb/setup.md)).

## 3. Data sources and access limits

Moved to `## Data sources and access` on [`forcing.md`](kb/forcing.md),
[`water-levels.md`](kb/water-levels.md), [`validation.md`](kb/validation.md),
[`vegetation-mud-ice.md`](kb/vegetation-mud-ice.md), and
[`coastal-structures.md`](kb/coastal-structures.md).

## 4. Pelabuhan Ratu results and caveats

Moved to [`docs/kb/sites/pelabuhanratu.md`](kb/sites/pelabuhanratu.md) (and Demak to
[`docs/kb/sites/demak.md`](kb/sites/demak.md)).

## 5. Open work and known gaps

Workflow-specific open work lives under `## Limitations and open issues` on each page in
[`docs/kb/`](kb/README.md). Cross-cutting items:

- **Measured validation nearshore**: no in-situ wave buoy or tide gauge at the modelled sites
  yet; only offshore satellite altimetry is available.
- **Uncertainty outside the extreme-value bootstrap**: sensitivity to SWAN physics settings,
  bathymetry, and forcing is not yet propagated across workflows.
- **Climate scenarios**: sea-level rise allowances and CMIP6 wave-climate projections are not
  implemented.
- **MPI load balance on land-heavy grids**: requests write no bottom exception value, which
  the manual asks for in MPI runs so land is left out of the strip split
  (`docs/kb/guides/parallel-runs.md`).

When a workflow changes, update its page in [`docs/kb/`](kb/README.md) (enforced by
`scripts/check_kb_touch.py`) and add a handoff-log entry below.

## 6. Skill & agent handoff log (Claude <-> Antigravity)

Short dated log so Claude and Antigravity stay in sync across sessions.
`CLAUDE.md` imports `AGENTS.md` and links to this log.

- **2026-12-30 (Claude, issue 164)**: `validate --insitu` scores one output point, chosen by its
  request name with `--point` (required when there are several). It used to mix all points of the
  `PTS` table: redo earlier in-situ scores of such runs. Tp is now scored, UTC offsets in CSV times
  are converted, and unreadable times are an error. See `docs/kb/validation.md`.

- **2026-12-29 (Codex, #160)** added spectral WEC yield and SAM export. Use explicit
  exceedance keys for AEP. Transfers record state assignments and selected grids.
  SAM includes wet calm hours in the first standard bin. See `docs/kb/wave-energy.md`.

- **2026-12-29 (Codex, issue 159)** added `convert --to spectra` for point spectra on all grids.
  Check the manifest for Parseval error and notices about table Hsig. CSV defaults to each site's
  peak Hm0. Use `--spectra-all-times` for every record and `--spectra-csv-only` without netCDF4.
- **2026-12-28 (Claude, release v0.3.3, branch `release/v0.3.3`)**: version 0.3.3. The tag
  `v0.3.2` (0f82141) was made before PR 156, so that release and its Zenodo archive report 0.3.1.
  Same code otherwise. Make the tag only after the version PR is merged, on its merge commit.
- **2026-12-28 (Claude, release v0.3.2, branch `release/v0.3.2`)**: version 0.3.2 in
  `pyproject.toml`, `src/swanagent/__init__.py`, `CITATION.cff`; README lists v0.3.2. Ships PRs
  143-146 and 149-155. Results change for set-up runs (155) and sheltered wave energy points
  (152). Tag `v0.3.2` after merge and attach the seven skill zips.
- **2026-12-26 (Claude, branch `fix/energy-gaps-and-labels`)**: `render_report.py` has `--footer TEXT` (default unchanged,
  empty for none) and `--toc-after-title`.
- **2026-12-26 (Claude, branch `fix/energy-gaps-and-labels`)**: `energy.analyse` with `te` given no
  longer drops samples without `tp` from power, Hs, Te, annual, monthly and seasonal results; only
  the Hs-Tp table and mean Tp use fewer, counted in `n_without_tp`. `wave_energy.py maps` no longer
  crashes on an output point that is dry in every state (listed in `energy_maps.json` `dry_points`)
  and counts the dry hours of other points (`dropped_hours`). At a wet point, hours in which no waves
  reach it now count as zero power and Hs (`hours_without_waves`), not as dry: numbers of sheltered
  points are lower than before. Its `standards_meta` datum is now the
  template's (`unspecified` when none) instead of a fixed "bathymetry MSL".
- **2026-12-26 (Claude, branch `feature/openmeteo-record`)**: `fetch openmeteo-record`
  (`src/swanagent/openmeteo.py`) writes `era5_<year>.npz` records from Open-Meteo (CC BY 4.0,
  attribution "Weather data by Open-Meteo.com"; free API non-commercial only, 10,000 calls a
  day, 5,000 an hour, 600 a minute; `tp` missing after 18 November 2024). Against ARCO-ERA5 at
  Sumba (40 hours): Hs within 0.01 m, Te and Tp within 0.03 s, direction within 0.5 degrees,
  wind within 0.53 m/s (measured with Open-Meteo's default wind
  cell, before the code used `cell_selection=sea`). Details in [`forcing.md`](kb/forcing.md).
- **2026-12-28 (Codex, v0.3.2 release note)**: requests with wave setup and triads enabled
  (`coastal`, `swell`, or `triad: true`) now use `TRIAD LTA` per grid. This avoids NaN when setup
  floods a dry point. The report names LTA or warns about explicitly selected DCTA.
  **Existing setup runs can change even when the bed stays wet.** In the supplied SWAN 41.51AB
  comparison on a permanently wet bed, the largest nearshore changes were -7% in Hs and -30%
  in Tm01. Peak setup rose from 0.024 m to 0.030 m. Neither method was tested against observations
  in that comparison. Requests without setup keep their previous physics. See
  `docs/kb/coastal-structures.md` and `scripts/check_setup_openmp.py`.
- **2026-12-25 (Claude, branch `feat/convert`, issue #148)**: new command `swanagent convert RUNDIR
  --to netcdf,geotiff,gpkg,xlsx [--epsg CODE]` (`src/swanagent/convert.py`, page
  `docs/kb/convert.md`, optional extra `convert`). One reader, one small writer per format, each
  file checked against the run before it is renamed. A run in metres never gets a guessed
  projection. `export` still means the reproducibility bundle. `results.collect` takes `kinds=` so
  a caller can leave out the large map tables. The CI `test` job installs the extra.
  Shared readers fixed on the way: `parse_swn` missed `SET NAUTICAL` written in full and `NOR=60`,
  and figures took the convention from any line with SET and NAUT, comments too; a regular
  `COMPGRID` map takes its nodes from `CGRID` (the table drops a latitude of -9 and repeats
  coordinates on fine grids); times with seconds are cut to the minute instead of failing at
  hh:59:50; time-varying `POINTS ... FILE` tables keep the names in `<name>.names`.
  After the PR review: two outputs in one minute no longer stop `plots.load_run` (time levels are
  split by the full time), each map of a folder has its own peak time in the GeoTIFF, and
  `convert_manifest.json` drops files made from another `outcome.json`.
- **2026-12-25 (Claude, branch `fix/results-csv-precision`, issue #147)**: `results.csv` keeps the
  digits of the SWAN table. It rounded every number to 6 significant figures, which moved a UTM
  northing by metres and a longitude by tens of metres. Parquet and `results.collect` were right.
  Rebuild an old CSV with `swanagent results RUNDIR --format csv`.
- **2026-12-27 (Claude, branch `fix/request-output-folder`)**: `run_request` cleared `-o` even when it
  held the request or a file the request names, and on every request error. It now refuses the first
  and leaves a non-empty `-o` as it is on the second (no `outcome.json` is written then: read the
  returned error or the exit code). `tests/test_request_output_folder.py`.
- **2026-12-25 (Claude, branch `fix/windows-names-137`, issue #137)**: names like "Đà Nẵng" run on a
  real Windows (GitHub runner, code page 1252). Point and folder names already worked; site, nest
  and transect names did not, because SWAN opens file names in the ANSI code page. File names in a
  deck are now ASCII (`swangen.generator.ascii_name`); results keep the user's names. Use it for any
  new file name built from a user's name. CI job `windows-names` in `tests.yml`. Not tried: MS-MPI
  runs from such folders.
- **2026-12-25 (Claude, branch `fix/issue-135-intel-mac-setup`)**: one-command setup on Intel Macs
  (issue #135). Setup no longer calls Homebrew there; `setup.fix_dylibs` copies the four libraries
  of gfortran 12.1, the compiler of the official build, next to `swan.exe`. The conda-forge SWAN is
  the fallback: it runs, but has no OpenMP. The setup workflow has a 30-minute limit.
- **2026-12-25 (Claude, issue #136, branch `fix/setup-openmp`)**: wave set-up on several OpenMP
  threads. New `scripts/check_setup_openmp.py` compares 1 thread with 2, 3, 4 and 8 on four
  cases; every grid value and the hotfile were identical with the official Linux build. Set-up
  runs keep their threads (the manual says this is unsupported) and the report carries a note
  (`swan_runner.setup_threads_note`). Found on the way: `SETUP` + `TRIAD` (DCTA) NaN, addressed in the 2026-12-28 entry.
- **2026-12-26 (Claude, branch `fix/safe-run-names`)**: a nest named `..` made `run_request` clear
  the parent of the `-o` folder, and an operation named `../x` was written outside it. Names that
  become folders are now checked first (`swanagent.names.unsafe_name`), and a nest or spin-up run
  clears only a folder directly in `-o`. `scripts/wave_energy.py` has the same rules for point
  names on `fix/energy-gaps-and-labels`: let it call `unsafe_name` once both are merged.
  With #137 merged, the check looks at the ASCII folder a name really gets ("cọn" becomes `con`).
- **2026-12-22 (Claude, release v0.3.1, branch `release/v0.3.1`)**: version 0.3.1 in
  `pyproject.toml`, `src/swanagent/__init__.py`, `CITATION.cff`; README lists v0.3.1. Ships the
  review and workflow-check fixes (PRs 129-133). Schema and policy versions that start with 0.3.0
  (`refstudy`, `tolerances`) are not package versions and stay. Tag `v0.3.1` after merge; Zenodo
  makes the version DOI from the GitHub release.
- **2026-12-22 (Claude, branch `fix/workflow-check-small`)**: the small items of the same check.
  `metocean` takes several record folders and lists what it left out; the obstacle check works on
  meshes and rotated grids; `twl`/`slr` have `--hs-depth` (Stockdon needs deep-water Hs);
  `equilibrium_orientation` lists only real balance points; `port_design.py` and the yield command
  are in the cheatsheet and skills. `tests/test_skills.py` now fails when a workflow script is in
  neither: add new scripts to both.
- **2026-12-22 (Claude, branch `fix/workflow-check-next`)**: the four "fix next" items of the same
  check. (1) `compare_obstacles.py` maps the storm peak, not the first hour, and prints its times.
  (2) `compare_tide.py` works on runs of 24 h or less. (3) The Courant guard uses the lowest
  frequency at the local depth, as SWAN does; more time-varying requests now get `PROP BSBT`,
  where SWAN used to refuse the run. (4) EurOtop design run-up cap 1.07 and run-up obliquity 0.0022 on
  smooth slopes; overtopping is unchanged. Redo `ru2_design` and old time-varying obstacle maps.
- **2026-12-22 (Claude, branch `fix/workflow-check-findings`)**: four fixes from running every
  workflow. (1) Figure sidecars never replace a results file of the same stem (`stations.json`,
  `crest_design.json`): they go to `<stem>.figure.json`. (2) `coastal_impact.py toe` reads the real
  `design.json` / `water_levels.json`. (3) `design_waves.py metocean` contours follow the storm GPD
  in the tail and are compared with GEV/GPD. (4) `port_design.py agitation` takes the offshore wave
  from the run's `request.yaml` or stops. Old contours and run-folder Kd tables need a rerun. New
  tests use the layouts the commands write, not invented ones: please keep that habit.
- **2026-12-22 (Claude, branch `fix/untrusted-run-status`)**: a run whose runner result is not ok
  (input or executable changed during the run, serial copies instead of MPI, non-zero exit code)
  was reported PASS when SWAN wrote `norm_end`, and batch reused it. `pipeline.run_spec` now tests
  `res.ok`, an untrusted spin-up fails the main run, `quality.execution` reads `run.ok`, and
  `batchrecord.prior` reruns such cases stored by v0.3.0 (`status_fail`). Tests with a fake solver:
  `tests/test_runner_errors.py`. The CI `solver` job now also runs the whole suite with SWAN.
- **2026-12-22 (Claude, branch `fix/review-small-items`)**: every text file read or written by
  `src/` and `scripts/` names its encoding (UTF-8; `utf-8-sig` for user CSV/YAML), so names such as
  "Đà Nẵng" work on Windows; `tests/test_text_encoding.py` guards it. Bundle manifests hide the home
  folder and `swanagent export` warns about copied run files that still show it. The `setup`
  workflow uses `macos-15-intel` (GitHub retired `macos-13`).
- **2026-12-19 (Claude, release v0.3.0, branch `release/v0.3.0`)**: version 0.3.0 in
  `pyproject.toml`, `src/swanagent/__init__.py`, `CITATION.cff`; README marks v0.3.0 done. Ships
  RUN-01 to RUN-10 (PRs 99-110, 119, 122-124). Tag `v0.3.0` after merge; Zenodo makes the version
  DOI from the GitHub release.
- **2026-12-19 (Claude, branch `v03/r07-doc-01`)**: R07-DOC-01 (Issue #112 docs). `docs/kb/swan-runs.md` no longer says runs do not write `run_record.json`: batch/sweep cases write record then v3 marker; integrity, optional/restart roles and migration codes summarised, details in `run-checks.md` (heading now "(batch reuse)"). Page trimmed so it stays under 24 KB with CRLF endings. Docs only.

- **2026-12-18 (OpenAI Codex)**: separated sediment/shoreline methods from run-up/overtopping and added a synthetic in-situ buoy validation walkthrough. The walkthrough exposed a point timestamp typo and incorrect in-situ plot calls; added offline CLI and plot regressions. No solver behavior changed.

- **2026-12-17 (Claude, branch `v03/run-08-solver-identity`)**: RUN-08. New
  `swan_runner.identity` (`capture`, `compare`, `sha256_file`); `run_swan` stores
  `SwanResult.solver` (-> `outcome.json` `run.solver`) for the binary that actually ran, and
  flags an exe replaced during the run. `find_swan_exe` no longer falls back to PATH when an
  explicit `exe=` / `SWAN_EXE` is not a file; `mpi_build_kind` caches by content hash, not
  mtime + size. Fixtures for RUN-05/10 in `tests/fixtures/solver_identity/`. Not yet used by
  `batch.py` reuse (that is RUN-01 PR 2/3).
  Review fix (R08-01/R08-02): policy `swan_runner.solver_compat/2` validates each record
  (64-hex digests, positive integer MPI, known threads, hashed launcher when MPI > 1);
  unknown threads on both sides now means rerun, so a batch must pass explicit threads to
  be reusable. The MPI launcher is hashed before launch and checked after, like the exe.
  R08-01B: thread counts must be a positive int or <= 32-char ASCII decimal string, at most
  2**31-1; reason details never echo malformed values.
- 2026-12-17 Claude: RUN-01 PR 1, provisional run record `swanagent.run_record/1`
  (`src/swanagent/runrecord.py`: validate, canonical dumps, atomic write/read) and fixtures in
  `tests/fixtures/runrecord/`. The `solver` section embeds the RUN-08 identity record unchanged.
  Nothing writes it yet (PR 2 hashing and reuse, PR 3 batch). Antigravity: review names in COLLAB.md.
  Review fix (R01A-01..05): validation is structural only (unknown threads and failed attempts
  are storable; `reuse_gaps()` gives RUN-08 reasons), strict reference grammar, `portable_solver()`
  tokenizes exe/launcher locators, reason-code registry, non-finite JSON rejected, writer-owned temp files.
  Sign-off fix: decoder recursion and huge/odd marker versions give bounded diagnostics; provider ids
  reject `.`/`..`/empty segments; integers beyond 1024 bits are `record_corrupt` so valid records always encode.
- 2026-12-17 Claude: RUN-01 PR 2, `swanagent.runinputs` (input inventory, streaming SHA-256,
  physics digest) and `swanagent.runcompat.decide` (pure reuse decision, policy `swanagent.compat/1`).
  Not called by `batch.py` yet (PR 3). Rules in `docs/kb/run-checks.md`; examples in `tests/fixtures/runcompat/`.
- 2026-12-17 Claude: PR 109 review fix (R01B-01/02): `runcompat.decide` rejects duplicate or invalid
  current input ids as `record_corrupt` before indexing, and FAIL/not-complete never reuses even if `accept` lists it.
- 2026-12-18 Claude: PR 109 review fix (R01B-03/04): a required current row with an unknown state or a
  resolved row without a valid SHA-256 is `record_corrupt`; `runinputs.resolve` raises on colliding generated ids
  (literal dotted key beside the nested path) instead of silently dropping one file.
- 2026-12-18 Claude: RUN-01 PR 3 (in progress): `batch` reuse now goes through `swanagent.batchrecord`
  (marker v3 bound to `run_record.json`, `runcompat.decide`). Default pipeline reports staged files + generated decks via
  `pipeline.plan_bindings`; MPI cases rerun.
- 2026-12-18 Claude: R01C-01/02 fix: batch hashes the copies SWAN read against the plan after each run
  (mismatch = error, nothing published); malformed v3 markers are per-case `record_corrupt`.
- 2026-12-18 Claude: R01C-01B: `run_swan` launches only if the staged `INPUT` matches the deck hash and
  re-checks it before removal; a mismatch is FAIL (never reusable).
- 2026-12-18 Claude: R01C-01C: `swan_runner.inputguard` holds INPUT against writes (Windows share-mode handle;
  POSIX 0o444 + inode/ctime) from check to solver exit; no guard = no launch.
- 2026-12-18 Claude: RUN-01 PR 3 matrix (tests/test_batch_matrix.py): missing required inputs block before
  SWAN; `.dep` is a data suffix; mesh builder figures no longer break reuse. C24 waits for #110.
- 2026-12-18 Claude: PR 119 Codex round 1 (R01C-03..07): run_swan checks decks and data copies against
  the batch plan and guards data copies; bad requests are per-case errors; the request title is no
  longer written into the deck (PROJ titles empty); guards released on Ctrl+C; strict marker v3.
- 2026-12-18 Claude: PR 119 Codex round 2: run_swan takes each stage's input set from the batch plan
  (missing planned file = no launch, R01C-03B); declared_inputs expands Triangle/EasyMesh stems to
  their companion files and ADCIRC to fort.14 (R01C-03C).
- 2026-12-18 Claude: PR 119 Codex round 3: run_swan guards every planned stage file without a
  second is_file filter and trusts a run only with full guard coverage (R01C-03D); declared_inputs
  reads mesh keywords outside quoted names and accepts double quotes (R01C-03E).
- 2026-12-18 Claude (branch `v03/run-07-integrity`): RUN-07 slice 1. batchrecord.inventory() records
  every case output in run_record.outputs (swanagent.outputs/1); check_outputs() verifies containment
  (lstat only) and required files before reuse. New reason codes output_* / outputs_*. Antigravity's
  tests/test_run07_outputs.py (4bd521d) imported unchanged.
- 2026-12-18 Claude: RUN-07 R07-01. batchrecord.expected_outputs() reads declared outputs from the
  verified staged decks; publish() refuses a PASS/WARN that lacks one and rechecks before the marker;
  prior() treats an inventory that misses a declared output as outputs_corrupt. Migration: records
  from 05ceb2b with a complete inventory stay reusable; incomplete ones rerun once.
  declared_outputs() now reads double-quoted names too.
- 2026-12-18 Claude: RUN-07 R07-01B. Producer evidence: pipeline.run_spec hashes each stage's declared
  outputs when SWAN ends; batch._run_pipeline returns them (plus outcome.json and other required files
  at their final write) as `produced`; batchrecord.publish refuses a deck-planned PASS/WARN whose required
  files differ from it, lack it, or whose declared table has no data row. Migration: deck-planned records
  without a swanagent.outputs/2 inventory are outputs_unverified and rerun once. Custom runners with a
  deck plan must return `produced` (batchrecord.produced); runners with no deck are unchanged.
- 2026-12-19 Claude: RUN-07 R07-01C. A declared output a stage could not capture is kept as None in
  the evidence; batch._run_pipeline puts its post-run scan under `late`, which never covers a file a deck
  names. Inventories are now swanagent.outputs/3; outputs/2 (PR head 8038fb3 only) is outputs_unverified
  and reruns once.
- **2026-12-17 (Claude, branch `v03/run-02-solver-ci`)**: RUN-02. New `solver` job in
  `tests.yml` installs the official SWAN and runs the sloping-beach, flat-bottom and shoaling
  benchmark tests on every push/PR. `tests/conftest.py`: with `SWANAGENT_REQUIRE_SWAN=1` a
  test that skips for want of SWAN fails instead. Review fix: `REQUIRED_SOLVER_TESTS` in
  `tests/conftest.py` is the only list; with the env var pytest runs just those and fails unless
  each has a passing call (any skip reason, xfail, missing node). `tests/test_require_swan.py`.
  Second review: no env override of the list (empty/duplicate list is a usage error); the
  synthetic harness runs in a sealed temp project (`-c`, `--rootdir`, `--confcutdir`).
- **2026-12-17 (Claude, branch `feature/near-dry-surf-checks`)**: section 3A of the Enric
  Günther (SWAN_GPU) handoff. New `swancheck` checks `near_dry:<map>` (WARN on Hs/d > 1.5,
  worst cell position/time/depth), `surf_dissipation:<map>` (DISSURF > 5 x p95) and
  `points:<table>` (wet fraction, QB, `dries`/`surf_zone`/`pumping` over time steps);
  `sweep.md`/`sweep.json` get the same per-point states across variants. Request runs write
  `QB` (points, maps) and `DISSURF` (maps); `QB` = -1 is parsed as an exception. Every request
  run's `outcome.json` now has `standards_meta` (`standards.swan_run_meta`): default friction,
  breaking and unnamed vertical datum (new request key `datum:`) are `defaulted_inputs`, so
  reports citing `outcome.json` must disclose them. KB: new page `docs/kb/run-checks.md` owns
  `swancheck/checks.py` + `parsers.py` (moved out of `swan-runs.md`, which was at 24 KB).
  Skills `swan-wave-model` and `swan-validate` read it.
- **2026-12-17 (Claude, release v0.2.1, branch `release/v0.2.1`)**: version 0.2.1 in
  `pyproject.toml`, `src/swanagent/__init__.py`, `CITATION.cff`. Ships PRs 94-97 (Sumba guards,
  nonstationary accuracy check, batch resume identity, near-dry/surf-zone checks). Tag `v0.2.1`
  after merge; Zenodo makes the version DOI from the GitHub release.
- **2026-12-17 (Claude, v0.2.1 FIX-01..05, branch `fix/batch-resume-identity`)**: `batch`
  rejects two requests with the same stem before writing anything; `batch_done.json` v2
  (`marker_version: 2`) is written atomically after `outcome.json` exists and records the
  request sha256 and the fingerprints of data files it names; a case is reused only if PASS
  (or WARN without `--rerun-warn`), outputs intact, statuses agree and nothing changed. v1
  markers rerun. Reruns move the old folder to `OUT/_previous/<stem>/<time>/`. `run_batch`
  now returns a ledger `{stem: {action, status, reason, ...}}` for every case and writes
  `batch_summary.json`; exit 1 on any FAIL/error/unresolved. Tests: `tests/test_batch.py`
  (fake runner, serial + parallel). Auto-downloaded data is not fingerprinted yet (RUN-01).
- **2026-12-17 (Claude, Sumba bug, branch `fix/flexible-nonstat-accuracy`)**: time-varying
  runs with one iteration per step (flexible-mesh storms) print no convergence lines, so
  `swancheck` gave every one a WARN. The `accuracy` check now counts the .prt "Time of
  computation" steps against `COMPUTE NONSTAT` (`SwnInput.nonstat_steps`, `PrtFile.steps`):
  PASS when all are there, FAIL when steps are missing.
- **2026-12-17 (Claude, Sumba bugs, branch `fix/sumba-design-waves`)**: `design_waves.py
  nearshore` runs `transfer.check_transfer` per point (storms that set the design values but no
  SWAN storm covers, predictions far above the SWAN peaks, 100-year Hs above 1.5x offshore or 2x
  the largest SWAN peak = IMPLAUSIBLE); warnings print, head `design_hs.md`, and land in
  `design.json` (`coverage`, `warnings`, `standards_meta.extrapolated`). The Sumba 23-storm trial
  (38.6 m at WANOKAKA) now comes out IMPLAUSIBLE; the full 37 storms give no warning.
  `offshore` comments out the GMRT line of `fetch.sh` when the template's depth grid exists.
  Every CLI calls `swanagent.console.safe_console()` (cp1252 consoles no longer crash).
- **2026-12-16 (Claude, v0.2.0 review)**: Zenodo DOI 10.5281/zenodo.25283361 is the v0.2.0
  version DOI; the concept ("all versions") DOI is 10.5281/zenodo.25283360. README badge and
  citation, CITATION.cff, llms.txt and pyproject now use the concept DOI so they stay valid for
  later releases. Release assets: attach the 7 `install_skills.py claude-science` zips to each
  GitHub release (v0.1.0 had them; v0.2.0 shipped without).
- **2026-12-16 (Antigravity, unstructured-mesh altimetry validation + submerged-obstacle reflection guard, branch `fix/validate-mesh-and-submerged-kr`)**:
  - `src/swanagent/validate.py`: added `UnstructuredGrid` (linear barycentric interpolation via `matplotlib.tri.Triangulation` + `LinearTriInterpolator`) and `_mesh_node_coords` (loads full-precision `.node` coordinates so 4-decimal `COMPGRID` rounding does not collapse small coastal triangles in `TrapezoidMapTriFinder`), updated `run_info` to use `nanmin`/`nanmax` on mesh coords, and updated `model_grids` to skip mesh `spinup/` folders. Verified live on a 14-day Mandalika / Southern Lombok flexible-mesh hindcast (87 IMOS points, 9 passes, SI 0.19, r 0.88).
  - `src/swanagent/request.py`: added a pre-flight `RequestError` in `_obstacle` when `goda`/`dangremond` transmission has `crest <= water_level` and `reflection > 0` (which otherwise aborts SWAN with `Kt^2 + Kr^2 > 1`).
  - Added tests in `tests/test_validate.py` and `tests/test_coastal.py`, and updated `docs/kb/validation.md`, `docs/kb/coastal-structures.md`, and `docs/kb/swan-runs.md`.
- **2026-12-16 (Claude, Overture archipelago fix)**: `coast.load_land` and `fetch coast` drop
  Overture `base/land` features of class `archipelago` (`coast.NOT_LAND_CLASSES`). They are OSM
  place=archipelago outlines tagged subtype `land` that cover whole island groups, sea included;
  a Sumba mesh failed with "open side E has no water after cleaning". Coast files fetched before
  this fix are filtered on load, so they need no re-download.
- **2026-12-16 (Claude + Antigravity, flexible mesh, branch `feature/flexible-mesh`)**:
  `domain.type: flexible` (`mesh.expand_flexible`) translates `resolution` / `refinement_zones`
  into `type: unstructured` sizes, defaults disclosed as "default (not from data)". New in
  `mesh.py`: `size.obstacles` refinement along obstacle lines, `check_points` (points outside
  the mesh stop the build), node-based size ratio with growth-rate warning and hard fail > 3.0,
  50k-node warning, I4 figure on every build. `request.py`: run-time estimate note; obstacle
  corners no longer shifted on meshes (was a real bug: box-grid quarter-cell rule moved them up
  to size.max/4). Antigravity built `mesh_figure.py` (I4; its draft said I3, which is taken by
  boundary_spectrum), `mesh_cost.py`, `scripts/make_flexible_bay.py` + `examples/flexible_bay.yaml`
  and the doc drafts (merged into `docs/kb/meshing.md`, cheatsheet 19b). Antigravity's clone is
  `D:\forthewave\swan-agent-agy`; handoffs go to its gitignored `runs/` folder.

- **2026-12-16 (Claude, MPI support)**: `--mpi N` on every run command (`SWAN_MPI`), MPI
  build via `swanagent setup --mpi` (`src/swanagent/mpi_setup.py`, `build_swan.sh mpi` now
  links Metis and has an MSYS2/MS-MPI branch), `--machinefile`, `batch --shard K/N`.
  `run_swan` handles `PRINT-00k`/`Errfile-00k`, refuses non-MPI builds, runs `SETUP` (and mesh
  `BOUNDSPEC SEGMENT/VARIABLE`) on 1 process, and the mesh spin-up passes per-process hot files
  (`INITIAL HOTSTART MULTIPLE`). Skill `swan-wave-model` step 2 mentions `--mpi`. Guide:
  `docs/kb/guides/parallel-runs.md`. CI: `.github/workflows/mpi.yml`.
- **2026-12-16 (Claude, PR 84 conflicts)**: retargeted to main with PR 83 merged in; Birkemeier and
  Dean A(ws) checked. `docs/kb/coastal-impact.md` is now 24,572 of 24,576 bytes: split it (e.g. a
  separate run-up/overtopping page) before adding anything more.
- **2026-12-15 (Antigravity, Workflow Gaps Batch 7: Sediment & morphology)**:
  - Extended `src/swanagent/sediment.py` and `scripts/coastal_impact.py` (`morphology` subcommand):
    1. **Closure depth & active profile**: added Birkemeier (1985) closure depth (`Dc_birkemeier`, `Dc_birkemeier_simple`) to `closure_depth()`, plus Ferguson & Church (2004) `settling_velocity()` and Dean (1977/1991) equilibrium profile `dean_profile()` ($h = Ax^{2/3}$, active width $W_*$).
    2. **Equilibrium shoreline orientation** (`equilibrium_orientation`): sweeps shore-normal bearing for zero net longshore drift, classifying roots as stable/unstable and reporting angular offset from current shoreline normal.
    3. **Empirical cross-shore storm erosion screening** (`storm_erosion_kriebel_dean`): Kriebel & Dean (1993) convolution model for bermed sandy beaches (potential retreat $R_\infty$, time-dependent $R_{\max}$, eroded volume, explicitly flagging **XBeach** for process-based dune erosion).
  - Added tests in `tests/test_coastal_impact.py` and updated `docs/kb/coastal-impact.md`.

- **2026-12-16 (Claude, PR 83 conflicts)**: retargeted to main with PR 82 merged in; dropped the
  unchecked ISO 19901-1 clause citation in `validate_insitu`. HH and Willmott d checked against
  their definitions.
- **2026-12-15 (Antigravity, Workflow Gaps Batch 6: In-situ validation & extended skill metrics)**:
  - Upgraded `src/swanagent/validate.py` and `swanagent validate`:
    1. Extended `stats()` with **Hanna–Heinold `hh`** (Mentaschi et al. 2013), **Willmott `willmott_d`** (1981), `mae`, and **Q-Q tail diagnostics** (P90/P95/P99 bias and ratio).
    2. Added `dir_stats()` (circular directional bias/MAE/RMSE wrapped on $[-180, 180)$) and `peak_timing_stats()` (storm peak magnitude bias/RMSE and timing lag in hours).
    3. Added `read_insitu()` (CSV, NDBC `.txt` stdmet with `99.00`/`999`/`MM` sentinel filtering, CMEMS In-Situ NetCDF) and `validate_insitu()` (colocation, spin-up exclusion, `insitu_stats.json`, `insitu.md`, `insitu_colocated.csv`, `insitu_qq.png`, `insitu_timeseries.png`), wired to `swanagent validate RUNDIR --insitu FILE [--point NAME]`.
  - Added tests in `tests/test_validate.py` and updated `docs/kb/validation.md` and `docs/kb/README.md`.

- **2026-12-16 (Claude, PR 82 conflicts)**: PRs 79-81 had been merged into their stacked base
  branches, not main; PR 85 lands them. PR 82 retargeted to main with that work merged in; IEC TS
  62600-101 clause numbers 9.2.x removed from citations (paywalled, not checked, and the unchecked list
  may only shrink).
- **2026-12-15 (Antigravity, Workflow Gaps Batch 5: Renewables — WEC yield CLI & IEC 62600-101)**:
  - Extended `src/swanagent/energy.py` and `scripts/wave_energy.py` with:
    1. **WEC device yield CLI** (`wave_energy.py yield`, `load_power_matrix` YAML/CSV, `wec_yield_assessment`): gross/net AEP, mean electrical power, capacity factor, capture width ratio, interannual uncertainty, and `standards_meta` (disclosing default availability/rated power).
    2. **Full IEC TS 62600-101 parameter set** (`iec_parameters` for 1D/2D spectra: $J$, $T_e$, $H_{m0}$, spectral width $\epsilon_0$, directionally resolved $J_{\theta,\max}$, $\theta_{J_{\max}}$, directionality coefficient $d$; plus `directionality_from_series` automatically attached to `analyse()` when `direction` is present).
    3. **Variability & persistence** (`seasonal_variability_index` SVI added alongside MVI & COV; `power_persistence` above device cut-in threshold).
  - Added tests in `tests/test_energy.py` and updated `docs/kb/wave-energy.md` and `docs/kb/README.md`.

- **2026-12-15 (Claude, review fixes on Batch 4, PR 81)**: merged PR 80; `armour_design` feeds Van der
  Meer 1988 the mean period Tm (`tm=` or estimated from Tm-1,0 via DNV-RP-C205 JONSWAP Tz/Tp),
  Hudson H=Hm0 caveat; `agitation_study` reports offshore sea states outside the modelled cases;
  BS 6349-1-1 Cl 20/22 checked. Next batch: branch from current main, not from an older PR branch.
- **2026-12-15 (Antigravity, Workflow Gaps Batch 4: Port core)**:
  - Added `src/swanagent/port.py` and `scripts/port_design.py` implementing all 4 P1 port-engineering workflows:
    1. **Harbour agitation study** (`agitation_study`, `port_design.py agitation`): directional/period $K_d = H_{s,\text{berth}} / H_{s,\text{off}}$ tables and optional berth-limit % exceedance / downtime days/yr.
    2. **Breakwater armour & toe stability** (`armour_design`, `port_design.py armour`): Hudson, Van der Meer (1988, plunging & surging), Van Gent (2003, shallow-water $H_{2\%}$), layer thickness/underlayer/core sizing, and Gerding (1993) / Van der Meer (1998) toe rock stability.
    3. **Crest level design matrix** (`crest_design_matrix`, `port_design.py crest`): EurOtop (2018) required crest elevation vs return period & $q$ limits, wired to `overtopping.plot_crest_design` (D6).
    4. **Berth downtime by berth** (`berth_downtime`): per-berth annual & monthly workable %, downtime days/yr for vessel-specific limits (with required source), feeding `operations.plot_berth_operability` (D4).
  - Added `tests/test_port.py` (5 tests) and updated `docs/kb/coastal-structures.md` and `docs/kb/README.md`.

- **2026-12-15 (Claude, review fixes on Batch 3, PR 80)**: merged PR 79; `onshore` toe caps use
  `overtopping.goda_hm0_toe` (the `toe_wave_height` it called does not exist, so every run fell back
  to 0.55 h); `joint_hs_swl` infers `dt_hours` from the time stamps. Two tests added.
- **2026-12-15 (Antigravity, Workflow Gaps Batch 3: Onshore interface)**:
  - Added `src/swanagent/onshore.py` implementing all 4 P1 onshore-interface workflows:
    1. **Structure-toe design table** (`toe_design_table`): combines `design.json` and
       `water_levels.json` into return-period $H_{m0}$, $T_{m-1,0}$, direction, SWL, toe depth,
       and depth-limited breaking check.
    2. **Joint probability of waves & water level** (`joint_hs_swl`): Gaussian copula with
       semi-parametric (empirical + GPD tail) marginals producing joint return-period $(H_s, \text{SWL})$
       pairs under observed dependence vs independence.
    3. **TWL & coastal flooding screening** (`twl_flooding_screening`): Stockdon (2006) setup &
       $R_{2\%}$ time series against dune toe / crest levels, exceedance hours/yr, declustered
       events/yr, Sallenger regimes, extreme TWL, and SLR sensitivity (wired to `plot_twl_timeseries`).
    4. **Sea-level rise scenarios** (`slr_scenarios`): user-selected SLR offsets evaluated on toe
       $H_s$ (water-level response $k$ + depth limit), EurOtop (2018) overtopping $q$, required
       crest raise, and Stockdon beach TWL.
  - Wired `toe`, `twl`, and `slr` subcommands in `scripts/coastal_impact.py`, added
    `tests/test_onshore.py` (5 tests), and updated `docs/kb/coastal-impact.md`,
    `docs/kb/README.md`, and `.agents/skills/swan-coastal-impact/SKILL.md`.

- **2026-12-15 (Claude, review fixes on Batch 2, PR 79)**: merged PR 78; DNV-RP-C205 Cl 2 and 3.6
  added to x-clauses from the full text, ISO 19901-1 Cl 7 citation dropped; two new caveats in
  `metocean` (fitted conditional Tp form, ERA5 winds as 1-h means).
- **2026-12-15 (Antigravity, Workflow Gaps Batch 2: Metocean core)**:
  - Added `src/swanagent/metocean.py` implementing all 5 P1 metocean core deliverables:
    1. Joint $H_s\text{–}T_p$ Weibull-lognormal model & **IFORM / ISORM environmental contours**
       with design sea states per return period (DNV-RP-C205 Sec. 3.6.3, 3.7.2); upgraded
       `extremes.plot_env_contours` to support both `iform` and `isorm`.
    2. **Wind statistics & extremes** (`wind_statistics`): U10 rose, Weibull fit, monthly table,
       and GEV/GPD return levels for 1-h, 10-min, and 3-s gust (default gust factors `1.06`/`1.35`
       disclosed in `standards_meta.defaulted_inputs`).
    3. **Directional & seasonal extremes** (`directional_extremes`, `seasonal_extremes`) with
       omni-directional consistency checks (max-subset ratio + independent annual non-exceedance product).
    4. **Wave climate summary tables** (`hs_dir_table`, `hs_tp_table`, `monthly_statistics` + CSV writers).
    5. **EVA diagnostics** (`goodness_of_fit` KS + Anderson–Darling with parametric bootstrap p-values,
       `declustering_sensitivity`, `eva_diagnostics`).
  - Wired `scripts/design_waves.py metocean` CLI, added `tests/test_metocean.py` (6 tests), and
    updated `docs/kb/design-waves.md`, `docs/kb/README.md`, `docs/cheatsheet.md`, and
    `.agents/skills/swan-design-waves/SKILL.md`.

- **2026-12-15 (Claude, review fixes on Batch 1, PR 78)**: merged main; `bundle.py` skips
  credential files, writes `~` for the home folder, takes git info from the swan-agent checkout and
  builds `standards_meta` with `standards_meta()`. Branch from current main before the next batch.
- **2026-12-15 (Antigravity, Workflow Gaps Batch 1: reproducibility bundle, decision framing, out-of-scope KB)**:
  - Added reproducibility bundle exporter & verifier `src/swanagent/bundle.py` (`export_bundle`,
    `verify_bundle`) and CLI `swanagent export SOURCE ... -o OUT [--zip] [--context FILE]` /
    `swanagent export --verify BUNDLE`. Packages requests, `.swn`/specs, commands, software/git/SWAN
    versions, figure sidecars, aggregated `standards_meta`, and SHA-256 checksums (`manifest.json`,
    `README.md`, `checksums.sha256`, `commands.txt`), hashing large binary/grid data without copying
    by default. Added `tests/test_bundle.py` (5 tests).
  - Added **Decision framing** (engineering question, decision supported, pass/fail criterion, and
    direct answer citing `[Sn]` + readiness/guess caveat) to
    `docs/kb/guides/project-context-template.md`, `docs/kb/guides/project-context.md`,
    `docs/report_template.md`, `.agents/skills/swan-site-report/references/report-template.md`, and
    all 7 skills under `.agents/skills/`.
  - Documented all 10 out-of-scope (`X`) workflows with recommended external models (Delft3D-FM,
    XBeach, SWASH, ADCIRC, FUNWAVE-TVD, MIKE 21, AQWA/OrcaFlex/WAMIT, OpenFOAM/DualSPHysics,
    TELEMAC/FVCOM) in a summary table in `docs/kb/guides/start-here.md` and in the `Scope` sections
    of `swan-runs.md`, `coastal-structures.md`, `coastal-impact.md`, `vegetation-mud-ice.md`,
    `operations.md`, `forcing.md`, and `wave-energy.md`.

- **2026-12-15 (Claude, tidy results file)**: every request run writes `results.parquet`
  (pyarrow) or `results.csv` + `results_meta.json` (`src/swanagent/results.py`, all tables of
  all grids, long form); `swanagent results RUNDIR` for old runs, `results.load()` for pandas.
  Skill `swan-wave-model` section 4 and the Claude Science guide point to it.
- **2026-12-15 (Claude, zone statistics)**: requests (and nests) take `zones: [{name, polygon}]`;
  `zones.json` in the run folder, `summary.zone_stats` adds mean/p90/max Hs per zone to
  `report.txt` and `outcome.json` (`summary[].zones`). Zones switch the grid's map on.
  Skill `swan-wave-model` section 2 tells agents to add zones for basins.
- **2026-12-15 (Claude, sweep command)**: `swanagent sweep BASE.yaml --set PATH=V1,V2 -o OUT`
  (`src/swanagent/sweep.py`): variant requests in OUT/variants, runs via `batch` (resume), and
  `sweep.md/csv/json` comparing Hs/period/direction per point and grid. Paths take list item
  names and find a unique nest. Skill `swan-wave-model` section 5 tells agents to use it.
- **2026-12-15 (Antigravity, Phase 2 P1 figure catalogue)**:
  - Implemented all 16 Phase 2 (P1) new figures using `swanagent.style` only:
    `B1` (`plot_setup_domain`), `B3` (`plot_tp_map`, `plot_dir_map`), `B4` (`plot_hs_ratio_map`),
    `D1` (`plot_agitation_map`) in `src/swanagent/plots.py`; `A1` (`plot_wave_rose`), `A2`
    (`plot_wind_rose`), `A3` (`plot_scatter_hs_tp`), `A4` (`plot_env_contours`, IFORM), `A5`
    (`plot_monthly_box`), `E3` (`plot_design_spectrum`) in `src/swanagent/extremes.py`; `D4`
    (`plot_berth_operability`), `E6` (`plot_operability_heatmap`) in `src/swanagent/operations.py`;
    `D6` (`plot_crest_design`), `H4` (`plot_twl_timeseries`) in `src/swanagent/overtopping.py`;
    `G2` (`plot_qq`, auto-drawn in `validate_run`) and `G3` (`plot_validation_timeseries`) in
    `src/swanagent/validate.py`.
  - Added 17 synthetic `forthewave` gallery PNGs (`docs/kb/figures/p1_*.png`), updated
    `docs/kb/figures.md` and `style.FIGURES`, and added `tests/test_phase2_figures.py`.

- **2026-12-15 (Antigravity, Phase 1 figure style system)**:
  - Added `src/swanagent/style.py` and 6 built-in themes in `src/swanagent/themes/`
    (`swan`, `journal` targeting Elsevier 90/190 mm 8 pt sans-serif, `report`, `slides`,
    `mono`, and Faris's house theme `forthewave` with serif typography and `cmocean` maps).
  - Routed every existing plotting routine across `src/swanagent/` (`plots.py`, `energy.py`,
    `extremes.py`, `mesh.py`, `operations.py`, `overtopping.py`, `validate.py`) and
    `scripts/` (`coastal_impact.py`, `design_waves.py`, `wave_energy.py`, `operations.py`,
    `compare_tide.py`, `compare_obstacles.py`, `compare_spectra.py`, `validate_coastal.py`)
    through `style.*`, replacing `RdYlGn` and `hsv` with semantic `difference` and `direction`.
  - Added `swanagent style list|show|check|preview` and `--style` / `--allow-unsafe-palette`
    across CLIs, `SWANAGENT_STYLE` env var, and `Figure style:` in
    `docs/kb/guides/project-context-template.md`.
  - Added PNG/PDF provenance metadata + `<stem>.json` caption/source/guessed sidecars and
    wired sidecar reading into `.agents/skills/swan-site-report/SKILL.md`.
  - Added `docs/kb/figures.md` and `tests/test_style.py` (schema, CVD/contrast/colormap checks,
    all-theme preview smoke test, and repo-wide lint test banning hard-coded colours/dpi/cmaps).

- **2026-12-15 (Claude, fine-grid top frequency)**: `request._spectrum` defaults `fhigh` to 2 Hz
  on grids with cells <= 20 m (1 Hz elsewhere) and recomputes `msc` when a request overrides
  `flow`/`fhigh` without it. Checked on the PPN port grid: inner-basin tail share 70% -> 12%.
- **2026-12-15 (Claude, fixes from a Claude Science session)**: `swancheck` adds SWAN's
  f^-pwtail tail when it compares `.spc` Hs with table Hs (the false 45% WARN on the PPN port
  grid) and adds a `resolution:` WARN when over 25% of a point's energy is in that tail (raise
  `fhigh`). Obstacle run notes come from the actual crest/transmission/reflection; a `note`
  that contradicts them is flagged `[NOTE OUT OF DATE: ...]`.
- **2026-12-15 (Claude, Claude Science on Windows)**: `docs/kb/guides/claude-science.md` gained a
  Windows section from Claude support's reply: AppContainer sandbox, only `C:\Windows` and
  `C:\Program Files` readable without a grant (setup installs SWAN under
  `%LOCALAPPDATA%\Programs\swan`), cmd and git need admin approval, swan.exe launch unconfirmed.
- **2026-12-15 (Claude, Claude Science)**: new guide `docs/kb/guides/claude-science.md` (bundled
  into every installed skill) for Anthropic's Claude Science desktop app: upload zips or Import
  from GitHub, a separate task environment for the package, folders to grant (clone, SWAN
  folder, `SWAN_REPO`), network hosts per workflow, CDS key via `CDSAPI_KEY` or `CDSAPI_RC`.
  `scripts/install_skills.py claude-science` writes the zips to `dist/claude-science/`. Every
  skill's Tool notes gained a Claude Science line. Not yet tried in the app itself.
- **2026-12-12 (Claude, mesh skill guidance)**: `swan-wave-model` SKILL.md now says when to offer a
  mesh instead of nests (and when not), starting sizes (`coast`, `max` 2-3 km, `points`),
  30-40 min steps with a half-step check at a new site, and a pre-flight `mesh build` + report
  + plot step. Reinstall installed skill copies (`scripts/install_skills.py`).
- **2026-12-12 (Claude, meshing build)**: `domain.type: unstructured` now builds a mesh from the
  request (`src/swanagent/mesh.py`, `src/swanagent/coast.py`, `fetch coast`, extra `mesh`,
  `setup.py --mesh`, CLI `swanagent mesh build|check|plot`). Departs from the spec: the key is
  `domain.type` (not `grid.type`), size zones take `coast` (coast-only refinement) as well as
  `size`. SWAN 41.51 aborts on a second `COMPUTE` on a mesh, so time-varying mesh runs do the
  stationary start as a separate run (`spinup/`, `HOTFILE` + `INITIAL HOTSTART`; `PlannedRun.spinup`,
  handled in `pipeline.run_request`). Docs: `docs/kb/meshing.md`, skill + request schema updated.
- **2026-12-12 (Claude, SWAN statements vs official docs)**: checked every SWAN default and
  quirk in `docs/kb/`, the skills and the README against the 41.51 user/technical/implementation
  manuals (same text as the official online docs behind https://delftwaves.github.io/swan-docs/),
  the 41.51 source and small live SWAN 41.51AB runs. Fixed: Westhuysen/`WU`/DCTA became default in
  41.45, not 41.51; `swaninit` highest unit is 99999, not 99; `smpar` 0.2 and `alfa` 0.01 are
  manual advice, not defaults; `SETUP` on spherical grids stops SWAN (error level 2); bare
  `NUM STAT` is rejected, not ignored; `PROP` has no SORDUP/S&L keywords; R19 defaults are c2 and
  c4; manual section numbers in `manual-swan.md`. The Courant guard used the
  Tp_max deep-water group speed, SWAN the lowest frequency (fixed 2026-12-22).
- **2026-12-12 (Claude, project context)**: README disclaimer asks users for full project
  context; `docs/kb/guides/project-context-template.md` (form), `project-context.md` (per
  workflow: reliable inputs vs the code's fallbacks) and a filled example in
  `docs/examples/project-context-pelabuhanratu.md`. AGENTS.md and every SKILL.md: ask once for
  the context before a real-site run, then carry on and disclose missing items. When a
  workflow default changes, update its row in `project-context.md` too.
- **2026-12-12 (Claude, report checks)**: added `swanagent.numcheck` (report numbers vs their
  `[Sn]` source files, plus a disclosure check) and `swanagent.refcheck` (DOI / reference-list /
  title-page / clause evidence in `docs/kb/references.bib`; `lint` runs in pytest). New rule in
  AGENTS.md and every SKILL.md: say when a number rests on a guess, a code default or an
  extrapolation; `standards_meta` gained `defaulted_inputs` and `extrapolated`. When you add a
  reference, add its evidence (`docs/kb/guides/references.md`) or leave it `unverified`; when
  you cite a new ISO/IEC clause without the full text, `lint` fails until it is listed in
  `docs/kb/unchecked_clauses.txt` (that list may only shrink). EurOtop 2018 has no table numbered 3.4 (people limits are in its Table 3.3).

- **2026-12-12 (Claude, meshing spec)**: proposed `docs/specs/meshing.md`: unstructured mesh
  generation from a request (`grid.type: unstructured`): Overture/OSM/GSHHG coastline + cleaning,
  size function (distance, wavelength change, shallow floor, zones, gradient limit), Triangle
  mesher, SWAN hard rules (max angle 143 deg, 4-10 triangles per vertex), markers, node depths.
  Spec only, no code yet; build starts after Faris merges it, with early tests R1/R2 first.
- **2026-12-12 (Claude, pre-publish check)**: fresh clone on Linux, `python scripts/setup.py`
  in a new venv installed SWAN 41.51 (SourceForge mirror), test run and A21 benchmark OK;
  `examples/sloping_beach.yaml` demo PASS in ~10 s; `pytest -q` 357 passed, 20 skipped.
  README gained a status/limitations note, venv + demo lines in Install, and a note that
  setup uses the prebuilt Linux/macOS tarball. `scripts/setup.py --help` now prints help
  instead of starting the pip install.
- **2026-12-12 (Claude, EurOtop ch. 7 check)**: `overtopping.py` checked against the EurOtop
  2018 full text: eqs. 7.1-7.20 and 5.18-5.19 match. `q_vertical_eurotop` now adds
  `k_beta extrapolated` to `eq` when an oblique impulsive case is outside 1.35 <= Rc/Hm0 <= 4.
  `eurotop2018` in `references.bib` is now `verified`.
- **2026-12-12 (Claude, KB structure fixes)**: added `docs/kb/guides/start-here.md` (what is
  where, question to page to skill to cheatsheet section, how skills and installed copies use
  the KB), `docs/kb/guides/troubleshooting.md` (every recorded SWAN quirk and data access error
  by symptom, each linked to its owning page) and `docs/kb/guides/conventions.md` (datums,
  directions, units, time). `scripts/install_skills.py` now bundles every `guides/*.md` page
  into each installed skill's `kb/`; every `SKILL.md` points to troubleshooting, conventions
  and start-here. `scripts/render_report.py` resolves `[@key]` citations from
  `docs/kb/references.bib` with pandoc citeproc (`--bibliography`, `--no-citeproc`). New quirks
  still go on the owning workflow page first, then get a line in troubleshooting. Open:
  `providers.parse_time` drops a time zone offset without converting it (documented in
  conventions, not changed).
- **2026-12-12 (Claude, operations workflow built)**: new workflow `operations` (weather
  windows and downtime): `src/swanagent/operations.py`, `scripts/operations.py offshore|nearshore`,
  `tests/test_operations.py`, KB page `docs/kb/operations.md`, skill `.agents/skills/swan-operations/`,
  examples `examples/operations_{pelabuhanratu,demak}.yaml`, cheatsheet section 18. Limits are
  always user input with a required `source`; no default limits or alpha tables. `wave_energy.py
  maps` now also writes `points/<NAME>/transfer.npz` (read by `operations.py nearshore`), and
  `energy.assign_states` was split out of `select_states` (same results).
- **2026-12-12 (Claude, weather windows for all oceans)**: added
  `docs/kb/guides/weather-windows-global.md`, a site-neutral guide to downtime drivers per
  ocean basin and regime (storm tracks, Southern Ocean, swell coasts, swell pools, trade
  winds, monsoon seas, enclosed seas, cyclone basins, ice seas) with checked sources, linked
  from `docs/kb/README.md` (Guides) and `docs/specs/operations.md`. References are plain text
  for now; move them into `references.bib` when the `operations` KB page is written.
- **2026-12-12 (Claude, report wording after PR 52)**: `docs/examples/pelabuhanratu/report.md`
  now states only the method used (no PR numbers, `--legacy`, `ru2 = None` or "replacing the
  earlier cap" notes), and Table 3.1 lists the run-up beach slopes (1:17 Town, 1:10 Cimaja)
  next to the 1:20 longshore slope. Numbers unchanged; PDF re-rendered. Keep report prose
  free of code history; that belongs in this log.
- **2026-12-12 (Claude, review fixes on PR 48)**: merged main; moved the overtopping docs from
  the deleted `docs/coastal-impact.md` and old `docs/methods.md` §8.4 into
  `docs/kb/coastal-impact.md`; `_toe_hm0` now applies Goda's surf-zone limit even without a
  deeper design point (a 4 m wave used to pass a 2 m toe unchanged); eq. 7.11 batter factor
  held at 1.9 beyond 5:1; 2 new tests. Composite (7.14-7.15) and oblique impulsive (7.18-7.20)
  coefficients still need a second check against the manual.
- **2026-12-12 (Antigravity, unified Pelabuhan Ratu site report refresh)**:
  - Integrated PR #49 (`feature/era5-spectra-real`), PR #48 (`feature/eurotop-2018-vertical-goda`),
    and PR #51 (`fix/pratu-longshore-k227`) onto `main`, regenerated `fig8_overtopping.png`
    from the merged code, updated `docs/examples/pelabuhanratu/report.md` (Rev 2.1) and
    `docs/kb/sites/pelabuhanratu.md`, and re-rendered `docs/examples/pelabuhanratu/report.pdf`.
- **2026-12-11 (Claude, review fixes on PR 49)**: merged main into the branch, moved the
  real-data results from the old `docs/methods.md` §2.3 into `docs/kb/forcing.md`, and
  re-saved `tests/fixtures/era5_spec_pratu_sample.nc` without the scalar `step`, `number` and
  `meanSea` coordinates (xarray 2025.6 refused the `dtype` attribute cfgrib left on `step`,
  which failed CI on Python 3.10).
- **2026-12-11 (Antigravity, real ERA5 2D-spectra verification, PR 49)**: real CDS
  `reanalysis-era5-complete` spectra for the Pelabuhan Ratu storm of 28 Nov - 2 Dec 2017
  match ERA5 `swh` / `mwp` / `mwd` (Hs -2.7 %, Tm-1,0 -0.4 %, direction -0.5 deg mean);
  reader fixes in `era5spec.open_spectra` (`meanSea`, sorted axes, bracketing time slice),
  `tm10` from `integrate()`, `compare_spectra.py` reports Tm-1,0; SWAN side-by-side in
  `docs/kb/forcing.md`. Fixture + 2 regression tests in `tests/test_era5spec.py`.
- **2026-12-11 (Antigravity, EurOtop 2018 Ch. 7 + Goda 2000 overtopping)**:
  - Verified EurOtop (2018) Ch. 7 against `EurOtop_II_2018_Final_version.pdf` and replaced
    the old `0.55*h` toe cap, `1.8*Hm0` vertical run-up proxy, and Eq. 7.1-only vertical
    wall discharge in `src/swanagent/overtopping.py` and `scripts/coastal_impact.py`:
    - Added `goda_hb` (Goda 2000 Eq. 3.30) and `goda_hm0_toe` (Eqs. 3.31–3.34) as the
      default `toe_method="goda"` when shoaling from a deeper point (with `foreshore_slope`,
      default `0.02` marked in `estimated`), plus `toe_method="swan"` / `at_toe=True` for
      direct SWAN output at the toe.
    - Added `q_vertical_eurotop` covering all Ch. 7 regimes (Eqs. 7.1–7.20 + Eq. 5.18/5.19),
      both mean and design/assessment approaches, `mound_crest`/`mound_depth`, `foreshore`,
      and `batter`, with `ru2 = None` (`"-"` in markdown) for vertical walls.
    - Added `required_crest` bisection solver (`required_crest_m` per limit in `checks`,
      `overtopping.md`, and `overtopping.json`).
    - Retained the old heuristics behind `legacy=True` / `--legacy`.
    - Re-ran Pelabuhan Ratu (`examples/pelabuhanratu_structures.yaml`): PPN west breakwater
      at 100-yr SWL (+1.07 m) is non-depth-limited under Goda (2000) (`Hm0,toe = 2.21 m`,
      `q_design = 1.62 l/s/m`), with exact `required_crest` `+3.13 m` (`1.0 l/s/m`) and
      `+3.19 m` (`people`).
  - Updated `docs/kb/coastal-impact.md`, `docs/kb/references.bib` (`goda2000random`),
    `docs/kb/sites/pelabuhanratu.md`, `docs/report_template.md`, `standards-checklist.md`,
    `swan-coastal-impact/SKILL.md`, and `tests/test_coastal_impact.py`.
- **2026-12-11 (Antigravity, Pelabuhan Ratu longshore re-run with `K = 2.27`)**:
  - Re-ran all 77 coastal sea states and `scripts/coastal_impact.py longshore` for Pelabuhan
    Ratu with `K_KAMPHUIS = 2.27` (46 stations `S001..S046` on GMRT v4.5.1, 1979–2025 3-hourly
    ERA5 reconstructed at `7.50S, 106.25E` from CDS `reanalysis-era5-single-levels-timeseries`).
  - Regenerated `docs/examples/pelabuhanratu/figures/fig7_longshore.png`, updated Table 10.1
    and Section 10.1 in `docs/examples/pelabuhanratu/report.md`, removed the old 2.33/unscaled-figure
    note, updated `docs/kb/coastal-impact.md` and `docs/kb/sites/pelabuhanratu.md`, and
    re-rendered `report.pdf`.
  - Added `K_kamphuis` to `longshore.json` `inputs` and `longshore.md` summary in
    `scripts/coastal_impact.py`.
- **2026-12-11 (Claude, review of the knowledge base, PR 47)**: all 11 acceptance criteria
  hold; DOIs and ✓/○ marks match the old `methods.md`. Fixes: `validation.md` called
  `IWIND 3` "Wu drag" (it is Snyder/Komen wind input); restored facts dropped in the move
  (Komen/LTA rerun buoy errors 14.5%/13.4% vs the reference's 12.7%/11.9%; CERC K 0.92 with
  Hrms; the Mil-Homens et al. 2013 recalibrated Kamphuis formula); `kb/README.md` says what
  `x-checked-against` means on an unverified entry; removed the shadowed first
  `request._spectrum`; fixed the `validate_coastal.py` docstring (no `results.md`).
- **2026-12-11 (Antigravity, per-workflow knowledge base `docs/kb/`)**:
  - Built `docs/kb/` per `docs/specs/knowledge-base.md`: `README.md` index, `_template.md`,
    single verified bibliography `references.bib` (all 53 `methods.md` entries with ✓/○
    preserved plus report standards), `stale.yaml`, 11 workflow pages (`setup`, `swan-runs`,
    `forcing`, `water-levels`, `vegetation-mud-ice`, `coastal-structures`, `validation`,
    `design-waves`, `wave-energy`, `coastal-impact`, `site-report`), and 2 site pages
    (`sites/pelabuhanratu.md`, `sites/demak.md`) including section 11 memory facts.
  - Moved `docs/design-waves.md`, `docs/wave-energy.md`, `docs/coastal-impact.md`,
    `docs/validation.md`, `docs/benchmarks.md`, and `docs/coastal.md` into `docs/kb/`;
    slimmed `docs/methods.md` to a stub index (< 6 KB) and `docs/notes.md` to project-wide
    decisions, cross-cutting open work, pointers, and this handoff log.
  - Added `**Knowledge base.**` pointers to all 6 `.agents/skills/*/SKILL.md` files and
    updated `scripts/install_skills.py` so `install`/`zip` bundle each skill's KB pages,
    linked site pages, `README.md`, and `references.bib` into `<dest>/<skill>/kb/`.
  - Added `tests/test_kb.py` (10 offline checks: index, template, paths, ownership, skills,
    citations, code constants, stale values, sizes, links), extended `tests/test_skills.py`,
    added `scripts/check_kb_touch.py` + CI step in `.github/workflows/tests.yml`, and updated
    `AGENTS.md` with the KB update rule.

- **2026-12-11 (Antigravity, `standards_meta` + portable standards checklist)**:
  - Added `src/swanagent/standards.py` (`standards_meta`) and wired it into `stats.json`
    (`validate.py`), `offshore.json`/`water_levels.json`/`design.json` (`scripts/design_waves.py`),
    `energy.json`/`energy_maps.json` (`energy.py`, `scripts/wave_energy.py`),
    `longshore.json` (`scripts/coastal_impact.py`), and `overtopping.json` (`overtopping.py`).
  - Bundled `.agents/skills/swan-site-report/references/standards-checklist.md` and
    added `standards_meta` pointers in `swan-site-report`, `swan-validate`,
    `swan-design-waves`, `swan-wave-energy`, and `swan-coastal-impact`.

- **2026-12-11 (Antigravity, formal site report template)**:
  - Added standards-annotated `docs/report_template.md` defining a mandatory 13-section
    structure (`## 1. Executive Summary` .. `## 13. Appendices`) mapped to `swanagent`
    outputs and cited against IEC TS 62600-101, ISO 19901-1, DNV-RP-C205, BS 6349-1-1,
    USACE EM 1110-2-1100, EurOtop 2018, and Indonesian PUPR/SNI guidelines (with `[unverified]`
    markers on paywalled/uninspected sub-clauses).
  - Updated `.agents/skills/swan-site-report/references/report-template.md` and `SKILL.md`
    to enforce all 13 sections and mark missing workflows/items `Not assessed` instead of
    omitting sections.
  - Upgraded `scripts/render_report.py` with `--check`, `--strict`, `--fill-missing`,
    `--scaffold`, `--no-toc`, pandoc 2.x/3.x embed-flag detection, and formal multi-page A4
    print CSS; added `tests/test_report.py` verifying spec/template/example parity.
  - Regenerated `docs/examples/pelabuhanratu/report.md` and `report.pdf` in the 13-section
    format.

- **2026-12-11 (Claude, DNV and BS clause check)**: Faris supplied DNVGL-RP-C205 (August 2017)
  and BS 6349-1-1:2013 full texts. Every DNV and BS citation in `docs/report_template.md`,
  `standards-checklist.md` and `standards_meta` now uses subsection numbers checked against them;
  DNV is cited as the 2017 edition (not checked against 2019/2021). BS 2013 Cl. 4 is environmental
  impact assessment (removed from site description), tidal planes MHWS/MLWS are DNV 4.2.2 (not BS
  Cl. 8), BS Cl. 10 defers extreme extrapolation to BS 6349-1-2, sediment is BS Cl. 12 + Annex C.

- **2026-12-11 (Claude, review fixes to standards_meta)**: IEC clauses in `standards_meta`
  corrected (energy: Cl. 5, 9, 10; maps: Cl. 5, 7.4, 9, 10; Cl. 8 is MCP); DNV extremes Sec.
  3.6-3.7; ISO/BS editions named (2015/2013); `energy.analyse(iec_class=...)` so the class is not
  always Class 1; design.json datum points to water_levels.json; `standards-checklist.md` clause
  lists match `docs/report_template.md`. Merged main (per-site storm direction bins) in.

- **2026-12-11 (Claude, review fixes to the formal report template)**: corrected citations in
  `docs/report_template.md` after checking public tables of contents: IEC TS 62600-101 Cl. 8 is
  Measure-Correlate-Predict, Cl. 9 is Data analysis (J, spectral width, J_theta), AEP is Annex A
  (2024); DNV-RP-C205 Sec. 3 titles; EurOtop Ch. 3-4 titles; SNI 7963 is 2014; ISO 19901-1:2015
  and BS 6349-1-1:2013 are replaced (2026 and 2025 editions). Kamphuis cited as Kamphuis (1991)
  with 2.27, not Mil-Homens (see `docs/methods.md`); example Table 10.1 Kamphuis values scaled
  by 2.27/2.33. `render_report.py --check` now separates whole-section from partial
  `Not assessed`. The template points to `docs/methods.md` and lists its heuristics.

- **2026-12-11 (Claude, methods document)**: new `docs/methods.md`, the method of every
  workflow as coded (equations, defaults, guards) with primary references and DOIs, and
  where the code departs from the papers. Keep `docs/methods.md` in step when a method
  changes.

- **2026-12-11 (Claude, Kamphuis + storm direction bins)**: `sediment.K_KAMPHUIS` 2.33 ->
  2.27 (Kamphuis 1991; the old docstring wrongly called it the Mil-Homens 2013 form), so
  Kamphuis rates drop 2.6 %; the Pelabuhan Ratu example report was not re-run.
  `transfer.select_storms` no longer defaults to the Pelabuhan Ratu direction bins: new
  `transfer.direction_bins` takes equal-count bins from the site's own storms (works across
  north); `design_waves.py offshore --n-bins N` or `--dir-bins 150,195,...` to override.

- **2026-12-10 (Claude, coastal impact)**: new `swanagent.sediment` (shore stations from the
  0 m contour with seaward normals and a minimum offshore distance of two grid cells,
  linear shoaling + Snell refraction to breaking, CERC and Kamphuis, annual net/gross,
  Hallermeier closure depth, one-line shoreline change and hotspots) and
  `swanagent.overtopping` (EurOtop 2018 run-up and overtopping for rubble mounds, slopes,
  vertical walls, mean and design approach, tolerable limits, crest sensitivity; Stockdon
  2006 beach run-up with Sallenger regimes). `scripts/coastal_impact.py
  stations|longshore|overtopping`; the longshore step reuses the wave-energy sea states
  (`wave_energy.py offshore --template coast/template.yaml`). New skill
  `swan-coastal-impact`, site-report template section "Coastal impact", cheatsheet 17,
  `docs/coastal-impact.md`, examples `pelabuhanratu_coast.yaml`,
  `pelabuhanratu_structures.yaml`. Guessed inputs are listed in every output.

- **2026-12-10 (Claude, wave energy resource)**: new `swanagent.energy` (power from Hs/Te,
  spectra or TRANSP; occurrence/energy tables on IEC 0.5 m x 1 s bins; monthly, seasonal,
  exceedance, direction, trend; `select_states` + `weighted_maps`; `device_yield` hook for
  WEC power matrices), `scripts/wave_energy.py offshore|maps`, request key `energy: true`
  (adds TMM10 + TRANSP; SWAN writes TRANSP in m3/s, multiply by rho g), `era5-record --vars
  te` (= ERA5 mwp = Tm-1,0) and `spread`. New skill `swan-wave-energy`; site-report
  template has a wave energy section. Method: `docs/wave-energy.md`.

- **2026-12-10 (Claude, run folder safety)**: `run_spec` (so `swanagent run`/`swn`) refuses
  to clear `-o` when it holds the .swn, the spec, `--inputs`, an input file or the reference
  folder (FAIL at stage `setup`, nothing deleted). Before, `-o X --inputs X` deleted the
  inputs. `tests/test_swn_inputs_folder.py`.

- **2026-12-09 (Claude, mud in time-varying runs)**: root cause of the Demak NaN found
  with an instrumented SWAN build: a dry node next to a one-pixel island flooded under an
  uncapped mud layer (k < 0). New `Bathymetry.min_depth_around` (ElevationGrid/GEBCO,
  BottomFile: min of the 4 source pixels SWAN interpolates from); `_cap_mud` uses it.
  Tests in `tests/test_mud_nonstat.py` (one-pixel island, Ng k < 0 vs the 0.5 cap).

- **2026-12-09 (Claude, mud cap from neighbours)**: mud cap uses the shallowest depth within
  one cell; `no_waves` judges maps at the last output time; `nest_boundary` median diff >= 90%
  is a FAIL. `swanagent summary` only reprints the stored report (checks are not rerun).
  New `nan_output` FAIL check: any `nan` in the output tables (a run that blew up mid-way
  still has waves outside the bad cells, so `no_waves` misses it). `swanagent swn`
  `--timeout` default is now 6 h like `batch` (1 h killed the Demak nest rerun).

- **2026-12-09 (Claude, Demak on a Windows PC)**: request YAML read as `utf-8-sig` (a BOM
  from PowerShell 5.1 / Notepad broke the first key); STOFS chunks fetched concurrently;
  Demak WEDUNG point moved to 110.551 E (110.56 is land on GMRT). Finding: 93% of the
  Overture mangrove cells are land on GMRT (142 of 1,961 wet), so vegetation barely acts;
  coarse global bathymetry does not resolve mangrove fringes.

- **2026-12-09 (Claude, STOFS download size)**: `tide.fetch_stofs` reads exact byte ranges
  (5x less data per day) and caches the box's mesh nodes next to the output file.

- **2026-12-09 (Claude, second site: Demak, PRs 32 + follow-up)**:
  - Ran the agent at Demak (Central Java, mangrove/mud coast, NW-monsoon storm 26 Jan - 1 Feb
    2025; `examples/demak_mangrove.yaml`). Two silent Hs = 0 failures fixed (ERA5 `nan` peak
    period in TPAR; mud thicker than water), `no_waves` FAIL check, `fetch landcover`
    (mangroves, extra `landcover`), `design_waves.py offshore` box/GMRT now from the template,
    `compare_spectra.py --bbox` required. Follow-up: landcover prunes row groups by hand,
    STOFS download in `spec`/`request` prints progress (it was silent for an hour on a home
    link). Skill `swan-wave-model`: landcover fetcher, mangroves only act on wet cells.

- **2026-12-09 (Claude, site report example)**:
  - New skill `.agents/skills/swan-site-report/` with a bundled template
    (`references/report-template.md`); worked example `docs/examples/pelabuhanratu/`
    (report.md, report.pdf, four figures); `scripts/render_report.py` (pandoc to
    self-contained HTML, then headless Chrome/Chromium/Edge to PDF). Cheatsheet section 15.
  - The report cites run outputs by file (S1-S11); those outputs are not in the repo.
    Figure 1 of the example still shows the old `PRATU_PORT` position (March 2024 run).

- **2026-12-09 (Claude, one-command setup)**:
  - New `src/swanagent/setup.py` (`python -m swanagent setup [--yes] [--check]
    [--swan-from FILE|conda] [--bench full]`) and `scripts/setup.py` (pip install with
    extras, then setup). Steps: Python extras, CDS key (found / accepted / ERA5 licence;
    the key is never printed), SWAN install if missing, Windows DLLs, doctor test, shoaling
    benchmark. Asks before installing; without a terminal it needs `--yes`.
    `setup --cds-key` reads the user's CDS token with hidden typing (terminal only, never an
    argument), writes `~/.cdsapirc` (mode 600) and tests it; the ecmwf-datastores client is
    built with 2 tries (its default retries 500 times, 2 min apart, on network errors).
  - `.github/workflows/setup.yml` runs the setup on clean Windows, Linux and macOS runners
    when the setup code changes.
  - Skill `swan-wave-model` section 1 now uses `setup`; `swan-design-waves` requirements and
    `references/troubleshooting.md` point to it. Cheatsheet section 14 and README Install
    rewritten.

- **2026-12-09 (Claude, PR 22 tide and surge in design storms)**:
  - New `src/swanagent/gtsm.py` (`fetch gtsm`, GTSM reanalysis from the CDS; hourly months
    wait ~50 min each at the CDS, daily maxima for 46 years take ~1 h) and
    `src/swanagent/waterlevel.py` (utide harmonic fit, storm still water level, tide levels).
  - `scripts/design_waves.py water-levels` (new) and `nearshore --msl-runs/--baseline`;
    `transfer.level_response` (paired runs). `era5spec.cds_jobs` generalises the PR 15
    queue handling for any CDS dataset.
  - Skill `.agents/skills/swan-design-waves/SKILL.md`: new step 3b; cheatsheet section 10
    and `docs/design-waves.md` updated. Fixed `tests/test_swangen_initial.py` hotstart
    test to skip without SWAN (`find_swan_exe` raises).
  - Finding: tide/surge leave Pelabuhan Ratu design Hs unchanged; 100-yr still water level
    at the port +1.07 m. A regression water-level term was spurious; use paired runs.

- **2026-12-09 (Antigravity)**:
  - Added root `CLAUDE.md` (`@AGENTS.md` + handoff instructions) and added the
    cross-agent handoff rule to `AGENTS.md`.
  - Made `.agents/skills/` self-contained and portable (safe to copy to
    `~/.gemini/config/skills/`): removed `../../../` repo-relative links,
    added `$SWAN_ROOT` helper lookup for `scripts/`, and bundled
    `.agents/skills/swan-wave-model/references/request-schema.md`,
    `references/troubleshooting.md`, `examples/sloping_beach.yaml`, and
    `examples/spherical_nested_storm.yaml`.
  - Upgraded `.agents/skills/swan-wave-model/SKILL.md`: added harbour-scale
    `bathymetry.resample` + `edits` (`osm-land`), CDS `era5-spectra` one-queued-job
    caveat, `swanagent swn` / `summary` entry points, pre-flight dry-point &
    `L/10` checks, `--no-animation --no-3d` iteration tip, PowerShell syntax,
    and optional GitHub Actions offload.
  - Upgraded `.agents/skills/swan-design-waves/SKILL.md`: added standalone
    `swanagent.extremes.analyse` fast path, pre-batch confirmation gate +
    1-storm smoke test, Windows PowerShell handling for `runs/fetch.sh` /
    `runs/report.sh`, spin-up convergence check, and optional GitHub Actions
    offload.
  - Upgraded `.agents/skills/swan-validate/SKILL.md`: added Section 2 for A/B
    sensitivity comparisons (`compare_tide.py`, `compare_obstacles.py`,
    `compare_spectra.py`) and offshore skill-score interpretation guidance.
  - Added `tests/test_skills.py` to validate YAML frontmatter, relative links
    (enforcing self-containment for `.agents/skills/`), referenced `scripts/`,
    and bundled example YAMLs.
  - ~~Note for Claude about `skill/swan-wave-model/SKILL.md`~~: resolved by PR 18,
    which merged that skill into `.agents/skills/` and removed the `skill/` folder.
- **2026-12-09 (Antigravity — SWAN 41.51 manual gap pass)**:
  - Audited `.agents/skills/` and `swangen`/`swanagent` against `swanuse.pdf` and `swanimp.pdf` (SWAN 41.51).
  - Added `.agents/skills/swan-wave-model/references/manual-swan.md` (Ch. 2–3 modeling rules of thumb, full `swangen` spec capabilities, raw `.swn` playbook, and `swanimp.pdf` MPI/`swaninit`/`swanhcat`/CMake notes) and linked it from `.agents/skills/swan-wave-model/SKILL.md`.
  - Added `INITIAL` (`DEFAULT`, `ZERO`, `PAR`, `HOTSTART [SINGLE|MULTIPLE] 'fname' [FREE|UNFORMATTED]`) to `src/swangen/keywords.py` and `src/swangen/generator.py` (`boundary.initial`, combinable with `boundary.nest` or `boundary.conditions`), with 38 unit tests in `tests/test_swangen_initial.py`.
  - Added `currents:` support (constant `{u, v}` or `{speed, dir}` going-towards, uniform time series/CSV, and 2D/3D netCDF grid) to `src/swanagent/providers.py` and `src/swanagent/request.py` (emits `INPGRID CURRENT`/`READINP CURRENT`, appends `VEL` to tables, propagates to nests), with 8 tests including a live SWAN 41.51 run in `tests/test_request_currents.py`.
  - Updated `references/request-schema.md`, `README.md`, and `docs/cheatsheet.md`.
  - ~~Note for Claude about `skill/swan-wave-model/SKILL.md`~~: resolved; there is only
    `.agents/skills/` now and it already lists `currents:` and `boundary.initial`.
- **2026-12-09 (Claude — review of the Antigravity commits 5a7b650, c3543ae, 573b47a)**:
  - Checked `currents`, `INITIAL` and `HOTSTART` against the 41.51 user manual (READINP
    CURRENT: x = east, y = north, all x then all y; INITIAL syntax and its stationary-run
    rule; HOTSTART SINGLE/MULTIPLE, FREE/UNFORMATTED). The code matches.
  - Real SWAN check: SWAN test A33 (slanting current) run as a request with a gridded
    netCDF current reproduces the analytic solution (Hs within 0.9%, direction within
    0.4 deg); with the current reversed it is 8% / 8 deg off. Now a live test,
    `tests/test_request_currents.py::test_swan_slanting_current_matches_analytic`.
  - `swangen` now warns when a stationary run gets `INITIAL DEFAULT/ZERO/PAR` (SWAN takes
    it without complaint but ignores it; only HOTSTART is used in stationary mode).
  - `currents.grid` refuses netCDF axes with uneven spacing (INPGRID REGULAR has one
    spacing per axis).
  - HOTSTART live test now checks that leg 2 starts at leg 1's last Hs (it starts near zero
    without the hotfile), not just above 0.5 m.
  - `CLAUDE.md` no longer asks to keep a `skill/swan-wave-model/` copy aligned (that folder
    was removed in PR 18; `.agents/skills/` is the only copy, as AGENTS.md says).
  - `references/manual-swan.md` and `docs/high-resolution-checklist.md`: corrected the CMake
    options (`-DNETCDF=ON`, `-DMPI=ON`, `-DOPENMP=ON`, `-DMETIS=ON`; `NetCDF_ROOT` is an
    environment variable), the hotfile-merge tool (`hcat.exe`, built from `swanhcat.ftn`;
    `HOTFILE` has no MULTIPLE option, MPI runs write one hotfile per process), and the
    SETUP notes (manual: not supported with MPI or OpenMP; this project found OpenMP gives
    the same setup, see `docs/coastal.md`; on lon/lat grids SWAN runs but setup is wrong, so
    the builder refuses it).
- **2026-12-09 (Antigravity — GEBCO & WW3Spectra providers)**:
  - Implemented `GEBCO` NetCDF bathymetry provider in `src/swanagent/providers.py` (subclassing `ElevationGrid`, lazy domain bbox cropping, descending/0..360 coordinate handling, `depth = -elevation`, optional TID source-type summary when `tid`/`tid_var` is given) and wired `bathymetry.gebco` (including `stride`, `var`, `tid`, `tid_var`, `resample`, `edits`, and `resolve_paths`) into `src/swanagent/request.py`.
  - Implemented `WW3Spectra` boundary provider in `src/swanagent/providers.py` (reading `ww3_ounp` / gridded WW3 NetCDF including packed `log10` and `'WAVEWATCH III SPECTRA'` ASCII transfer files, normalizing frequency/direction/density conventions to ascending Hz, nautical coming-from deg, and `m2/Hz/deg`, writing per-point `.sp2` files for stationary or non-stationary runs) and wired `waves.ww3` (`ww3_spectra` alias) into `src/swanagent/request.py`.
  - Added synthetic NetCDF/ASCII + live SWAN tests in `tests/test_gebco_ww3.py`, updated `tests/test_swanagent.py`, and updated `README.md`, `docs/cheatsheet.md`, `docs/notes.md`, `.agents/skills/swan-wave-model/references/request-schema.md`, and `.agents/skills/swan-wave-model/SKILL.md`.
- **2026-12-09 (Claude — review of PR 24, GEBCO & WW3Spectra)**:
  - Checked against the 41.51 manual (standard spectral file: TIME/LONLAT/AFREQ/NDIR/QUANT
    VaDens m2/Hz/degr, FACTOR blocks; BOUNDSPEC SIDE .. CCW VARIABLE FILE) and WW3 conventions
    (ww3_ounp directions are nautical going-to, `m2 s rad-1`; ww3_outp transfer file writes
    lat before lon and E(f, theta) with f fastest). The code matches.
  - Station positions per time were filled with xarray `ffill`, which needs the optional
    `bottleneck` package: 3 tests failed on CI and on a clean install. Now plain numpy.
  - GEBCO on a Cartesian (metres) request now says "set coordinates: spherical" instead of
    a confusing "does not cover the domain".
- **2026-12-09 (Antigravity — vegetation, mud & sea ice physics)**:
  - Added `ICE` (block c), `VEGETATION`, `MUD`, `SICE` (block e), `INPGRID`/`READINP MUDLAYER`, `SET ... ICEWIND`, and `TABLE`/`BLOCK` wrapping at 180 chars to `src/swangen/keywords.py` and `src/swangen/generator.py` (verifying SWAN 41.51AB integer `iveg`/`nstems`, keyworded `MUD` with `MUDLAYER`, two-arg `ICE`, and 7-coeff `SICE R19` padding).
  - Added table header aliases (`SVEG`->`DISVEG`, `SMUD`->`DISMUD`, `SICE`->`DISICE`, `NPLANT`->`NPLANTS`) in `src/swancheck/parsers.py`.
  - Added reusable `ScalarGridFile`, `GriddedScalarFile` (2D static & 3D time-varying netCDF), and `ZoneScalarField` (box/polygon) in `src/swanagent/providers.py`, and wired top-level + per-nest `vegetation`, `mud`, and `ice` blocks (with nest propagation/override, `resolve_paths`, and automatic `DISVEG`/`NPLANTS`/`DISMUD`/`AICE`/`HICE`/`DISICE` table outputs) in `src/swanagent/request.py`.
  - Added unit and live SWAN 41.51 smoke tests in `tests/test_swangen_veg_mud_ice.py` and `tests/test_request_veg_mud_ice.py`.
  - Updated `README.md`, `docs/cheatsheet.md`, `docs/notes.md`, and `.agents/skills/swan-wave-model/` (`SKILL.md`, `references/request-schema.md`, `references/manual-swan.md`).
- **2026-12-09 (Antigravity — OBSTACLE TRANS1D / TRANS2D)**:
  - Verified SWAN 41.51AB `OBSTACLE TRANS1D` and `TRANS2D` grammar (`TRANS1D|TRANS2D` before `REFL` before `FREEBOARD` before `LINE`, `REFL` requires `CIRCLE`, `Kr^2 + max(Kt)^2 <= 1`, `FREEBOARD` emits a warning with non-constant transmission, `SECTOR` uses `mdc + 1` direction rows while `CIRCLE` uses `mdc`, `TRANS2D` row `j` follows SWAN's internal `cdir` order converted via `180 + nor - cdir` for `NAUTICAL`, omitted `msc` uses `NINT(log(fhigh/flow)/log(1.1))`).
  - Added `spectral_grid_bins`, `resolve_obstacle_transmission`, validation, and `<= 160`-char `&` line wrapping in `src/swangen/generator.py`.
  - Wired `TRANS1D`/`TRANS2D` (direct lists/matrices, `{freqs|periods, values|coefs|kt|table}`, `{dirs, freqs|periods, values}`, and 1D/2D CSV files with `resolve_paths` and off-nest grid skip before spectral bin validation) into `obstacles:` in `src/swanagent/request.py`, preserving constant/Goda/d'Angremond modes and quarter-cell nudging.
  - Updated `src/swancheck/parsers.py` (`cgrid`, `nautical`, `nor`, `trans_mode`, `trans_values`), `src/swancheck/checks.py` (obstacle range reporting and `max(Kt)` `no_effect` threshold), `src/swancheck/coastal.py` (`transmitted_hs_1d`, `transmitted_hs_2d`), and `src/swanagent/plots.py` (`plot_obstacle_transmission` writing `obstacles_transmission.png` in `plot_run`).
  - Added 11 unit and live SWAN 41.51 verification tests in `tests/test_obstacles_trans.py`, and updated `README.md`, `docs/cheatsheet.md`, `docs/coastal.md`, `docs/notes.md`, and `.agents/skills/swan-wave-model/` (`SKILL.md`, `references/request-schema.md`, `references/manual-swan.md`).
- **2026-12-09 (Antigravity — rotated/curvilinear nests & unstructured map plotting)**:
  - Verified against live SWAN 41.51AB: rotated regular nests work natively via `NGRID`/`NESTOUT`; warped curvilinear nests fail silently on `NGRID` (`Hs = 0` on warped boundary edges) and require perimeter `POINTS` + `SPECOUT` -> `BOUN NEST ... CLOSED`; top-level curvilinear grids reject `BOUN SIDE` and must use `BOUN SEGMENT XY`.
  - Extended `src/swangen/generator.py` (`CGRID CURVILINEAR [EXCEPTION]`, `READGRID COORDINATES [nhedvec]`, `INPGRID ... CURVILINEAR`, `_wrap_cmd` on long `BOUNDSPEC SEGMENT XY`) and `src/swanagent/providers.py` (`Grid` geometry helpers, `CurvilinearGrid`, `read_curvilinear_coords` with `idla` 1..6, `side_boundary_samples`; fixed `_GriddedBathy.field()` to use `coords_2d()`, `_cover_box` using `bbox()`, `ERA5BoundaryTPAR`, `ERA5SpectraBoundary`).
  - Removed the `angle == 0` nesting restriction in `src/swanagent/request.py` for Cartesian grids and added `type: curvilinear` domains/nests (`file`/`read`, inline `x`/`y`, 4 `corners`, `stretch`), rotated/curvilinear `_point_in`, `_inside`, `_too_coarse`, `resolve_paths`, `COMPGRID` map tables, and auto `NGRID`+`NESTOUT` vs `POINTS`+`SPECOUT` routing in `build_runs`.
  - Added `SwnInput.cgrid` / `readgrid` / `blocks` parsing in `src/swancheck/parsers.py`; implemented pure-NumPy `nest_consistency` (rotated regular bilinear + curvilinear quad-split barycentric interpolation + `parent_dir` check in `check_run`) in `src/swancheck/checks.py` and delegated `swanagent.pipeline.nest_consistency` to it.
  - Updated `src/swanagent/plots.py` to load and plot rotated `FRAME`, curvilinear `COMPGRID`, and unstructured triangular meshes (`fort.14`, Triangle `.node`/`.ele`, Easymesh `.n`/`.e`, `.mat`, or nodal tables via Delaunay fallback) with `tripcolor`/`tricontourf`, spatially binned direction arrows (`_arrow_samples`), rotated/polyline nest overlays, animation (`hs_animation.gif`), obstacles zoom, and 3D seabed plots (`plot_trisurf`).
  - Added synthetic + live SWAN tests in `tests/test_nonstat_nesting.py` and `tests/test_plots.py`, and updated `README.md`, `docs/cheatsheet.md`, `docs/notes.md`, `.agents/skills/swan-wave-model/references/request-schema.md`, and `SKILL.md`.
- **2026-12-09 (Claude — review of PRs 26, 27, 28)**:
  - All three branched from before PRs 20-25, so they failed CI on the old HOTSTART test
    (fixed on main) and conflicted with main and with each other. Merged in order 26, 27, 28
    on `review/prs-26-28`; conflicts were docs plus `request.py`, `generator.py` and
    `swancheck/parsers.py` (kept both sides: veg/mud/ice + TRANS1D/2D + curvilinear output,
    WW3 `notes` and `FileNotFoundError` handling, `SET NOR/NAUT` parsing).
  - Checked against the 41.51 manual: `VEGETATION [iveg] <height diamtr nstems drag>`, `MUD`,
    `SICE R19|D15|M18|R21B`, `ICE [aice] [hice]`, `SET .. [icewind]`, `OBSTACLE TRANS1D|TRANS2D`
    (msc+1 values; one row per direction). Named data without `=` (e.g. `MUD VISCM 0.05`) is
    accepted by SWAN 41.51: same dissipation as the positional form in a live run.
  - Known gap, not from these PRs: with a rotated domain the automatic side choice opens only
    sides facing within 90 deg of the mean direction, so a wave nearly parallel to a side loses
    directional spread energy (angle 30, dir 250: Hs 1.90 vs 2.00 unrotated). List `sides`
    explicitly for rotated grids until that is fixed.
