# Contributing to swan-agent

Thank you for considering contributing to `swan-agent`! Contributions of code, field validation
datasets, cross-platform SWAN test replications, domain review, and documentation are all welcome.

## Ways to help

- **Domain & validation help (no coding required):**
  - Run the offline synthetic reference study on your own Linux, macOS, or Windows SWAN 41.51 build and share your results ([#111](https://github.com/EinggrauMFW/swan-agent/issues/111)).
  - Point us to openly licensed nearshore wave buoy, ADCP/AWAC, or tide-gauge benchmarks paired with local bathymetry ([#113](https://github.com/EinggrauMFW/swan-agent/issues/113), [#114](https://github.com/EinggrauMFW/swan-agent/issues/114)).
  - Review coastal engineering conventions (vertical datums, SWAN deck outputs, physical defaults).
- **Documentation & first-time contributions:**
  - Look for [`good first issue`](https://github.com/EinggrauMFW/swan-agent/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) and [`help wanted`](https://github.com/EinggrauMFW/swan-agent/issues?q=is%3Aissue+is%3Aopen+label%3A%22help+wanted%22) labels (for example, [#116](https://github.com/EinggrauMFW/swan-agent/issues/116) does not require SWAN to be installed).
- **Code & providers:**
  - Pick up an open issue or open a new issue first for larger features so we can align on scope and interfaces. If you are testing `main` ahead of a release, feel free to file against the [`development`](https://github.com/EinggrauMFW/swan-agent/milestone/3) milestone.

## Local setup

Needs Python 3.10+ and `git`.

```bash
git clone https://github.com/EinggrauMFW/swan-agent && cd swan-agent
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
```

- **Full setup (includes SWAN 41.51):**
  ```bash
  python scripts/setup.py
  ```
- **Lightweight setup (docs, KB, or offline unit tests without SWAN):**
  ```bash
  pip install -e ".[test,plot]"
  ```

## Running checks

- Full offline/unit test suite (SWAN-gated tests skip automatically if SWAN is not installed):
  ```bash
  pytest -q
  ```
- Required real-SWAN solver checks (requires SWAN 41.51):
  ```bash
  SWANAGENT_REQUIRE_SWAN=1 pytest -q
  ```
- Knowledge base & skill consistency checks (size limits, citations, module ownership, links):
  ```bash
  pytest -q tests/test_kb.py tests/test_skills.py
  python scripts/check_kb_touch.py origin/main
  ```

## Pull request guidelines

1. **Branch from `main`** and keep PRs small and focused.
2. **Update the knowledge base (`docs/kb/`)** in the same PR whenever you change a workflow's method, default, coefficient, data source, SWAN workaround, or output (checked in CI by `scripts/check_kb_touch.py`; add `KB-skip: <reason>` to the PR body for typos, refactors, or test-only changes).
3. **Never commit** SWAN binaries or source tarballs, large raw datasets, `runs/` outputs, or API keys (`~/.cdsapirc`, `CDSAPI_KEY`).
4. **Keep everything portable** across Windows, Linux, and macOS (no hard-coded user paths).
5. **Disclose defaults and assumptions:** any parameter not supplied by the user or measured data should be disclosed via `standards_meta`. Never invent DOIs, standard clause numbers, or validation metrics.
6. **CI requirements on `main`:** `test (3.10)`, `test (3.13)`, and `solver` must pass before merge.

## Attribution & Zenodo releases

`swan-agent` archives releases on Zenodo using the concept DOI
[`10.5281/zenodo.25283360`](https://doi.org/10.5281/zenodo.25283360), with a new version DOI minted
for each GitHub release from [`CITATION.cff`](CITATION.cff).

Substantial contributors—whether to code, validation datasets/benchmarks, cross-platform solver
replications, or major documentation—are added to `authors:` in `CITATION.cff` (with their ORCID
on request) and credited on subsequent Zenodo releases.

## Licence

By contributing to `swan-agent`, you agree that your contributions will be licensed under the
project's **GNU GPL v3 or later** licence (see [`LICENSE`](LICENSE)).
