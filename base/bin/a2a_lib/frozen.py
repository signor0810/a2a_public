"""Frozen role: the role package as it was when `a2a call` started the run.

state/frozen/pkg/<start of the content hash>/   one copy per distinct content, shared by every run that started from it
state/frozen/tmp/<random>/         copies being made or verified with; `a2a prune --yes` removes forgotten ones
state/frozen/runs/<run key>.json   which copy a run uses, and its version

The record is found from the run's path, never from meta.json: a worker can write its own run folder.
Workers get deny rules for this folder. That stops ordinary edits, not a deliberate way around them (a worker
runs as the same user), so the content hash is checked again before a copy is used to retry or verify.
"""
import contextlib
import hashlib
import json
import os
import shutil
import time
from pathlib import Path

import yaml

from a2a_lib.store import (
    SNAPSHOT_SKIP_TOP, STATE, atomic_write_json, load_meta, locked, now, pkg_state, role_cfg, role_pkg,
)

FROZEN = STATE / "frozen"
PKGS = FROZEN / "pkg"
RECORDS = FROZEN / "runs"
TMP = FROZEN / "tmp"
TMP_MAX_AGE_S = 86400           # far longer than any copy or verify takes
ROLE_EDITOR = "coach"         # the only role whose runs may change a role package, see edits_of()
ENGINE_SKILL_NAMES = ("a2a",)  # provided by the engine (base/skills/); a role's own copy is left out


def copy_pkg(pkg, dest):
    """Copy what a run may see of a role package."""
    pkg = Path(pkg)
    shutil.copytree(pkg, dest, ignore=lambda d, names: [
        n for n in names
        if n in (".git", "__pycache__") or (n in SNAPSHOT_SKIP_TOP and Path(d) == pkg)
        or (n in ENGINE_SKILL_NAMES and Path(d) == pkg / "skills")
    ])


def pkg_info(role, pkg=None):
    """pkg: a candidate copy of the role instead of the registered package."""
    ver = (role_cfg(role) if pkg is None else pkg_cfg(pkg)).get("version")
    pkg = Path(pkg or role_pkg(role))
    sha, dirty = pkg_state(pkg)
    return {"version": ver, "sha": sha, "dirty": bool(dirty), "source": pkg.as_posix(),
            "tag": f"v{ver}-{sha or 'nogit'}" + ("-dirty" if dirty else "")}


def pkg_cfg(pkg):
    return yaml.safe_load((Path(pkg) / "role.yaml").read_text(encoding="utf-8")) or {}


def tree_hash(folder):
    """Hash of every relative path and file content below `folder`."""
    folder, h = Path(folder), hashlib.sha256()
    for rel, p in sorted((p.relative_to(folder).as_posix(), p) for p in folder.rglob("*") if not p.is_dir()):
        body = p.read_bytes()
        h.update(f"{rel}\0{len(body)}\0".encode("utf-8", "surrogateescape"))
        h.update(body)
    return h.hexdigest()


def pkg_dir(digest):
    """A short folder name (Windows paths end at 260 characters); the record keeps the whole hash to compare."""
    return PKGS / digest[:32]


@contextlib.contextmanager
def tmp_dir():
    """A private folder next to the frozen roles: on the drive the user chose for a2a, and denied to workers."""
    d = TMP / os.urandom(4).hex()
    d.mkdir(parents=True)
    try:
        yield d
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _record_file(run):
    key = os.path.normcase(str(Path(run).resolve()))
    return RECORDS / (hashlib.sha256(key.encode("utf-8", "surrogateescape")).hexdigest()[:32] + ".json")


def _read(f):
    try:
        rec = json.loads(f.read_text(encoding="utf-8"))
        return rec if isinstance(rec, dict) and rec.get("hash") and rec.get("role") and rec.get("run") else None
    except (OSError, ValueError):
        return None


