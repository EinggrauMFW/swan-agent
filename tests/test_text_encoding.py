"""Text files are read and written as UTF-8 on every system. Python on Windows defaults to the
ANSI code page (often cp1252), where a point called "Đà Nẵng" stops the run."""
import ast
from pathlib import Path

import pytest

from swanagent import request as RQ

ROOT = Path(__file__).resolve().parents[1]
BINARY_OPENERS = {"zf", "fs", "tarfile", "gzip", "rasterio"}    # archives, fsspec handles, GeoTIFF: bytes only


def _bare_text_io(path):
    for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(n, ast.Call):
            continue
        plain = isinstance(n.func, ast.Name)
        name = n.func.id if plain else getattr(n.func, "attr", None)
        if name not in ("open", "read_text", "write_text") or any(k.arg in ("encoding", None) for k in n.keywords):
            continue
        if name == "open":
            if not plain and ast.unparse(n.func.value) in BINARY_OPENERS:
                continue
            args = n.args[1:] if plain else n.args
            mode = [a for a in args[:1]] + [k.value for k in n.keywords if k.arg == "mode"]
            if any(isinstance(m, ast.Constant) and "b" in str(m.value) for m in mode):
                continue
        yield f"{path.relative_to(ROOT).as_posix()}:{n.lineno}"


def test_every_text_file_names_its_encoding():
    files = [*(ROOT / "src").rglob("*.py"), *(ROOT / "scripts").rglob("*.py")]
    assert files
    assert [hit for f in files for hit in _bare_text_io(f)] == []


@pytest.mark.parametrize("name", ["Đà Nẵng", "Łeba", "São Tomé"])
def test_request_files_keep_non_ascii_names(tmp_path, name):
    RQ.build({"name": "flat", "domain": {"length": [4000, 4000], "resolution": 100},
              "bathymetry": {"depth": 50}, "waves": {"hs": 1.0, "tp": 8, "dir": 270, "spread": 10},
              "points": [{"name": name, "x": 2000, "y": 2000}], "map": False}, tmp_path)
    assert (tmp_path / "PTS.names").read_bytes().decode("utf-8").split("\n")[0].strip() == name
