"""`swanagent setup`: build choice, installing a tarball, CDS key checks, the shoaling benchmark."""
import shutil
import sys
import tarfile

import numpy as np
import pytest

from swanagent import paths
from swanagent import setup as SU

KEY = "0123abcd-4567-89ef-0123-456789abcdef"


def _find_exe():
    try:
        return paths.swan_exe()
    except FileNotFoundError:
        return None


def test_official_build_names():
    assert SU.official_build("Windows", "AMD64") == "SWAN-41.51-Windows.exe"
    assert SU.official_build("Linux", "x86_64") == "SWAN-41.51-Linux.tar.gz"
    assert SU.official_build("Darwin", "arm64") == "SWAN-41.51-macOS-Silicon.tar.gz"
    assert SU.official_build("Darwin", "x86_64") == "SWAN-41.51-macOS.tar.gz"
    assert SU.official_build("Linux", "aarch64") is None       # no official build: conda/source


def test_file_kinds_and_installer_switches(tmp_path):
    exe = tmp_path / "a.exe"
    exe.write_bytes(b"MZ" + b"\0" * 100 + b"Nullsoft Install System")
    html = tmp_path / "b"
    html.write_bytes(b"<!DOCTYPE html><html>download starts shortly")
    assert SU.file_kind(exe) == "installer" and SU.file_kind(html) == "html"
    assert SU.installer_args(exe) == ["/S"]
    inno = tmp_path / "c.exe"
    inno.write_bytes(b"MZ Inno Setup Setup Data")
    assert "/VERYSILENT" in SU.installer_args(inno)
    plain = tmp_path / "d.exe"
    plain.write_bytes(b"MZ nothing known")
    assert SU.installer_args(plain) == []


def _tarball(tmp_path, name, members):
    src = tmp_path / "src"
    for rel, text in members.items():
        f = src / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    tb = tmp_path / name
    with tarfile.open(tb, "w:gz") as tf:
        for child in src.iterdir():
            tf.add(child, arcname=child.name)
    return tb


def test_install_prebuilt_tarball_links_bin_swan(tmp_path):
    tb = _tarball(tmp_path, "SWAN-41.51-Linux.tar.gz",
                  {"SWAN-41.51-Linux/bin/swan.exe": "#!/bin/sh\n", "SWAN-41.51-Linux/bin/swanrun": "x"})
    assert SU.file_kind(tb) == "tarball" and not SU.is_source_tarball(tb)
    home = tmp_path / "home"
    link = SU.install_tarball(tb, home, log=lambda *a: None)
    assert link == home / "bin" / "swan.exe" and link.exists()
    assert link.resolve().name == "swan.exe" and "SWAN-41.51-Linux" in str(link.resolve())
    src = _tarball(tmp_path / "s", "swan4151.tar.gz", {"swan4151/swanmain.ftn": "x"})
    assert SU.is_source_tarball(src)


def test_check_mode_installs_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(SU.paths, "swan_exe", lambda: (_ for _ in ()).throw(FileNotFoundError("none")))
    monkeypatch.setattr(SU, "install_swan", lambda *a, **k: pytest.fail("installed in --check"))
    monkeypatch.delenv("CDSAPI_KEY", raising=False)
    monkeypatch.setenv("CDSAPI_RC", str(tmp_path / "none"))
    lines = []
    assert SU.setup(check_only=True, log=lines.append) == 1
    assert any(ln.startswith("MISSING SWAN") for ln in lines)
    assert any("INFO    CDS key" in ln for ln in lines)          # reported even without SWAN


def test_not_asked_without_terminal(monkeypatch):
    monkeypatch.setattr(sys, "stdin", None)
    lines = []
    assert SU._ask("Install?", yes=False, check_only=False, log=lines.append) is False
    assert "--yes" in lines[0]
    assert SU._ask("Install?", yes=True, check_only=False, log=lines.append) is True
    assert SU._ask("Install?", yes=True, check_only=True, log=lines.append) is False


