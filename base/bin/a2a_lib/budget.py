"""V5: tree budget, call preflight, engine/protocol versions, verify, child-failure check, save-eval.

Kept out of protocol.py so each concern is one small, testable function.
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import yaml

from a2a_lib.store import CFG, ROOT, config_source, die, load_meta, now, role_pkg

ENGINE_VERSION = "5.10.0"
PROTOCOL_VERSION = 3

# ---------------------------------------------------------------- budget
# 0 = unlimited. Wall clock is a WARNING only (never stops a run), so multi-day work is safe.
BUDGET_DEFAULTS = {"max_children": 6, "max_tree_runs": 15, "max_tree_wall_s": 3600}
BUDGET_KEYS = (*BUDGET_DEFAULTS, "max_depth")      # max_depth: only when a tree is to be flatter than the global limit
_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_budget_value(key, v):
    """'72h' / '3d' / '90m' / '3600' -> int seconds for max_tree_wall_s; plain int for the rest."""
    if isinstance(v, bool):
        raise ValueError(f"{key}: not a number")
    if isinstance(v, int):
        n = v
    else:
        s = str(v).strip().lower()
        if s in ("0", "none", "off", "unlimited"):
            return 0
        m = re.fullmatch(r"(\d+)\s*([smhd]?)", s)
        if not m:
            raise ValueError(f"{key}: cannot parse {v!r} (use an integer, or for time 90m / 72h / 3d)")
        if m.group(2) and key != "max_tree_wall_s":
            raise ValueError(f"{key}: units are only allowed for max_tree_wall_s")
        n = int(m.group(1)) * _UNITS.get(m.group(2) or "s", 1)
    if n < 0:
        raise ValueError(f"{key}: must be >= 0 (0 = unlimited)")
    return n


def _apply(dst, src, where):
    for k, v in (src or {}).items():
        if k not in BUDGET_KEYS:
            die(f"unknown budget key '{k}' in {where} (allowed: {', '.join(BUDGET_KEYS)})", 2)
        try:
            dst[k] = parse_budget_value(k, v)
        except ValueError as e:
            die(f"budget in {where}: {e}", 2)
        top = CFG.get("max_depth", 3)
        if k == "max_depth" and not 1 <= dst[k] <= top:
            die(f"budget in {where}: max_depth must be 1 to {top} (the limit of this computer), not {v}", 2)


def parse_budget_args(items):
    out = {}
    for it in items or []:
        if "=" not in it:
            die(f"--budget expects key=value, got '{it}'", 2)
        k, v = it.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def resolve_budget(team=None, cli_items=None, sources=None):
    """built-in < a2a.config.yaml budget: < a2a_team.yaml budget: < --budget k=v (root call / as only)."""
    b = dict(BUDGET_DEFAULTS)
    _apply(b, CFG.get("budget"), "a2a.config.yaml")
    _apply(b, (team or {}).get("budget"), "a2a_team.yaml")
    cli = parse_budget_args(cli_items)
    _apply(b, cli, "--budget")
    if sources is not None:         # filled in for the caller: {key: where its value comes from}
        in_team = (team or {}).get("budget") or {}
        sources.update({k: "--budget" if k in cli else "a2a_team.yaml" if k in in_team else config_source("budget", k) for k in b})
    return b


def tree_root(run):
    r = Path(run)
    seen = set()
    while True:
        m = load_meta(r)
        p = m.get("parent_run")
        if not p or p in seen or not (Path(p) / "meta.json").exists():
            return r, m
        seen.add(p)
        r = Path(p)


def tree_runs(root):
    """All run dirs in the tree (root included)."""
    out, stack = [], [Path(root)]
    while stack:
        r = stack.pop()
        if not (r / "meta.json").exists():
            continue
        out.append(r)
        stack.extend(Path(c) for c in (load_meta(r).get("children") or []))
    return out


def max_depth(parent=None):
    """How deep the call chain may go: the global limit, or less when the tree of `parent` was opened that way."""
    top = CFG.get("max_depth", 3)
    b = (tree_root(parent)[1].get("budget") or {}) if parent else {}
    return min(top, b.get("max_depth") or top)


def fmt_budget(b):
    w = b.get("max_tree_wall_s", 0)
    wall = "unlimited" if not w else (f"{w // 86400}d{(w % 86400) // 3600}h" if w >= 86400 else f"{w // 3600}h{(w % 3600) // 60}m")
    lim = lambda n: "unlimited" if not n else n  # noqa: E731
    return f"max_children={lim(b.get('max_children'))} max_tree_runs={lim(b.get('max_tree_runs'))} max_tree_wall={wall}" + (
        f" max_depth={b['max_depth']}" if b.get("max_depth") else "")


def check_call_budget(parent):
    """Raise (die 2) if a new child of `parent` would exceed the tree budget stored on the root."""
    root, rm = tree_root(parent)
    b = rm.get("budget") or BUDGET_DEFAULTS
    pm = load_meta(parent)
    howto = (f"a worker must report this to its caller; only the top-level pane or a person can raise it "
             f"with `a2a budget {rm['run_id']} --set KEY=VALUE` (0 = unlimited)")
    mc = b.get("max_children", 0)
    if mc and len(pm.get("children") or []) >= mc:
        die(f"budget: {pm['run_id']} already has {len(pm['children'])} children (max_children={mc}); {howto}", 2)
    mt = b.get("max_tree_runs", 0)
    n = len(tree_runs(root))
    if mt and n >= mt:
        die(f"budget: tree of {rm['run_id']} already has {n} runs (max_tree_runs={mt}); {howto}", 2)
    return root, rm


def wall_alert(run, meta):
    """For a tree root: one alert text per crossing of max_tree_wall_s (warning only), else None."""
    b = meta.get("budget") or {}
    w = b.get("max_tree_wall_s", 0)
    if not w or meta.get("parent_run"):
        return None
    try:
        age = (datetime.now().astimezone() - datetime.fromisoformat(meta["created"])).total_seconds()
    except (KeyError, ValueError):
        return None
    if age < w or meta.get("budget_wall_alerted") == w:
        return None
    return w, f"budget：整棵樹已執行 {int(age // 3600)} 小時，超過 max_tree_wall_s={w}s（只是警告，不會停止）。要延長（只有最上層或人類可以）：a2a budget {meta['run_id']} --set max_tree_wall_s=3d"


def cmd_budget(a):
    from a2a_lib.store import resolve_run, update_meta
    run = resolve_run(a.target)
    root, rm = tree_root(run)
    if a.set:
        if os.environ.get("A2A_RUN_DIR"):
            die("budget: workers cannot change the tree budget; reply to your caller instead "
                "(only the top-level pane or a person may run `a2a budget --set`)", 2)
        new = parse_budget_args(a.set)

        def _upd(m):
            b = dict(m.get("budget") or BUDGET_DEFAULTS)
            _apply(b, new, "--set")
            m["budget"] = b
            m.pop("budget_wall_alerted", None)
        rm = update_meta(root, _upd)
    runs = tree_runs(root)
    print(json.dumps({
        "root": rm["run_id"],
        "budget": rm.get("budget") or BUDGET_DEFAULTS,
        "summary": fmt_budget(rm.get("budget") or BUDGET_DEFAULTS),
        "tree_runs": len(runs),
        "active": sum(1 for r in runs if load_meta(r).get("status") != "closed"),
        "created": rm.get("created"),
    }, ensure_ascii=False, indent=2))


# ---------------------------------------------------------------- preflight
_MODEL_CACHE = ROOT / "state" / "models_cache.json"
MODEL_CACHE_S = 600


def cached_models(agent_key):
    from a2a_lib.adapters import get_adapter
    try:
        cache = json.loads(_MODEL_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    ent = cache.get(agent_key)
    if ent and time.time() - ent.get("ts", 0) < MODEL_CACHE_S:
        return ent.get("models")
    models = get_adapter(agent_key).list_models()
    if models is not None:
        cache[agent_key] = {"ts": time.time(), "models": models}
        try:
            _MODEL_CACHE.parent.mkdir(parents=True, exist_ok=True)
            _MODEL_CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    return models


def preflight_model(agent_key, model):
    """die 2 when the CLI lists its models and `model` is not one of them; skip when it cannot list."""
    if (CFG.get("preflight") or {}).get("model_check", True) is False:
        return
    from a2a_lib.adapters import get_adapter
    from a2a_lib.admin import check_model_name
    eff = model or get_adapter(agent_key).cfg().get("default_model")
    ok, sugg = check_model_name(eff, cached_models(agent_key))
    if not ok:
        hint = f"; did you mean: {', '.join(repr(s) for s in sugg)}" if sugg else ""
        die(f"preflight: model {eff!r} is not in `{agent_key} models`{hint} (check with `a2a doctor --role <role>`)", 2)


def preflight_role(role, rc, agent_key, candidate=None):
    """MCP support and asset existence, checked before any run directory is created."""
    from a2a_lib.adapters import get_adapter
    from a2a_lib.store import role_mcp, run_assets
    pkg = candidate or role_pkg(role)
    mcp = role_mcp(pkg)
    if mcp and not get_adapter(agent_key).capabilities()["supports_mcp"]:
        die(f"preflight: role '{role}' needs MCP {sorted(mcp)}, but agent '{agent_key}' has no mcp: setting", 2)
    assets = run_assets(rc, role, candidate)
    bad = [f"{n}（{x['path']}）" for n, x in assets.items() if x["unresolved"] or not Path(x["path"]).exists()]
    if bad:
        hint = " (a writable asset must be in the candidate copy itself: copy it there)" if candidate else ""
        die(f"preflight: missing assets for role '{role}': {bad}{hint}", 2)
    if candidate:
        real = role_pkg(role)
        for n, x in assets.items():
            p = Path(x["path"]).resolve()
            if x["write"] and p.is_relative_to(real):
                die(f"preflight: writable asset '{n}' of the candidate is inside the registered role: {p.as_posix()}", 2)
            if x["write"] and not p.is_relative_to(Path(candidate)):
                print(f"a2a warning: 候選版可以寫 {n}（{p.as_posix()}），正式角色可能也用同一份", file=sys.stderr)


# ---------------------------------------------------------------- versions
def _ver(s):
    return tuple(int(x) for x in re.findall(r"\d+", str(s))[:3]) + (0,) * (3 - len(re.findall(r"\d+", str(s))[:3]))


def _engine_ok(spec, have=ENGINE_VERSION):
    for part in str(spec).replace(",", " ").split():
        m = re.fullmatch(r"(>=|<=|>|<|==)?\s*([\d.]+)", part)
        if not m:
            return False
        op, v = m.group(1) or ">=", _ver(m.group(2))
        h = _ver(have)
        if not {">=": h >= v, "<=": h <= v, ">": h > v, "<": h < v, "==": h == v}[op]:
            return False
    return True


PLATFORM = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")


def requires_problem(rc):
    """role.yaml `requires: {protocol: 3, engine: ">=5.0 <6"}` and `platforms: [windows]` (all optional)
    -> error text or None."""
    req = (rc or {}).get("requires") or {}
    if "protocol" in req:
        allowed = req["protocol"] if isinstance(req["protocol"], list) else [req["protocol"]]
        if PROTOCOL_VERSION not in [int(x) for x in allowed]:
            return f"needs protocol {allowed}, engine speaks protocol {PROTOCOL_VERSION}"
    plats = (rc or {}).get("platforms")
    if plats:
        plats = [plats] if isinstance(plats, str) else list(plats)
        if PLATFORM not in plats:
            return f"only runs on {plats}, this machine is {PLATFORM}"
    if "engine" in req and not _engine_ok(req["engine"]):
        return f"needs engine {req['engine']!r}, this engine is {ENGINE_VERSION}"
    return None


def check_requires(role, rc):
    p = requires_problem(rc)
    if p:
        die(f"role '{role}' {p} (role.yaml requires: / platforms:)", 2)


# ---------------------------------------------------------------- verify
def verify_source(run):
    """(role package to verify with, which version it is). The role as frozen when the run started, found without
    asking anything the worker can write: not <run>/role/, and not the role name in meta.json.
    Dies when the frozen copy is missing or changed. Runs from before 5.3.0 use the registered package."""
    from a2a_lib import frozen
    folder, rec, problem = frozen.lookup(run)
    if problem:
        die(f"verify: {problem}. Nothing was verified; check the result yourself, then close with --no-verify or reject it.", 2)
    if folder:
        return folder, {"from": "run start", **{k: rec[k] for k in ("role", "version", "sha", "dirty", "hash")}}
    role = load_meta(Path(run))["role"]
    info = frozen.pkg_info(role)
    return role_pkg(role), {"from": "registered now", "role": role, **{k: info[k] for k in ("version", "sha", "dirty")}}


def verify_specs(run, pkg=None):
    f = (pkg or verify_source(run)[0]) / "role.yaml"
    if not f.exists():
        return []
    v = (yaml.safe_load(f.read_text(encoding="utf-8")) or {}).get("verify") or []
    return [v] if isinstance(v, str) else list(v)


def run_verify(run, timeout=600):
    """Run the role's `verify:` commands (no arbitrary commands) and write verify.json."""
    from a2a_lib import frozen
    run = Path(run)
    src, which = verify_source(run)
    if "hash" not in which:
        print("a2a warning: 這個 run 沒有凍結的角色（5.3.0 以前開的），用角色現在的檢查驗收", file=sys.stderr)
        results = _run_specs(run, src.resolve(), timeout)
    else:
        # From a private copy, hashed after copying: what is checked is what runs, and a check that writes next
        # to itself cannot spoil the copy other runs share.
        with frozen.tmp_dir() as tmp:
            pkg = tmp.resolve() / "role"
            shutil.copytree(src, pkg)
            if frozen.tree_hash(pkg) != which["hash"]:
                die(f"verify: the frozen role of this run was changed after the run started: {src.as_posix()}", 2)
            results = _run_specs(run, pkg, timeout)
    rec = {"ts": now(), "ok": all(r["ok"] for r in results), "role_pkg": src.as_posix(), "role": which, "results": results}
    (run / "verify.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    return rec


def verify_meta(rec):
    """What meta.json keeps of a verify result."""
    return {"ts": rec["ts"], "ok": rec["ok"], "n": len(rec["results"]),
            "role_version": rec["role"]["version"], "role_sha": rec["role"]["sha"], "verify_sha": verify_sha(rec)}


def verify_sha(rec):
    """Which content the checks came from: the frozen role's hash, or the commit for a run without one."""
    return (rec["role"].get("hash") or "")[:12] or rec["role"]["sha"]


def _run_specs(run, pkg, timeout):
    py = (CFG.get("vars") or {}).get("python") or sys.executable
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    results = []
    for spec in verify_specs(run, pkg):
        argv = shlex.split(str(spec).replace("\\", "/"))
        script = (pkg / argv[0]).resolve() if argv else None
        if not argv or not script.is_file() or not script.is_relative_to(pkg):
            results.append({"cmd": spec, "ok": False, "rc": None, "out": "script must be a file inside the role package (e.g. tools/check.py)"})
            continue
        args = [a.replace("{run}", run.as_posix()).replace("{work}", (run / "work").as_posix()) for a in argv[1:]]
        cmd = [py, str(script), *args] if script.suffix == ".py" else [str(script), *args]
        try:
            p = subprocess.run(cmd, cwd=run, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env)
            out = ((p.stdout or "") + (p.stderr or ""))[-2000:]
            results.append({"cmd": spec, "ok": p.returncode == 0, "rc": p.returncode, "out": out})
        except (OSError, subprocess.TimeoutExpired) as e:
            results.append({"cmd": spec, "ok": False, "rc": None, "out": str(e)})
    return results


def cmd_verify(a):
    from a2a_lib.store import resolve_run, update_meta
    run = resolve_run(a.target)
    if not verify_specs(run):
        print(json.dumps({"run": Path(run).as_posix(), "verify": None, "note": "role.yaml has no verify:"}, ensure_ascii=False))
        return
    rec = run_verify(run)
    update_meta(run, lambda m: m.update({"verify": verify_meta(rec)}))
    print(json.dumps(rec, ensure_ascii=False, indent=2))
    if not rec["ok"]:
        sys.exit(1)


# ---------------------------------------------------------------- partial failure
BAD_VERDICTS = ("rejected", "abandoned")


def child_failures(meta):
    out = []
    for c in meta.get("children") or []:
        cp = Path(c)
        if not (cp / "meta.json").exists():
            continue
        cm = load_meta(cp)
        if cm.get("verdict") in BAD_VERDICTS or cm.get("status") == "failed":
            out.append({"run": cm["run_id"], "status": cm.get("status"), "verdict": cm.get("verdict")})
    return out


def result_has_degraded(run):
    from a2a_lib.store import parse_front_matter
    f = Path(run) / "result.md"
    if not f.exists():
        return False
    try:
        fm, _ = parse_front_matter(f.read_text(encoding="utf-8", errors="replace"))
    except ValueError:
        return False
    return bool(fm and fm.get("degraded"))


# ---------------------------------------------------------------- save-eval
def save_eval(run, meta):
    """Copy task + accepted result into <role pkg>/evals/cases/<run name>/ (not committed)."""
    dest = role_pkg(meta["role"]) / "evals" / "cases" / Path(run).name
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("task.md", "result.md", "verify.json"):
        src = Path(run) / name
        if src.exists():
            shutil.copy2(src, dest / name)
    (dest / "case.yaml").write_text(yaml.safe_dump({
        "from_run": meta["run_id"],
        "run_dir": Path(run).as_posix(),
        "role_version": meta.get("role_version"),
        "role_sha": meta.get("role_sha"),
        "verdict": meta.get("verdict"),
        "agent": (meta.get("attempts") or [{}])[-1].get("agent"),
        "model": (meta.get("attempts") or [{}])[-1].get("model"),
        "saved": now(),
        "note": "inputs are referenced by absolute path in task.md; copy them here if they may disappear",
    }, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return dest
