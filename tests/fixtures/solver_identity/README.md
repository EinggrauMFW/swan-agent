# Solver identity fixtures (RUN-08)

Schema `swan_runner.solver_identity/1`, policy `swan_runner.solver_compat/1`
(`src/swan_runner/identity.py`). Each record has the shape `run_swan` stores as
`outcome.json["run"]["solver"]`. `cases.json` lists pairs (a = earlier result, b = now) with
the decision and reason codes `identity.compare` must give; `tests/test_solver_identity.py`
checks them. Hashes and paths are placeholders, not real binaries. RUN-05 / RUN-10 group
results by execution profile = `exe.sha256` + `launcher.sha256` + `mode.effective`.
For the legacy case `b` is null and the test calls `compare(None, a)`.
