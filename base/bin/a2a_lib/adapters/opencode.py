"""OpenCode CLI adapter (v2)."""
import json
import os
import re
import subprocess
from pathlib import Path

from a2a_lib.adapters import AgentAdapter
from a2a_lib.store import atomic_write_text, fill, merge_json, session_vars

# Taken over from the person's own config: which models exist and how to reach them. Nothing else.
PROVIDER_KEYS = ("providers", "provider", "model", "small_model", "enabled_providers", "disabled_providers")


class OpenCodeAdapter(AgentAdapter):
    key = "opencode"
    DEFAULTS = {
        "command_bin": "opencode",
        "command": "{command_bin} --standalone -s {session_id} {perm_arg}",
        "default_model": "opencode/big-pickle",
        "perm_arg": {"ask": "", "auto": "--auto"},
        "skills_dirs": [".opencode/skills"],
        "mcp": {"file": "opencode.json", "format": "opencode", "merge_key": "mcp"},
        "session": {
            "id_from": "generate",
            "id_format": "ses_a2a{stamp}",
            "export": "{command_bin} session export --standalone {session_id}",
        },
        "session_files": {
            "opencode.json": '{"$schema": "https://opencode.ai/config.json", "model": "{model}", '
                             '"skills": ["{ws}/.opencode/skills"], "permissions": []}'
        },
        "pkg_deny": {"file": "opencode.json", "key": "permissions",
                     "write_items": ['{"action": "edit", "resource": "{pat}", "effect": "deny"}']},
        "asset_deny": {
            "file": "opencode.json",
            "key": "permissions",
            "item": '{"action": "edit", "resource": "{pat}", "effect": "deny"}',
        },
    }

    def probe_argv(self, model, prompt):
        argv = [self.cfg()["command_bin"], "run", "--standalone"]
        model = model or self.cfg().get("default_model")
        if model:
            argv += ["-m", model]
        return argv + [prompt]

    def list_models(self):
        try:
            p = subprocess.run([self.cfg()["command_bin"], "models"], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return None
        out = [(l.strip(), l.strip()) for l in (p.stdout or "").splitlines() if "/" in l and " " not in l.strip()]
        return out or None

    def inherit_markers(self):
        return [".opencode", ".claude", ".agents", "opencode.json", "AGENTS.md"]

    def isolate(self, cwd=None):
        """Own HOME, plus --standalone in every command: the shared background service has its own environment.

        Project discovery is off because it climbs to the filesystem root: a workspace below the person's home
        would load ~/.claude/skills and ~/.agents/skills again. The run's own config is named explicitly."""
        src_dir = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "opencode"
        conf, problem = {"$schema": "https://opencode.ai/config.json"}, None
        for name in ("opencode.json", "opencode.jsonc"):
            f = src_dir / name
            if not f.is_file():
                continue
            text = re.sub(r"^\s*//.*$", "", f.read_text(encoding="utf-8"), flags=re.M)
            text = text.replace("{file:~/", f"{{file:{Path.home().as_posix()}/").replace("{file:./", f"{{file:{src_dir.as_posix()}/")
            try:
                conf.update({k: v for k, v in json.loads(text).items() if k in PROVIDER_KEYS})
            except ValueError as e:
                problem = f"讀不懂 {f.as_posix()}（{e}），worker 用不到裡面設定的模型"
        conf.update({"share": "disabled", "update": "disable"})
        out = self.agent_home() / ".config" / "opencode" / "opencode.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(out, json.dumps(conf, ensure_ascii=False, indent=2) + "\n")
        if os.name != "nt":
            out.chmod(0o600)     # a provider entry may hold a key
        env = {**self.home_env(), "OPENCODE_CONFIG_PROJECT_DISABLE": "1"}
        if cwd:
            env["OPENCODE_CONFIG"] = (Path(cwd) / "opencode.json").as_posix()
        return env, problem

    def _format_mcp_servers(self, servers):
        conv = {}
        for n, sv in servers.items():
            if sv.get("url"):
                conv[n] = {"type": "remote", "url": sv["url"], "headers": sv.get("headers") or {}}
            else:
                conv[n] = {
                    "type": "local",
                    "command": [sv["command"]] + list(sv.get("args") or []),
                    "environment": sv.get("env") or {},
                }
        return {"servers": conv}

    def prepare_session(self, cwd):
        sc = self.cfg().get("session") or {}
        if sc.get("id_from") != "generate":
            return None
        return fill(sc.get("id_format", "a2a{stamp}"), session_vars(cwd, None))

    def collect_session(self, cfg, att, out_dir):
        a = self.cfg()
        sc = a.get("session") or {}
        sid = att.get("session_id")
        if not sid or not sc:
            return None
        cwd = str(att.get("cwd") or cfg.get("ws"))
        dest_dir = Path(out_dir)
        dest_dir.mkdir(exist_ok=True)
        v = session_vars(Path(cwd), sid)
        v["command_bin"] = a.get("command_bin", self.key)
        base = f"a{att['n']}_{att['agent']}_{sid}"
        if sc.get("export"):
            try:
                p = subprocess.run(
                    fill(sc["export"], v),
                    shell=True,
                    cwd=cwd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    env={**os.environ, **(att.get("env") or {})},
                )
                if p.returncode != 0 or not p.stdout.strip():
                    return f"export failed: {(p.stderr or '')[:200]}"
                out = dest_dir / f"{base}.json"
                out.write_text(p.stdout, encoding="utf-8")
                return out.as_posix()
            except OSError as e:
                return f"copy failed: {e}"
        return super().collect_session(cfg, att, out_dir)

    def setup_master_project(self, proj_dir, tool, slash_body=None, slash_mark=None):
        out = []
        if slash_body:
            written = self._write_slash_file(proj_dir, ".opencode/commands/a2a.md", slash_body, slash_mark)
            if written:
                out.append(written)
        oc_json = Path(proj_dir) / "opencode.json"
        merge_json(oc_json, ["permissions"], [{"action": "shell", "resource": f"{tool} *", "effect": "allow"}])
        out.append(f"{oc_json.as_posix()}（shell 放行 `{tool} *`）")
        return out
