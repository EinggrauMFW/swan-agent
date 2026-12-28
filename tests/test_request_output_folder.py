"""`swanagent request R.yaml -o OUT` clears OUT: never while OUT holds the request or a file it names,
and never because of a request error. Needs no SWAN; every folder lies in pytest's temporary folder."""
import json
import os
import sys
from pathlib import Path

import pytest
import yaml

from swanagent import batch as B, pipeline as PL

GOOD = {"name": "main", "domain": {"length": [10000, 6000], "resolution": 500}, "bathymetry": {"depth": 20},
        "waves": {"hs": 2, "tp": 10, "dir": 270}}


@pytest.fixture(autouse=True)
def no_swan(monkeypatch):
    """The real pipeline up to the solver, which is not found."""
    def none():
        raise FileNotFoundError("no SWAN in this test")
    monkeypatch.setattr(PL, "swan_exe", none)


@pytest.fixture
def out(tmp_path):
    o = tmp_path / "out"
    (o / "data").mkdir(parents=True)
    (o / "data" / "mine.txt").write_text("keep")
    (o / "outcome.json").write_text("{}")
    return o


def _write(path, **over):
    path.write_text(yaml.safe_dump({**GOOD, **over}), encoding="utf-8")
    return path


def _content(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def _refused(res, out, before):
    assert res.status == "FAIL" and "nothing was written or deleted" in res.error
    assert _content(out) == before


@pytest.mark.parametrize("where", ["r.yaml", "data/r.yaml"])
def test_request_file_in_the_output_folder(out, where):
    req = _write(out / where)
    before = _content(out)
    res = PL.run_request(str(req), out)
    _refused(res, out, before)
    assert "the request" in res.error and "give -o a new folder" in res.error


@pytest.mark.parametrize("over", [
    {"bathymetry": {"file": {"path": "out/data/mine.txt", "origin": [0, 0], "cells": [1, 1], "spacing": [1, 1]}}},
    {"bathymetry": {"esri": "out/data/mine.txt"}},
    {"wind": {"series": "out/data/mine.txt"}},
    {"waves": {"file": "out/data/mine.txt", "dir": 270}},
    {"nests": [{"name": "in", "domain": {"origin": [6000, 2000], "length": [3000, 2000], "resolution": 250},
                "bathymetry": {"esri": "out/data/mine.txt"}}]},
    {"domain": {"type": "unstructured", "mesh": {"file": "out/data/mesh"}}},     # a stem: no such file
    {"water_level": {"stofs": True, "file": "out/data/cache.nc"}}])              # would be written, then cleared
def test_file_named_by_the_request_in_the_output_folder(tmp_path, out, over):
    before = _content(out)
    res = PL.run_request(str(_write(tmp_path / "r.yaml", **over)), out)
    _refused(res, out, before)
    assert "a file the request names" in res.error


@pytest.mark.parametrize("path", ["out/data/mine.txt", Path("out/data/mine.txt"), "out/data/mesh"])
def test_request_given_as_a_dict_uses_the_current_folder(tmp_path, out, monkeypatch, path):
    (out / "data" / "mesh.node").write_text("keep")
    monkeypatch.chdir(tmp_path)
    before = _content(out)
    res = PL.run_request({**GOOD, "wind": {"series": path}}, out)
    _refused(res, out, before)
    assert "a file the request names" in res.error


@pytest.mark.parametrize("over", [{"typo": 1}, {"coordinates": "polar"}, {"bathymetry": {"esri": "nosuch.asc"}}])
def test_request_error_leaves_an_existing_folder_as_it_is(tmp_path, out, over):
    before = _content(out)
    res = PL.run_request(str(_write(tmp_path / "r.yaml", **over)), out)
    _refused(res, out, before)
    assert res.stage == "request"


@pytest.mark.parametrize("exists", [False, True])
def test_request_error_is_recorded_in_a_new_or_empty_folder(tmp_path, exists):
    o = tmp_path / "new"
    if exists:
        o.mkdir()
    res = PL.run_request(str(_write(tmp_path / "r.yaml", typo=1)), o)
    assert "typo" in res.error and "typo" in json.loads((o / "outcome.json").read_text())["error"]


def test_figures_step_writes_nothing_after_a_refusal(tmp_path, out, monkeypatch):
    monkeypatch.setitem(sys.modules, "matplotlib", None)        # not installed
    before = _content(out)
    PL.make_figures(PL.run_request(str(_write(tmp_path / "r.yaml", typo=1)), out))
    assert _content(out) == before


def test_rerun_with_inputs_elsewhere_still_clears_the_folder(tmp_path, out, monkeypatch):
    """The run name may equal the folder name: a name is not a file."""
    monkeypatch.chdir(tmp_path)
    res = PL.run_request(str(_write(tmp_path / "out.yaml", name="out")), out)
    assert "no SWAN in this test" in res.error                  # reached the solver
    assert not (out / "data").exists() and (out / "out.swn").exists()


def _batch(req, root, **kw):
    return B.run_batch([req], root, plot=False, threads=1, log=lambda *_, **__: None, **kw)["a"]


def test_batch_leaves_the_case_folder_alone_on_a_request_error(tmp_path):
    root = tmp_path / "root"
    (root / "a").mkdir(parents=True)
    (root / "a" / "mine.txt").write_text("keep")
    assert _batch(_write(tmp_path / "a.yaml", typo=1), root)["action"] == "error"
    assert _content(root / "a") == {"mine.txt": b"keep"}


def test_batch_rerun_still_works(tmp_path, monkeypatch):
    """The old case folder is moved aside, so the rerun starts in a new one."""
    from swanagent.paths import swan_exe
    try:
        swan_exe()
    except FileNotFoundError:
        pytest.skip("SWAN executable not available")
    monkeypatch.setattr(PL, "swan_exe", swan_exe)               # this test runs SWAN: undo no_swan
    req, root = _write(tmp_path / "a.yaml", points=[{"name": "C", "x": 5000, "y": 3000}]), tmp_path / "root"
    for redo in (False, True):
        case = _batch(req, root, redo=redo)
        assert case["action"] == "ran" and case["status"] in B.ACCEPT, case
    assert len(list((root / "_previous" / "a").glob("*/outcome.json"))) == 1


@pytest.mark.parametrize("link_in_out", [True, False])
def test_link_into_or_inside_the_output_folder(tmp_path, out, link_in_out):
    """Clearing OUT deletes a link in it, and the real file behind a link that points into it."""
    other = tmp_path / "other"
    other.mkdir()
    (other / "w.txt").write_text("keep")
    link, target = (out / "link", other) if link_in_out else (tmp_path / "link", out / "data")
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)
    before = _content(out)
    res = PL.run_request({**GOOD, "wind": {"series": str(link / ("w.txt" if link_in_out else "mine.txt"))}}, out)
    _refused(res, out, before)
    assert "a file the request names" in res.error and link.exists()
