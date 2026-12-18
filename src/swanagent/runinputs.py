"""Resolved inputs and request identity for a run record (RUN-01, PR 2 of 3).

`resolve(request, base, raw=None, extra=())` returns the `request` and `inputs` sections of a
`swanagent.run_record/1` record plus diagnostics. It reads files only (no SWAN, no network).

Inputs. Every string in the path-resolved request (`request.resolve_paths`) that names an
existing file or folder (relative ones against the request folder) becomes a binding; so does a string with a data-file suffix that names
nothing (state `missing`). Its id is the key path where the request uses it
(`bathymetry.esri`, `nests.0.waves.file`), its role comes from the top-level key. A folder is
hashed as a sorted manifest of its files. Inputs the request does not name (provider/cache
selection, the generated deck, a parent grid's boundary file) come in through `extra` from the
code that chose them; PR 3 adds those hooks in the pipeline. An extra binding without a path
is `unresolved`. All inputs found this way are required unless `extra` says otherwise.
Two request paths that give the same id (a literal key `bathymetry.esri.path` next to the
nested one) raise ValueError, like an `extra` id that repeats one: the caller must not reuse
anything then (PR 3: a resolution error blocks reuse, never falls back to an old inventory).

Hashing streams the bytes in 1 MiB blocks through SHA-256, full length, no size or mtime
shortcut. File metadata is only used to see instability: if size, mtime or file id change
while hashing, it retries once and then gives up (`unresolved`). Unreadable means
`unresolved`, absent means `missing`.

Physics identity (normalization `swanagent.normalize/0`): canonical JSON of the
path-resolved request with (1) top-level PRESENTATION keys removed, (2) every string that is a
bound input path replaced by `@input:<id>`, so the digest follows input ids and their
hashes, not where files live. Nothing else is changed: key order and whitespace of the YAML do
not matter, list order does, unknown keys are kept, and writing out a default explicitly IS a
physics change (conservative: it causes a rerun, never a false reuse).
"""
from __future__ import annotations

import copy
import hashlib
import os
import re
from pathlib import Path

from . import runrecord as RR

PRESENTATION = ("title",)          # proven not to reach the SWAN deck or the checks
ROLE_OF = {"bathymetry": "bathymetry", "waves": "spectra", "spectra": "spectra", "spectrum": "spectra",
           "wind": "forcing", "currents": "forcing", "water_level": "forcing", "domain": "mesh",
           "obstacles": "mask", "zones": "mask", "vegetation": "mask", "mud": "mask", "ice": "mask"}
DATA_SUFFIXES = {".asc", ".nc", ".xyz", ".bot", ".bnd", ".sp1", ".sp2", ".grd", ".geojson", ".shp",
                 ".csv", ".dat", ".dep", ".tif", ".tiff", ".hot", ".txt", ".node", ".ele", ".msh", ".14", ".swn"}
CHUNK = 2 ** 20
_SAFE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._ -]*")


class Unstable(OSError):
    """The file changed while it was being read."""


def _sig(st):
    return (st.st_size, st.st_mtime_ns, st.st_ino, st.st_dev)


def hash_file(p, reader=open) -> tuple[str, int]:
    """(sha256, bytes) of a file, streamed; one retry if it changes while read, then Unstable."""
    for _ in range(2):
        before = os.stat(p)
        h, n = hashlib.sha256(), 0
        with reader(p, "rb") as f:
            opened = _sig(os.fstat(f.fileno())) if hasattr(f, "fileno") else _sig(before)
            for block in iter(lambda: f.read(CHUNK), b""):
                h.update(block)
                n += len(block)
        if _sig(before) == opened == _sig(os.stat(p)) and n == before.st_size:
            return h.hexdigest(), n
    raise Unstable(f"{Path(p).name} changed while hashing")


def hash_path(p, reader=open) -> tuple[str, int]:
    """A file, or a folder as the SHA-256 of its sorted `relpath NUL sha256 LF` manifest."""
    p = Path(p)
    if not p.is_dir():
        return hash_file(p, reader)
    h, total = hashlib.sha256(), 0
    for f in sorted(x for x in p.rglob("*") if x.is_file()):
        d, n = hash_file(f, reader)
        h.update(f"{f.relative_to(p).as_posix()}\0{d}\n".encode())
        total += n
    return h.hexdigest(), total


def _walk(x, path=()):
    if isinstance(x, dict):
        for k, v in x.items():
            yield from _walk(v, path + (str(k),))
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from _walk(v, path + (str(i),))
    elif isinstance(x, str):
        yield path, x


