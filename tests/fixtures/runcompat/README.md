# Reuse decision examples (RUN-01 PR 2)

`cases.json`: `runcompat.decide(prior, current)` for each published run record fixture
(`tests/fixtures/runrecord/`), policy `swanagent.compat/1`. `current` is that fixture's
`request`, `inputs` and `solver`. Digests are placeholders; real content hashing is tested in
`tests/test_runcompat.py`. `presentation_only` differs only in its raw request digest, so it
is reused. `tests/test_runcompat.py::test_published_decision_examples` keeps this file current.
