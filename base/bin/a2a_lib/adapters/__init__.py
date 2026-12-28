"""Agent adapter interface and registry."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from a2a_lib.frozen import FROZEN, candidate_dirs
from a2a_lib import project_files
from a2a_lib.store import ASSETS_DIR, CFG, ROOT, die, fill, registry, role_pkg, roles_root, session_vars


def outside_role_pkgs():
    """Registered role packages that are not under roles_root (e.g. registered from a scratch folder)."""
    rr = roles_root().resolve()
    out = {}
    for name in registry().get("roles") or {}:
        try:
            p = role_pkg(name).resolve()
        except SystemExit:
            continue
        if not p.is_relative_to(rr):
            out[f"role:{name}"] = {"path": p.as_posix()}
    return out


def _role_pkg_dirs():
    rr = roles_root()
    pkgs = {d.resolve() for d in rr.iterdir() if d.is_dir()} if rr.is_dir() else set()
    for name in registry().get("roles") or {}:
        try:
            pkgs.add(role_pkg(name).resolve())
        except SystemExit:
            continue
    pkgs |= {p.resolve() for p in candidate_dirs()}     # a copy that is being tried out
    return sorted(p for p in pkgs if p.is_dir())


def _around(root, keep):
    """`root` as one path; or, when a folder in `keep` lies inside it, everything around those folders.
    A `keep` folder that holds the root does not open it."""
    root = Path(root).resolve()
    keep = [k for k in (Path(k).resolve() for k in keep) if root in k.parents]

    def around(p):
        if any(k == p or k in p.parents for k in keep):
            return []
        if not any(p in k.parents for k in keep):
            return [p]
        return [x for c in sorted(p.iterdir()) for x in around(c)] if p.is_dir() else [p]
    return around(root)


def protected(writable=(), cwd=None, edits=None):
    """(folders a worker may not write to with its edit tools, folders inside them that stay writable).
    Protected: the roles folder, role packages elsewhere, the roles that running runs started from, the engine
    folder (for the edit tools only: a worker runs a2a from there).
    edits: the one package this run may change (frozen.edits_of); its assets/ stay protected."""
    FROZEN.mkdir(parents=True, exist_ok=True)
    rr = roles_root().resolve()
    roots = ([rr] if rr.is_dir() else []) + [p for p in _role_pkg_dirs() if rr not in p.parents] + [FROZEN, ROOT.resolve()]
    if edits:
        edits = Path(edits).resolve()
        roots = [r for r in roots if r != edits] + [edits / ASSETS_DIR]
    # where runs live: this worker's own run and workspace, and the folder that holds all workspaces
    runs = [CFG["workspace_fallback"], *((cwd, Path(cwd).parent) if cwd else ())]
    return roots, [Path(str(k)).expanduser().resolve() for k in (*writable, *runs, *([edits] if edits else ()))]


def pkg_deny_paths(writable=(), cwd=None, edits=None):
    """(write rules, shell rules) as concrete paths.

    Write rules name whole folders, so that new files are covered too. Only around a writable asset or a workspace
    inside such a folder do they name what exists now; a new file next to those is not covered.
    Shell rules: every top-level entry of every package except assets/, so tools and databases in assets/ stay
    usable from the shell (read-only assets are still guarded by their fingerprint and write rules). A blanket
    rule on the whole roles folder blocked them (stock facts_tool)."""
    roots, keep = protected(writable, cwd, edits)
    write = [x for r in roots for x in ([r] if r == FROZEN else _around(r, keep))]
    open_pkg = Path(edits).resolve() if edits else None
    shell = [c for pkg in _role_pkg_dirs() if pkg != open_pkg for c in sorted(pkg.iterdir()) if c.name != ASSETS_DIR]
    return write, shell + [FROZEN]


def _deny_subs(p):
    pat = Path(p).as_posix()
    drive, rest = pat.split(":", 1) if ":" in pat else ("", pat)
    return {
        "pat": pat,
        "pat_json": json.dumps(pat)[1:-1],
        "pat_native_json": json.dumps(str(Path(p)))[1:-1],
        "pat_claude": f"//{drive.lower()}/{rest.lstrip('/')}" if drive else "/" + pat,
        "pat_agy": rest,
        "pat_regex_json": json.dumps(".".join(re.escape(x) for x in rest.strip("/").split("/")))[1:-1],
    }


class AgentAdapter:
    key = ""
    reads_above = True      # not isolated, it loads settings from the folders above the run
    DEFAULTS = {}

    def cfg(self):
        c = CFG.get("agents", {}).get(self.key)
        if not c:
            die(f"agent '{self.key}' not defined in a2a.config.yaml")
        merged = dict(self.DEFAULTS)
        merged.update(c)
        if "command_bin" not in merged:
            merged["command_bin"] = self.key
        return merged

    def capabilities(self):
        c = self.cfg()
        return {
            "tier": 1,
            "skills_dirs": list(c.get("skills_dirs") or []),
            "supports_mcp": bool(c.get("mcp")),
            "cwd_mode": c.get("cwd_mode", "ws"),
        }

    def inherit_markers(self):
        return []

    # ---- isolation: a worker loads the role's settings, never the person's own rules, skills, hooks or MCP
    def isolate(self, cwd=None):
        """Prepare isolation. Returns (environment for the worker, problem text or None).
        A problem never stops a run: it is reported and the run goes on without isolation."""
        return {}, f"{self.key} 還沒有驗證過的隔離方法，worker 會讀到你個人的設定"

    def isolation(self, cwd=None):
        """isolate(), unless this computer turned it off (agents.<agent>.isolate: false)."""
        if self.cfg().get("isolate") is False:
            return {}, f"本機設定關閉了 {self.key} 的隔離，worker 會讀到你個人的設定"
        return self.isolate(cwd)

    def agent_home(self):
        return Path(str(CFG["agent_home"])).expanduser() / self.key

    def home_env(self):
        """Environment that moves the agent (not the a2a commands it runs) to its own clean HOME."""
        home, real = self.agent_home(), Path.home()
        env = {
            "HOME": home.as_posix(),
            "XDG_CONFIG_HOME": (home / ".config").as_posix(),
            "XDG_DATA_HOME": (home / ".local/share").as_posix(),
            "XDG_STATE_HOME": (home / ".local/state").as_posix(),
            "XDG_CACHE_HOME": (home / ".cache").as_posix(),
            "A2A_USER_HOME": real.as_posix(),
        }
        if os.name == "nt":
            env["USERPROFILE"] = str(home)
        elif os.environ.get("PATH"):
            env["PATH"] = os.environ["PATH"]    # the shell no longer reads the real ~/.bashrc, which often sets it
        if (real / ".gitconfig").exists():
            env["GIT_CONFIG_GLOBAL"] = (real / ".gitconfig").as_posix()
        return env

    def _substitutions(self, cwd, model, perm_mode, session_id="", mcp_arg=""):
        a = self.cfg()
        ws = Path(cwd)
        native = str(ws)
        model = model or a.get("default_model")
        rr = roles_root()
        drive, rest = rr.as_posix().split(":", 1) if ":" in rr.as_posix() else ("", rr.as_posix())
        regex = ".".join(re.escape(part) for part in rest.strip("/").split("/"))
        return {
            "command_bin": a.get("command_bin", self.key),
            "session_root": str(a.get("session_root") or ""),
            "model_arg": fill(a.get("model_arg", ""), {"model": model}) if model else "",
            "perm_arg": (a.get("perm_arg") or {}).get(perm_mode, ""),
            "model": model or "",
            "ws": ws.as_posix(),
            "ws_native": native,
            "ws_native_json": json.dumps(native)[1:-1],
            "roles_root": rr.as_posix(),
            "roles_root_json": json.dumps(rr.as_posix())[1:-1],
            "roles_root_native_json": json.dumps(str(rr))[1:-1],
            "roles_root_claude": f"//{drive.lower()}/{rest.lstrip('/')}" if drive else "/" + rr.as_posix(),
            "roles_root_agy": rest,
            "roles_regex_json": json.dumps(regex)[1:-1],
            "session_id": session_id or "",
            "mcp_arg": mcp_arg or "",
        }

    def sync_native_skills(self, snap, cwd, extra=None):
        snap = Path(snap)
        ws = Path(cwd)
        srcs = (
            {p.name: p for p in (snap / "skills").iterdir() if (p / "SKILL.md").exists()}
            if (snap / "skills").exists()
            else {}
        )
        srcs.update({n: Path(p) for n, p in (extra or {}).items()})  # engine skills win over a same-named role skill
        names = sorted(srcs)
        for d in self.capabilities()["skills_dirs"]:
            target = ws / d
            target.mkdir(parents=True, exist_ok=True)
            mf = target / ".a2a_managed.json"
            old = json.loads(mf.read_text(encoding="utf-8")) if mf.exists() else []
            for n in set(old) - set(names):
                shutil.rmtree(target / n, ignore_errors=True)
            for n in names:
                src, dst = srcs[n], target / n
                shutil.copytree(src, dst, dirs_exist_ok=True)
                keep = {p.relative_to(src) for p in src.rglob("*")}
                for p in sorted(dst.rglob("*"), reverse=True):
                    if p.relative_to(dst) not in keep:
                        shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
            mf.write_text(json.dumps(names), encoding="utf-8")
        return names

    def _write_session_files(self, cwd, sub):
        ws = Path(cwd)
        for rel, tmpl in (self.cfg().get("session_files") or {}).items():
            f = ws / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(fill(tmpl, sub), encoding="utf-8")

    def _format_mcp_servers(self, servers):
        return servers

    def _write_mcp(self, cwd, servers):
        spec = self.cfg().get("mcp")
        if not spec:
            return ""
        ws = Path(cwd)
        f = ws / spec["file"]
        if not servers and not f.exists():
            return ""
        body = self._format_mcp_servers(servers)
        f.parent.mkdir(parents=True, exist_ok=True)
        for rel, text in (spec.get("also") or {}).items():
            (ws / rel).parent.mkdir(parents=True, exist_ok=True)
            (ws / rel).write_text(text, encoding="utf-8")
        if spec.get("merge_key"):
            data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
            data[spec["merge_key"]] = body
        else:
            data = {"mcpServers": body}
        f.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return fill(spec.get("arg", ""), {"mcp_file": f.as_posix()}) if servers else ""

    def _add_deny(self, cwd, file, key, items):
        if not items:
            return
        f = Path(cwd) / file
        data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        node = data
        keys = key.split(".")
        for k in keys[:-1]:
            node = node.setdefault(k, {})
        lst = node.setdefault(keys[-1], [])
        for it in items:
            if it not in lst:
                lst.append(it)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _apply_asset_deny(self, cwd, assets):
        spec = self.cfg().get("asset_deny")
        ro = [a["path"] for a in (assets or {}).values() if not a.get("write") and not a.get("unresolved")]
        if not spec or not ro:
            return
        items = []
        for p in ro:
            pat = p + "/**" if Path(p).is_dir() else p
            for tmpl in spec.get("items") or [spec["item"]]:
                items.append(json.loads(fill(tmpl, _deny_subs(pat))))
        self._add_deny(cwd, spec["file"], spec["key"], items)

    def _apply_pkg_deny(self, cwd, assets, edits=None):
        """Role packages are read-only while a run works (§17); see pkg_deny_paths."""
        spec = self.cfg().get("pkg_deny")
        if not spec:
            return
        writable = [a["path"] for a in (assets or {}).values() if a.get("write") and not a.get("unresolved")]
        write, shell = pkg_deny_paths(writable, cwd, edits)
        items = []
        for p in write:
            for tmpl in spec.get("write_items") or []:
                items.append(json.loads(fill(tmpl, _deny_subs(p.as_posix() + "/**" if p.is_dir() else p.as_posix()))))
                if p.is_dir():
                    items.append(json.loads(fill(tmpl, _deny_subs(p.as_posix()))))
        for p in shell:
            for tmpl in spec.get("shell_items") or []:
                items.append(json.loads(fill(tmpl, _deny_subs(p.as_posix()))))
        self._add_deny(cwd, spec["file"], spec["key"], items)

    def prepare_workspace(self, cwd, role_snap, mcp, ro_assets, vars_cfg, perm, model=None, engine_skills=None, env=None, edits=None):
        """env: what isolation() returned for this run. edits: the role package this run may change."""
        skills = self.sync_native_skills(role_snap, cwd, engine_skills)
        sub = self._substitutions(cwd, model, perm)
        self._write_session_files(cwd, sub)
        mcp_arg = self._write_mcp(cwd, mcp or {})
        self._apply_asset_deny(cwd, ro_assets)
        self._apply_pkg_deny(cwd, ro_assets, edits)
        return {
            "cwd": Path(cwd),
            "skills": skills,
            "skills_dirs": self.capabilities()["skills_dirs"],
            "mcp_arg": mcp_arg,
            "session_id": None,
        }

    def prepare_session(self, cwd):
        return None

    def build_command(self, cfg, model, perm, ctx):
        a = self.cfg()
        sub = self._substitutions(
            ctx["cwd"],
            model,
            perm,
            session_id=ctx.get("session_id") or "",
            mcp_arg=ctx.get("mcp_arg") or "",
        )
        cmd_tmpl = fill(a["command"], {"command_bin": a.get("command_bin", self.key)})
        return " ".join(fill(cmd_tmpl, sub).split())

    def handle_startup(self, pane, herdr_mod, timeout, run=None, att=None):
        """'ready' once the agent can take its first prompt. att: the attempt (cwd, started, env), if known."""
        return herdr_mod.wait_ready(pane, timeout, run)

    def send_first_prompt(self, herdr_mod, target, pane, text, att, wait_s=8):
        """Send the first prompt and confirm the agent started. Returns (ok, message, session_id or None).
        Default: trust Herdr's state (working/blocked) after the prompt."""
        ok, res = herdr_mod.prompt_confirmed(target, text, wait_s=wait_s)
        return ok, res, None

    def _session_root(self, att):
        return str(self.cfg().get("session_root") or "")

    def discover_session_id(self, att):
        """Fallback when Herdr does not report the agent's session id. Default: unknown."""
        return None

    def collect_session(self, cfg, att, out_dir):
        a = self.cfg()
        sc = a.get("session") or {}
        sid = att.get("session_id")
        if not sid or not sc:
            return None
        cwd = Path(att.get("cwd") or cfg.get("ws"))
        dest_dir = Path(out_dir)
        dest_dir.mkdir(exist_ok=True)
        v = session_vars(cwd, sid)
        v["session_root"] = self._session_root(att)
        base = f"a{att['n']}_{att['agent']}_{sid}"
        try:
            src = Path(fill(sc["copy"], v))
            if src.is_dir():
                shutil.copytree(src, dest_dir / base, dirs_exist_ok=True)
                return (dest_dir / base).as_posix()
            if src.exists():
                out = dest_dir / f"{base}{src.suffix}"
                shutil.copy2(src, out)
                for extra in ("-wal", "-shm"):
                    if Path(str(src) + extra).exists():
                        shutil.copy2(str(src) + extra, str(out) + extra)
                return out.as_posix()
            return f"not found: {src.as_posix()}"
        except OSError as e:
            return f"copy failed: {e}"

    def answer_problem(self, session_file):
        """doctor --agent: why the model gave no answer, or None (also when this agent's records cannot tell)."""
        return None

    def check_worker(self, att, expected, outside):
        """doctor --agent: (isolation problem, skill problem, note why neither could be checked), each text or None.
        expected: skills the worker must have; outside: name of a skill in the folder above, which it must not have."""
        return None, None, None

    # ---- token usage (a2a usage) ----
    def usage_source(self, att, run_dir):
        """Path of a transcript with token counts for this attempt, or None."""
        f = att.get("session_file")
        if f and Path(f).is_file():
            return Path(f)
        sc = self.cfg().get("session") or {}
        sid = att.get("session_id")
        if not sid or not sc.get("copy"):
            return None
        v = session_vars(Path(att.get("cwd") or run_dir), sid)
        v["session_root"] = self._session_root(att)
        try:
            src = Path(fill(sc["copy"], v))
        except (KeyError, ValueError):
            return None
        return src if src.is_file() else None

    # ---- quick model probe (a2a doctor --role) ----
    def probe_argv(self, model, prompt):
        """One-shot, non-interactive command that sends `prompt` with `model` and exits."""
        argv = [self.cfg()["command_bin"], "-p", prompt]
        if model:
            argv += ["--model", model]
        return argv

    def list_models(self):
        """[(id, display_name), ...] if the CLI can list models, else None."""
        return None

    def _write_slash_file(self, proj_dir, rel, body, mark):
        """The /a2a file of the person's project, written so that `a2a team remove` can take it out."""
        f = Path(proj_dir) / rel
        if f.exists() and mark not in f.read_text(encoding="utf-8", errors="replace"):
            print(f"  ! {f.as_posix()} 已存在且不是 a2a 產生的，沒有覆蓋")
            return None
        project_files.write_file(f, body, ours=True)
        return f.as_posix()

    def setup_master_project(self, proj_dir, tool, slash_body=None, slash_mark=None):
        return []


def get_adapter(key):
    from a2a_lib.adapters.claude import ClaudeAdapter
    from a2a_lib.adapters.agy import AgyAdapter
    from a2a_lib.adapters.cursor import CursorAdapter
    from a2a_lib.adapters.hermes import HermesAdapter
    from a2a_lib.adapters.opencode import OpenCodeAdapter

    mapping = {
        "claude": ClaudeAdapter,
        "agy": AgyAdapter,
        "cursor": CursorAdapter,
        "opencode": OpenCodeAdapter,
        "hermes": HermesAdapter,
    }
    cls = mapping.get(key)
    if not cls:
        die(f"agent '{key}' not defined in a2a.config.yaml")
    return cls()


def all_adapters():
    return [get_adapter(k) for k in ("claude", "cursor", "opencode", "agy", "hermes") if k in (CFG.get("agents") or {})]
