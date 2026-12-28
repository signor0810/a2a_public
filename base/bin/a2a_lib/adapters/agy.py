"""Antigravity CLI (agy) adapter."""
import json
import os
import re
import shutil
import time
from datetime import datetime
from pathlib import Path

from a2a_lib.adapters import AgentAdapter

# Lines of agy's own log (log/cli-<time>.log, agy 1.6.4) that the engine relies on.
LOG_WORKSPACE = re.compile(r"workspaceDirs=\[([^\]\n]*)\]")
LOG_READY = "CLI ready for user input"
LOG_INPUT = "HandleUserInput called with text:"
LOG_CONVERSATION = re.compile(r"Created conversation ([0-9a-fA-F-]{8,})")


def _skill_names(folder):
    """Names under which the skill in `folder` can be listed: the folder name and its front-matter name."""
    names = {folder.name}
    try:
        head = (folder / "SKILL.md").read_text(encoding="utf-8", errors="replace")[:2000]
    except OSError:
        return names
    m = re.match(r"\ufeff?---\s*\n.*?^name:[ \t]*[\"']?([^\"'\n]+?)[\"']?[ \t]*$", head, re.S | re.M)
    if m:
        names.add(m.group(1))
    return names


def _skills_in(folder):
    """Skill names found at `folder`: one skill, or a folder of skills."""
    try:
        if (folder / "SKILL.md").is_file():
            return _skill_names(folder)
        return {n for d in folder.iterdir() if d.is_dir() for n in _skill_names(d)}
    except OSError:
        return set()


