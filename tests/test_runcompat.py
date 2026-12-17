"""RUN-01 PR 2: resolved inputs, content hashes and reuse decisions (B01-B22)."""
import copy
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from swanagent import batch as B
from swanagent import runcompat as RC
from swanagent import runinputs as RI
from swanagent import runrecord as RR
from swan_runner import identity as ID

SID = Path(__file__).parent / "fixtures" / "solver_identity"
SOLVER = json.loads((SID / "serial_reference.json").read_text(encoding="utf-8"))


def sid(name):
    return json.loads((SID / f"{name}.json").read_text(encoding="utf-8"))


def keep_meta_write(p: Path, data: bytes):
    st = p.stat()
    p.write_bytes(data)
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))


def site(tmp_path, name="A", bathy=b"0 0 10\n1 0 12\n" * 200):
    d = tmp_path / name
    (d / "data").mkdir(parents=True)
    (d / "data" / "grid.asc").write_bytes(bathy)
    req = {"name": name, "domain": {"length": [4000, 4000], "resolution": 100},
           "bathymetry": {"esri": "data/grid.asc"}, "waves": {"hs": 1.0, "tp": 8, "dir": 270}}
    return d, req


def current(d, req, extra=(), solver=None, reader=open):
    r = RI.resolve(req, d, extra=extra, case_key=req["name"], reader=reader)
    return {"request": r["request"], "inputs": r["inputs"], "solver": copy.deepcopy(solver or SOLVER)}


def record(cur, state="complete", status="PASS"):
    return {"schema": RR.SCHEMA, "producer": {"version": "0.3.0.dev", "commit": None},
            "case": {"key": "A", "attempt": "a1", "parent": None, "state": state},
            "request": cur["request"], "inputs": cur["inputs"], "solver": cur["solver"],
            "compat": None, "outputs": None, "evidence": {"provenance": None, "provider_history": None,
                                                           "quality": None},
            "completion": None if state in ("planned", "running") else {"status": status, "codes": [], "text": ""}}


def codes(d):
    return [r["code"] for r in d["reasons"]]


def check_valid(d, prior):
    r = copy.deepcopy(prior)
    r["compat"] = d
    assert RR.validate(r) == [], RR.validate(r)
    assert all(isinstance(v, str) for x in d["reasons"] for v in x.values())


# ------------------------------------------------------------------ the gap PR 2 closes
def test_false_reuse_legacy_fingerprint_vs_content_hash(tmp_path, monkeypatch):
    """Legacy batch.fingerprint misses both changes below; the run-record inputs catch both."""
    # (1) data selected through a folder the request names, not the file itself
    for c in "AB":
        (tmp_path / c / "cache").mkdir(parents=True)
        (tmp_path / c / "cache" / "bathy.xyz").write_bytes(b"0 0 10\n1 0 12\n" * 100)
        (tmp_path / c / f"{c}.yaml").write_text(f"name: {c}\ncache_dir: cache\nwaves: {{hs: 1, tp: 8, dir: 270}}\n")
    a = tmp_path / "A" / "cache" / "bathy.xyz"
    legacy = B.fingerprint(tmp_path / "A" / "A.yaml")
    req = {"name": "A", "cache_dir": "cache", "waves": {"hs": 1, "tp": 8, "dir": 270}}
    before = current(tmp_path / "A", req)
    keep_meta_write(a, a.read_bytes().replace(b"12", b"13"))
    assert B.fingerprint(tmp_path / "A" / "A.yaml") == legacy          # legacy: false reuse
    d = RC.decide(record(before), current(tmp_path / "A", req))
    assert d["decision"] == "rerun" and "input_changed" in codes(d)
    # (2) large-file size+mtime fallback (threshold lowered for the test only)
    big = tmp_path / "C" / "grid.asc"
    big.parent.mkdir()
    big.write_bytes(b"x" * 4096)
    (tmp_path / "C" / "C.yaml").write_text("name: C\nbathymetry: {esri: grid.asc}\nwaves: {hs: 1, tp: 8, dir: 270}\n")
    monkeypatch.setattr(B, "FULL_HASH_MAX", 1024)
    legacy = B.fingerprint(tmp_path / "C" / "C.yaml")
    req = {"name": "C", "bathymetry": {"esri": "grid.asc"}, "waves": {"hs": 1, "tp": 8, "dir": 270}}
    before = current(tmp_path / "C", req)
    keep_meta_write(big, b"x" * 4095 + b"y")
    assert B.fingerprint(tmp_path / "C" / "C.yaml") == legacy
    assert codes(RC.decide(record(before), current(tmp_path / "C", req)))[0] == "input_changed"