def freeze(run, role, candidate=None, edits=None):
    """Keep the registered package of `role` (or the candidate copy) for `run`. Works for uncommitted changes and
    without git. edits: name of the role whose package this run may change."""
    PKGS.mkdir(parents=True, exist_ok=True)
    RECORDS.mkdir(parents=True, exist_ok=True)
    with tmp_dir() as d:
        tmp = d / "role"        # not d itself: copying a folder also copies its age, and cleanup() goes by age
        copy_pkg(candidate or role_pkg(role), tmp)
        digest = tree_hash(tmp)
        rec = {"run": Path(run).resolve().as_posix(), "role": role, "hash": digest, "taken": now(), **pkg_info(role, candidate)}
        if candidate:
            rec["candidate"] = Path(candidate).as_posix()
        if edits:
            rec["edits"] = edits
        with locked(FROZEN / "index", timeout=30.0, stale=60.0):
            dest = pkg_dir(digest)
            if dest.exists() and tree_hash(dest) != digest:
                shutil.rmtree(dest)             # someone changed the shared copy: put the right content back
            if not dest.exists():
                os.replace(tmp, dest)
            atomic_write_json(_record_file(run), rec)
    return rec


def candidate_of(run, meta=None):
    """The folder of the candidate copy this run tries out, or None. meta.json only counts without a record."""
    rec = _read(_record_file(run))
    return (rec if rec else meta or {}).get("candidate")


def edits_of(run):
    """The role package this run may change, or None. Read from the record, which a worker cannot write; its
    meta.json can be changed by the worker itself."""
    rec = _read(_record_file(run)) or {}
    return role_pkg(rec["edits"]).resolve() if rec.get("edits") and rec["role"] == ROLE_EDITOR else None


def candidate_dirs():
    """Candidate copies that open runs started from."""
    out = set()
    for f in RECORDS.glob("*.json") if RECORDS.is_dir() else []:
        rec = _read(f)
        if not rec or not rec.get("candidate") or not Path(rec["candidate"]).is_dir():
            continue
        try:
            if json.loads((Path(rec["run"]) / "meta.json").read_text(encoding="utf-8")).get("status") != "closed":
                out.add(Path(rec["candidate"]))
        except (OSError, ValueError):
            continue
    return out


def lookup(run, meta=None, check=True):
    """(folder, record, problem). All None: a run from before 5.3.0, which has no frozen role.
    With a problem the copy must not be used. check=False skips the content hash (for limits read often)."""
    rec = _read(_record_file(run))
    if rec is None:
        if (meta or load_meta(run)).get("role_frozen"):
            return None, None, "the frozen role of this run is missing from base/state/frozen/"
        return None, None, None
    folder = pkg_dir(rec["hash"])
    if not folder.is_dir():
        return None, rec, f"the frozen role of this run is gone: {folder.as_posix()}"
    if check and tree_hash(folder) != rec["hash"]:
        return None, rec, f"the frozen role of this run was changed after the run started: {folder.as_posix()}"
    return folder, rec, None


def run_role_cfg(run, meta):
    """role.yaml as this run started with it; the registered one for a run without a usable frozen role."""
    folder, _, _ = lookup(run, meta, check=False)
    if folder is None:
        return role_cfg(meta["role"])
    return yaml.safe_load((folder / "role.yaml").read_text(encoding="utf-8")) or {}


def cleanup():
    """Forget runs whose folder was deleted, then the copies no run uses any more. A run whose workspace is
    not there at all (a drive that is not mounted) is kept."""
    if not FROZEN.is_dir():
        return 0
    removed = 0
    for d in TMP.iterdir() if TMP.is_dir() else []:         # left behind by an interrupted call or verify
        with contextlib.suppress(OSError):
            if time.time() - d.stat().st_mtime > TMP_MAX_AGE_S:
                shutil.rmtree(d, ignore_errors=True)
    with locked(FROZEN / "index", timeout=30.0, stale=60.0):
        used = set()
        for f in RECORDS.glob("*.json"):
            rec = _read(f)
            if rec is None:
                return 0        # cannot tell which copy it uses: keep them all
            run = Path(rec["run"])
            if run.parent.is_dir() and not run.exists():
                f.unlink(missing_ok=True)
            else:
                used.add(pkg_dir(rec["hash"]).name)
        for d in PKGS.iterdir() if PKGS.is_dir() else []:
            if d.is_dir() and d.name not in used:
                shutil.rmtree(d, ignore_errors=True)
                removed += 1
    return removed
