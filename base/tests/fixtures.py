"""Isolated test fixture and mocks for A2A v3 tests.

All paths live inside a TemporaryDirectory; real base/state/, D:/scratch/,
and D:/Project/a2a/roles/ are never touched.
"""
import contextlib
import hashlib
import importlib
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
BIN_DIR = BASE_DIR / "bin"
TZ_TW = timezone(timedelta(hours=8))


def _git(cwd, *args):
    p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, encoding="utf-8")
    if p.returncode != 0:
        raise RuntimeError(f"git {args} failed in {cwd}: {p.stdout} {p.stderr}")
    return p.stdout.strip()


class MockHerdr:
    def __init__(self):
        self.calls = []
        self.panes = {"w0:p1": {"pane_id": "w0:p1", "cwd": ""}}
        self.agents = {}
        self.next_pane = 1
        self.screen_text = "ready prompt >"
        self.prompt_moves_to_working = True
        self.down = False  # simulate Herdr unreachable (restart / timeout): every call fails

    @staticmethod
    def _err(code, msg):
        return 1, json.dumps({"error": {"code": code, "message": msg}})

    def handle(self, args):
        self.calls.append(list(args))
        if self.down:
            return 124, "herdr timeout"
        cmd = tuple(args[:2])
        if cmd == ("pane", "split"):
            pid = f"w1:p{self.next_pane}"
            self.next_pane += 1
            self.panes[pid] = {"pane_id": pid}
            return 0, json.dumps({"result": {"pane": {"pane_id": pid}}})
        if cmd == ("pane", "rename"):
            return 0, "{}"
        if cmd == ("pane", "run"):
            pane = args[2]
            self.agents[pane] = {
                "pane_id": pane,
                "agent_name": None,
                "agent_status": "idle",
                "agent_session": {"value": f"sess-{pane.replace(':', '_')}"},
            }
            return 0, "{}"
        if cmd == ("pane", "list"):
            return 0, json.dumps({"result": {"panes": list(self.panes.values())}})
        if cmd == ("pane", "read"):
            return 0, self.screen_text
        if cmd == ("pane", "send-keys"):
            return 0, "{}"
        if cmd == ("pane", "close"):
            pane = args[2]
            self.panes.pop(pane, None)
            self.agents.pop(pane, None)
            return 0, json.dumps({"result": {"type": "ok"}})
        if cmd == ("agent", "list"):
            return 0, json.dumps({"result": {"agents": list(self.agents.values())}})
        if cmd == ("agent", "rename"):
            pane, name = args[2], args[3]
            if pane in self.agents:
                self.agents[pane]["agent_name"] = name
            return 0, "{}"
        if cmd == ("agent", "get"):
            target = args[2]
            ag = self.agents.get(target) or next(
                (a for a in self.agents.values() if a.get("agent_name") == target), None
            )
            if not ag:
                return self._err("agent_not_found", f"agent target {target} not found")
            return 0, json.dumps({"result": {"agent": ag}})
        if cmd == ("agent", "prompt"):
            target = args[2]
            ag = self.agents.get(target) or next(
                (a for a in self.agents.values() if a.get("agent_name") == target), None
            )
            if not ag:
                return self._err("agent_not_found", f"agent target {target} not found")
            if self.prompt_moves_to_working and ag["agent_status"] == "idle":
                ag["agent_status"] = "working"
            return 0, "{}"
        if cmd == ("notification", "show"):
            return 0, json.dumps({"result": {"type": "notification_show", "shown": True}})
        return 0, "{}"