# ------------------------------------------------------------------ B01-B05 identity
def test_b01_same_case_twice_and_fresh_process(tmp_path):
    d, req = site(tmp_path)
    a, b = current(d, req), current(d, req)
    dec = RC.decide(record(a), b)
    assert dec == RC.decide(record(a), b) and codes(dec) == ["identical"] and dec["decision"] == "reuse"
    check_valid(dec, record(a))
    code = ("import json,sys;from swanagent import runinputs as RI;"
            f"print(json.dumps(RI.resolve({req!r}, sys.argv[1])['request']))")
    out = subprocess.run([sys.executable, "-c", code, str(d)], capture_output=True, text=True,
                         env={**os.environ, "PYTHONHASHSEED": "123"}, check=True).stdout
    assert json.loads(out) == a["request"]


def test_b02_auto_cache_bytes_change_only_affects_that_case(tmp_path):
    reads = []

    def reader(p, mode):
        reads.append(Path(p).name)
        return open(p, mode)
    cases = {}
    for c in "AB":
        d, req = site(tmp_path, c)
        (d / "cache").mkdir()
        (d / "cache" / f"tile_{c}.nc").write_bytes(c.encode() * 5000)
        extra = [{"id": "provider.gebco", "role": "bathymetry", "origin": "cache",
                  "path": d / "cache" / f"tile_{c}.nc", "locator": f"cache/tile_{c}.nc"}]
        cases[c] = (d, req, extra, record(current(d, req, extra, reader=reader)))
    assert {"tile_A.nc", "tile_B.nc"} <= set(reads)
    t = cases["A"][0] / "cache" / "tile_A.nc"
    keep_meta_write(t, b"Z" + t.read_bytes()[1:])
    for c, want in (("A", "rerun"), ("B", "reuse")):
        d, req, extra, prior = cases[c]
        dec = RC.decide(prior, current(d, req, extra))
        assert dec["decision"] == want, dec
    assert codes(RC.decide(cases["A"][3], current(*cases["A"][:3])))[0] == "input_changed"


def test_b03_multichunk_streaming_matches_independent_hash(tmp_path, monkeypatch):
    monkeypatch.setattr(RI, "CHUNK", 1000)
    d, req = site(tmp_path, bathy=os.urandom(10_500))
    f = d / "data" / "grid.asc"
    sizes = []

    def reader(p, mode):
        fh = open(p, mode)
        real = fh.read
        fh_read = lambda n=-1: (sizes.append(n), real(n))[1]   # noqa: E731
        fh.read = fh_read
        return fh
    a = current(d, req, reader=reader)
    assert a["inputs"][0]["sha256"] == hashlib.sha256(f.read_bytes()).hexdigest() and set(sizes) == {1000}
    keep_meta_write(f, f.read_bytes()[:-1] + bytes([f.read_bytes()[-1] ^ 1]))
    assert codes(RC.decide(record(a), current(d, req)))[0] == "input_changed"


def test_b04_mtime_move_and_order_do_not_matter(tmp_path):
    d, req = site(tmp_path)
    a = current(d, req)
    os.utime(d / "data" / "grid.asc", ns=(1, 10 ** 18))
    assert RC.decide(record(a), current(d, req))["decision"] == "reuse"
    moved = tmp_path / "elsewhere" / "deep"
    moved.mkdir(parents=True)
    (d / "data").rename(moved / "data")
    dec = RC.decide(record(a), current(moved, req))
    assert dec["decision"] == "reuse"
    prior = record(a)
    prior["inputs"] = list(reversed(prior["inputs"]))
    assert RC.decide(prior, current(moved, req))["decision"] == "reuse"
    assert str(tmp_path) not in RR.dumps(record(current(moved, req)))


