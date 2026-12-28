"""Hermes Agent adapter (measured on 0.23.5, Linux and Windows).

Hermes keeps one background process (its gateway) per data folder, and that process does the work: closing the pane
does not stop it, and its environment is that of whoever started it. So a2a has its own data folder with its own
gateway, and every attempt gets a profile in it: own settings, sessions and skills. The profile is deleted once the
session has been collected, which also stops the work; the gateway goes with the last profile.
"""
import json
import os
import re
import secrets
import shlex
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

import yaml

from a2a_lib import herdr as herdr_mod
from a2a_lib.adapters import AgentAdapter, pkg_deny_paths, protected
from a2a_lib.store import BIN_DIR, PY, atomic_write_text, locked

# Taken over from the person's own config: which models exist and how to reach them. Nothing else.
PROVIDER_KEYS = ("model", "providers", "custom_providers", "fallback_providers", "fallback_model", "bedrock", "openrouter",
                 "_config_version")
KEY_LINE = re.compile(r"^\s*(?:export\s+)?\w+_(?:API_KEY|BASE_URL)\s*=")     # of .env; not bot tokens and the like
# The gateway does not see the pane's environment; the terminal client sends these names along for the tools.
PANE_NAMES = ["A2A_ROOT", "A2A_RUN_DIR", "A2A_ROLE", "A2A_LOCAL_CONFIG", "PYTHONIOENCODING", "HERDR_ENV", "HERDR_PANE_ID",
              "HERDR_TAB_ID", "HERDR_WORKSPACE_ID", "HERDR_SOCKET_PATH", "HERDR_BIN_PATH"]
READY = re.compile(r"\bready\s*[│|]")      # the status line of the TUI, once a session is open
WORKER = {
    "terminal": {"client_env_passthrough": PANE_NAMES},
    "display": {"busy_input_mode": "queue", "language": "en"},       # a doorbell waits instead of breaking off the work
    "memory": {"memory_enabled": False, "user_profile_enabled": False},
    "curator": {"enabled": False},
    "auxiliary": {"title_generation": {"enabled": False}, "background_review": {"enabled": False}},
    "telemetry": {"shared_metrics": {"enabled": False, "send": False}},
    "onboarding": {"profile_build": "off"},
    "hooks_auto_accept": True,      # the only hook is hermes_guard.py
}
CLOSED = "a2a-closed"       # in a profile whose session has been collected
NO_TOOLSETS = ["memory", "cronjob", "messaging", "clarify", "session_search", "delegation", "connections", "computer_use"]


def _private(path, text):
    atomic_write_text(path, text)
    if os.name != "nt":
        path.chmod(0o600)       # a provider entry may hold a key


def own_home():
    """The data folder the person's `hermes` uses."""
    if os.environ.get("HERMES_HOME", "").strip():
        return Path(os.environ["HERMES_HOME"]).expanduser()
    root = Path.home() / ".hermes"
    if os.name == "nt" and not root.is_dir() and os.environ.get("LOCALAPPDATA"):
        root = Path(os.environ["LOCALAPPDATA"]) / "hermes"
    active = root / "active_profile"
    name = active.read_text(encoding="utf-8").strip() if active.is_file() else ""
    return root / "profiles" / name if name and name != "default" and (root / "profiles" / name).is_dir() else root


