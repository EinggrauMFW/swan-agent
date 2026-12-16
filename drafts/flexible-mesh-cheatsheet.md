## 19b. Flexible mesh shorthand (`domain.type: flexible`)

- **Ask:** "Run this bay on a flexible mesh: 350 m offshore, 100 m along the coast, 40 m at
  the output points, and 30 m inside the harbour."
- **Commands:** `swanagent mesh build examples/flexible_bay.yaml -o runs/bay_mesh` (build
  mesh, check `mesh/mesh_report.md` and `<stem>_mesh_diag.png`), then
  `swanagent request examples/flexible_bay.yaml -o runs/bay`.
- **Needs:** `pip install -e ".[mesh]"` (plus `.[plot]` for figures); `domain.type: flexible`
  with optional `resolution` (`offshore_m`, `nearshore_m`, `poi_m`, `growth_rate`), optional
  `refinement_zones` (`bbox`, `polygon`, or `center` + `radius` with `resolution_m`), and
  any `domain.mesh` keys (`coastline`, `open_sides`, `clean`).
- **Gives:** `<name>.node/.ele/.bot`, `mesh/mesh_report.json` and `mesh/mesh_report.md`
  (QA pass/fail, angles, neighbour size ratios, wet-point check, heuristic run-time
  estimate), diagnostic figure I3 (`<name>_mesh_diag.png` with bathymetry, wireframe, up to
  4 zone/point insets, and QA box), plus standard run tables and maps.
- **Assumptions:** translates into `domain.type: unstructured` (Triangle); run-time estimate
  is a heuristic calibrated from two Pelabuhan Ratu serial runs (thread exponent 0.8 is a
  guess; warns above 50,000 nodes or 1 h). No `SETUP`, `SURFBEAT`, `GROUP` output,
  diffraction (SWAN forbids diffraction smoothing on meshes, so `swan-agent` refuses
  diffraction), or regular-in-mesh nests yet. Details: `docs/kb/meshing.md`.
- **Runs:** your computer (serial or OpenMP, not MPI); the synthetic bay example
  (`examples/flexible_bay.yaml`, no downloads) runs in under 30 s.