def test_b05_key_order_and_raw_bytes(tmp_path):
    d, req = site(tmp_path)
    a = RI.resolve(req, d, raw=b"name: A\n")
    re_ordered = dict(reversed(list(req.items())))
    b = RI.resolve(re_ordered, d, raw=b"# reformatted\nname:   A\n")
    assert a["request"]["raw_sha256"] != b["request"]["raw_sha256"]
    assert a["request"]["physics_sha256"] == b["request"]["physics_sha256"]
    explicit = {**req, "physics": "propagation"}         # writing a default out: conservative rerun
    assert RI.resolve(explicit, d)["request"]["physics_sha256"] != a["request"]["physics_sha256"]


# ------------------------------------------------------------------ B06-B08 physics and bindings
@pytest.mark.parametrize("change,ok", [
    (lambda r: r.update(title="Storm run"), True),
    (lambda r: r["waves"].update(hs=1.5), False),
    (lambda r: r["domain"].update(resolution=50), False),
    (lambda r: r.update(time={"start": "2024-01-01T00:00", "end": "2024-01-01T06:00", "step": "10 min"}), False),
    (lambda r: r.update(map=False), False),
    (lambda r: r.update(points=[{"name": "P", "x": 1, "y": 2}]), False),
    (lambda r: r.update(unknown_knob=3), False),
])
def test_b06_b07_presentation_vs_physics(tmp_path, change, ok):
    d, req = site(tmp_path)
    a = current(d, req)
    req2 = copy.deepcopy(req)
    change(req2)
    dec = RC.decide(record(a), current(d, req2))
    assert (dec["decision"] == "reuse") is ok
    if not ok:
        assert codes(dec) == ["physics_changed"]


def test_b07_ordered_sequence_not_sorted(tmp_path):
    d, req = site(tmp_path)
    req["points"] = [{"name": "P1", "x": 1, "y": 1}, {"name": "P2", "x": 2, "y": 2}]
    a = current(d, req)
    req["points"].reverse()
    assert codes(RC.decide(record(a), current(d, req))) == ["physics_changed"]


def test_b08_swapped_bindings_same_hash_multiset(tmp_path):
    d, req = site(tmp_path)
    (d / "data" / "w.bnd").write_bytes(b"spectra bytes")
    req["waves"] = {"file": "data/w.bnd"}
    a = current(d, req)
    g, w = (d / "data" / "grid.asc").read_bytes(), (d / "data" / "w.bnd").read_bytes()
    keep_meta_write(d / "data" / "grid.asc", w)
    keep_meta_write(d / "data" / "w.bnd", g)                # same multiset of hashes, slots swapped
    dec = RC.decide(record(a), current(d, req))
    assert [r["field"] for r in dec["reasons"]] == ["inputs.bathymetry.esri.path", "inputs.waves.file"]
    prior = record(a)
    prior["inputs"][1]["role"] = "forcing"            # relabel a role
    keep_meta_write(d / "data" / "grid.asc", g)
    keep_meta_write(d / "data" / "w.bnd", w)
    assert [r["detail"] for r in RC.decide(prior, current(d, req))["reasons"]] == ["role changed"]
    with pytest.raises(ValueError, match="duplicate"):
        RI.resolve(req, d, extra=[{"id": "bathymetry.esri.path", "path": d / "data" / "grid.asc"}])
    added = current(d, req, extra=[{"id": "deck", "role": "deck", "origin": "generated", "path": d / "data" / "w.bnd"}])
    assert [r for r in RC.decide(record(a), added)["reasons"] if r["field"] == "inputs.deck"][0]["detail"] == "added"


# ------------------------------------------------------------------ B09-B13 availability
def test_b09_missing_denied_and_unresolved(tmp_path):
    d, req = site(tmp_path)
    a = record(current(d, req))

    def deny(p, mode):
        raise PermissionError(p)
    assert codes(RC.decide(a, current(d, req, reader=deny))) == ["input_unresolved"]
    nobytes = [{"id": "provider.era5", "role": "forcing", "origin": "provider", "path": None,
                "locator": "provider:era5/2024-01"}]
    dec = RC.decide(a, current(d, req, nobytes))
    assert "input_unresolved" in codes(dec) and dec["decision"] == "rerun"
    (d / "data" / "grid.asc").unlink()
    cur = current(d, req)
    assert cur["inputs"][0]["state"] == "missing" and codes(RC.decide(a, cur)) == ["input_missing"]
    assert RI.resolve(req, d)["problems"][0]["code"] == "input_missing"


