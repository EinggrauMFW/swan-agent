# Run record fixtures (RUN-01 PR 1, PROVISIONAL)

Canonical `swanagent.run_record/1` records (`swanagent.runrecord.dumps`: sorted keys, ASCII, LF).
Digests are placeholders, not real files. The `solver` section is the published
`tests/fixtures/solver_identity/serial_reference.json` record (already portable: its locator is
the token `<SWAN_HOME>/bin/swan.exe`). Real identities go through `runrecord.portable_solver()`,
which replaces only the exe and launcher display locators.

| File | What differs from `complete.json` | Valid |
|---|---|---|
| complete.json | baseline: two resolved required inputs, PASS | yes |
| missing_input.json | `bathy` state `missing`, no digest | yes |
| mismatched_input.json | `bathy` state `mismatched`, other digest | yes |
| unresolved_input.json | `bathy` is a provider id not yet fetched | yes |
| solver_changed.json | different exe digest | yes |
| presentation_only.json | different raw request digest, same physics digest | yes |
| legacy_marker_v2.json | a v0.2.1 `batch_done.json` marker, not a run record | no: `legacy_marker` |

Validity only. Reuse decisions between these records come with RUN-01 PR 2.

Storage versus reuse (R01A-03). A record that validates may still not support reuse:

| Attempt | Stored | Reuse (`reuse_gaps`, RUN-08 policy) |
|---|---|---|
| complete, known portable identity | yes | candidate, subject to PR 2 checks |
| complete, unknown thread count (null kept) | yes | no: `threads_unknown` |
| failed, honest evidence (exe missing, replaced during run) | yes | no: `solver_unknown` / `solver_unstable` |
| planned, running, or failed before launch: `solver` null | yes | no: `solver_unknown` |
| complete with `solver` null | no: `record_corrupt` | no |
| bad digest, host locator, impossible or boolean count | no: `record_corrupt` | no |

`compat` is null (no decision) or `{decision, policy, reasons}`; reason codes must be in
`runrecord.REASON_CODES` (RUN-01 codes plus every RUN-08 `identity.compare` code).
Consumers (RUN-03 quality, RUN-04 bundles): comment on names in COLLAB.md before PR 2.
