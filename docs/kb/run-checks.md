---
workflow: run-checks
title: Run checks (swancheck)
skills: [swan-wave-model, swan-validate]
modules:
  - src/swancheck/checks.py
  - src/swancheck/parsers.py
  - src/swanagent/runinputs.py
  - src/swanagent/runcompat.py
  - src/swanagent/batchrecord.py
  - src/swan_runner/inputguard.py
scripts: []
tests:
  - tests/test_near_dry.py
  - tests/test_swancheck.py
  - tests/test_nonstat_nesting.py
  - tests/test_runcompat.py
  - tests/test_batch_runrecord.py
  - tests/test_batch_matrix.py
  - tests/test_runner_errors.py
related: [swan-runs, validation, coastal-structures, water-levels, site-report]
verified: 2026-12-25 issue 148, direction convention from SET
---

# Run checks (swancheck)

What `swancheck.checks.check_run()` looks at after every SWAN run, what each `PASS`/`WARN`/`FAIL` means, and the tolerances behind them. `swanagent` runs it on every run (`report.txt`, `outcome.json` `checks`); `python -m swancheck` runs it on any run folder. A converged run with `norm_end` is not yet a usable run: the checks below catch runs that end normally but should not be reported as they stand. Benchmarks and measured data are on [`validation.md`](validation.md); obstacle and setup checks on [`coastal-structures.md`](coastal-structures.md).

## Scope

Answers: did SWAN finish and converge, do the outputs exist and agree with each other, is the top frequency high enough, does a nest agree with its parent, are there numerical spikes at the wet/dry edge, and are output points dry or inside the breaker zone across tide levels or time steps. It does not judge whether the physics settings suit the site (see the defaults in `standards_meta`, [`site-report.md`](site-report.md)) or score the run against measurements ([`validation.md`](validation.md)).

## Inputs and outputs

Input: a run folder with the `.swn`, `.prt`, `norm_end` and the output tables and spectra. Output: a list of checks `{name, status, detail, metrics}`; the run's status is the worst of them. Request runs write map tables with `XP YP DEP HS TPS TM01 DIR QB DISSURF` and point tables with `... DEP HS ... QB` (see [`swan-runs.md`](swan-runs.md)), which the near-dry and point checks need; runs without those columns skip the parts they cannot do. SWAN writes `QB` = -1 on dry points; the parser turns it into NaN like the other exception values (`swancheck.parsers.COLUMN_EXCEPTIONS`). The `DISSURF` header label is `Ssurf`.

## Method

Checks, in order:

- `norm_end`, `prt_errors`, `prt_warnings` (`SERIOUS_WARNINGS`: boundary file exhausted, outside comp./bottom grid, no boundary), `prt_stop`, `prt_nan`.
- `accuracy`: every stationary computation reaches the required convergence (99.5% by default); time-varying runs with `mxitns = 1` instead need every time step in the `.prt`.
- `output:<file>` and `consistency:<spc>`: `.spc` integrated with SWAN's $f^{-p}$ tail above the top frequency, $E(f_h) f_h/(p-1)$ added to $m_0$ [@swanteam2024manual], against the table `HS`.
- `resolution:<spc>`: WARN when more than `tail_share_max` of a point's $m_0$ is in that tail, which SWAN does not propagate.
- `nest_boundary`: child outer-ring $H_s$ against the parent interpolated to it (PASS up to 10% median difference, FAIL from 90%).
- `near_dry:<map>`: $H_s/d$ in every wet map cell (all time steps). With Battjes-Janssen breaking ($\gamma = 0.73$) $H_s/d$ stays below about 0.8-1.0 in the surf zone [@battjes1978energy]; a 5 m test beach gave 0.8 inside the surf zone and 0.9-1.2 in the last wet cell. WARN when a cell exceeds `hsd_max` (1.5), with the count, how many are shallower than `near_dry_depth` (0.10 m), and the worst cell's position, time, depth and $H_s$. PASS reports the highest $H_s/d$ and where.
- `surf_dissipation:<map>`: WARN when a cell's `DISSURF` exceeds `dissurf_spike` (5) times the 95th percentile of the cells that break (at least `dissurf_min_cells`). Isolated spikes come from the wet/dry edge or a one-cell shoal.
- `points:<table>`: per output point over all states (time steps of a time-varying run, one state for a stationary run): wet fraction, $H_s$, depth and `QB` ranges (`checks.point_states`). Flags `dries` (dry or exception in some state), `surf_zone` (`QB` >= `qb_surf`) and `pumping` (in the breaker zone and $H_s$ follows depth: correlation >= `pump_corr` over a depth range >= `pump_min_range`). WARN on `dries` or `pumping`; surf-zone points are listed.
- `swanagent sweep` writes the same wet count, $H_s$ and depth range, highest `QB` and flags per point across the variants (`sweep.point_states`, table in `sweep.md`, `point_states` in `sweep.json`), for water-level sweeps.
- `pipeline.run_spec()` adds `nan_output` and `no_waves` ([`swan-runs.md`](swan-runs.md)).
- Runner errors: the run is FAIL whenever `SwanResult.ok` is false, even with `norm_end` and clean
  checks: an input or the executable changed during the run, separate serial copies instead of
  MPI, or a non-zero exit code. The report says "result not trusted although SWAN ended normally".
  An error in the spin-up run fails the main run too. (v0.3.0 and earlier: such a run could be PASS.)