def test_b09_named_but_absent_data_file_is_missing_not_ignored(tmp_path):
    d, req = site(tmp_path)
    req["waves"] = {"file": "data/nothere.bnd"}
    e = [x for x in current(d, req)["inputs"] if x["id"] == "waves.file"][0]
    assert e["state"] == "missing" and e["required"]


def test_b10_file_replaced_while_hashing(tmp_path):
    d, req = site(tmp_path)
    f = d / "data" / "grid.asc"
    n = {"i": 0}

    def flaky(p, mode):
        fh = open(p, mode)
        n["i"] += 1
        keep = f.read_bytes()
        f.write_bytes(keep + b"x" * n["i"])          # size changes under the reader every time
        return fh
    e = current(d, req, reader=flaky)["inputs"][0]
    assert e["state"] == "unresolved" and e["sha256"] is None and n["i"] == 2

    def once(p, mode):
        fh = open(p, mode)
        if n.setdefault("j", 0) == 0:
            n["j"] = 1
            f.write_bytes(b"stable now")
        return fh
    e = current(d, req, reader=once)["inputs"][0]
    assert e["state"] == "resolved" and e["sha256"] == hashlib.sha256(b"stable now").hexdigest()


@pytest.mark.parametrize("role,name", [("mesh", "m.msh"), ("spectra", "s.sp2"), ("mask", "z.geojson"),
                                       ("forcing", "wind.nc"), ("restart", "r.hot"), ("deck", "A.swn")])
def test_b11_each_required_role_invalidates(tmp_path, role, name):
    d, req = site(tmp_path)
    f = d / name
    f.write_bytes(b"one" * 100)
    extra = [{"id": role, "role": role, "origin": "generated", "path": f}]
    a = record(current(d, req, extra))
    keep_meta_write(f, b"two" * 100)
    dec = RC.decide(a, current(d, req, extra))
    assert [(r["code"], r["field"]) for r in dec["reasons"]] == [("input_changed", "inputs." + role)]


def test_b12_parent_boundary_child_reruns_sibling_reuses(tmp_path):
    d, req = site(tmp_path)
    bnd = d / "parent" / "child.bnd"
    bnd.parent.mkdir()
    bnd.write_bytes(b"boundary v1" * 50)
    child = [{"id": "parent_boundary", "role": "parent_boundary", "origin": "generated", "path": bnd,
              "produced_by": "parent"}]
    pc, ps = record(current(d, req, child)), record(current(d, req))
    assert pc["inputs"][-1]["produced_by"] == "parent"
    keep_meta_write(bnd, b"boundary v2" * 50)
    assert RC.decide(pc, current(d, req, child))["decision"] == "rerun"
    assert RC.decide(ps, current(d, req))["decision"] == "reuse"
    unknown = [{**child[0], "path": None, "locator": "unresolved/parent_boundary"}]
    assert "input_unresolved" in codes(RC.decide(pc, current(d, req, unknown)))


def test_b13_optional_display_asset_vs_required_set(tmp_path):
    d, req = site(tmp_path)
    logo = d / "logo.png"
    logo.write_bytes(b"png1")
    opt = [{"id": "logo", "role": "other", "path": logo, "required": False}]
    a = record(current(d, req, opt))
    logo.write_bytes(b"png2-different")
    assert RC.decide(a, current(d, req, opt))["decision"] == "reuse"
    cur = current(d, req)
    cur["inputs"][0]["required"] = False
    dec = RC.decide(a, cur)
    assert [r["detail"] for r in dec["reasons"]] == ["no longer required"]


# ------------------------------------------------------------------ B14-B16 prior record
@pytest.mark.parametrize("prior,code", [
    ({"marker_version": 2, "status": "PASS"}, "legacy_marker"), ({"status": "PASS", "minutes": 1}, "legacy_marker"),
    ({"schema": "swanagent.run_record/0"}, "schema_unknown"), (None, "record_corrupt"), ("junk", "record_corrupt"),
])
def test_b14_bad_prior_records(tmp_path, prior, code):
    d, req = site(tmp_path)
    dec = RC.decide(prior, current(d, req))
    assert dec["decision"] == "rerun" and codes(dec) == [code]