class FakeClient:
    licences = [{"id": SU.ERA5_LICENCE}]
    fail = None

    def __init__(self, url, key, progress, **kw):
        self.key = key

    def check_authentication(self):
        if self.fail:
            e = RuntimeError(f"{self.fail} Client Error for key {self.key}")
            e.response = type("R", (), {"status_code": self.fail})() if self.fail != "down" else None
            raise e
        return {}

    def get_accepted_licences(self, scope=None):
        return self.licences


def _cds(monkeypatch, tmp_path, text=None, env=None):
    monkeypatch.delenv("CDSAPI_KEY", raising=False)
    monkeypatch.delenv("CDSAPI_URL", raising=False)
    rc = tmp_path / ".cdsapirc"
    monkeypatch.setenv("CDSAPI_RC", str(rc))
    if text is not None:
        rc.write_text(text)
    if env:
        monkeypatch.setenv("CDSAPI_KEY", env)


def test_cds_key_states_never_show_the_key(monkeypatch, tmp_path):
    _cds(monkeypatch, tmp_path)
    assert SU.check_cds(client_factory=FakeClient)[0] == SU.INFO           # no key: optional
    _cds(monkeypatch, tmp_path, f"url: https://cds.climate.copernicus.eu/api\nkey: {KEY}\n")
    st, msg = SU.check_cds(client_factory=FakeClient)
    assert st == SU.OK and "licence accepted" in msg and KEY not in msg
    FakeClient.licences = []
    st, msg = SU.check_cds(client_factory=FakeClient)
    assert st == SU.FAIL and "accept the terms" in msg
    FakeClient.licences = [{"id": SU.ERA5_LICENCE}]
    FakeClient.fail = 401
    st, msg = SU.check_cds(client_factory=FakeClient)
    assert st == SU.FAIL and "refused" in msg and KEY not in msg
    FakeClient.fail = "down"                                   # proxy/network error: not the key's fault
    st, msg = SU.check_cds(client_factory=FakeClient)
    assert st == SU.INFO and "could not be reached" in msg and KEY not in msg
    FakeClient.fail = None
    _cds(monkeypatch, tmp_path, "url: https://cds.climate.copernicus.eu/api\nkey: 12345:" + KEY + "\n")
    assert "old CDS format" in SU.check_cds(client_factory=FakeClient)[1]
    _cds(monkeypatch, tmp_path, "url: https://cds.climate.copernicus.eu/api\n")
    assert SU.check_cds(client_factory=FakeClient)[0] == SU.FAIL           # no key line
    _cds(monkeypatch, tmp_path, env=KEY)
    st, msg = SU.check_cds(client_factory=FakeClient)
    assert st == SU.OK and "CDSAPI_KEY" in msg and KEY not in msg


def test_shoaling_analytic_matches_linear_theory():
    # deep end unchanged; at 1 m depth a 10 s wave has shoaled by sqrt(Cg(20 m) / sqrt(g h))
    assert SU.shoaling_analytic([20.0])[0] == pytest.approx(1.0)
    assert SU.shoaling_analytic([1.0])[0] == pytest.approx(np.sqrt(9.2743 / np.sqrt(9.81 * 1.0)), rel=0.02)
    sp = SU.shoaling_spec()
    assert sp["outputs"][0]["requests"][0]["table"]["file"] == "shoal.tab"


@pytest.mark.skipif(_find_exe() is None, reason="no SWAN executable")
def test_shoaling_benchmark_runs(tmp_path):
    st, msg = SU.run_shoaling(tmp_path / "shoal")
    assert st == SU.OK, msg


