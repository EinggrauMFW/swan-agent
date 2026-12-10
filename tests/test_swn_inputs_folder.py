"""`swanagent swn/run -o DIR` clears DIR first: it must refuse when DIR holds the inputs."""
from swanagent import pipeline as PL


def _inputs(folder):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "a.swn").write_text("PROJ 'a' '1'\nSTOP\n")
    (folder / "a.bot").write_text("1 1\n1 1\n")
    return folder


def test_same_folder_for_output_and_inputs_is_refused(tmp_path):
    d = _inputs(tmp_path / "x")
    out = PL.run_spec(workdir=d, swn=d / "a.swn", input_dir=d)
    assert out.status == "FAIL" and out.stage == "setup"
    assert "nothing was deleted" in out.error
    assert sorted(p.name for p in d.iterdir()) == ["a.bot", "a.swn"]


def test_output_folder_above_the_inputs_is_refused(tmp_path):
    d = _inputs(tmp_path / "run" / "inputs")
    out = PL.run_spec(workdir=tmp_path / "run", swn=d / "a.swn", input_dir=d)
    assert out.status == "FAIL" and (d / "a.bot").exists()


def test_swn_inside_output_folder_is_refused(tmp_path):
    d = _inputs(tmp_path / "x")
    out = PL.run_spec(workdir=d, swn=d / "a.swn", input_dir=tmp_path / "elsewhere")
    assert out.status == "FAIL" and "command file" in out.error and (d / "a.swn").exists()


def test_inputs_inside_helper(tmp_path):
    w = (tmp_path / "w").resolve()
    assert PL._inputs_inside(w, input_dir=tmp_path / "in") is None
    assert PL._inputs_inside(w, input_files=[w / "sub" / "f.nst"]).startswith("an input file")
    assert PL._inputs_inside(w, spec={"project": {}}) is None