def test_b14_invalid_digest_and_unreadable_file(tmp_path):
    d, req = site(tmp_path)
    p = record(current(d, req))
    p["inputs"][0]["sha256"] = "x"
    assert codes(RC.decide(p, current(d, req))) == ["record_corrupt"]
    (tmp_path / RR.NAME).write_bytes(b"{not json")
    rec, problems = RR.read(tmp_path)
    assert codes(RC.decide(rec, current(d, req), prior_problems=problems)) == ["record_corrupt"]


@pytest.mark.parametrize("state,status,accept,ok", [
    ("complete", "PASS", RC.ACCEPT, True), ("complete", "WARN", RC.ACCEPT, True),
    ("complete", "WARN", ("PASS",), False), ("complete", "FAIL", RC.ACCEPT, False),
    ("planned", None, RC.ACCEPT, False), ("running", None, RC.ACCEPT, False), ("failed", "FAIL", RC.ACCEPT, False),
])
def test_b15_only_complete_accepted_reuse(tmp_path, state, status, accept, ok):
    d, req = site(tmp_path)
    dec = RC.decide(record(current(d, req), state, status), current(d, req), accept=accept)
    assert (dec["decision"] == "reuse") is ok
    if not ok:
        assert codes(dec) == ["status_fail"]


def fixture_pair():
    prior = json.loads((Path(__file__).parent / "fixtures" / "runrecord" / "complete.json").read_text(encoding="ascii"))
    return prior, {k: copy.deepcopy(prior[k]) for k in ("request", "inputs", "solver")}


@pytest.mark.parametrize("variant", ["conflict_first", "conflict_last", "same_bytes", "optional_copy",
                                     "both_optional", "null", "empty", "list", "object", "missing", "row"])
def test_r01b01_ambiguous_or_invalid_current_ids(variant):
    """PR 109 review R01B-01: a dict keyed by id must never pick one of two rows."""
    prior, cur = fixture_pair()
    rows = cur["inputs"]
    other = copy.deepcopy(rows[0])
    at = 0
    if variant.startswith("conflict"):
        other["sha256"] = "f" * 64
    if variant in ("optional_copy", "both_optional"):
        other["required"] = False
    if variant == "both_optional":
        other["id"] = "extra.display"
        rows.append(copy.deepcopy(other))
    if variant in ("conflict_first", "conflict_last", "same_bytes", "optional_copy", "both_optional"):
        at = 0 if variant == "conflict_first" else len(rows)
        rows.insert(at, other)
        at = len(rows) - 1 if at else 1
    elif variant == "missing":
        del rows[0]["id"]
    elif variant == "row":
        rows[0] = "bathy"
    else:
        rows[0]["id"] = {"null": None, "empty": "", "list": [], "object": {}}[variant]
    before = copy.deepcopy((prior, cur))
    d = RC.decide(prior, cur)
    assert d == RC.decide(prior, cur) and (prior, cur) == before
    assert d["decision"] == "rerun" and "identical" not in codes(d)
    bad = [r for r in d["reasons"] if r["code"] == "record_corrupt"]
    want = f"inputs[{at}]" if variant == "row" else f"inputs[{at}].id"
    assert [(r["field"], r["side"]) for r in bad] == [(want, "new")]
    check_valid(d, prior)


def test_r01b01_current_inputs_not_a_list_and_unique_reorder():
    prior, cur = fixture_pair()
    cur["inputs"].reverse()
    assert codes(RC.decide(prior, cur)) == ["identical"]
    cur["inputs"] = {"bathymetry": cur["inputs"][0]}
    assert [(r["code"], r["field"]) for r in RC.decide(prior, cur)["reasons"]] == [("record_corrupt", "inputs")]


@pytest.mark.parametrize("change,field,detail", [
    ({"state": "unknown", "sha256": None, "bytes": None}, "state", "unknown input state"),
    ({"state": "unknown"}, "state", "unknown input state"),                       # matching digest kept
    ({"state": "unknown", "sha256": "f" * 64}, "state", "unknown input state"),
    ({"state": None}, "state", "unknown input state"), ({"state": ""}, "state", "unknown input state"),
    ({"state": []}, "state", "unknown input state"), ({"state": {}}, "state", "unknown input state"),
    ({"state": "RESOLVED"}, "state", "unknown input state"), ("del state", "state", "unknown input state"),
    ({"sha256": None}, "sha256", "resolved without a sha256 digest"),
    ({"sha256": "F" * 64}, "sha256", "resolved without a sha256 digest"),
    ({"sha256": []}, "sha256", "resolved without a sha256 digest"),
    ("del sha256", "sha256", "resolved without a sha256 digest"),
    ({"required": "yes"}, "required", "not a boolean"), ("del required", "required", "not a boolean"),
])
def test_r01b03_malformed_required_evidence_fails_closed(change, field, detail):
    """PR 109 review R01B-03: an unknown state or a resolved row without a digest never matches."""
    prior, cur = fixture_pair()
    row = cur["inputs"][0]
    if isinstance(change, str):
        del row[change.split()[1]]
    else:
        row.update(change)
    before = copy.deepcopy((prior, cur))
    d = RC.decide(prior, cur)
    assert d == RC.decide(prior, cur) and (prior, cur) == before
    assert d["reasons"] == [{"code": "record_corrupt", "field": f"inputs[0].{field}", "side": "new", "detail": detail}]
    check_valid(d, prior)


