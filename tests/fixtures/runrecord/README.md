# Run record fixtures (RUN-01 PR 1, PROVISIONAL)

Canonical `swanagent.run_record/1` records (`swanagent.runrecord.dumps`: sorted keys, ASCII, LF).
Digests are placeholders, not real files. The `solver` section is the published
`tests/fixtures/solver_identity/serial_reference.json` record, embedded unchanged.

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
Consumers (RUN-03 quality, RUN-04 bundles): comment on names in COLLAB.md before PR 2.
