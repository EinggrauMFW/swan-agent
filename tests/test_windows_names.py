"""Names and folders with accented or non-Latin letters (issue #137). SWAN on Windows opens file
names in the ANSI code page, so names inside a deck are ASCII while results keep the user's names.
The real runs need SWAN; the `windows` job of tests.yml sets SWANAGENT_REQUIRE_NAMES=1 so that a
missing SWAN fails there instead of skipping."""
import json
import os
import subprocess
import sys
import warnings
from pathlib import Path

import pytest
import yaml

import swan_runner as SR
from swanagent import providers as PV
from swanagent import request as RQ
from swangen.generator import SpecError, ascii_name, generate

NAME = "Đà Nẵng"


def _swan_ready():
    from swanagent.paths import swan_exe
    try:
        swan_exe()
        return True
    except FileNotFoundError:
        return os.environ.get("SWANAGENT_REQUIRE_NAMES") == "1"


needs_swan = pytest.mark.skipif(not _swan_ready(), reason="no SWAN executable")


def _request(**kw):
    return {"name": "beach1", "domain": {"length": [4000, 2000], "resolution": 200},
            "bathymetry": {"slope": {"start": 20, "end": -2, "axis": "x"}},
            "waves": {"hs": 2.0, "tp": 10, "dir": 250, "spread": 25}, "wind": {"speed": 12, "dir": 260},
            "points": [{"name": NAME, "x": 2000, "y": 1000}], "map": True, **kw}


def _all_names_request():
    return _request(name=NAME, transects=[{"name": n, "start": [0, 1000], "end": [4000, 1000], "n": 20}
                                          for n in (NAME, "Łeba", "Leba")],
                    nests=[{"name": "Vịnh Đà Nẵng phía", "domain": {"origin": [1500, 500], "length": [1000, 1000],
                                                                    "resolution": 100},
                            "points": [{"name": "海岸", "x": 2000, "y": 1000}], "map": True}])


def test_ascii_name():
    assert ascii_name("Pelabuhan Ratu's", 12) == "Pelabuhan Ra"           # ASCII: only cut, as before
    assert ascii_name(NAME, 16) == "Da Nang"
    assert ascii_name("Đà Nẵng", 16) == ascii_name("Đa\u0300 Na\u0306\u0303ng", 16)     # NFC == NFD
    assert ascii_name("Łeba", 8, {"leba"}) not in ("Leba", "Łeba")
    a, b = ascii_name("海岸", 12), ascii_name("港口", 12)
    assert a != b and (a + b).isascii() and a and b
    for s in (NAME, "海岸", "São Tomé ½", "Vịnh Đà Nẵng phía đông", "🌊"):
        for n in (8, 12, 16):
            got = ascii_name(s, n, tag=True)
            assert got.isascii() and 0 < len(got) <= n and "/" not in got


def test_every_file_name_in_the_deck_is_ascii(tmp_path):
    runs = RQ.build_runs(_all_names_request(), tmp_path)
    assert [r.name for r in runs] == [NAME, "Vịnh Đà Nẵng phí"]           # results keep the user's names
    for r in runs:
        text, _ = generate(r.spec)
        files = SR.declared_inputs(text) + SR.declared_outputs(text)
        assert files and all(f.isascii() for f in files), files
    curves = [o["requests"][0]["table"]["file"] for o in runs[0].spec["outputs"] if "curve" in o]
    assert len(set(curves)) == 3 and "da nang_leba.tab" in curves         # Łeba and Leba stay apart
    assert any("'Da Nang' in the results" in n for n in runs[0].notes)


def test_user_file_with_accents_is_copied_under_an_ascii_name(tmp_path):
    src = tmp_path / "sóng.tpar"
    src.write_text("TPAR\n20240101.000000 1.0 8.0 270. 20.\n", encoding="utf-8")
    out = tmp_path / "run"
    out.mkdir()
    f = PV.SpectrumFile(str(src)).conditions(["W"], out, "x")["conditions"][0]["constant"]["file"]
    assert f.isascii() and f.endswith(".tpar") and (out / f).read_bytes() == src.read_bytes()