def _looks_like_file(s: str) -> bool:
    return 0 < len(s) <= 1024 and "\n" not in s and Path(s).suffix.lower() in DATA_SUFFIXES


def _locator(p: Path, base: Path, iid: str) -> str:
    try:
        rel = p.resolve().relative_to(base.resolve()).as_posix()
        if all(_SAFE.fullmatch(s) for s in rel.split("/")) and RR._rel_ok(rel):
            return rel
    except ValueError:
        pass
    return "external/" + iid                       # outside the request folder: never a host path


def find_bindings(spec: dict, base) -> list[dict]:
    """Bindings named by a path-resolved request, in request order (nests included).
    Two different request paths that join to the same id (a literal dotted key next to the
    nested one) raise ValueError: picking either would hide the other file."""
    out, seen = [], set()
    for path, s in _walk({k: v for k, v in spec.items() if k not in PRESENTATION}):
        p = Path(s) if Path(s).is_absolute() else Path(base) / s   # keys resolve_paths does not know
        try:
            exists = 0 < len(s) <= 1024 and "\n" not in s and p.exists()
        except (OSError, ValueError):
            exists = False
        if not exists and not _looks_like_file(s):
            continue
        iid = ".".join(path)
        if iid in seen:              # e.g. key "bathymetry.esri.path" next to the nested one
            raise ValueError(f"ambiguous input id {iid[:200]!r}: two request paths collide")
        seen.add(iid)
        key = next((k for k in path if k != "nests" and not k.isdigit()), "")
        out.append({"id": iid, "role": ROLE_OF.get(key, "other"), "origin": "user", "path": p,
                    "text": s, "required": True})
    return out


def bind(b: dict, base, reader=open, used_by=()) -> dict:
    """One `inputs[]` entry from a binding {id, role, origin, path|None, required, locator?}."""
    iid, base = b["id"], Path(base)
    p = b.get("path")
    e = {"id": iid, "role": b.get("role", "other"), "origin": b.get("origin", "user"),
         "required": bool(b.get("required", True)), "produced_by": b.get("produced_by"),
         "used_by": list(used_by), "sha256": None, "bytes": None}
    if p is None:
        e.update(state="unresolved", locator=b.get("locator") or "unresolved/" + iid)
        return e
    p = Path(p)
    e["locator"] = b.get("locator") or _locator(p, base, iid)
    try:
        e["sha256"], e["bytes"] = hash_path(p, reader)
        e["state"] = "resolved"
        if b.get("expect_sha256") and b["expect_sha256"] != e["sha256"]:
            e["state"] = "mismatched"
    except FileNotFoundError:
        e["state"] = "missing"
    except OSError:                                   # unreadable or Unstable
        e.update(state="unresolved", sha256=None, bytes=None)
    return e


def physics_sha256(spec: dict, bindings: list[dict]) -> str:
    paths = {b["text"]: b["id"] for b in bindings if b.get("text") is not None}
    s = copy.deepcopy({k: v for k, v in spec.items() if k not in PRESENTATION})

    def sub(x):
        if isinstance(x, dict):
            return {k: sub(v) for k, v in x.items()}
        if isinstance(x, list):
            return [sub(v) for v in x]
        return f"@input:{paths[x]}" if isinstance(x, str) and x in paths else x
    return RR.physics_sha256(sub(s))


def resolve(request: dict, base, raw: bytes | None = None, extra=(), case_key: str = "case",
            reader=open) -> dict:
    """{"request": section, "inputs": [entries], "problems": [...]} for one case attempt."""
    from . import request as RQ
    spec = RQ.resolve_paths(request, base)
    bindings = find_bindings(spec, base)
    ids = [b["id"] for b in bindings]
    for b in extra:
        if b["id"] in ids:
            raise ValueError(f"duplicate input binding {b['id']!r}")
        ids.append(b["id"])
        bindings.append(b)
    inputs = [bind(b, base, reader, used_by=[case_key]) for b in bindings]
    problems = [{"code": "input_" + ("missing" if e["state"] == "missing" else "unresolved"),
                 "field": "inputs." + e["id"], "detail": e["state"]}
                for e in inputs if e["required"] and e["state"] in ("missing", "unresolved")]
    req = {"raw_sha256": hashlib.sha256(raw if raw is not None else RR.dumps(request).encode()).hexdigest(),
           "physics_sha256": physics_sha256(spec, bindings), "normalization": RR.NORMALIZATION,
           "presentation_keys": [k for k in PRESENTATION if k in request], "defaults_applied": {}}
    return {"request": req, "inputs": inputs, "problems": problems}