def test_r01b03_known_states_keep_their_reasons_and_blockers_keep_order():
    prior, cur = fixture_pair()
    for state, code in (("missing", "input_missing"), ("unresolved", "input_unresolved"),
                        ("mismatched", "input_changed")):
        c = copy.deepcopy(cur)
        c["inputs"][0].update(state=state, sha256=None, bytes=None)
        assert codes(RC.decide(prior, c)) == [code]
    c = copy.deepcopy(cur)
    c["inputs"][0]["sha256"] = "e" * 64
    assert codes(RC.decide(prior, c)) == ["input_changed"]
    c = copy.deepcopy(cur)
    c["inputs"].reverse()
    assert codes(RC.decide(prior, c)) == ["identical"]
    opt = copy.deepcopy(cur)
    opt["inputs"].append({"id": "logo", "role": "other", "required": False, "state": "whatever"})
    assert RC.decide(prior, opt)["decision"] == "reuse"                       # optional rows never decide
    c["inputs"][0]["state"] = "unknown"
    p = copy.deepcopy(prior)
    p["completion"]["status"] = "FAIL"
    assert codes(RC.decide(p, c, force=True)) == ["status_fail", "forced", "record_corrupt"]


def _grids(tmp_path):
    grid = "ncols 2\nnrows 2\nxllcorner 0\nyllcorner 0\ncellsize 1\nNODATA_value -9999\n"
    (tmp_path / "other.asc").write_text(grid + "-1 -1\n-1 -1\n")
    (tmp_path / "depth.asc").write_text(grid + "-2 -2\n-2 -2\n")
    return grid


@pytest.mark.parametrize("req", [
    {"bathymetry.esri.path": "other.asc", "bathymetry": {"esri": {"path": "depth.asc"}}},
    {"bathymetry": {"esri": {"path": "depth.asc"}}, "bathymetry.esri.path": "other.asc"},
    {"bathymetry.esri.path": "depth.asc", "bathymetry": {"esri": {"path": "depth.asc"}}},
    {"bathymetry": {"esri.path": "other.asc", "esri": {"path": "depth.asc"}}},
    {"nests.0.waves.file": "other.asc", "nests": [{"waves": {"file": "depth.asc"}}]},
], ids=["dotted_first", "nested_first", "same_file", "inner_dot", "nest_list"])
def test_r01b04_colliding_binding_ids_rejected(tmp_path, req):
    """PR 109 review R01B-04: never silently drop one of two files that join to the same id."""
    _grids(tmp_path)
    with pytest.raises(ValueError, match="ambiguous input id") as e:
        RI.resolve(copy.deepcopy(req), tmp_path)
    assert str(tmp_path) not in str(e.value)


