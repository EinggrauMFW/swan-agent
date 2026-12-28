"""Names from a request or a template that become folders or files stay inside the output folder.

Needs no SWAN. Every folder a test could clear lies in pytest's temporary folder."""
import os
from pathlib import Path

import pytest

from swanagent import operations as OP, overtopping as OT, pipeline as PL, request as RQ

BAD = ["", "  ", ".", "..", "../..", "a/b", "a\\b", "A.", "A ", "a?b", "a\nb", "NUL"]
ABSOLUTE = ["C:swanfix_nosuch", "/swanfix_nosuch", "\\\\host\\share"]       # never given to a run: outside tmp_path


def _request(**over):
    return {"name": "main", "domain": {"length": [10000, 6000], "resolution": 500}, "bathymetry": {"depth": 20},
            "waves": {"hs": 2, "tp": 10, "dir": 270}, **over}


def _nest(name, **over):
    return {"name": name, "domain": {"origin": [6000, 2000], "length": [3000, 2000], "resolution": 250}, **over}


@pytest.fixture
def out(tmp_path):
    """OUT in a parent folder that holds other work, and an earlier result in OUT."""
    o = tmp_path / "parent" / "out"
    o.mkdir(parents=True)
    (o.parent / "keep.txt").write_text("keep")
    (o / "earlier.txt").write_text("keep")
    return o


def _files(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))


@pytest.fixture
def main_run_done(monkeypatch):
    """The main run "finishes" without SWAN and writes the boundary file of its nest; a nested run is
    the real run_spec up to the solver, which is not found."""
    real = PL.run_spec

    def no_swan():
        raise FileNotFoundError("no SWAN in this test")

    def run_spec(spec, workdir, **kw):
        if kw["name"] != "main":
            return real(spec, workdir, **kw)
        Path(workdir).mkdir(parents=True, exist_ok=True)
        for o in spec["outputs"]:
            for r in o["requests"]:
                if "nestout" in r:
                    (Path(workdir) / r["nestout"]["file"]).write_text("spectra")
        return PL.RunOutcome(name="main", workdir=Path(workdir), status="PASS")

    monkeypatch.setattr(PL, "swan_exe", no_swan)
    monkeypatch.setattr(PL, "run_spec", run_spec)


@pytest.mark.parametrize("bad", BAD)
def test_unsafe_nest_name_stops_before_anything_is_written_or_deleted(out, main_run_done, bad):
    before = _files(out.parent)
    res = PL.run_request(_request(nests=[_nest(bad)]), out)
    assert res.status == "FAIL" and "nest name" in res.error
    assert _files(out.parent) == before


@pytest.mark.parametrize("nests", [
    [_nest("Harbour"), _nest("harbour")],
    [_nest("MAIN")],
    [_nest("outer", nests=[_nest("..")])],
    [_nest("outer", nests=[_nest("OUTER")])]])
def test_nest_names_are_checked_at_every_level_and_ignore_case(out, main_run_done, nests):
    before = _files(out.parent)
    res = PL.run_request(_request(nests=nests), out)
    assert res.status == "FAIL" and "nest name" in res.error
    assert _files(out.parent) == before


@pytest.mark.parametrize("over, what", [
    ({"name": "../evil"}, "request name"),
    ({"name": ".."}, "request name"),
    ({"transects": [{"name": "/../../x", "start": [0, 3000], "end": [9000, 3000]}]}, "transect name"),
    ({"nests": [_nest("in", transects=[{"name": "a/b", "start": [6500, 3000], "end": [8000, 3000]}])]},
     "transect name")])
def test_other_request_names_that_become_files(out, main_run_done, over, what):
    before = _files(out.parent)
    res = PL.run_request(_request(**over), out)
    assert res.status == "FAIL" and what in res.error
    assert _files(out.parent) == before


def test_build_runs_and_mesh_build_write_nothing_for_an_unsafe_name(tmp_path):
    with pytest.raises(RQ.RequestError, match="nest name"):
        RQ.build_runs(_request(nests=[_nest("..")]), tmp_path / "build")
    with pytest.raises(RQ.RequestError, match="request name"):
        RQ.build_mesh_only({"name": "../x", "domain": {"type": "unstructured"}}, tmp_path / "build")
    assert _files(tmp_path) == []


@pytest.mark.parametrize("name, folder", [
    ("Reef 1.5 m", "reef 1.5 m"), ("R\u00edo-Grande_2", "rio-grande_2"), ("(north)", "(north)"), (".hidden", ".hidden"),
    ("outer reef b east", "outer reef b"), ("north beach. east", "north beach")])   # cut at 12, no dot or blank left
def test_safe_nest_names_keep_working(out, main_run_done, name, folder):
    res = PL.run_request(_request(nests=[_nest(name)]), out)
    assert res.nests[0].workdir == out / folder and (out / folder / "outcome.json").exists()
    assert "no SWAN in this test" in res.nests[0].error            # reached the solver
    assert (out.parent / "keep.txt").exists()