def test_macos_missing_gfortran_runtime_uses_homebrew(monkeypatch, tmp_path):
    exe = tmp_path / "swan.exe"
    monkeypatch.setattr(SU.paths, "swan_exe", lambda: exe)
    errs = iter(["dyld: Library not loaded: /opt/homebrew/opt/gcc/lib/gcc/current/libgfortran.5.dylib; x", None])
    monkeypatch.setattr(SU, "start_error", lambda e: next(errs))
    monkeypatch.setattr(SU.sys, "platform", "darwin")
    monkeypatch.setattr(SU.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(SU.shutil, "which", lambda n: "/opt/homebrew/bin/brew" if n == "brew" else None)
    calls = []
    monkeypatch.setattr(SU.subprocess, "run", lambda cmd, **k: calls.append(cmd))
    monkeypatch.delenv("CDSAPI_KEY", raising=False)
    monkeypatch.setenv("CDSAPI_RC", str(tmp_path / "none"))
    lines = []
    import swanagent.doctor as D                    # stop before the SWAN runs
    monkeypatch.setattr(D, "doctor", lambda **k: 1)
    SU.setup(yes=True, log=lines.append)
    assert calls == [["brew", "install", "gcc"]]
    assert any(ln.startswith("OK      runtime libraries") for ln in lines)


INTEL_ERR = "dyld[1]: Library not loaded: @rpath/libgfortran.5.dylib; x"


def _intel_mac(monkeypatch, tmp_path, errs):
    """Setup on a pretend Intel Mac with Homebrew; returns the log. Any brew call fails the test."""
    exe = tmp_path / "swan.exe"
    exe.write_text("x")
    monkeypatch.setattr(SU.paths, "swan_exe", lambda: exe)
    errs = iter(errs)
    monkeypatch.setattr(SU, "start_error", lambda e: next(errs))
    monkeypatch.setattr(SU.sys, "platform", "darwin")
    monkeypatch.setattr(SU.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(SU.shutil, "which", lambda n: "/usr/local/bin/brew" if n == "brew" else None)
    monkeypatch.setattr(SU.subprocess, "run", lambda cmd, **k: pytest.fail(f"ran {cmd}"))
    monkeypatch.delenv("CDSAPI_KEY", raising=False)
    monkeypatch.setenv("CDSAPI_RC", str(tmp_path / "none"))
    import swanagent.doctor as D                    # stop before the SWAN runs
    monkeypatch.setattr(D, "doctor", lambda **k: 1)
    return exe


def test_intel_mac_adds_libraries_without_homebrew(monkeypatch, tmp_path):
    exe = _intel_mac(monkeypatch, tmp_path, [INTEL_ERR, None])
    calls, lines = [], []
    monkeypatch.setattr(SU, "fix_dylibs", lambda e, log: calls.append(e))
    SU.setup(yes=True, log=lines.append)
    assert calls == [exe]
    assert any(ln.startswith("OK      runtime libraries") for ln in lines)


def test_intel_mac_says_what_to_do_when_the_libraries_fail(monkeypatch, tmp_path):
    _intel_mac(monkeypatch, tmp_path, [INTEL_ERR])
    monkeypatch.setattr(SU, "fix_dylibs", lambda e, log: (_ for _ in ()).throw(RuntimeError("no network")))
    lines = []
    assert SU.setup(yes=True, log=lines.append) == 1
    row = next(ln for ln in lines if ln.startswith("FAIL    runtime libraries"))
    assert "no network" in row and "--swan-from conda" in row and "brew" not in row


def test_intel_mac_check_mode_downloads_nothing(monkeypatch, tmp_path):
    _intel_mac(monkeypatch, tmp_path, [INTEL_ERR])
    monkeypatch.setattr(SU, "fix_dylibs", lambda e, log: pytest.fail("changed something in --check"))
    assert SU.setup(check_only=True, log=lambda m: None) == 1


def test_intel_mac_hints_never_name_a_homebrew_install(monkeypatch, tmp_path):
    from swanagent import mpi_setup
    monkeypatch.setattr(SU.sys, "platform", "darwin")
    monkeypatch.setattr(SU.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr("swanagent.doctor.starts", lambda exe: 0)
    monkeypatch.setattr(SU.subprocess, "run", lambda cmd, **k: SU.subprocess.CompletedProcess(
        cmd, 134, "", "dyld[1]: Library not loaded: @rpath/libgfortran.5.dylib"))
    err = SU.start_error(tmp_path / "swan.exe")
    assert "@rpath/libgfortran.5.dylib" in err and "brew" not in err
    assert "conda-forge" in mpi_setup.unix_hint()


def _fake_dmg(monkeypatch, libs, sha=None):
    """hdiutil and pkgutil replaced by copies of `libs`; returns the commands that ran."""
    import hashlib
    from pathlib import Path
    monkeypatch.setattr(SU, "download", lambda url, dest, log=print: dest.write_bytes(b"dmg"))
    monkeypatch.setattr(SU, "GFORTRAN_DMG_SHA256", sha or hashlib.sha256(b"dmg").hexdigest())
    ran = []

    def run(cmd, **k):
        ran.append(cmd[:2])
        if cmd[1] == "attach":
            (Path(cmd[cmd.index("-mountpoint") + 1]) / "gfortran.pkg").write_text("pkg")
        elif cmd[0] == "pkgutil":
            lib = Path(cmd[-1]) / "Payload" / "usr" / "local" / "gfortran" / "lib"
            lib.mkdir(parents=True)
            for n in libs:
                (lib / n).write_text(n)
        return SU.subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(SU.subprocess, "run", run)
    return ran


def test_fix_dylibs_copies_next_to_the_real_executable(monkeypatch, tmp_path):
    ran = _fake_dmg(monkeypatch, SU.GFORTRAN_DYLIBS)
    real = tmp_path / "SWAN" / "bin" / "swan.exe"
    real.parent.mkdir(parents=True)
    real.write_text("x")
    link = tmp_path / "bin" / "swan.exe"
    link.parent.mkdir()
    try:
        link.symlink_to(real)
    except OSError:
        pytest.skip("no symlinks here")
    SU.fix_dylibs(link, log=lambda m: None)
    assert {p.name for p in real.parent.iterdir()} == {"swan.exe", *SU.GFORTRAN_DYLIBS}
    assert ran[-1] == ["hdiutil", "detach"]


def test_fix_dylibs_refuses_an_unexpected_file(monkeypatch, tmp_path):
    exe = tmp_path / "swan.exe"
    exe.write_text("x")
    ran = _fake_dmg(monkeypatch, SU.GFORTRAN_DYLIBS, sha="0" * 64)
    with pytest.raises(RuntimeError, match="SHA-256"):
        SU.fix_dylibs(exe, log=lambda m: None)
    assert ran == []
    _fake_dmg(monkeypatch, SU.GFORTRAN_DYLIBS[:2])
    with pytest.raises(RuntimeError, match="libgcc_s.1.1.dylib"):
        SU.fix_dylibs(exe, log=lambda m: None)
    assert [p.name for p in tmp_path.iterdir()] == ["swan.exe"]          # nothing half copied


def test_cds_key_written_from_hidden_prompt(monkeypatch, tmp_path):
    _cds(monkeypatch, tmp_path)
    monkeypatch.setattr(SU, "check_cds", lambda: (SU.OK, "key accepted"))
    lines = []
    assert SU.write_cds_key(log=lines.append, prompt=lambda q: f"  {KEY}\n") == 0
    rc = tmp_path / ".cdsapirc"
    assert rc.read_text() == f"url: {SU.CDS_URL}\nkey: {KEY}\n"
    if sys.platform != "win32":
        assert rc.stat().st_mode & 0o077 == 0                  # owner only
    assert not any(KEY in ln for ln in lines)                  # the token is never echoed
    # existing file kept unless confirmed; old UID:KEY and junk refused; nothing written
    assert SU.write_cds_key(log=lines.append, prompt=lambda q: KEY, confirm=lambda q: False) == 1
    rc.unlink()
    assert SU.write_cds_key(log=lines.append, prompt=lambda q: "12345:" + KEY) == 1
    assert SU.write_cds_key(log=lines.append, prompt=lambda q: "my password!") == 1
    assert SU.write_cds_key(log=lines.append, prompt=lambda q: "") == 1
    assert not rc.exists()


def test_cds_key_needs_a_terminal(monkeypatch):
    monkeypatch.setattr(sys, "stdin", None)
    lines = []
    assert SU.write_cds_key(log=lines.append) == 1 and "own terminal" in lines[0]