def test_name_limits_count_bytes():
    spec = {"project": {"name": "Đà Nẵng cảng", "nr": "A1"}}               # 12 letters, 18 bytes
    with pytest.raises(SpecError, match="18 bytes"):
        generate(spec)


@pytest.mark.parametrize("page,encoding,refused", [(1252, "utf-8", True), (65001, "utf-8", False),
                                                   (None, "utf-8", False), (1252, "cp1252", False)])
def test_given_deck_with_names_swan_cannot_open(tmp_path, monkeypatch, page, encoding, refused):
    swn = tmp_path / "a.swn"
    swn.write_bytes("READINP BOTTOM 1. 'são.bot' 1 0 FREE\n".encode(encoding))
    monkeypatch.setattr(SR, "_ansi_code_page", lambda: page)
    exe = tmp_path / "missing.exe"
    with pytest.raises(ValueError if refused else FileNotFoundError,
                       match="são.bot.*Rename" if refused else "missing.exe"):
        SR.run_swan(swn, exe=exe)


@needs_swan
@pytest.mark.parametrize("folder", ["plain", "Đà Nẵng dự án", "São Tomé", "海岸 模型"])
def test_point_name_in_real_run(tmp_path, folder):
    """The command line, as a user runs it: name right in the report, outcome.json and figures."""
    pytest.importorskip("matplotlib")
    d = tmp_path / folder
    d.mkdir()
    (d / "yêu cầu.yaml").write_text(yaml.safe_dump(_request(), allow_unicode=True), encoding="utf-8")
    p = subprocess.run([sys.executable, "-W", "always", "-m", "swanagent", "request", "yêu cầu.yaml", "-o",
                        "kết quả", "--no-animation", "--no-3d"], cwd=d, capture_output=True, timeout=300)
    err = p.stderr.decode(errors="replace")
    assert p.returncode == 0, p.stdout.decode(errors="replace") + err
    assert "missing from" not in err                                       # matplotlib: glyph not in the font
    out = d / "kết quả"
    assert NAME in (out / "report.txt").read_text(encoding="utf-8")
    o = json.loads((out / "outcome.json").read_text(encoding="utf-8"))
    assert o["status"] == "PASS" and o["summary"][0]["rows"][0]["name"] == NAME
    assert len(o["figures"]) >= 3 and all(Path(f).is_file() for f in o["figures"])


@needs_swan
def test_names_drawn_in_figures(tmp_path, monkeypatch):
    pytest.importorskip("matplotlib")
    from matplotlib.figure import Figure
    from matplotlib.text import Text
    from swanagent.pipeline import make_figures, run_request
    drawn, save = set(), Figure.savefig

    def spy(self, *a, **k):
        r = save(self, *a, **k)
        drawn.update(t.get_text() for t in self.findobj(Text))
        return r
    monkeypatch.setattr(Figure, "savefig", spy)
    out = run_request(_request(), tmp_path / "out", omp_threads=2)
    with warnings.catch_warnings():
        warnings.filterwarnings("error", message="Glyph .* missing")
        make_figures(out, animate=False, three_d=False)
    assert out.figures and any(NAME in t for t in drawn), (out.notes, drawn)


@needs_swan
def test_site_nest_and_transect_names_in_real_run(tmp_path):
    from swanagent.pipeline import run_request
    out = run_request(_all_names_request(), tmp_path / "out", omp_threads=2)
    assert out.status != "FAIL", out.report_text()
    assert out.name == NAME and out.nests[0].name == "Vịnh Đà Nẵng phí"
    assert out.nests[0].summary[0].rows[0].name == "海岸"
    assert {t.location for t in out.summary if t.kind == "curve"} >= {"Da Nang", "Łeba", "Leba"}
