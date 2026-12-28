"""Files that `a2a team` writes into a project, and how to take them out again.

<project>/.a2a/project_files.json records what was written: whole files with the hash of what a2a wrote and the text
that was there before, and single entries added to a JSON file the person may also use. Taking them out touches only
what is still as a2a left it; anything the person changed since then stays and is reported.
"""
import contextlib
import hashlib
import json
from pathlib import Path

from a2a_lib.store import atomic_write_json, atomic_write_text

RECORD = ".a2a/project_files.json"
_open = None        # the record being written, while recording() is active


def _hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _read(f):
    """Text with \\n line ends, so a file git or an editor converted still counts as unchanged."""
    return f.read_text(encoding="utf-8", errors="replace")


def load(proj):
    """The record of this project, or None (never installed, or installed before 5.7.0)."""
    f = Path(proj) / RECORD
    if not f.is_file():
        return None
    try:
        rec = json.loads(f.read_text(encoding="utf-8"))
        if not isinstance(rec.get("files"), dict) or not isinstance(rec.get("json"), dict):
            return None
        root = Path(proj).resolve()     # the record travels with the project: never follow it outside
        names = [*rec["files"], *rec["json"], *(rec.get("dirs") or [])]
        return rec if all((root / n).resolve().is_relative_to(root) for n in names) else None
    except (OSError, ValueError, AttributeError):
        return None


@contextlib.contextmanager
def recording(proj, keep=None):
    """Everything written with write_file()/add_json() inside is added to the project's record.
    keep: entries of an earlier record that still hold."""
    global _open
    proj = Path(proj).resolve()
    _open = {"proj": proj, "files": {}, "json": {}, "dirs": [], **(keep or {})}
    try:
        yield
    finally:        # also after an error half way: what was written must stay removable
        rec, _open = _open, None
        rec.pop("proj")
        (proj / ".a2a").mkdir(exist_ok=True)
        atomic_write_json(proj / RECORD, {"version": 1, **rec})


def _rel(f):
    if _open is None:
        return None
    try:
        return Path(f).resolve().relative_to(_open["proj"]).as_posix()
    except ValueError:
        return None


def _make_parents(f):
    missing = []
    d = Path(f).parent
    while not d.exists():
        missing.append(d)
        d = d.parent
    Path(f).parent.mkdir(parents=True, exist_ok=True)
    for d in reversed(missing):
        rel = _rel(d)
        if rel and rel not in _open["dirs"]:
            _open["dirs"].append(rel)


def write_file(f, text, ours=False):
    """ours: what is there now is an older file of a2a, not something to give back later."""
    f = Path(f)
    before = _read(f) if f.is_file() and not ours else None
    _make_parents(f)
    f.write_text(text, encoding="utf-8")
    rel = _rel(f)
    if rel:
        _open["files"][rel] = {"sha": _hash(text), "before": before}


def add_json(f, path, items):
    """Add list items or dict entries at `path` of a JSON file, recording only what was not there yet."""
    f = Path(f)
    existed = f.is_file()
    data = json.loads(f.read_text(encoding="utf-8")) if existed else {}
    node, made = data, []           # made: containers that did not exist
    for i, k in enumerate(path):
        if k not in node:
            node[k] = {} if i < len(path) - 1 or isinstance(items, dict) else []
            made.append(list(path[:i + 1]))
        node = node[k]
    if isinstance(items, dict):
        added = {k: {"value": v, "had": k in node, "before": node.get(k)} for k, v in items.items() if k not in node or node[k] != v}
        node.update(items)
    else:
        added = [x for x in items if x not in node]
        node += added
    _make_parents(f)
    atomic_write_text(f, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    rel = _rel(f)
    if rel and (added or made or not existed):
        rec = _open["json"].setdefault(rel, {"created": not existed, "added": []})
        rec["added"].append({"path": list(path), "items": added, "made": made})


def _at(data, path):
    for k in path:
        if not isinstance(data, dict) or k not in data:
            return None
        data = data[k]
    return data


def _undo_json(f, rec, note):
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        assert isinstance(data, dict)
    except (OSError, ValueError, AssertionError):
        note(f"{f.as_posix()} 不是讀得懂的 JSON，沒有動；請自己移除 a2a 加的設定")
        return False
    for step in reversed(rec["added"]):
        node = _at(data, step["path"])
        if isinstance(step["items"], dict) and isinstance(node, dict):
            for k, x in step["items"].items():
                if k in node and node[k] == x["value"]:
                    if x["had"]:
                        node[k] = x["before"]
                    else:
                        del node[k]
                elif k in node:
                    note(f"{f.as_posix()} 的 {k} 之後被改過，保留")
        elif isinstance(step["items"], list) and isinstance(node, list):
            for x in step["items"]:
                if x in node:
                    node.remove(x)
        for path in reversed(step["made"]):
            parent = _at(data, path[:-1])
            if isinstance(parent, dict) and parent.get(path[-1]) in ({}, []):
                del parent[path[-1]]
    if rec["created"] and not data:
        f.unlink()
    else:
        atomic_write_text(f, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return True


def undo(proj, rec, skip=()):
    """Take out what `rec` lists, except the files in `skip`. Returns (done, notes)."""
    proj, done, notes = Path(proj).resolve(), [], []
    for rel, x in rec["json"].items():
        f = proj / rel
        if f.is_file() and _undo_json(f, x, notes.append):
            done.append(rel)
    for rel, x in rec["files"].items():
        f = proj / rel
        if rel in skip or not f.is_file():
            continue
        if _hash(_read(f)) != x["sha"]:
            notes.append(f"{f.as_posix()} 之後被改過，保留")
            continue
        if x["before"] is None:
            f.unlink()
        else:
            f.write_text(x["before"], encoding="utf-8")
        done.append(rel)
    for rel in reversed(rec.get("dirs") or []):
        with contextlib.suppress(OSError):      # not empty: something else is in there
            (proj / rel).rmdir()
    return done, notes


def forget(proj):
    """After a removal: the record itself, and .a2a/ when nothing else is in it (events of `a2a notify` stay)."""
    d = Path(proj) / ".a2a"
    (d / "project_files.json").unlink(missing_ok=True)
    (d / "master_pane.json").unlink(missing_ok=True)
    with contextlib.suppress(OSError):
        d.rmdir()