def test_r01b04_valid_dotted_and_nested_controls(tmp_path):
    grid = _grids(tmp_path)
    req = {"name": "A", "bathymetry": {"esri": {"path": "depth.asc"}}}
    a = current(tmp_path, req)
    assert [(e["id"], e["locator"]) for e in a["inputs"]] == [("bathymetry.esri.path", "depth.asc")]
    (tmp_path / "depth.asc").write_text(grid + "-3 -3\n-3 -3\n")
    b = current(tmp_path, req)
    assert a["inputs"][0]["sha256"] != b["inputs"][0]["sha256"]
    assert codes(RC.decide(record(a), b)) == ["input_changed"]
    one = RI.resolve({"bathymetry.esri.path": "other.asc"}, tmp_path)["inputs"]
    assert [e["id"] for e in one] == ["bathymetry.esri.path"]
    extra = [{"id": i, "role": r, "origin": o, "path": None, "locator": loc} for i, r, o, loc in (
        ("altimetry.JASON-3.008S-106E", "other", "cache", "provider:imos/JASON-3/008S-106E-DM00.nc"),
        ("forcing.era5.2024", "forcing", "provider", "provider:arco-era5/full_37-1h-0p25deg/2024"),
        ("bathymetry.gmrt", "bathymetry", "provider", "provider:gmrt/gridserver/v4"))]
    ids = [e["id"] for e in RI.resolve(req, tmp_path, extra=extra)["inputs"]]
    assert ids == ["bathymetry.esri.path", "altimetry.JASON-3.008S-106E", "forcing.era5.2024", "bathymetry.gmrt"]
    with pytest.raises(ValueError, match="duplicate input binding"):
        RI.resolve(req, tmp_path, extra=[{"id": "bathymetry.esri.path", "path": tmp_path / "other.asc"}])


@pytest.mark.parametrize("state,status,accept,ok", [
    ("complete", "FAIL", ("PASS", "WARN", "FAIL"), False), ("complete", "FAIL", ("FAIL",), False),
    ("complete", "FAIL", None, False), ("complete", "WARN", None, True), ("complete", "WARN", ("PASS",), False),
    ("complete", "PASS", (), False), ("complete", "PASS", ("PASS",), True),
    ("failed", "PASS", ("PASS", "WARN", "FAIL"), False),
])
def test_r01b02_caller_cannot_widen_accepted_status(state, status, accept, ok):
    """PR 109 review R01B-02: FAIL (or a not-complete attempt) never reuses, whatever `accept` says."""
    prior, cur = fixture_pair()
    prior["case"]["state"], prior["completion"]["status"] = state, status
    assert RR.validate(prior) == []
    d = RC.decide(prior, cur, **({} if accept is None else {"accept": accept}))
    assert (d["decision"] == "reuse") is ok
    if not ok:
        assert [(r["code"], r["field"], r["side"]) for r in d["reasons"]] == [("status_fail", "completion.status", "old")]
    check_valid(d, prior)


def test_r01b02_fail_with_force_and_stale_stored_reuse():
    prior, cur = fixture_pair()
    prior["completion"]["status"] = "FAIL"
    prior["compat"] = {"decision": "reuse", "policy": RC.POLICY,
                       "reasons": [{"code": "identical", "field": "record", "side": "both", "detail": "x"}]}
    assert RR.validate(prior) == []
    d = RC.decide(prior, cur, accept=("PASS", "WARN", "FAIL"), force=True)
    assert codes(d) == ["status_fail", "forced"] and prior["completion"]["status"] == "FAIL"


def test_b16_force_and_stale_stored_decision(tmp_path):
    d, req = site(tmp_path)
    p = record(current(d, req))
    assert codes(RC.decide(p, current(d, req), force=True)) == ["forced"]
    p["compat"] = {"decision": "reuse", "policy": RC.POLICY, "reasons": [{"code": "identical"}]}
    req["waves"]["hs"] = 2.0
    assert RC.decide(p, current(d, req))["decision"] == "rerun"


# ------------------------------------------------------------------ B17-B19 solver (RUN-08)
@pytest.mark.parametrize("new,code", [
    (lambda: sid("serial_replaced_same_version"), "solver_changed"),
    (lambda: {**SOLVER, "exe": {**SOLVER["exe"], "sha256_after": "b" * 64}}, "solver_unstable"),
    (lambda: sid("serial_threads_changed"), "mode_changed"),
    (lambda: sid("serial_threads_unknown"), "threads_unknown"),
    (lambda: None, "solver_unknown"),
])
def test_b17_b18_solver_blockers(tmp_path, new, code):
    d, req = site(tmp_path)
    cur = current(d, req)
    cur["solver"] = new()
    dec = RC.decide(record(current(d, req)), cur)
    assert dec["decision"] == "rerun" and code in codes(dec)


def test_b17_launcher_bytes(tmp_path):
    d, req = site(tmp_path)
    a, b = current(d, req, solver=sid("mpi_2")), current(d, req, solver=sid("mpi_2"))
    b["solver"]["launcher"]["sha256"] = "d" * 64
    assert "launcher_changed" in codes(RC.decide(record(a), b))