## Parameters and defaults

| Parameter | Value | Code | Source | Status |
|---|---|---|---|---|
| Reference check $H_s$ relative tolerance | 0.05 | `swancheck.checks.Options.hs_rtol` | this project | heuristic |
| Reference check $T_{m01}$ relative tolerance | 0.05 | `swancheck.checks.Options.tm01_rtol` | this project | heuristic |
| Reference check absolute floor (m or s) | 0.02 | `swancheck.checks.Options.abs_floor` | this project | heuristic |
| Spectra vs table $H_s$ relative tolerance (tail added) | 0.05 | `swancheck.checks.Options.spc_hs_rtol` | this project | heuristic |
| Share of $m_0$ in SWAN's diagnostic tail before `resolution:` WARN | 0.25 | `swancheck.checks.Options.tail_share_max` | this project | heuristic |
| High-frequency tail power `pwtail` (read from the `.swn`) | 4 (`GEN3` KOMEN/WESTH), 5 (`GEN1`, `GEN2`, `GEN3 JANSSEN`), or `SET PWTAIL` | `swancheck.parsers.SwnInput.pwtail` | `swanteam2024manual` (SET) | documented |
| Nest boundary median $H_s$ WARN tolerance | 0.10 | - | this project | heuristic |
| Highest $H_s/d$ in a map cell before `near_dry` WARN | 1.5 | `swancheck.checks.Options.hsd_max` | this project | heuristic |
| Depth of a wet/dry-edge cell (m) | 0.10 | `swancheck.checks.Options.near_dry_depth` | this project | heuristic |
| `DISSURF` spike factor over the 95th percentile | 5.0 | `swancheck.checks.Options.dissurf_spike` | this project | heuristic |
| Breaking cells needed to judge `DISSURF` spikes | 20 | `swancheck.checks.Options.dissurf_min_cells` | this project | heuristic |
| `QB` from which a point is in the breaker zone | 0.05 | `swancheck.checks.Options.qb_surf` | this project | heuristic |
| $H_s$-depth correlation for `pumping` | 0.7 | `swancheck.checks.Options.pump_corr` | this project | heuristic |
| Depth range needed for `pumping` (m) | 0.10 | `swancheck.checks.Options.pump_min_range` | this project | heuristic |

## Data sources and access

None known.

## SWAN quirks and workarounds