class IsolatedA2A:
    """Self-contained temporary A2A workspace for tests."""

    def __init__(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="a2a_test_")
        self.tmp = Path(self._tmp.name).resolve()
        self.root = self.tmp / "base"
        self.roles_root = self.tmp / "roles"
        self.ws_root = self.tmp / "scratch"
        self.proj_dir = self.tmp / "projTest"
        self.sessions_src = self.tmp / "sessions_src"
        self.vars_dir = self.tmp / "vars"
        self.herdr = MockHerdr()
        self._tick = 0
        self._hex_counter = 0
        self._uuid_counter = 0      # session ids of claude attempts: ...-000000000001, ...2
        self._orig_subprocess_run = subprocess.run
        self._orig_sleep = time.sleep
        self._orig_token_hex = secrets.token_hex
        self._orig_env = {}
        self._patches = []
        self._orig_uuid4 = uuid.uuid4
        self.model_lists = {}
        self.hermes_calls = []

    def setup(self):
        self.root.mkdir()
        (self.root / "state").mkdir()
        (self.root / "logs").mkdir()
        self.roles_root.mkdir()
        self.ws_root.mkdir()
        self.proj_dir.mkdir()
        self.sessions_src.mkdir()
        (self.vars_dir / "share_repo").mkdir(parents=True)
        (self.vars_dir / "internal_share").mkdir(parents=True)
        (self.vars_dir / "poppler").mkdir(parents=True)
        (self.vars_dir / "mcp_root").mkdir(parents=True)

        shutil.copy2(BASE_DIR / "BASE_AGENT.md", self.root / "BASE_AGENT.md")
        if (BASE_DIR / "role_template").exists():
            shutil.copytree(BASE_DIR / "role_template", self.root / "role_template")
        shutil.copytree(BASE_DIR / "skills", self.root / "skills")
        self._write_config()
        self._create_roles()
        self._write_registry()
        self._write_team()
        self.herdr.panes["w0:p1"]["cwd"] = self.proj_dir.as_posix()
        return self

    def _write_config(self):
        ss = self.sessions_src.as_posix()
        ws_fb = self.ws_root.as_posix()
        cfg = {
            "workspace_fallback": ws_fb,
            "agent_home": (self.tmp / "agent_home").as_posix(),
            "max_depth": 3,
            "default_direction": "right",
            "launch_timeout_s": 5,
            "master_tool": "a2a",
            "watch": {"interval_s": 20, "idle_alert_min": 15},
            "trust_dialog": {
                "detect": ["trust this folder", "Do you trust the contents"],
                "accept": ["Yes, I trust this folder", "Yes, I trust"],
            },
            "vars": {
                "uv": "uv",
                "python": Path(sys.executable).as_posix(),
                "mcp_root": (self.vars_dir / "mcp_root").as_posix(),
            },
            "agents": {
                "claude": {
                    "command_bin": "claude",
                    "session_root": f"{ss}/claude",
                    "cwd_mode": "ws",
                },
                "agy": {
                    "command_bin": "agy",
                    "session_root": f"{ss}/agy",
                    "cwd_mode": "ws",
                    "home_config": (self.tmp / "agy_home").as_posix(),  # never read the real home skills
                },
                "cursor": {
                    "command_bin": "cursor-agent",
                    "session_root": f"{ss}/cursor",
                    "cwd_mode": "ws",
                },
                "opencode": {
                    "command_bin": "opencode",
                    "default_model": "opencode/big-pickle",
                    "cwd_mode": "ws",
                },
                "hermes": {"command_bin": "hermes", "cwd_mode": "run"},
            },
        }
        import yaml
        (self.root / "a2a.config.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True), encoding="utf-8")

    def _init_role_git(self, pkg):
        _git(pkg, "init", "-q")
        _git(pkg, "config", "user.name", "test")
        _git(pkg, "config", "user.email", "test@example.com")
        _git(pkg, "add", "-A")
        _git(pkg, "commit", "-q", "-m", "init")

    def _create_roles(self):
        import yaml

        # 1. runner
        p = self.roles_root / "runner"
        (p / "skills" / "run-and-capture").mkdir(parents=True)
        (p / "tools").mkdir()
        (p / "memory").mkdir()
        (p / "LESSONS.md").write_text("# Lessons\n", encoding="utf-8")
        (p / "ROLE.md").write_text("# Runner\n", encoding="utf-8")
        (p / "skills" / "run-and-capture" / "SKILL.md").write_text("---\nname: run-and-capture\n---\nRun commands.\n", encoding="utf-8")
        (p / "role.yaml").write_text(yaml.safe_dump({
            "name": "runner", "version": 2, "purpose": "Run commands.",
            "can_call": [],
            "workspace": (self.ws_root / "runner_temp").as_posix(),
            "runtime": {"default": {"agent": "agy", "model": None}, "fallbacks": [{"agent": "claude", "model": "sonnet"}],
                        "allowed_agents": ["claude", "agy", "cursor", "opencode"], "permission_mode": "auto"},
            "memory": {"read": ["LESSONS.md", "memory/"], "write_during_run": False},
            "limits": {"max_feedback_rounds": 3, "idle_alert_min": 15},
        }, sort_keys=False), encoding="utf-8")
        self._init_role_git(p)

        # 2. researcher
        p = self.roles_root / "researcher"
        (p / "skills" / "cite-sources").mkdir(parents=True)
        (p / "tools").mkdir()
        (p / "memory").mkdir()
        (p / "LESSONS.md").write_text("# Lessons\n", encoding="utf-8")
        (p / "ROLE.md").write_text("# Researcher\n", encoding="utf-8")
        (p / "skills" / "cite-sources" / "SKILL.md").write_text("---\nname: cite-sources\n---\nCite.\n", encoding="utf-8")
        (p / "role.yaml").write_text(yaml.safe_dump({
            "name": "researcher", "version": 1, "purpose": "Research.",
            "can_call": ["runner"],
            "workspace": (self.ws_root / "researcher_temp").as_posix(),
            "runtime": {"default": {"agent": "claude", "model": "sonnet"}, "fallbacks": [{"agent": "agy", "model": None}],
                        "allowed_agents": ["claude", "agy"], "permission_mode": "auto"},
            "memory": {"read": ["LESSONS.md", "memory/"], "write_during_run": False},
            "limits": {"max_feedback_rounds": 3, "idle_alert_min": 15},
        }, sort_keys=False), encoding="utf-8")
        self._init_role_git(p)

        # 3. stock_data_collector (has MCP + assets, all 4 allowed_agents)
        p = self.roles_root / "stock_data_collector"
        (p / "skills" / "collect-twse-facts").mkdir(parents=True)
        (p / "tools").mkdir()
        (p / "memory").mkdir()
        (p / "assets" / "bin").mkdir(parents=True)
        (p / ".gitignore").write_text("assets/\n", encoding="utf-8")
        (p / "assets" / "facts.sqlite").write_text("sqlite-dummy", encoding="utf-8")
        (p / "assets" / "bin" / "facts_db.py").write_text("# db tool\n", encoding="utf-8")
        (p / "LESSONS.md").write_text("# Lessons\n", encoding="utf-8")
        (p / "ROLE.md").write_text("# Stock Data Collector\n", encoding="utf-8")
        (p / "skills" / "collect-twse-facts" / "SKILL.md").write_text("---\nname: collect-twse-facts\n---\nCollect.\n", encoding="utf-8")
        (p / "mcp.json").write_text(json.dumps({
            "mcpServers": {
                "twse-local": {
                    "command": "{uv}",
                    "args": ["--directory", "{mcp_root}/twse", "run", "server.py"],
                    "env": {"TWSE_MODE": "test"},
                }
            }
        }, indent=2), encoding="utf-8")
        (p / "role.yaml").write_text(yaml.safe_dump({
            "name": "stock_data_collector", "version": 6, "purpose": "Collect TWSE facts.",
            "can_call": [],
            "workspace": (self.ws_root / "stock_data_collector_temp").as_posix(),
            "mcp": {"config": "mcp.json"},
            "assets": {
                "facts_db": {"path": "assets/facts.sqlite", "write": True, "desc": "DB"},
                "facts_tool": {"path": "assets/bin", "desc": "tool"},
            },
            "runtime": {"default": {"agent": "claude", "model": "sonnet"},
                        "fallbacks": [{"agent": "cursor", "model": None}],
                        "allowed_agents": ["claude", "cursor", "opencode", "agy", "hermes"], "permission_mode": "auto"},
            "memory": {"read": ["LESSONS.md", "memory/"], "write_during_run": False},
            "limits": {"max_feedback_rounds": 3, "idle_alert_min": 15},
        }, sort_keys=False), encoding="utf-8")
        self._init_role_git(p)

        # 4. reporter
        p = self.roles_root / "reporter"
        (p / "skills" / "write-html-report").mkdir(parents=True)
        (p / "tools").mkdir()
        (p / "memory").mkdir()
        (p / "LESSONS.md").write_text("# Lessons\n", encoding="utf-8")
        (p / "ROLE.md").write_text("# Reporter\n", encoding="utf-8")
        (p / "skills" / "write-html-report" / "SKILL.md").write_text("---\nname: write-html-report\n---\nReport.\n", encoding="utf-8")
        (p / "role.yaml").write_text(yaml.safe_dump({
            "name": "reporter", "version": 3, "purpose": "Render reports.",
            "can_call": [],
            "workspace": (self.ws_root / "reporter_temp").as_posix(),
            "vars": {
                "share_repo": (self.vars_dir / "share_repo").as_posix(),
                "internal_share_dir": (self.vars_dir / "internal_share").as_posix(),
                "libreoffice": None,
                "poppler": (self.vars_dir / "poppler").as_posix(),
            },
            "runtime": {"default": {"agent": "claude", "model": "sonnet"},
                        "fallbacks": [{"agent": "agy", "model": None}],
                        "allowed_agents": ["claude", "agy", "cursor", "opencode"], "permission_mode": "auto"},
            "memory": {"read": ["LESSONS.md", "memory/"], "write_during_run": False},
            "limits": {"max_feedback_rounds": 3, "idle_alert_min": 20},
        }, sort_keys=False), encoding="utf-8")
        self._init_role_git(p)

        # 5. intern (empty mcp.json)
        p = self.roles_root / "intern"
        (p / "skills").mkdir(parents=True)
        (p / "tools").mkdir()
        (p / "memory").mkdir()
        (p / "LESSONS.md").write_text("# Lessons\n", encoding="utf-8")
        (p / "ROLE.md").write_text("# Intern\n", encoding="utf-8")
        (p / "mcp.json").write_text('{"mcpServers": {}}\n', encoding="utf-8")
        (p / "role.yaml").write_text(yaml.safe_dump({
            "name": "intern", "version": 1, "purpose": "General intern.",
            "workspace": (self.ws_root / "intern_temp").as_posix(),
            "mcp": {"config": "mcp.json"},
            "assets": {},
            "vars": [],
            "runtime": {"default": {"agent": "claude", "model": "sonnet"},
                        "fallbacks": [{"agent": "agy", "model": None}],
                        "allowed_agents": ["claude", "agy", "cursor", "opencode", "hermes"], "permission_mode": "auto"},
            "memory": {"read": ["LESSONS.md", "memory/"], "write_during_run": False},
            "limits": {"max_feedback_rounds": 3, "idle_alert_min": 15},
        }, sort_keys=False), encoding="utf-8")
        self._init_role_git(p)

    def _write_registry(self):
        import yaml
        reg = {
            "roles_root": self.roles_root.as_posix(),
            "roles": {
                r: (self.roles_root / r).as_posix()
                for r in ("researcher", "runner", "stock_data_collector", "reporter", "intern")
            },
        }
        (self.root / "registry.yaml").write_text(yaml.safe_dump(reg, sort_keys=False), encoding="utf-8")

    def _write_team(self):
        import yaml
        team = {
            "project": "projTest",
            "roles": ["stock_data_collector", "reporter", "intern", "runner", "researcher"],
            "overrides": {},
        }
        (self.proj_dir / "a2a_team.yaml").write_text(yaml.safe_dump(team, sort_keys=False), encoding="utf-8")

    def normalize(self, text):
        """Normalize volatile paths/timestamps/hashes for stable golden comparison."""
        s = text.replace(self.tmp.as_posix(), "<TMP>")
        s = s.replace(str(self.tmp), "<TMP_NATIVE>")
        s = s.replace(str(self.tmp).replace("\\", "\\\\"), "<TMP_JSON>")
        # Drive-normalized patterns for roles_root (claude //c/... and agy /Users/... or /...)
        rr = self.roles_root.as_posix()
        if ":" in rr:
            drv, rest = rr.split(":", 1)
            s = s.replace(f"//{drv.lower()}/{rest.lstrip('/')}", "<ROLES_CLAUDE>")
            s = s.replace(rest, "<ROLES_AGY>")
            regex = ".".join(re.escape(part) for part in rest.strip("/").split("/"))
            regex_json = json.dumps(regex)[1:-1]
            regex_double = json.dumps(regex_json)[1:-1]
            s = s.replace(regex_double, "<ROLES_REGEX>")
            s = s.replace(regex_json, "<ROLES_REGEX>")
            s = s.replace(regex, "<ROLES_REGEX>")
        s = s.replace((BIN_DIR / "a2a.py").as_posix(), "<CLI>")
        s = re.sub(r"((?:[A-Za-z]:)?[A-Za-z0-9_./\\-]*\bpython3?(?:\.exe)?|\bpy)\s+<CLI>", "<TOOL>", s, flags=re.I | re.A)
        s = re.sub(r"\b[0-9a-f]{7}\b", "<SHA>", s)
        s = re.sub(r'"fingerprint":\s*"file:\d+:\d+"', '"fingerprint": "file:<SIZE>:<MTIME>"', s)
        s = re.sub(r'"fingerprint":\s*"dir:\d+:\d+:\d+"', '"fingerprint": "dir:<N>:<SIZE>:<MTIME>"', s)
        s = re.sub(r"fingerprint: file:\d+:\d+", "fingerprint: file:<SIZE>:<MTIME>", s)
        return s

    def _next_uuid(self):
        self._uuid_counter += 1
        return self._uuid_counter

    def seed_fake_session(self, agent_key, cwd_path, sid):
        native = str(cwd_path)
        if agent_key == "claude":
            slug = re.sub(r"[^A-Za-z0-9]", "-", native)
            f = self.sessions_src / "claude" / slug / f"{sid}.jsonl"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text('{"type":"user"}\n', encoding="utf-8")
        elif agent_key == "agy":
            f = self.sessions_src / "agy" / f"{sid}.db"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("agy-db", encoding="utf-8")
        elif agent_key == "cursor":
            md5 = hashlib.md5(native.encode("utf-8")).hexdigest()
            f = self.sessions_src / "cursor" / md5 / sid / "chat.json"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text('{"chat":"ok"}', encoding="utf-8")

    @contextlib.contextmanager
    def activate(self, herdr_pane="w0:p1"):
        if str(BIN_DIR) not in sys.path:
            sys.path.insert(0, str(BIN_DIR))

        env_backup = dict(os.environ)
        for k in list(os.environ):      # nothing of the session or machine that runs the tests may leak in
            if k.startswith(("A2A_", "HERDR_", "HERMES_", "XDG_")):
                del os.environ[k]
        home = self.tmp / "home"        # never read the real user settings
        home.mkdir(exist_ok=True)
        os.environ["HOME"] = os.environ["USERPROFILE"] = str(home)
        os.environ["A2A_ROOT"] = str(self.root)
        os.environ["HERDR_PANE_ID"] = herdr_pane
        os.environ.pop("CLAUDE_CONFIG_DIR", None)

        orig_cwd = os.getcwd()
        os.chdir(self.proj_dir)

        fixed_dt_base = datetime(2026, 12, 6, 12, 0, 0, tzinfo=TZ_TW)
        fixture = self

        class FakeDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed_dt_base.astimezone(tz) if tz else fixed_dt_base.replace(tzinfo=None)

        def fake_token_hex(nbytes=16):
            fixture._hex_counter += 1
            return f"{fixture._hex_counter:0{nbytes * 2}x}"[: nbytes * 2]

        def fake_run(cmd, *args, **kwargs):
            if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == "herdr":
                rc, out = fixture.herdr.handle(cmd[1:])
                return subprocess.CompletedProcess(cmd, rc, stdout=out, stderr="")
            if isinstance(cmd, str) and "cursor-agent" in cmd and "create-chat" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout="11111111-2222-3333-4444-555555555555\n", stderr="")
            if isinstance(cmd, (list, tuple)) and len(cmd) == 2 and cmd[1] == "models":
                listing = fixture.model_lists.get(cmd[0])
                if listing is None:  # default: the CLI "cannot list" -> preflight skips the name check
                    return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")
                return subprocess.CompletedProcess(cmd, 0, stdout=listing, stderr="")
            if isinstance(cmd, (list, tuple)) and Path(cmd[0]).stem == "hermes":
                return subprocess.CompletedProcess(cmd, 0, stdout=fixture.hermes(cmd[1:], kwargs["env"]), stderr="")
            if isinstance(cmd, str) and "opencode session list" in cmd:
                kwargs["stdout"].write(b"[]\n")
                return subprocess.CompletedProcess(cmd, 0, stderr="")
            if isinstance(cmd, str) and "opencode session export" in cmd:
                kwargs["stdout"].write(b'{"messages": []}\n')
                return subprocess.CompletedProcess(cmd, 0, stderr="")
            return fixture._orig_subprocess_run(cmd, *args, **kwargs)

        subprocess.run = fake_run
        time.sleep = lambda _s: None
        secrets.token_hex = fake_token_hex
        uuid.uuid4 = lambda: uuid.UUID(int=fixture._next_uuid())

        # Reload a2a / a2a_lib modules cleanly so A2A_ROOT takes effect
        for mod_name in list(sys.modules):
            if mod_name == "a2a" or mod_name.startswith("a2a_lib"):
                del sys.modules[mod_name]

        import a2a
        a2a.datetime = FakeDateTime
        # Patch datetime in any loaded a2a_lib submodules too
        for mod_name, mod in list(sys.modules.items()):
            if mod_name.startswith("a2a_lib") and hasattr(mod, "datetime"):
                setattr(mod, "datetime", FakeDateTime)

        try:
            yield a2a
        finally:
            os.chdir(orig_cwd)
            subprocess.run = self._orig_subprocess_run
            time.sleep = self._orig_sleep
            secrets.token_hex = self._orig_token_hex
            uuid.uuid4 = self._orig_uuid4
            os.environ.clear()
            os.environ.update(env_backup)

    def hermes(self, args, env):
        """The `hermes` commands a2a uses; calls are kept with the data folder they were for."""
        home = Path(env["HERMES_HOME"])
        self.hermes_calls.append((" ".join(args), home, env))
        if args[:2] == ["profile", "delete"]:
            shutil.rmtree(home / "profiles" / args[2], ignore_errors=True)
        return ""

    def run_cli(self, a2a_mod, argv):
        class _CapIO(io.StringIO):
            def reconfigure(self, **kwargs):
                pass
        buf = _CapIO()
        err = _CapIO()
        old_argv = sys.argv
        sys.argv = ["a2a.py", *argv]
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
                a2a_mod.main()
        finally:
            sys.argv = old_argv
        return buf.getvalue(), err.getvalue()

    def cleanup(self):
        self._tmp.cleanup()
