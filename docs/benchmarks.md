# Benchmark run: swanagent step 1 (2026-12-08)

All 12 test-bench runs went through the whole pipeline: swangen spec -> generated .swn ->
SWAN 41.51AB (serial gfortran build) -> swancheck -> wave summary. Command: `python3 -m swanagent bench`.
(Per-run reports are written to the `-o` folder.)

| case | run | result | what was compared |
|---|---|---|---|
| refrac | a11refr | PASS | reference 0.00% diff; analytical Hs 0.19%, Dir 0.10 deg |
| shoal | a21sho01 | PASS | reference 0.00%; analytical Hs 0.13% |
| shoal | a21sho02 | PASS | reference 0.00%; analytical Hs 0.30% |
| shoal | a21sho03 | PASS | reference 0.00% (stepped beach, no analytical) |
| shoal | a21sho04 | PASS | reference 0.00% (unstructured grid) |
| slancur | a33curs | PASS | reference 0.00%; analytical Hs 0.18% |
| ring | ring | PASS | reference 0.00% (now generated; QC scattering, 210 s) |
| haringvliet | f31har01 | WARN (buoys PASS) | reference Hs 12.2%, Tm01 28.6% off; buoys Hs 19.2%, Tm01 14.1% (tol 25%) |
| haringvliet | f31har02-04 | PASS | run checks only (no outputs ship) |
| f32harin | f32har01 | WARN (buoys PASS) | reference Hs 11.8%, Tm01 10.1% off; buoys Hs 18.2%, Tm01 12.4% |

10 pass, 2 warn, 0 fail. Every run converged (>= 99.5% of wet points) and ended normally.

## Why the two Haringvliet runs differ from their reference

The references were made with SWAN 41.41 or older. The .prt files show that 41.51 picks
different physics for the same commands:

| | reference (.prt) | 41.51 run (.prt) |
|---|---|---|
| `GEN3` | Komen whitecapping, Snyder/Komen wind input (IWCAP 1, IWIND 3) | Van der Westhuysen whitecapping, Yan wind input (IWCAP 7, IWIND 5) |
| `TRIADS` | LTA, trfac 0.05 (ITRIAD 11) | DCTA, trfac 4.4 (ITRIAD 5) |

Test: rerunning f31har01 with `GEN3 KOMEN DRAG WU` and `TRIAD LTA` (old physics written
explicitly) cuts the difference to 9.8% Hs / 8.7% Tm01 and the buoy errors to 14.5% / 13.4%,
close to the reference's own 12.7% / 11.9%. What remains is other code changes between versions.
So the pipeline is fine; the 5% reference tolerance doesn't hold across SWAN versions for this
shallow field case. The idealised cases match the old references exactly.

## Decision (Faris, 2026-12-08)

Field cases with buoy data are judged on the buoys. Differences from an old-version reference
run are warnings for those cases (swancheck `Options.strict_reference=False`, CLI
`--strict-reference` to restore failing). Idealised cases still fail on a >5% reference diff.