- **Direction convention.** `parse_swn` reads `SET NAUTICAL` / `SET CARTESIAN`, abbreviated or in full, and `NOR` as `NOR 60` or `NOR=60`. Comments do not count. Figures and `convert` take the convention from here.
- **Wet/dry-edge spikes pass every convergence check:** cells a few cm deep at the shoreline can carry $H_s/d$ far above any breaking limit, worst in time-varying runs where the tide moves the edge. A 10 m test beach with a ±1 m tide (SWAN 41.51AB, 2026-12-17) gave $H_s/d$ = 4.4 in a 0.099 m deep cell at the lateral boundary while `norm_end` and the time-step check passed. Do not report values from such cells; `near_dry` names them. Reported from 5-10 m rocky-coast runs by Enric Günther (SWAN_GPU, swanmodel-users list, 2026-12-16).
- **`QB` exception value is -1, not -9/-99:** without `COLUMN_EXCEPTIONS` a dry point reads as negative breaking (`swanmain.ftn`, OVEXCV). Guarded by `tests/test_near_dry.py`.
- **SWAN's table $H_s$ includes a diagnostic tail:** see `consistency:` above and [`swan-runs.md`](swan-runs.md#swan-quirks-and-workarounds).

## Checks and validation

`tests/test_near_dry.py` (synthetic beach maps with an edge spike and a `DISSURF` spike, points over five tide levels, sweep point states, `QB` exception), `tests/test_swancheck.py` (parsers, tail, selftest on the SWAN test-bench references), `tests/test_nonstat_nesting.py` (nest boundary). Live SWAN 41.51AB check 2026-12-17: stationary 5 m beach, highest $H_s/d$ 1.22 (PASS), two points on land WARN as dry; time-varying tide run, `near_dry` WARN (30 cells, highest 4.4) and `points` WARN (surf-zone point wet 11/13 with $r$ = 0.97, edge point wet 6/13); five-level water-level sweep table flags the same points.

### Is an earlier run still valid? (batch reuse)

`swanagent.runinputs.resolve` lists what a case reads and hashes it; `swanagent.runcompat.decide`
compares that with a stored `run_record.json` (policy `swanagent.compat/1`). Rules:

- Inputs: every file or folder the request names (relative ones against its folder), plus
  bindings the caller adds (provider/cache picks, generated deck, parent boundary). Id = the
  request key path (`bathymetry.esri.path`, `nests.0.waves.file`). Full streaming SHA-256,
  no size/mtime shortcut; a folder hashes its sorted file list. Changed while read: one
  retry, then `unresolved`. Unreadable: `unresolved`. Absent: `missing`. A named data file
  that does not exist is still a required input (`missing`), never dropped.
- Physics digest (`swanagent.normalize/0`): canonical JSON of the request minus `title`,
  with bound paths replaced by input ids. Key order and YAML layout do not matter; list order,
  unknown keys and explicitly written defaults do (conservative rerun).
- A stored PASS/WARN whose `outcome.json` has `run.ok` false (main run, a nest or the spin-up;
  written by v0.3.0 or earlier) is `status_fail` and reruns.
- Rerun on: bad, legacy or unknown prior record; prior not complete with PASS (or WARN unless
  excluded); force; physics change; any required input added, removed, changed, swapped,
  relabelled, made optional, missing or unresolved; any RUN-08 solver blocker. Optional inputs
  never decide. Reuse starts with `identical` and keeps RUN-08 `info_*` reasons.
- `accept` can only narrow PASS/WARN: FAIL or a not-complete attempt is `status_fail` whatever
  the caller passes. Current inputs that are not a list of objects with unique nonempty string
  ids are `record_corrupt` (side `new`, position named) before any comparison, so a duplicate id
  can never pick one row. A required current row with an unknown state, a non-boolean `required`,
  or `resolved` without a valid SHA-256 is also `record_corrupt` (malformed evidence), unlike
  a known `unresolved` dependency (`input_unresolved`).
- Two request paths that join to one id (a literal key `bathymetry.esri.path` beside the nested
  one, or `nests.0.waves.file` beside `nests: [...]`) make `resolve` raise `ValueError`
  (ambiguous input id), even for the same file. A single dotted key is fine. PR 3 must treat a
  resolution error as no reuse, never fall back to an older inventory.
