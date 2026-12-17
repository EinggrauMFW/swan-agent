"""Local-run helpers: picking MSYS2 runtime packages, and batch resume (no SWAN needed)."""
from swanagent.batch import read_list
from swanagent.doctor import package_file


def test_latest_packages_natural_order():
    html = "".join(f'<a href="mingw-w64-ucrt-x86_64-{f}-any.pkg.tar.zst">' for f in (
        "gcc-libs-9.3.0-1", "gcc-libs-16.2.0-7", "gcc-libs-16.2.0-10", "gcc-libgfortran-16.2.0-3",
        "libwinpthread-14.0.0.r98.g19-1", "libwinpthread-14.0.0.r777.g38-2", "libwinpthread-git-12.0.0.r9-1"))
    assert package_file(html, "gcc-libs").endswith("gcc-libs-16.2.0-10-any.pkg.tar.zst")
    assert package_file(html, "gcc-libs", "16.2.0-7").endswith("gcc-libs-16.2.0-7-any.pkg.tar.zst")
    assert package_file(html, "gcc-libgfortran").endswith("16.2.0-3-any.pkg.tar.zst")
    w = package_file(html, "libwinpthread")
    assert "r777" in w and "-git-" not in w


def test_batch_read_list(tmp_path):
    """Resume rules (reuse only unchanged PASS/WARN) are tested in tests/test_batch.py."""
    lst = tmp_path / "requests.txt"
    lst.write_text("# storms\nruns/a.yaml\nruns/b.yaml  # second\n\n")
    assert [p.name for p in read_list([lst])] == ["a.yaml", "b.yaml"]
