"""Benchmark registry for the six SWAN test cases shipped in SWAN-Repo.

Each run names its command file; outputs are discovered from the .swn.
`analytic` compares a transect table against an analytical .ana file.
`measured` compares point output against buoy data in haringvliet/data.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class AnalyticSpec:
    ana_file: str          # e.g. a11refr.ana
    table_file: str        # transect table with DIST and HS columns
    coord: str = "DIST"    # table column matched to the .ana YP column
    hs_rtol: float = 0.02  # relative tolerance on Hs (reference outputs are within 0.3%)
    min_depth: float = 0.5 # skip points shallower than this (surf zone / dry)
    max_coord: float | None = None  # only compare up to this distance


@dataclass
class MeasuredSpec:
    table_file: str                       # point table with HS and TM01 (one row per buoy)
    spectra: dict[int, str] = field(default_factory=dict)   # buoy index -> data file
    params_file: str | None = None        # alternative: file with buoy hs tm01
    hs_rtol: float = 0.25
    tm01_rtol: float = 0.25
    fmin: float | None = None             # integrate measured spectra over model range
    fmax: float | None = None
    data_case: str | None = None          # case folder holding the data files, if not this one


@dataclass
class RunSpec:
    swn: str
    analytic: AnalyticSpec | None = None
    measured: MeasuredSpec | None = None
    has_reference: bool = True            # reference outputs ship in the tarball


@dataclass
class Case:
    name: str
    runs: list[RunSpec]
    description: str = ""


_HVL_2100 = {0: "data/wav_2100.dat", 1: "data/wr1_2100.dat", 2: "data/wr2_2100.dat", 7: "data/e75_2100.dat"}

CASES: dict[str, Case] = {
    "refrac": Case("refrac", [
        RunSpec("a11refr.swn", analytic=AnalyticSpec("a11refr.ana", "a11ref01.tab", max_coord=3800.)),
    ], "Refraction on a sloping beach, oblique incidence (Ris 1997)."),
    "shoal": Case("shoal", [
        RunSpec("a21sho01.swn", analytic=AnalyticSpec("a21shoa.ana", "a21sho01.tab", max_coord=3800.)),
        RunSpec("a21sho02.swn", analytic=AnalyticSpec("a21shoa.ana", "a21sho02.tab", max_coord=3800.)),
        RunSpec("a21sho03.swn"),   # stepwise beach: no analytical file
        RunSpec("a21sho04.swn"),
    ], "Shoaling on a sloping (01/02) and stepped (03/04) beach, regular and unstructured grids."),
    "slancur": Case("slancur", [
        RunSpec("a33curs.swn", analytic=AnalyticSpec("a33curs.ana", "a33cur01.tab")),
    ], "Waves on a slanting current (Ris 1997)."),
    "ring": Case("ring", [RunSpec("ring.swn")],
                 "Wave-current interaction around a ring vortex; reference comparison only."),
    "haringvliet": Case("haringvliet", [
        RunSpec("f31har01.swn", measured=MeasuredSpec("f31har01.tab", spectra=_HVL_2100, fmin=0.0521, fmax=1.0)),
        RunSpec("f31har02.swn", has_reference=False),
        RunSpec("f31har03.swn", has_reference=False),
        RunSpec("f31har04.swn", has_reference=False),
    ], "Haringvliet estuary field case, 14 Oct 1982. Only run 01 (21:00 UTC) ships with outputs."),
    "f32harin": Case("f32harin", [
        RunSpec("f32har01.swn", measured=MeasuredSpec("f32har01.tab", spectra=_HVL_2100, fmin=0.0521, fmax=1.0,
                                                    data_case="haringvliet")),
    ], "Haringvliet on an unstructured mesh; uses the 21:00 boundary (f31har01.bnd)."),
}