- Batch (RUN-01 PR 3, `swanagent.batchrecord`): per case, resolve today's request, inputs and
  planned solver first (a resolution error is a ledger `error`, not run, old folder kept); then
  read `batch_done.json` v3 (`case`, `attempt`, `run_record_sha256`), hash the exact
  `run_record.json` bytes, check case/attempt/status and `outcome.json`, and call `decide`.
  v1/v2 markers are `legacy_marker`: rerun once, old folder kept under `_previous/`. After a run
  the inputs are resolved again; if they changed nothing reusable is published. Record first,
  marker last. The v2 fingerprint no longer decides anything.
- A runner must report inputs it picks itself (`runner.bindings(req)`); a runner without it
  always reruns. The default pipeline uses `pipeline.plan_bindings`: `request.build_runs` in a
  scratch folder (provider/cache picks happen there, as in a real run), then every staged file
  and each generated deck is a required input whose locator names the copy SWAN reads
  (`generated/<path in the run folder>`, `spinup/` and nest folders included). After the run
  `batchrecord.check_consumed` hashes those copies: any difference from the plan (request
  edited mid-run, provider file swapped, deck changed, copy missing) is a case `error` with
  nothing published, so no record pairs a plan with a run that used other bytes (R01C-01).
  The planned deck is `<name>.swn`; SWAN reads the staged copy `INPUT`, which `run_swan`
  checks against `<name>.swn` before launch and before removal (R01C-01B). A failed check is
  FAIL: not reusable, the next batch call reruns it. From check to solver exit
  `swan_runner.inputguard` protects `INPUT` (R01C-01C). Windows: a handle opened with
  share mode read-only, so any write, rename or delete fails (OS-enforced, all processes);
  SWAN still reads it. POSIX: no mandatory lock exists; `INPUT` is made 0o444 (ordinary
  writes fail) and its inode and ctime are compared after the run, so a change that was
  restored, even with the old mtime, is still caught. Root, or a write followed by a ctime
  reset, is not covered. No guard (error opening it) means SWAN is not launched. A denied or
  detected change makes the run FAIL; a denied write the solver never saw leaves a valid run.
  Not a defence against code with full control of the Python process. MPI ranks read the
  same guarded `INPUT`; MPI under the guard is not yet exercised on every platform. Nest boundary files made by the parent
  run are not yet hashed as consumed inputs.
- A required input that is missing or unreadable when the batch plans the case (a file the
  request names, a picked cache tile) is a ledger `error` before SWAN, old folder untouched.
  `.dep` counts as a data file. Builder diagnostics under `figures/` are not inputs (they
  are not read by SWAN and are not byte-stable). Regression matrix: `tests/test_batch_matrix.py`.
- The batch hands its plan (SHA-256 of every generated deck and staged data copy) to the
  solver step: SWAN starts only if each copy still holds the planned bytes, and the data copies
  are guarded like INPUT until SWAN exits (R01C-03). The files checked for a stage come from
  the plan, so a planned file that is missing at launch blocks it (R01C-03B), and a Triangle or
  EasyMesh stem counts as its `.node`/`.ele` (`.n`/`.e`) pair (R01C-03C). Every file in that
  set is guarded with no second existence check, and the result is trusted only if all of them
  stayed guarded (R01C-03D). Mesh keywords are read outside quoted names, so a data file such
  as `'unstructured.bot'` is staged normally; double-quoted names count too (R01C-03E). A request that cannot be read or parsed
  is a per-case error; other cases still run (R01C-04). The request `title` is not written
  into the deck, so a title edit never reruns a case (R01C-05). The marker version must be the
  integer 3 and each output listed once (R01C-07).
- A v3 marker is checked before use: case, attempt, digest, a valid status and `outputs` as a
  non-empty list of safe relative paths. Anything else, or JSON too deep to parse, is
  `record_corrupt` for that case only; it reruns, the damaged folder goes to `_previous/`,
  other cases are unaffected (R01C-02). Planned solver: serial only;
  MPI launchers are picked at run time, so MPI cases rerun.
