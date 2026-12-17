# Solver identity fixtures (RUN-08)

Schema `swan_runner.solver_identity/1`, policy `swan_runner.solver_compat/2`
(`src/swan_runner/identity.py`). Each record has the shape `run_swan` stores as
`outcome.json["run"]["solver"]`. `cases.json` lists pairs (a = earlier result, b = now) with
the decision and reason codes `identity.compare` must give; `tests/test_solver_identity.py`
checks them. Hashes and paths are placeholders, not real binaries. RUN-05 / RUN-10 group
results by execution profile = `exe.sha256` + `launcher.sha256` + `mode.effective`.
For the legacy case `b` is null and the test calls `compare(None, a)`.

Policy 2 (R08-01/R08-02 review): each side is validated first (64-hex digests, present
state, positive integer MPI, known positive thread count, hashed launcher when MPI > 1, no
change between launch and exit). Any problem means rerun with `side` and `field`; unknown
threads on both sides is not evidence of equal threading.

Thread counts (R08-01B): `mode.effective.omp_threads` is valid only as a positive int (not
bool) or a string of at most `MAX_RAW` = 32 characters that is ASCII decimal digits after
stripping ASCII whitespace, in both cases 1..`MAX_COUNT` = 2,147,483,647 (a storage-policy
bound, not a SWAN limit). Unicode digits, longer strings, floats, containers and larger
values are `threads_unknown`. Diagnostics never echo a malformed or huge value.
