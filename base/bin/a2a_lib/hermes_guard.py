"""pre_tool_call hook of a Hermes worker: refuses what its deny list names. Standard library only.

Hermes has no path rules of its own, so a2a gives it this script (see adapters/hermes.py). It runs once per tool
call: the call comes in as JSON on stdin, the answer is JSON on stdout. Hermes refuses the call when this fails.
Usage: hermes_guard.py <deny list.json> <run folder>
"""
import json
import os
import re
import sys
from pathlib import Path

READS = ("read_file", "search_files", "skill_view", "skills_list", "vision_analyze")      # may name any path
PATCH_FILE = re.compile(r"^(\*\*\*\s*(?:(?:Update|Add|Delete)\s+File|Move\s+to)\s*:\s*)(.+?)\s*$", re.M | re.I)


def _norm(p):
    return os.path.normcase(os.path.realpath(p))


def _under(p, root):
    return p == root or p.startswith(root.rstrip(os.sep) + os.sep)


def _text(s):
    """For finding a path inside a command: one kind of slash, and no letter case on Windows."""
    s = re.sub(r"[\\/]+", "/", s)
    return s.lower() if os.name == "nt" else s


def _strings(v):
    if isinstance(v, dict):
        v = list(v.values())
    return [s for x in v for s in _strings(x)] if isinstance(v, list) else [str(v)]


def check(name, args, deny, run):
    """The answer for Hermes: {} lets the call through."""
    args = args or {}
    rules = [(_norm(re.sub(r"/\*\*$", "", p)), kind == "write") for kind in ("write", "keep") for p in deny.get(kind, ())]

    def blocked(p):
        """The most specific rule decides: a writable asset inside a protected folder, a read-only one inside that."""
        hits = [(len(r), no) for r, no in rules if _under(_norm(p), r)]
        return bool(hits) and max(hits)[1]

    def full(p):
        p = os.path.expanduser(str(p).strip().strip("'\""))
        return p if os.path.isabs(p) else os.path.join(run, p)

    def refuse(p):
        return {"action": "block", "message": f"a2a: {p} is read-only for this run. Do not work around it; report it."}

    if name in ("write_file", "patch"):
        new = dict(args)
        if args.get("path"):
            new["path"] = full(args["path"])
        if args.get("patch"):
            new["patch"] = PATCH_FILE.sub(lambda m: m.group(1) + full(m.group(2)), str(args["patch"]))
        for p in [new.get("path")] + [m.group(2) for m in PATCH_FILE.finditer(str(new.get("patch") or ""))]:
            if p and blocked(p):
                return refuse(p)
        # Hermes resolves a relative path from wherever the last `cd` went: say exactly which file was checked
        return {"action": "modify", "args": new} if new != args else {}
    if name == "skill_manage":
        return {"action": "block", "message": "a2a: skills are read-only for this run; put a new one in skills_draft/."}
    # everything else may run commands (terminal, execute_code, browser_exec, ...): naming a protected path is enough
    said = "" if name in READS else _text("\n".join(_strings(args)))
    for p in deny["shell"]:
        if _text(p) in said:
            return refuse(p)
    return {}


def main():
    deny = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["deny"]
    rules = {k: [d["path"] for d in deny if d["for"] == k] for k in ("write", "keep", "shell")}
    rules["write"].append(sys.argv[1])
    call = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    print(json.dumps(check(call.get("tool_name"), call.get("tool_input"), rules, sys.argv[2])))


if __name__ == "__main__":
    main()