- RUN-07 output inventory. Only batch (and sweep) cases write these files. Versions: record
  `swanagent.run_record/1`, marker `marker_version` 3, inventory `swanagent.outputs/3` for a
  planned deck or `swanagent.outputs/1` for a custom runner with no deck (below). After each run
  `run_record.outputs` lists every file in the case folder (path, role, size, SHA-256, sorted). `outcome.json` and SWAN
  result files (`.tab .mat .nc .spc .sp1 .sp2 .blk .csv`) are `required`, hotfiles `restart`
  (recorded, not checked for the writer), plots, logs and PRINT `optional`. Before reuse every
  path is checked for containment with `lstat` only (absolute, `..` or a symlink anywhere on
  the path = `output_unsafe_path` at `outputs.files[i].path`, nothing opened), then each
  required file for size and SHA-256 (`output_missing`, `output_changed`, `output_unreadable`).
  A bad inventory or one whose required paths differ from the marker is `outputs_corrupt`; a v3
  record written before RUN-07 (`outputs: null`) is `outputs_unrecorded`. All of them rerun that
  case only.
- Declared outputs (R07-01): every file a planned deck names (TABLE, BLOCK, SPECOUT, NESTOUT
  with a file name, any suffix; TABLE to PRINT names none) is required. The batch reads the
  staged deck copies only after checking they hold the planned bytes. A PASS/WARN whose
  declared file is missing or not a regular file is not published (no marker; the case reruns
  next time), and coverage is checked again after `run_record.json` and before the marker. On
  reuse, an inventory that does not cover a declared output, or a deck that is missing or
  changed, is `outputs_corrupt`. A FAIL is recorded without its declared outputs. A custom
  runner with no generated deck in its plan falls back to `outcome.json` plus the suffix rule.
- Producer evidence (R07-01B): each SWAN stage hashes the files its deck names as soon as SWAN
  ends; the batch runner adds `outcome.json` and the other required files at its last write
  and returns them as `produced`. A planned-deck PASS/WARN is published only if every required
  file still has the size and SHA-256 the producer reported and every declared TABLE has a data
  row, so a table emptied, cut or edited after the run is refused and the case reruns. Missing
  evidence is refused too, never trusted from a new scan. A declared file the stage could not
  capture stays missing (R07-01C): the late evidence covers only files written after SWAN,
  such as `outcome.json`, and never a file the deck names. Such inventories are
  `swanagent.outputs/3`; a deck-planned record without it (before R07-01C, including
  `outputs/2` from the PR head that let a late scan fill a gap) is `outputs_unverified` and
  reruns once. A custom runner with a deck plan must return
  `produced` (build it with `batchrecord.produced`); one with no deck keeps outputs/1.

## Limitations and open issues

- `hsd_max`, `near_dry_depth`, `dissurf_spike`, `qb_surf`, `pump_corr` and `pump_min_range` are heuristics from a synthetic beach, not calibrated on many sites; steep reef faces with other breaking formulations may need other limits (`Options`).
- `near_dry` uses depth alone to call a cell an edge cell (no neighbour test), so it also works on meshes.
- Sweep point states use each variant's reported row (the peak for time-varying variants, `QB` and depth at the last output time).
- WARN only: no check fails a run for edge spikes or drying points.

## Lessons from sites

None known.

## Decisions

- **2026-12-22 (Claude):** `obstacle:<name>` also works on meshes and rotated or curvilinear grids (nearest map points on both sides of the line); it was always `SKIP` there.
- **2026-12-17 (Faris, Claude):** Added the near-dry, surf-dissipation and point-state checks after Enric Günther's review on the swanmodel-users list; request runs now write `QB` (points, maps) and `DISSURF` (maps). Checks moved here from `swan-runs.md` to keep that page under its size limit.

## References

- [@battjes1978energy]
- [@swanteam2024manual]
