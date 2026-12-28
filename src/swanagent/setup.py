"""Set up a new machine in one go: SWAN, its Windows DLLs, Python extras, CDS key, a benchmark.

  swanagent setup              check everything, ask before installing SWAN or DLLs
  swanagent setup --yes        install what is missing without asking (for assistants/scripts)
  swanagent setup --check      only check and report, change nothing
  swanagent setup --swan-from FILE|conda   use a local SWAN file (offline) or conda-forge
  swanagent setup --cds-key    type your CDS token (hidden) once; writes ~/.cdsapirc and tests it
  swanagent setup --bench full also run the 12 SWAN test-bench runs (needs SWAN_REPO, ~8 min)
  swanagent setup --mpi        also build SWAN with MPI and test a 2-process run (mpi_setup.py)

Steps, each reported as OK / MISSING / FAIL / INFO:

1. Python extras: which optional packages (plot, era5, tide, validate, extremes, spectra)
   import, and the pip command for the missing ones (`python scripts/setup.py` installs them).
2. Copernicus CDS key (only ERA5 2D spectra and GTSM surge need it): found in CDSAPI_KEY or
   ~/.cdsapirc, accepted by the CDS, ERA5 licence accepted. The key is never printed,
   copied or stored. A missing or bad key does not stop the rest.
3. SWAN: finds a working swan.exe (see paths.py). When there is none it downloads the
   official SWAN 41.51 build for this system from SourceForge:
   Windows `SWAN-41.51-Windows.exe` (installer), Linux x86-64 `SWAN-41.51-Linux.tar.gz`,
   macOS `SWAN-41.51-macOS.tar.gz` / `SWAN-41.51-macOS-Silicon.tar.gz`. Tarballs unpack to
   $SWANAGENT_HOME (default ~/.local/share/swanagent) with bin/swan.exe pointing at the
   executable, which is where swanagent looks. `--swan-from` takes instead a file you
   downloaded (installer, prebuilt tarball, or the source swan4151.tar.gz, which is built
   with scripts/build_swan.sh), or `conda` (conda-forge `swan`, Linux and Intel macOS).
4. Runtime libraries. Windows: the official swan.exe lacks the gfortran/OpenMP runtime DLLs;
   they are copied from MSYS2 next to swan.exe (same as `swanagent doctor --fix-dlls`).
   macOS Apple Silicon: the official build loads Homebrew's gcc runtime; `brew install gcc`
   adds it. macOS Intel: the official build loads the runtime of the gfortran 12.1 it was
   compiled with; four libraries are copied from that gfortran's installer next to swan.exe
   (a 189 MB download, once). Homebrew is not used there: it would compile gcc for hours.
   Linux: says which runtime library is missing, if any.
5. The 2-second doctor test run, then a small benchmark with a known answer: SWAN test A21
   (shoaling of a 10 s swell on a 20 m to 0 m slope, no dissipation), Hs compared with
   linear wave theory, Hs/Hs0 = sqrt(Cg0/Cg) (agrees with the test's own .ana file within
   0.1%). Needs no data. `--bench full` adds the SWAN test bench.

Installing SWAN, DLLs, macOS libraries or Homebrew gcc is asked first (y/N); --yes answers yes, and without a terminal
(an assistant's shell) nothing is installed unless --yes is given.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

from . import paths

# tried in order (the first is the address the SWAN download page links to)
SF_URLS = ("https://swanmodel.sourceforge.io/download/zip/{}",
           "https://downloads.sourceforge.net/project/swanmodel/swan/{}",
           "https://sourceforge.net/projects/swanmodel/files/swan/{}/download")
SF_PAGE = "https://sourceforge.net/projects/swanmodel/files/swan/"
VERSION = "41.51"
CDS_URL = "https://cds.climate.copernicus.eu/api"
CDS_HOWTO = "https://cds.climate.copernicus.eu/how-to-api"
ERA5_LICENCE = "licence-to-use-copernicus-products"
# the gfortran that the official Intel macOS build was compiled with (its rpath names
# /usr/local/gfortran/lib/gcc/x86_64-apple-darwin21/12.1.0), and the libraries swan.exe loads
GFORTRAN_DMG = ("https://github.com/fxcoudert/gfortran-for-macOS/releases/download/"
                "12.1-monterey/gfortran-Intel-12.1-Monterey.dmg")
GFORTRAN_DMG_SHA256 = "ef3e1b4fa981c60bbe97aea8a67691d0040a74bc0962d9d9eaf9b00b536b97e0"
GFORTRAN_DYLIBS = ("libgfortran.5.dylib", "libgomp.1.dylib", "libgcc_s.1.1.dylib", "libquadmath.0.dylib")

EXTRAS = {           # extra -> modules it brings (import names)
    "plot": ["matplotlib", "PIL"],
    "era5": ["xarray", "pandas", "netCDF4", "zarr", "gcsfs"],
    "tide": ["s3fs", "h5py", "utide", "scipy"],
    "validate": ["xarray", "netCDF4"],
    "extremes": ["scipy"],
    "spectra": ["cfgrib", "cdsapi", "ecmwf.datastores"],
}
BASE_EXTRAS = ["plot", "era5", "tide", "validate", "extremes", "test"]

OK, MISSING, FAIL, INFO = "OK", "MISSING", "FAIL", "INFO"


# ---------------------------------------------------------------------------------------
# which official build fits this machine


def official_build(system: str | None = None, machine: str | None = None) -> str | None:
    """File name of the official SWAN build for this OS/CPU, or None when there is none."""
    system = system or platform.system()
    machine = (machine or platform.machine()).lower()
    if system == "Windows":
        return f"SWAN-{VERSION}-Windows.exe" if machine in ("amd64", "x86_64") else None
    if system == "Linux":
        return f"SWAN-{VERSION}-Linux.tar.gz" if machine in ("x86_64", "amd64") else None
    if system == "Darwin":
        return f"SWAN-{VERSION}-macOS-Silicon.tar.gz" if machine in ("arm64", "aarch64") \
            else f"SWAN-{VERSION}-macOS.tar.gz"
    return None


def file_kind(path: Path) -> str:
    """'installer' (Windows .exe), 'tarball' (gzip), 'html' (a web page instead of the file) or '?'."""
    head = Path(path).read_bytes()[:512]
    if head[:2] == b"MZ":
        return "installer"
    if head[:2] == b"\x1f\x8b":
        return "tarball"
    if b"<html" in head.lower() or b"<!doctype" in head.lower():
        return "html"
    return "?"


def is_source_tarball(path: Path) -> bool:
    """True for the SWAN source tarball (swanXXXX.tar.gz, has swanmain.ftn)."""
    try:
        with tarfile.open(path) as tf:
            return any(n.endswith("swanmain.ftn") for n in tf.getnames())
    except (tarfile.TarError, OSError):
        return False


def download(url: str, dest: Path, log=print) -> Path:
    log(f"downloading {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "swanagent-setup"})
    with urllib.request.urlopen(req, timeout=300) as r, open(dest, "wb") as fh:
        shutil.copyfileobj(r, fh)
    if file_kind(dest) == "html":
        raise RuntimeError(f"{url} returned a web page, not the file")
    return dest


# ---------------------------------------------------------------------------------------
# installing


def find_swan_in(folder: Path) -> Path | None:
    """The SWAN executable inside an unpacked build (swan.exe, else a file named swan)."""
    hits = sorted(p for p in folder.rglob("swan.exe") if p.is_file())
    hits += sorted(p for p in folder.rglob("swan") if p.is_file())
    return hits[0] if hits else None


def install_tarball(tarball: Path, home: Path = None, log=print) -> Path:
    """Unpack a prebuilt SWAN tarball into HOME/<name> and point HOME/bin/swan.exe at it."""
    home = Path(home or paths.HOME)
    name = re.sub(r"\.tar\.gz$|\.tgz$", "", Path(tarball).name)
    dest = home / name
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    with tarfile.open(tarball) as tf:
        try:
            tf.extractall(dest, filter="data")
        except TypeError:                                    # Python < 3.12 without filter
            tf.extractall(dest)
    exe = find_swan_in(dest)
    if exe is None:
        raise RuntimeError(f"no swan executable in {tarball.name}")
    exe.chmod(exe.stat().st_mode | 0o755)
    link = home / "bin" / "swan.exe"
    link.parent.mkdir(parents=True, exist_ok=True)
    if link.is_symlink() or link.exists():
        link.unlink()
    try:
        link.symlink_to(exe)
    except OSError:                                           # no symlinks: copy the folder's exe
        shutil.copy2(exe, link)
    log(f"installed {exe} (linked as {link})")
    return link


def installer_args(installer: Path) -> list[str]:
    """Silent switches for the Windows installer when its type is recognised, else []."""
    data = Path(installer).read_bytes()
    if b"Nullsoft" in data or b"NSIS" in data:
        return ["/S"]
    if b"Inno Setup" in data:
        return ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER"]
    return []


def run_installer(installer: Path, log=print) -> None:
    args = installer_args(installer)
    if args:
        log(f"running {installer.name} {' '.join(args)} (silent install, default folder)")
    else:
        log(f"starting {installer.name}: click through it and keep the default folder")
    r = subprocess.run([str(installer), *args])
    if r.returncode not in (0, 3010):                         # 3010: reboot later
        raise RuntimeError(f"{installer.name} exited with status {r.returncode}")
    time.sleep(2)


def build_from_source(tarball: Path, log=print) -> None:
    script = Path(__file__).resolve().parents[2] / "scripts" / "build_swan.sh"
    if not script.exists():
        raise RuntimeError("scripts/build_swan.sh not found: run setup from a clone of swan-agent")
    if not shutil.which("bash"):
        raise RuntimeError("building from source needs bash, gfortran, make and perl "
                           "(on Windows use the official installer instead)")
    log(f"building SWAN from {tarball.name} (OpenMP), a few minutes")
    r = subprocess.run(["bash", str(script), str(tarball), "omp"])
    if r.returncode:
        raise RuntimeError(f"build_swan.sh failed (status {r.returncode})")


def conda_install(log=print) -> None:
    conda = shutil.which("mamba") or shutil.which("conda")
    if not conda:
        raise RuntimeError("conda/mamba not found")
    log(f"{Path(conda).name} install -y -c conda-forge swan")
    if subprocess.run([conda, "install", "-y", "-c", "conda-forge", "swan"]).returncode:
        raise RuntimeError("conda install failed (conda-forge has swan for Linux and Intel macOS)")


def install_swan(source: str | None = None, log=print) -> None:
    """Install SWAN from `source` (a file, 'conda') or the official build for this machine."""
    if source == "conda":
        return conda_install(log)
    if source:
        f = Path(source).expanduser()
        if not f.is_file():
            raise RuntimeError(f"{f} is not a file")
    else:
        name = official_build()
        if name is None:
            raise RuntimeError(
                f"there is no official SWAN build for {platform.system()} {platform.machine()}: "
                "use --swan-from conda, or build from source with --swan-from swan4151.tar.gz")
        dl = paths.HOME / "downloads"
        dl.mkdir(parents=True, exist_ok=True)
        f = dl / name
        for url in SF_URLS:
            try:
                download(url.format(name), f, log)
                break
            except (OSError, RuntimeError) as e:
                log(f"  failed: {e}")
        else:
            f.unlink(missing_ok=True)
            raise RuntimeError(f"could not download {name}. Download it by hand from "
                               f"{SF_PAGE} and run `swanagent setup --swan-from PATH`")
    kind = file_kind(f)
    if kind == "installer":
        if sys.platform != "win32":
            raise RuntimeError(f"{f.name} is the Windows installer")
        run_installer(f, log)
    elif kind == "tarball":
        if is_source_tarball(f):
            build_from_source(f, log)
        else:
            install_tarball(f, log=log)
    else:
        raise RuntimeError(f"{f.name} is neither the SWAN installer nor a SWAN tarball")


def intel_mac() -> bool:
    return sys.platform == "darwin" and platform.machine().lower() in ("x86_64", "amd64")


def fix_dylibs(exe: Path, log=print) -> list[str]:
    """Intel Mac: copy the gfortran/OpenMP runtime of gfortran 12.1 next to `exe`.

    swan.exe looks in its own folder first (rpath @loader_path), so nothing is installed
    system-wide and no administrator is needed. The installer image is checked by SHA-256,
    unpacked in a temporary folder and deleted afterwards."""
    dest = Path(exe).resolve().parent
    if not os.access(dest, os.W_OK):
        raise RuntimeError(f"cannot write to {dest}")
    with tempfile.TemporaryDirectory(prefix="swanagent-gfortran-") as tmp:
        dmg, mnt, pkg = Path(tmp) / "gfortran.dmg", Path(tmp) / "mnt", Path(tmp) / "pkg"
        download(GFORTRAN_DMG, dmg, log)
        with open(dmg, "rb") as fh:
            digest = hashlib.sha256()
            for block in iter(lambda: fh.read(1 << 20), b""):
                digest.update(block)
        if digest.hexdigest() != GFORTRAN_DMG_SHA256:
            raise RuntimeError(f"{GFORTRAN_DMG} does not have the expected SHA-256; not used")
        mnt.mkdir()
        _run_tool("hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", mnt, dmg)
        try:
            image = next(mnt.rglob("gfortran.pkg"), None)
            if image is None:
                raise RuntimeError("no gfortran.pkg in the gfortran installer image")
            _run_tool("pkgutil", "--expand-full", image, pkg)
        finally:
            subprocess.run(["hdiutil", "detach", "-force", str(mnt)], capture_output=True)
        found = {n: next((p for p in pkg.rglob(n) if p.is_file()), None) for n in GFORTRAN_DYLIBS}
        lost = [n for n, p in found.items() if p is None]
        if lost:
            raise RuntimeError(f"not in the gfortran installer: {', '.join(lost)}")
        for name, src in found.items():
            shutil.copy2(src, dest / name)
    log(f"copied to {dest}: {', '.join(GFORTRAN_DYLIBS)}")
    return list(GFORTRAN_DYLIBS)


def _run_tool(*cmd) -> None:
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"{cmd[0]} failed (status {r.returncode}): {(r.stderr or '').strip()[:200]}")


def start_error(exe: Path) -> str | None:
    """Why `exe` cannot start (missing libraries etc.), or None when it starts."""
    from .doctor import starts, DLL_ERRORS
    code = starts(exe)
    if sys.platform == "win32":
        return f"runtime DLLs are {DLL_ERRORS[code]}" if code in DLL_ERRORS else None
    with tempfile.TemporaryDirectory() as tmp:
        try:
            r = subprocess.run([str(exe)], cwd=tmp, input="", capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired:
            return None
        except OSError as e:
            return str(e)
    msg = (r.stderr or "") + (r.stdout or "")
    if r.returncode in (126, 127) or "shared librar" in msg or "Library not loaded" in msg:
        line = next((ln for ln in msg.splitlines() if "librar" in ln.lower()), msg.strip()[:200])
        if intel_mac():                     # never `brew install gcc`: it compiles gcc for hours
            return (f"{line.strip()}; `swanagent setup --yes` copies the gfortran runtime next to "
                    "swan.exe, or use --swan-from conda")
        hint = ("brew install gcc" if sys.platform == "darwin"
                else "sudo apt install libgfortran5 libgomp1 (or dnf install libgfortran libgomp)")
        return f"{line.strip()}; install the gfortran runtime ({hint}) or use --swan-from conda"
    return None


# ---------------------------------------------------------------------------------------
# checks


def check_extras() -> tuple[str, list[str]]:
    missing = [x for x, mods in EXTRAS.items() if any(_no_module(m) for m in mods)]
    if not missing:
        return OK, []
    return (MISSING if set(missing) - {"spectra"} else INFO), missing


def _no_module(m: str) -> bool:
    try:
        return importlib.util.find_spec(m) is None
    except (ModuleNotFoundError, ValueError):
        return True


def pip_command(extras) -> str:
    root = Path(__file__).resolve().parents[2]
    target = f'"{root}[{",".join(extras)}]"' if (root / "pyproject.toml").exists() \
        else f'"swan-agent[{",".join(extras)}]"'
    return f"python -m pip install -e {target}"


def cdsapirc() -> Path:
    return Path(os.environ.get("CDSAPI_RC", Path.home() / ".cdsapirc"))


def read_cds_config() -> tuple[str | None, str | None, str]:
    """(url, key, where) from CDSAPI_URL/CDSAPI_KEY or the .cdsapirc file; the key stays here."""
    url, key = os.environ.get("CDSAPI_URL"), os.environ.get("CDSAPI_KEY")
    if key:
        return url or CDS_URL, key.strip(), "the CDSAPI_KEY environment variable"
    rc = cdsapirc()
    if rc.is_file():
        cfg = {}
        for line in rc.read_text(errors="replace", encoding="utf-8").splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                cfg[k.strip().lower()] = v.strip()
        return cfg.get("url") or url or CDS_URL, cfg.get("key"), str(rc)
    return None, None, ""


def check_cds(online: bool = True, client_factory=None) -> tuple[str, str]:
    """Status and message for the CDS key. Never returns or logs the key itself."""
    url, key, where = read_cds_config()
    howto = f"get a free key at {CDS_HOWTO} and put it in {cdsapirc()} or CDSAPI_KEY"
    if not where:
        return INFO, f"no CDS key (only ERA5 2D spectra and GTSM surge need one): {howto}"
    if not key:
        return FAIL, f"{where} has no 'key:' line: {howto}"
    if re.fullmatch(r"\d+:[0-9a-fA-F-]{20,}", key):
        return FAIL, (f"the key in {where} is the old CDS format (UID:KEY), which the new CDS "
                      f"(since Sept 2024) refuses: {howto}")
    if "cds.climate.copernicus.eu" not in url:
        return INFO, f"key found in {where} for {url} (not the Copernicus CDS; not tested)"
    if not online:
        return OK, f"key found in {where} (not tested: --check-offline)"
    try:
        if client_factory is None:
            from ecmwf.datastores import Client as client_factory
    except ImportError:
        return OK, f"key found in {where} (not tested: install the spectra extra to test it)"
    try:
        # few quick tries: the client's default is 500 tries 2 minutes apart
        client = client_factory(url=url, key=key, progress=False, timeout=30,
                                maximum_tries=2, retry_after=5)
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            client.check_authentication()
    except Exception as e:                                                 # noqa: BLE001
        code = getattr(getattr(e, "response", None), "status_code", None)
        if code in (401, 403):
            return FAIL, f"the CDS refused the key in {where}: {howto}"
        text = str(e).replace(key, "***")
        return INFO, f"key found in {where}, but the CDS could not be reached to test it ({text[:120]})"
    try:
        ids = {(lic.get("id") or "") for lic in client.get_accepted_licences(scope="dataset")}
    except Exception:                                                      # noqa: BLE001
        return OK, f"key in {where} accepted by the CDS (licences not checked)"
    if ERA5_LICENCE not in ids:
        return FAIL, (f"key in {where} works, but the Copernicus licence is not accepted yet: log "
                      "in, open https://cds.climate.copernicus.eu/datasets/reanalysis-era5-complete "
                      "?tab=download and accept the terms at the bottom")
    return OK, f"key in {where} accepted by the CDS, ERA5 licence accepted"


def write_cds_key(log=print, prompt=None, confirm=None) -> int:
    """Ask for the CDS token with hidden typing and write ~/.cdsapirc (owner-only on Linux/macOS).

    The token is read from the terminal only (never a command-line argument, which would
    land in the shell history) and is never printed. Then the key is tested."""
    import getpass
    if prompt is None:
        if not sys.stdin or not sys.stdin.isatty():
            log("FAIL    CDS key: --cds-key needs a terminal to type the token in. Run "
                "`python -m swanagent setup --cds-key` in your own terminal (not through an assistant).")
            return 1
        prompt = getpass.getpass
        confirm = confirm or (lambda q: input(q).strip().lower() in ("y", "yes"))
    rc = cdsapirc()
    if os.environ.get("CDSAPI_KEY"):
        log("        note: CDSAPI_KEY is set in this environment and wins over the file; "
            "remove it to use the file")
    log(f"Copy your Personal Access Token from your profile page at "
        f"https://cds.climate.copernicus.eu (see {CDS_HOWTO}).")
    token = (prompt("CDS Personal Access Token (typing is hidden): ") or "").strip()
    if not token:
        log("FAIL    CDS key: nothing typed, nothing written")
        return 1
    if re.fullmatch(r"\d+:[0-9a-fA-F-]{20,}", token):
        log("FAIL    CDS key: that is the old CDS format (UID:KEY); copy the new Personal Access "
            "Token from your profile page instead. Nothing written.")
        return 1
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,}", token):
        log("FAIL    CDS key: that does not look like a CDS token (letters, digits and dashes, "
            "like 0123abcd-...). Nothing written.")
        return 1
    if rc.exists() and confirm and not confirm(f"{rc} exists. Replace it? [y/N] "):
        log("        kept the existing file; nothing written")
        return 1
    rc.write_text(f"url: {CDS_URL}\nkey: {token}\n", encoding="utf-8")
    if os.name != "nt":
        rc.chmod(0o600)
    log(f"OK      wrote {rc}" + ("" if os.name == "nt" else " (readable by you only)"))
    del token
    st, msg = check_cds()
    log(f"{st:<8}CDS key: {msg}")
    return 0 if st == OK else 1


# ---------------------------------------------------------------------------------------
# benchmark with a known answer (SWAN test A21, shoaling)


def shoaling_spec() -> dict:
    """SWAN test A21 run 1 as a swangen spec, reduced to the transect output."""
    import yaml
    sp = yaml.safe_load((paths.SPEC_DIR / "a21sho01.yaml").read_text(encoding="utf-8"))
    sp["project"] = {"name": "setupA21", "nr": "A21"}
    sp["outputs"] = [o for o in sp["outputs"] if "curve" in o]
    sp["outputs"][0]["requests"] = [{"table": {"header": True, "file": "shoal.tab",
                                               "quantities": ["DIST", "DEP", "HS"]}}]
    sp.pop("layout", None)
    sp.pop("test", None)
    return sp


def shoaling_analytic(depth, depth0: float = 20.0, period: float = 10.0):
    """Hs/Hs0 from linear theory (energy flux conserved, normal incidence)."""
    import numpy as np
    from swancheck.coastal import group_velocity
    cg0, _ = group_velocity(1 / period, depth0)
    cg, _ = group_velocity(1 / period, np.asarray(depth, float))
    return np.sqrt(cg0 / cg)


def run_shoaling(workdir: Path, threads: int | None = None, tol: float = 0.02,
                 mpi: int | None = None) -> tuple[str, str]:
    import numpy as np
    from .pipeline import run_spec
    from swancheck.parsers import parse_table
    with tempfile.TemporaryDirectory() as inp:
        # depth 20 m along y = 0 (the wave side) to 0 m at y = 4000 m; IDLA 1 starts at the top row
        Path(inp, "a21shoa.bot").write_text("0. 0.\n20. 20.\n", encoding="utf-8")
        out = run_spec(shoaling_spec(), workdir, input_dir=inp, name="setupA21",
                       timeout=600, omp_threads=threads, mpi=mpi)
    tab_file = Path(workdir) / "shoal.tab"
    if out.stage != "check" and not tab_file.exists():
        return FAIL, f"SWAN run failed: {out.error or out.status}"
    t = parse_table(tab_file)
    dist, dep, hs = t["DIST"], t["DEP"], t["HS"]
    m = ~np.isnan(hs) & (dep >= 0.5) & (dist <= 3800)
    rel = np.abs(hs[m] - shoaling_analytic(dep[m])) / shoaling_analytic(dep[m])
    mx = float(rel.max())
    at = float(dep[m][rel.argmax()])
    hs_end = float(hs[m][-1])
    msg = (f"shoaling (SWAN test A21): max Hs error vs linear theory {mx:.2%} at {at:.1f} m depth, "
           f"{int(m.sum())} points, Hs 1.00 -> {hs_end:.2f} m (tolerance {tol:.0%})")
    return (OK if mx <= tol else FAIL), msg


# ---------------------------------------------------------------------------------------


def _ask(question: str, yes: bool, check_only: bool, log) -> bool:
    if check_only:
        return False
    if yes:
        return True
    if not sys.stdin or not sys.stdin.isatty():
        log(f"      (not asked: {question} Rerun with --yes to allow it.)")
        return False
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


def setup(yes: bool = False, check_only: bool = False, swan_from: str | None = None,
          bench: str = "small", threads: int | None = None, cds_online: bool = True,
          workdir: str | Path | None = None, log=print, mpi: bool = False) -> int:
    """Run every step; returns 0 when SWAN runs and the benchmark passes.
    mpi=True adds the MPI build and its 2-process benchmark (see mpi_setup.py)."""
    rows: list[tuple[str, str, str]] = []

    def report(step, status, msg):
        rows.append((step, status, msg))
        log(f"{status:<8}{step}: {msg}")

    log(f"swan-agent setup on {platform.system()} {platform.machine()}, Python "
        f"{platform.python_version()} ({sys.executable})")

    # 1. python extras
    st, missing = check_extras()
    report("python packages", st, "all optional extras import" if not missing else
           f"missing extras {', '.join(missing)}: {pip_command(missing)}"
           + (" (spectra is only for ERA5 2D spectra / GTSM via the CDS)" if "spectra" in missing else ""))

    # 2. CDS key (optional; checked first so it is reported even when SWAN is missing)
    st, msg = check_cds(online=cds_online)
    report("CDS key", st, msg)

    # 3. SWAN
    exe = None
    try:
        exe = paths.swan_exe()
    except FileNotFoundError:
        pass
    if exe is None or swan_from:
        what = swan_from or official_build() or "nothing (no official build for this machine)"
        log(f"        SWAN: {'not found; ' if exe is None else ''}would install from {what}"
            + ("" if swan_from else f" ({SF_PAGE}); SWAN is GPL software by TU Delft"))
        if _ask(f"Download and install SWAN {VERSION} from {what}?", yes, check_only, log):
            try:
                install_swan(swan_from, log)
                exe = paths.swan_exe()
            except (OSError, RuntimeError, FileNotFoundError) as e:
                report("SWAN", FAIL, str(e))
                exe = None
        if exe is None:
            if not any(r[0] == "SWAN" for r in rows):
                report("SWAN", MISSING, "no SWAN executable; run `swanagent setup --yes` to install "
                                        "it, or see docs/install.md, section 'SWAN itself'")
            return _finish(rows, log)
    report("SWAN", OK, str(exe))

    # 4. runtime libraries (Windows DLLs)
    err = start_error(exe)
    if err and sys.platform == "win32":
        log(f"        swan.exe cannot start: its {err}")
        if _ask("Download the gfortran/OpenMP runtime DLLs from MSYS2 (repo.msys2.org) "
                "next to swan.exe?", yes, check_only, log):
            from .doctor import fix_dlls
            try:
                fix_dlls(exe, log)
            except (OSError, RuntimeError) as e:
                report("runtime DLLs", FAIL, f"{e} (a folder under Program Files needs an administrator shell)")
                return _finish(rows, log)
            err = start_error(exe)
        if err:
            report("runtime DLLs", FAIL, f"swan.exe still cannot start ({err}); "
                                         "`swanagent setup --yes` adds the DLLs")
            return _finish(rows, log)
        report("runtime DLLs", OK, f"added next to {exe}")
    elif err:
        if intel_mac() and "@rpath/" in err:
            log(f"        swan.exe cannot start: {err.split(';')[0]}")
            if _ask("Download the gfortran 12.1 installer (189 MB, GitHub) and copy its four runtime "
                    "libraries next to swan.exe?", yes, check_only, log):
                try:
                    fix_dylibs(exe, log)
                except (OSError, RuntimeError, subprocess.SubprocessError) as e:
                    report("runtime libraries", FAIL, f"{e}. Other way: --swan-from conda "
                           "(conda-forge SWAN, needs conda or mamba; runs on one core unless --mpi is used)")
                    return _finish(rows, log)
                err = start_error(exe)
                if not err:
                    report("runtime libraries", OK, f"added next to {Path(exe).resolve()}")
        # the official Apple Silicon build links Homebrew's gcc (libgfortran/libgomp under
        # /opt/homebrew): `brew install gcc` puts them there. On Intel Macs Homebrew has no
        # prebuilt gcc any more and compiles it for hours, and swan.exe does not look there.
        elif sys.platform == "darwin" and not intel_mac() and "libgfortran" in err and shutil.which("brew"):
            log(f"        swan.exe cannot start: {err.split(';')[0]}")
            if _ask("Install the gfortran runtime with Homebrew (brew install gcc, a few minutes)?",
                    yes, check_only, log):
                subprocess.run(["brew", "install", "gcc"])
                err = start_error(exe)
                if not err:
                    report("runtime libraries", OK, "gfortran runtime installed with Homebrew (gcc)")
        if err:
            report("runtime libraries", FAIL, err)
            return _finish(rows, log)

    # 5. doctor test run and benchmark
    if not check_only:
        from .doctor import doctor
        lines = []
        code = doctor(threads=threads, log=lines.append)
        report("test run", OK if code == 0 else FAIL, lines[-1].split("  ", 1)[-1] if lines else "?")
        if code == 0:
            wd = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="swanagent-setup-"))
            st, msg = run_shoaling(wd / "shoaling", threads)
            report("benchmark", st, msg)
            if bench == "full":
                _full_bench(wd / "bench", threads, report)
            if not workdir:
                shutil.rmtree(wd, ignore_errors=True)
    else:
        report("test run", INFO, "skipped (--check)")
    if mpi:
        from .mpi_setup import setup_mpi
        setup_mpi(yes, check_only, swan_from, threads, report,
                  lambda q: _ask(q, yes, check_only, log), log)
    return _finish(rows, log)


def _full_bench(root: Path, threads, report) -> None:
    try:
        paths.swan_repo()
    except FileNotFoundError as e:
        report("test bench", INFO, f"skipped: {e}")
        return
    from .bench import run_benchmarks
    rows = run_benchmarks(root, omp_threads=threads, log=lambda m: None)
    n = {s: sum(r["status"] == s for r in rows) for s in ("PASS", "WARN", "FAIL")}
    report("test bench", FAIL if n["FAIL"] else OK,
           f"{len(rows)} runs: {n['PASS']} PASS, {n['WARN']} WARN, {n['FAIL']} FAIL "
           "(expected 10 PASS, 2 WARN: the Haringvliet field runs)")


def _finish(rows, log) -> int:
    log("\nsummary")
    for step, st, msg in rows:
        log(f"  {st:<8}{step}")
    if any(r[0] == "CDS key" and r[1] == FAIL for r in rows):
        log("\nThe CDS key line failed: ERA5 2D spectra and GTSM surge downloads will not work "
            "until it is fixed; everything else does.")
    bad = [r for r in rows if r[1] in (FAIL, MISSING) and r[0] not in ("python packages", "CDS key")]
    if bad:
        log("\nNot ready yet: fix the FAIL / MISSING lines above and run setup again.")
        return 1
    if any(r[0] == "benchmark" and r[1] == OK for r in rows):
        log("\nReady. Try: python -m swanagent request examples/sloping_beach.yaml -o runs/beach")
    else:
        log("\nNothing failed, but the SWAN runs were not done (--check).")
    return 0