def test_b19_informational_only(tmp_path):
    d, req = site(tmp_path)
    cur = current(d, req, solver=sid("serial_relocated"))
    dec = RC.decide(record(current(d, req)), cur)
    assert dec["decision"] == "reuse" and codes(dec)[0] == "identical" and "info_exe_locator" in codes(dec)
    check_valid(dec, record(current(d, req)))
    fb = RC.decide(record(current(d, req)), current(d, req, solver=sid("mpi_requested_serial_fallback")))
    assert fb["decision"] == "reuse" and "info_requested" in codes(fb)


# ------------------------------------------------------------------ B20-B21 robustness
def test_b20_many_failures_stable_order_pure(tmp_path):
    d, req = site(tmp_path)
    p = record(current(d, req), "complete", "FAIL")
    req2 = copy.deepcopy(req)
    req2["waves"]["hs"] = 3.0
    (d / "data" / "grid.asc").write_bytes(b"other")
    cur = current(d, req2, solver=sid("serial_threads_unknown"))
    before = copy.deepcopy((p, cur))
    d1 = RC.decide(p, cur, force=True)
    assert (p, cur) == before and d1 == RC.decide(p, cur, force=True)
    assert codes(d1)[:4] == ["status_fail", "forced", "physics_changed", "input_changed"]
    assert "threads_unknown" in codes(d1)
    check_valid(d1, p)


def test_b21_pr1_diagnostics_preserved(tmp_path):
    d, req = site(tmp_path)
    for mutate in (lambda r: r["inputs"][0].update(id=[]),
                   lambda r: r["inputs"][0].update(locator="provider:gebco/../x"),
                   lambda r: r["request"]["defaults_applied"].update(n=10 ** 5000)):
        p = record(current(d, req))
        mutate(p)
        before = copy.deepcopy(p)
        dec = RC.decide(p, current(d, req))
        assert codes(dec) == ["record_corrupt"] and p == before


# ------------------------------------------------------------------ B22 real SWAN
def _have_swan():
    try:
        from swanagent.paths import swan_exe
        swan_exe()
        return True
    except FileNotFoundError:
        return False


@pytest.mark.skipif(os.environ.get("SWANAGENT_SKIP_SWAN") == "1" or not _have_swan(), reason="no SWAN executable")
def test_b22_real_swan_reuse_then_rerun(tmp_path, monkeypatch):
    from swanagent.pipeline import run_request
    req = {"name": "flat", "domain": {"length": [4000, 4000], "resolution": 100}, "bathymetry": {"depth": 50},
           "waves": {"hs": 1.0, "tp": 8, "dir": 270, "spread": 10}, "physics": "propagation",
           "points": [{"name": "C", "x": 2000, "y": 2000}], "map": False}
    run = tmp_path / "run"
    out = run_request(req, run, omp_threads=1)
    assert out.status == "PASS", out.report_text()
    solver = RR.portable_solver(out.run["solver"])
    deck = [{"id": "deck", "role": "deck", "origin": "generated", "path": run / "flat.swn"}]
    first = {**current(tmp_path, req, deck), "solver": solver}
    assert first["inputs"][0]["sha256"] == hashlib.sha256((run / "flat.swn").read_bytes()).hexdigest()
    prior = record(first)
    RR.write(run, prior)
    stored, problems = RR.read(run)
    assert problems == []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("comparison dispatched a process"))
    again = {**current(tmp_path, req, deck), "solver": copy.deepcopy(solver)}
    assert RC.decide(stored, again)["decision"] == "reuse"
    changed = copy.deepcopy(req)
    changed["waves"]["hs"] = 1.5
    dec = RC.decide(stored, {**current(tmp_path, changed, deck), "solver": copy.deepcopy(solver)})
    assert codes(dec) == ["physics_changed"]
    check_valid(dec, stored)


def test_published_decision_examples():
    fx = Path(__file__).parent / "fixtures"
    for c in json.loads((fx / "runcompat" / "cases.json").read_text(encoding="ascii")):
        prior = json.loads((fx / c["prior"]).read_text(encoding="ascii"))
        cur = json.loads((fx / c["current"]).read_text(encoding="ascii"))
        assert RC.decide(prior, {k: cur[k] for k in ("request", "inputs", "solver")}) == c["compat"], c["name"]
