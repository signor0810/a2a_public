"""Frozen role: the role package as it was when `a2a call` started the run.

state/frozen/pkg/<content hash>/   one copy per distinct content, shared by every run that started from it
state/frozen/runs/<run key>.json   which copy a run uses, and its version

The record is found from the run's path, never from meta.json: a worker can write its own run folder.
Workers get deny rules for this folder. That stops ordinary edits, not a deliberate way around them (a worker
runs as the same user), so the content hash is checked again before a copy is used to retry or verify.
"""
import hashlib
import json
import os
import shutil
from pathlib import Path

import yaml

from a2a_lib.store import (
    SNAPSHOT_SKIP_TOP, STATE, atomic_write_json, load_meta, locked, now, pkg_state, role_cfg, role_pkg,
)

FROZEN = STATE / "frozen"
PKGS = FROZEN / "pkg"
RECORDS = FROZEN / "runs"
ENGINE_SKILL_NAMES = ("a2a",)  # provided by the engine (base/skills/); a role's own copy is left out


def copy_pkg(pkg, dest):
    """Copy what a run may see of a role package."""
    pkg = Path(pkg)
    shutil.copytree(pkg, dest, ignore=lambda d, names: [
        n for n in names
        if n in (".git", "__pycache__") or (n in SNAPSHOT_SKIP_TOP and Path(d) == pkg)
        or (n in ENGINE_SKILL_NAMES and Path(d) == pkg / "skills")
    ])


def pkg_info(role):
    pkg = role_pkg(role)
    sha, dirty = pkg_state(pkg)
    ver = role_cfg(role).get("version")
    return {"version": ver, "sha": sha, "dirty": bool(dirty), "source": pkg.as_posix(),
            "tag": f"v{ver}-{sha or 'nogit'}" + ("-dirty" if dirty else "")}


def tree_hash(folder):
    """Hash of every relative path and file content below `folder`."""
    folder, h = Path(folder), hashlib.sha256()
    for rel, p in sorted((p.relative_to(folder).as_posix(), p) for p in folder.rglob("*") if not p.is_dir()):
        body = p.read_bytes()
        h.update(f"{rel}\0{len(body)}\0".encode("utf-8", "surrogateescape"))
        h.update(body)
    return h.hexdigest()


def _record_file(run):
    key = os.path.normcase(str(Path(run).resolve()))
    return RECORDS / (hashlib.sha256(key.encode("utf-8", "surrogateescape")).hexdigest()[:32] + ".json")


def _read(f):
    try:
        rec = json.loads(f.read_text(encoding="utf-8"))
        return rec if isinstance(rec, dict) and rec.get("hash") and rec.get("role") and rec.get("run") else None
    except (OSError, ValueError):
        return None


def freeze(run, role):
    """Keep the registered package of `role` for `run`. Works for uncommitted changes and without git."""
    PKGS.mkdir(parents=True, exist_ok=True)
    RECORDS.mkdir(parents=True, exist_ok=True)
    tmp = PKGS / f".tmp-{os.urandom(6).hex()}"
    try:
        copy_pkg(role_pkg(role), tmp)
        digest = tree_hash(tmp)
        rec = {"run": Path(run).resolve().as_posix(), "role": role, "hash": digest, "taken": now(), **pkg_info(role)}
        with locked(FROZEN / "index", timeout=30.0, stale=60.0):
            dest = PKGS / digest
            if dest.exists() and tree_hash(dest) != digest:
                shutil.rmtree(dest)             # someone changed the shared copy: put the right content back
            if not dest.exists():
                os.replace(tmp, dest)
            atomic_write_json(_record_file(run), rec)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return rec


def lookup(run, meta=None, check=True):
    """(folder, record, problem). All None: a run from before 5.3.0, which has no frozen role.
    With a problem the copy must not be used. check=False skips the content hash (for limits read often)."""
    rec = _read(_record_file(run))
    if rec is None:
        if (meta or load_meta(run)).get("role_frozen"):
            return None, None, "the frozen role of this run is missing from base/state/frozen/"
        return None, None, None
    folder = PKGS / rec["hash"]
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
                used.add(rec["hash"])
        for d in PKGS.iterdir() if PKGS.is_dir() else []:
            if d.is_dir() and not d.name.startswith(".tmp-") and d.name not in used:
                shutil.rmtree(d, ignore_errors=True)
                removed += 1
    return removed