class HermesAdapter(AgentAdapter):
    key = "hermes"
    DEFAULTS = {
        "command_bin": "hermes",
        "command": "{command_bin} chat --tui --accept-hooks {model_arg} {perm_arg}",
        "model_arg": "--model {model}",
        "perm_arg": {"ask": "", "auto": "--yolo"},
        "skills_dirs": [".hermes/skills"],
        "mcp": {"file": ".a2a/hermes.json", "merge_key": "mcp_servers"},
        "session_files": {".a2a/hermes.json": '{"deny": []}'},
        "asset_deny": {"file": ".a2a/hermes.json", "key": "deny", "item": '{"for": "write", "path": "{pat}"}'},
    }

    def inherit_markers(self):
        return [".hermes.md", "HERMES.md", "AGENTS.md", "AGENTS.override.md", "CLAUDE.md", ".cursorrules", ".cursor"]

    # ---- a2a's own data folder and the profile of one attempt
    def data_root(self):
        return self.agent_home() / ".hermes"

    def _run(self, *args, home=None, timeout=120):
        """One `hermes` command in a2a's data folder, without this run's variables: the gateway may start from it."""
        env = {k: v for k, v in os.environ.items() if not k.startswith(("A2A_", "HERDR_", "HERMES_"))}
        env.update({"HERMES_HOME": str(home or self.data_root()), "HERMES_NONINTERACTIVE": "1"})
        exe = self.cfg()["command_bin"]
        try:
            p = subprocess.run([shutil.which(exe) or exe, *args], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=timeout, env=env, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as e:
            return False, str(e)[:200]
        return p.returncode == 0, (p.stdout + p.stderr).strip()

    def _start_gateway(self):
        ok, said = self._run("gateway", "ensure", "--timeout", "600", timeout=660)      # the first time it installs itself
        if not ok and "windows_breakaway_unavailable" in said:
            # Windows ties what an agent starts from its shell to that shell. A pane of its own is not tied to it.
            said = self._ensure_in_pane() or said
            ok, again = self._run("gateway", "ensure", "--timeout", "60")       # still there without that pane?
            said = said if ok else f"{said[-200:]} / {again}"
        return ok, said

    def _ensure_in_pane(self, wait_s=660):
        """`gateway ensure` from a pane that exists only for this. Returns what it said."""
        root, exe = self.data_root(), self.cfg()["command_bin"]
        ask, answer = root / "a2a-gateway.json", root / "a2a-gateway.out"
        answer.unlink(missing_ok=True)
        ask.write_text(json.dumps({"argv": [shutil.which(exe) or exe, "gateway", "ensure", "--timeout", "600"],
                                   "home": str(root), "out": str(answer)}), encoding="utf-8")
        ok, res = herdr_mod.herdr("pane", "split", "--direction", "down", "--cwd", root.as_posix(), "--no-focus", "--current")
        if not ok:
            return f"pane split failed: {res}"
        pane = res["result"]["pane"]["pane_id"]
        try:
            py = PY if " " not in PY else "python"      # a quoted program name does not start in every shell
            herdr_mod.herdr("pane", "run", pane, f'{py} "{(BIN_DIR / "a2a_lib" / "hermes_gateway.py").as_posix()}" "{ask.as_posix()}"')
            end = time.time() + wait_s
            while time.time() < end and not answer.is_file():
                time.sleep(1)
            return answer.read_text(encoding="utf-8") if answer.is_file() else "no answer from the pane that starts it"
        finally:
            herdr_mod.herdr("pane", "close", pane)

    def isolation(self, cwd=None):
        """Not to be turned off: the rules that protect the role packages live in the worker's own profile."""
        return self.isolate(cwd)

    def isolate(self, cwd=None):
        root, mine = self.data_root(), own_home()
        env = {"HERMES_HOME": root.as_posix(), "HERMES_NONINTERACTIVE": "1"}
        conf, problem = {}, None
        if (mine / "config.yaml").is_file():
            try:
                data = yaml.safe_load((mine / "config.yaml").read_text(encoding="utf-8")) or {}
                conf = {k: data[k] for k in PROVIDER_KEYS if data.get(k)}
                effort = (data.get("agent") or {}).get("reasoning_effort")
                if effort:
                    conf["agent"] = {"reasoning_effort": effort}
            except (yaml.YAMLError, AttributeError) as e:
                problem = f"讀不懂 {(mine / 'config.yaml').as_posix()}（{str(e)[:80]}），worker 用不到裡面設定的模型"
        text = (mine / ".env").read_text(encoding="utf-8", errors="replace") if (mine / ".env").is_file() else ""
        keys = "".join(l + "\n" for l in text.splitlines() if KEY_LINE.match(l))
        profile = root / "profiles" / f"a2a-{secrets.token_hex(5)}" if cwd else None
        root.mkdir(parents=True, exist_ok=True)
        with self._lock():
            for d in filter(None, (root, profile)):
                d.mkdir(parents=True, exist_ok=True)
                if os.name != "nt":
                    d.chmod(0o700)
                (d / ".no-bundled-skills").touch()
                _private(d / "config.yaml", yaml.safe_dump({**conf, **WORKER}, allow_unicode=True))
                _private(d / ".env", keys)
            problem = self._login(root, mine) or problem
            if not cwd:     # only asked how things are, or one short question (doctor)
                return env, problem
            ok, said = self._start_gateway()
        if not ok:
            problem = f"Hermes 的背景程式沒有啟動：{said[-300:]}"
        return {**env, "HERMES_HOME": profile.as_posix()}, problem

    def _lock(self):
        """One worker must not stop the gateway while another one is starting on it."""
        return locked(self.data_root() / "a2a", timeout=700, stale=700)

    def _login(self, root, mine):
        """Logins (OAuth) stay one file, because using one replaces its token: profiles read the root's."""
        src = next((f for f in (mine / "auth.json", mine.parent.parent / "auth.json") if f.is_file()), None)
        dst = root / "auth.json"
        if not src or src.resolve() == dst.resolve():
            return None
        try:
            if dst.is_symlink():
                dst.unlink()
            elif dst.exists():
                return None     # made by Hermes itself: nothing to take over, or a person logged in here
            dst.symlink_to(src.resolve())
        except OSError:
            return "Hermes 的 OAuth 登入沒有帶過來（這台不能建立連結）；用 API key 的模型不受影響"
        return None

    def prepare_workspace(self, cwd, *args, env=None, **kw):
        ctx = super().prepare_workspace(cwd, *args, env=env, **kw)
        cwd, f = Path(cwd).resolve(), Path(env["HERMES_HOME"]) / "config.yaml"
        rules = cwd / ".a2a" / "hermes.json"
        conf = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        guard = [PY, (BIN_DIR / "a2a_lib" / "hermes_guard.py").as_posix(), rules.as_posix(), cwd.as_posix()]
        _private(f, yaml.safe_dump({
            **conf,
            "agent": {**(conf.get("agent") or {}), "disabled_toolsets": NO_TOOLSETS},
            "skills": {"external_dirs": [(cwd / d).as_posix() for d in ctx["skills_dirs"]], "project_discovery": False},
            "mcp_servers": json.loads(rules.read_text(encoding="utf-8")).get("mcp_servers") or {},
            "hooks": {"pre_tool_call": [{"command": shlex.join(guard), "timeout": 60, "fail_closed": True}]},
        }, allow_unicode=True))
        return ctx

    def _apply_pkg_deny(self, cwd, assets, edits=None):
        """The guard knows exceptions, so whole folders are named; new files are covered next to a writable asset too."""
        writable = [a["path"] for a in (assets or {}).values() if a.get("write") and not a.get("unresolved")]
        roots, keep = protected(writable, cwd, edits)
        rules = {"write": roots, "keep": keep, "shell": pkg_deny_paths(writable, cwd, edits)[1]}
        self._add_deny(cwd, ".a2a/hermes.json", "deny", [{"for": k, "path": p.as_posix()} for k, ps in rules.items() for p in ps])

    def _format_mcp_servers(self, servers):
        return {n: {k: v for k, v in sv.items() if k != "type" and v} for n, sv in servers.items()}

    # ---- start
    def handle_startup(self, pane, herdr_mod, timeout, run=None, att=None):
        """Herdr knows Hermes long before its input box is there."""
        end, seen = time.time() + timeout, "no_agent"
        while time.time() < end:
            ag = herdr_mod.agent_in_pane(pane)
            seen = ag["agent_status"] if ag else "no_agent"
            if seen == "blocked":
                return "blocked"
            if ag and READY.search(herdr_mod.screen(pane)):
                return "ready"
            time.sleep(1)
        return f"timeout:{seen}"

    def send_first_prompt(self, herdr_mod, target, pane, text, att, wait_s=8):
        def received():
            sid = next((m["session_id"] for m in self._rows(att, "messages") if m["role"] == "user"
                        and text in str(m["content"])), None)
            return bool(sid), sid
        return herdr_mod.prompt_with_proof(target, pane, text, received)

    # ---- session: every session of the profile belongs to the attempt
    def _rows(self, att, table):
        db = Path(((att or {}).get("env") or {}).get("HERMES_HOME") or "/nonexistent") / "state.db"
        if not db.is_file():
            return []
        try:
            with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as c:
                c.row_factory = sqlite3.Row
                order = {"messages": "id", "sessions": "started_at"}.get(table, "first_seen")
                return [dict(r) for r in c.execute(f"SELECT * FROM {table} ORDER BY {order}")]
        except sqlite3.Error:
            return []

    def discover_session_id(self, att):
        return next((s["id"] for s in self._rows(att, "sessions")), None)

    def collect_session(self, cfg, att, out_dir):
        """Writes the session as JSON, then deletes the profile (that stops the work, also when the pane is gone)."""
        home = Path(((att or {}).get("env") or {}).get("HERMES_HOME") or "/nonexistent")
        out = Path(out_dir) / f"a{att['n']}_{att['agent']}.json"
        if not home.is_dir():
            return out.as_posix() if out.is_file() else "session not found: its profile is gone"
        self._run("gateway", "stop", home=home)     # no more writing while it is read
        sessions = [{k: v for k, v in s.items() if v is not None and k != "system_prompt"} for s in self._rows(att, "sessions")]
        keep = ("id", "session_id", "role", "content", "tool_calls", "tool_name", "reasoning", "finish_reason", "timestamp")
        data = {"agent": self.key, "sessions": sessions, "usage": self._rows(att, "session_model_usage"),
                "messages": [{k: m[k] for k in keep if m.get(k) is not None} for m in self._rows(att, "messages")]}
        if sessions:
            att["session_id"] = att.get("session_id") or sessions[0]["id"]
            out.parent.mkdir(exist_ok=True)
            out.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
        (home / CLOSED).touch()
        with self._lock():
            _, said = self._run("profile", "delete", home.name, "-y")
            left = list(self.data_root().glob("profiles/a2a-*"))
            if all((p / CLOSED).is_file() for p in left):       # nobody needs the gateway any more
                self._run("gateway", "stop")
                for p in left:      # on Windows a file that the gateway holds open cannot be deleted before
                    _, said = self._run("profile", "delete", p.name, "-y")
        if home.is_dir():
            print(f"a2a warning: Hermes 的 profile 沒有刪掉，它可能還在工作；最後一個 Hermes worker 結案時會再刪一次："
                  f"{home.as_posix()}（{said[-300:]}）", file=sys.stderr)
        return out.as_posix() if sessions else "session not found: Hermes started no session"

    def usage_source(self, att, run_dir):
        f = att.get("session_file")
        return Path(f) if f and Path(f).is_file() else None

    def answer_problem(self, session_file):
        data = json.loads(Path(session_file).read_text(encoding="utf-8"))
        if any(m["role"] == "assistant" and str(m.get("content") or "").strip() for m in data["messages"]):
            return None
        return "模型沒有回答（看 screen）"

    # ---- small things
    def probe_argv(self, model, prompt):
        exe = self.cfg()["command_bin"]
        return [exe, "chat", "-Q", "-q", prompt] + (["--model", model] if model else [])

    def setup_master_project(self, proj_dir, tool, slash_body=None, slash_mark=None):
        """Hermes reads AGENTS.md by itself. Its settings are the person's own, so a2a only says what is missing."""
        exe, f = self.cfg()["command_bin"], own_home() / "config.yaml"
        if not shutil.which(exe) or not f.is_file():
            return []
        try:
            data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
            passed = (data.get("terminal") or {}).get("client_env_passthrough") or []
        except (yaml.YAMLError, AttributeError):
            passed = []
        need = [n for n in PANE_NAMES if n.startswith("HERDR_") and n not in passed]
        if need:
            print(f"  ! 用 Hermes 派工前，先在 {f.as_posix()} 的 terminal.client_env_passthrough 加上 {need}；"
                  f"沒加的話 a2a 會把通知送到別的 pane。啟動時要用 `{exe} --tui`")
        return []