class AgyAdapter(AgentAdapter):
    key = "agy"
    reads_above = False     # the empty .hg in the run folder stops it, isolated or not
    DEFAULTS = {
        "command_bin": "agy",
        "command": "{command_bin} {model_arg} {perm_arg} --settings {ws}/.a2a/agy_settings.json",
        "model_arg": "--model \"{model}\"",
        "perm_arg": {"ask": "", "auto": "--dangerously-skip-permissions"},
        "skills_dirs": [".agents/skills"],
        "mcp": {
            "file": ".agents/plugins/role/mcp_config.json",
            "format": "agy",
            "also": {
                ".agents/plugins/role/plugin.json": '{"name": "role", "description": "a2a: MCP servers of the current role"}'
            },
        },
        "session": {"id_from": "herdr", "copy": "{session_root}/{session_id}.db"},
        "session_files": {
            ".a2a/agy_settings.json": '{"trustedWorkspaces": ["{ws_native_json}"], "artifactReviewPolicy": "always-proceed", "allowNonWorkspaceAccess": true, "permissions": {"deny": []}}'
        },
        "pkg_deny": {
            "file": ".a2a/agy_settings.json",
            "key": "permissions.deny",
            "write_items": ['"write_file({pat_agy})"', '"edit_file({pat_agy})"'],
            "shell_items": ['"command(regex:(?i).*{pat_regex_json}.*)"'],
        },
        "asset_deny": {
            "file": ".a2a/agy_settings.json",
            "key": "permissions.deny",
            "items": ['"write_file({pat_agy})"', '"edit_file({pat_agy})"'],
        },
    }

    def home_config_dirs(self):
        """agy's global config folder(s). agents.agy.home_config overrides; on Windows HOME and
        USERPROFILE may differ, so every candidate is looked at."""
        override = self.cfg().get("home_config")
        if override:
            return [Path(override).expanduser()]
        homes = [Path.home()] + [Path(os.environ[k]) for k in ("HOME", "USERPROFILE") if os.environ.get(k)]
        return list(dict.fromkeys(h / ".gemini" / "config" for h in homes))

    def home_skill_names(self):
        names = set()
        for cfg_dir in self.home_config_dirs():
            names |= _skills_in(cfg_dir / "skills")
            try:
                entries = json.loads((cfg_dir / "skills.json").read_text(encoding="utf-8-sig")).get("entries") or []
            except (OSError, ValueError, AttributeError):
                continue
            for e in entries:
                raw = e.get("path") if isinstance(e, dict) else e
                if raw:
                    p = Path(str(raw)).expanduser()
                    names |= _skills_in(p if p.is_absolute() else cfg_dir / p)
        return names

    def write_skill_isolation(self, cwd, own):
        """<cwd>/.agents/skills.json: hide the home skills, except names the role itself provides."""
        exclude = sorted(self.home_skill_names() - set(own))
        f = Path(cwd) / ".agents" / "skills.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"entries": [], "exclude": exclude}, ensure_ascii=False, indent=2), encoding="utf-8")
        return exclude

    def inherit_markers(self):
        return [".agents", "AGENTS.md"]

    def isolate(self, cwd=None):
        """agy has no switch for this; a separate HOME works, but needs its own login (kept by agy per HOME)."""
        env = self.home_env()
        if (self.agent_home() / ".gemini").is_dir() and self._models(env):
            return env, None
        return {}, (f"agy 還沒有隔離用的登入，worker 會讀到你個人的設定（skill 會先藏起來，GEMINI.md 和 MCP 不會）。只要做一次：用 HOME={self.agent_home().as_posix()} "
                    "啟動 agy 並登入（見 base/MACHINE_SETUP.md）")

    def prepare_workspace(self, cwd, *args, env=None, **kw):
        # agy reads AGENTS.md, rules and skills of every folder up to the repository root. An empty .hg makes the
        # run that root (agy 1.6.4), while git still finds the project's own repository from here.
        (Path(cwd) / ".hg").mkdir(parents=True, exist_ok=True)
        ctx = super().prepare_workspace(cwd, *args, env=env, **kw)
        if not env:     # no isolated login yet: at least hide the person's own skills by name
            self.write_skill_isolation(cwd, ctx["skills"])
        return ctx

    def _session_root(self, att):
        home = ((att or {}).get("env") or {}).get("HOME")
        return f"{home}/.gemini/antigravity-cli/conversations" if home else super()._session_root(att)

    # ---- agy's own log: one log/cli-<time>.log per process (agy 1.6.4) ----
    def _cli_roots(self, att):
        home = ((att or {}).get("env") or {}).get("HOME")
        homes = [Path(home)] if home else [Path.home()] + [Path(os.environ[k]) for k in ("HOME", "USERPROFILE") if os.environ.get(k)]
        return list(dict.fromkeys(h / ".gemini" / "antigravity-cli" for h in homes))

    def _run_log(self, att):
        """Text of agy's log for this attempt: the newest log started since the attempt whose
        workspaceDirs line names the attempt's folder. None when there is no such log."""
        cwd = (att or {}).get("cwd")
        if not cwd:
            return None
        want = Path(cwd).as_posix().lower()
        try:
            since = datetime.fromisoformat(att["started"]).timestamp() - 5
        except (KeyError, ValueError, TypeError):
            since = 0
        for root in self._cli_roots(att):
            try:
                logs = sorted((f for f in (root / "log").glob("cli-*.log") if f.stat().st_mtime >= since), reverse=True)
            except OSError:
                continue
            for f in logs:
                try:
                    text = f.read_text(encoding="utf-8", errors="replace")[:2_000_000]
                except OSError:
                    continue
                m = LOG_WORKSPACE.search(text)
                if m and want in m.group(1).replace("\\\\", "/").replace("\\", "/").lower():
                    return text
        return None

    def handle_startup(self, pane, herdr_mod, timeout, run=None, att=None):
        """Herdr reports agy idle seconds before agy can take input; a prompt sent in between is lost
        (seen on Windows, agy 1.6.4 / Herdr 0.9.5). Also wait for agy's own log to say it is ready.
        No log at all (another agy version or layout): Herdr's state is all there is."""
        st = super().handle_startup(pane, herdr_mod, timeout, run)
        if st != "ready" or att is None:
            return st
        seen_log = False
        for _ in range(max(int(timeout), 1)):
            text = self._run_log(att)
            if text is not None:
                seen_log = True
                if LOG_READY in text:
                    time.sleep(1)   # the line comes just before the input box is drawn
                    return "ready"
            time.sleep(1)
        if seen_log:
            return "timeout:agy log never said ready"
        att["input_unverified"] = True
        return "ready"

    def send_first_prompt(self, herdr_mod, target, pane, text, att, wait_s=8):
        """Proof that agy took the prompt comes from its own log (HandleUserInput, then the new
        conversation's id), not from Herdr's working state."""
        if att.get("input_unverified") or self._run_log(att) is None:
            return super().send_first_prompt(herdr_mod, target, pane, text, att, wait_s)

        def received():
            log = self._run_log(att) or ""
            if LOG_INPUT not in log:
                return False, None
            m = LOG_CONVERSATION.search(log)
            return True, m.group(1) if m else None
        ok, res, sid = herdr_mod.prompt_with_proof(target, pane, text, received)
        if ok and not sid:
            for _ in range(5):      # the conversation is created a moment after the input is logged
                time.sleep(1)
                sid = received()[1]
                if sid:
                    break
        return ok, res, sid

    def discover_session_id(self, att):
        """Herdr does not always report agy's conversation id (seen on 0.9.5). Find it on disk:
        first agy's own log of this attempt, then a brain/<id>/ written since the attempt started
        whose transcript mentions the run folder (the BOOT prompt carries that path)."""
        m = LOG_CONVERSATION.search(self._run_log(att) or "")
        if m:
            return m.group(1)
        root = self._session_root(att)
        cwd = att.get("cwd")
        if not root or not cwd:
            return None
        brain = Path(root).parent / "brain"
        try:
            since = datetime.fromisoformat(att["started"]).timestamp() - 60
        except (KeyError, ValueError, TypeError):
            since = 0
        needles = {cwd, cwd.replace("/", "\\\\"), cwd.replace("/", "\\")}
        hits = []
        try:
            dirs = [d for d in brain.iterdir() if d.is_dir() and d.stat().st_mtime >= since]
        except OSError:
            return None
        for d in dirs:
            f = d / ".system_generated" / "logs" / "transcript.jsonl"
            try:
                with f.open(encoding="utf-8", errors="replace") as fh:
                    head = fh.read(400_000)
            except OSError:
                continue
            if any(n in head for n in needles):
                hits.append(d.name)
        return hits[0] if len(hits) == 1 else None

    def _transcript_full(self, att):
        sid = att.get("session_id")
        if not sid:
            return None
        root = Path(self._session_root(att)).parent  # .../antigravity-cli/conversations -> .../antigravity-cli
        f = root / "brain" / sid / ".system_generated" / "logs" / "transcript_full.jsonl"
        return f if f.is_file() else None

    def collect_session(self, cfg, att, out_dir):
        res = super().collect_session(cfg, att, out_dir)
        src = self._transcript_full(att)
        if src:  # the .db has no readable token counts; keep the per-call log next to it
            try:
                Path(out_dir).mkdir(exist_ok=True)
                shutil.copy2(src, Path(out_dir) / f"a{att['n']}_agy_{att['session_id']}.transcript_full.jsonl")
            except OSError:
                pass
        return res

    def usage_source(self, att, run_dir):
        sid = att.get("session_id")
        if sid:
            c = Path(run_dir) / "sessions" / f"a{att['n']}_agy_{sid}.transcript_full.jsonl"
            if c.is_file():
                return c
        return self._transcript_full(att)

    def list_models(self):
        return self._models()

    def _models(self, env=None):
        import subprocess
        try:
            p = subprocess.run([self.cfg()["command_bin"], "models"], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=60, env={**os.environ, **(env or {})})
        except (OSError, subprocess.TimeoutExpired):
            return None
        out = []
        for line in (p.stdout or "").splitlines():
            if "\t" in line:
                mid, name = line.split("\t", 1)
                out.append((mid.strip(), name.strip()))
        return out or None

    def setup_master_project(self, proj_dir, tool, slash_body=None, slash_mark=None):
        # agy has no commands/ folder: a workspace skill is invoked as /<skill-name>
        # (verified 2026-12-07; .agents/workflows/*.md is not loaded as a slash command).
        if not slash_body:
            return []
        body = slash_body.replace("---\n", "---\nname: a2a\n", 1)
        written = self._write_slash_file(proj_dir, ".agents/skills/a2a/SKILL.md", body, slash_mark)
        return [written] if written else []

    def _format_mcp_servers(self, servers):
        return {
            n: (
                {"serverUrl": sv["url"], "headers": sv.get("headers") or {}}
                if sv.get("url")
                else {k: v for k, v in sv.items() if k != "type"}
            )
            for n, sv in servers.items()
        }