@pytest.mark.parametrize("nests, folders", [
    (["R\u00edo", "Rio"], None), (["\u0110\u00e0 N\u1eb5ng", "\u0110\u00e0 N\u1eb5ng"], "repeats"), (["c\u1ecdn"], "device")])
def test_accented_nest_names_are_checked_as_their_ascii_folder(tmp_path, nests, folders):
    """Folders are ASCII (``ascii_name``): the check looks at the folder that is really made."""
    req = _request(nests=[_nest(n) for n in nests])
    if folders:
        with pytest.raises(RQ.RequestError, match=folders):
            RQ.build_runs(req, tmp_path / "build")
        assert _files(tmp_path) == []
        return
    with pytest.raises(RQ.RequestError, match="repeats"):          # "Rio" comes second and keeps its plain name
        RQ.build_runs(req, tmp_path / "build")
    runs = RQ.build_runs(_request(nests=[_nest(n) for n in reversed(nests)]), tmp_path / "ok")
    names = [r.folder.name for r in runs[1:]]
    assert names[0] == "rio" and names[1].startswith("rio_") and len(set(names)) == 2


def test_long_free_text_request_name_keeps_working(tmp_path):
    runs = RQ.build_runs(_request(name="north beach. storm 1/100", nests=[_nest("in")]), tmp_path)
    assert [r.folder.name for r in runs] == ["north beach", "in"]


@pytest.mark.parametrize("target", ["..", ".", "sub/deeper", "../other"])
def test_run_spec_clears_only_a_folder_directly_inside_the_output_folder(out, target):
    (out / "sub" / "deeper").mkdir(parents=True)
    (out.parent / "other").mkdir()
    before = _files(out.parent)
    res = PL.run_spec({}, out / target, inside=out)
    assert res.status == "FAIL" and "nothing was deleted" in res.error
    assert _files(out.parent) == before


def test_a_link_in_the_output_folder_is_not_followed(out, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    (other / "file").write_text("keep")
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(other), str(out / "link"))
    else:
        (out / "link").symlink_to(other, target_is_directory=True)
    res = PL.run_spec({}, out / "link", inside=out)
    assert res.status == "FAIL" and "nothing was deleted" in res.error
    assert (other / "file").read_text() == "keep"


def test_run_spec_refuses_an_unsafe_project_name(out):
    before = _files(out.parent)
    res = PL.run_spec({"project": {"name": "../evil"}}, out)
    assert res.status == "FAIL" and "project name" in res.error
    assert _files(out.parent) == before


# ------------------------------------------------------------------ operations
def _operation(name):
    return {"name": name, "limits": {"hs_max": 1.5}, "duration_h": 6, "source": "test"}


@pytest.mark.parametrize("bad", [b for b in BAD if b] + ABSOLUTE)
def test_unsafe_operation_name_is_refused(bad):
    with pytest.raises(ValueError, match="operation name"):
        OP.parse_operation(_operation(bad))


def test_operation_names_that_differ_only_in_case_are_refused(tmp_path):
    f = tmp_path / "ops.yaml"
    f.write_text("operations:\n" + "".join(
        f"  - {{name: {n}, limits: {{hs_max: 1}}, duration_h: 6, source: test}}\n" for n in ("Crane", "crane")))
    with pytest.raises(ValueError, match="unique"):
        OP.load_operations(f)


def test_operations_script_writes_nothing_for_an_unsafe_name(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import operations as script
    f = tmp_path / "ops.yaml"
    f.write_text("operations:\n  - {name: ../../evil, limits: {hs_max: 1}, duration_h: 6, source: test}\n")
    before = _files(tmp_path)
    with pytest.raises(SystemExit, match="operation name"):
        script.main(["offshore", str(tmp_path / "rec"), "--lon", "1", "--lat", "1", "--ops", str(f),
                     "-o", str(tmp_path / "a" / "b" / "out")])
    assert _files(tmp_path) == before


# ------------------------------------------------------------------ names used in figure files
def test_structure_name_cannot_move_its_figure(tmp_path):
    pytest.importorskip("matplotlib")
    row = {"T": 10, "level": "MSL", "swl": 0.0, "twl": 2.0, "R2": 1.0, "setup": 0.2}
    res = {"structures": [{"name": "/../../x", "type": "beach", "geometry": {}, "estimated": [],
                            "rows": [row, {**row, "T": 100}]}]}
    out = tmp_path / "a" / "out"
    out.mkdir(parents=True)
    files = OT.plot_results(res, out)
    assert files and all(Path(f).resolve().parent == out.resolve() for f in files)
    assert not [p for p in _files(tmp_path) if p.endswith(".png") and not p.startswith("a/out/")]


@pytest.mark.parametrize("bad", BAD + ABSOLUTE)
def test_unsafe_name_gives_a_reason(bad):
    from swanagent.names import unsafe_name
    assert unsafe_name(bad)
    assert unsafe_name("Buoy 1.5 m") is None


def test_file_tag_keeps_ordinary_names():
    from swanagent.names import file_tag
    assert file_tag("P1") == "p1" and file_tag("Sea wall (N)") == "sea wall (n)"
    assert file_tag("/../../x") == "_.._.._x" and file_tag("P1/2:a") == "p1_2_a"
