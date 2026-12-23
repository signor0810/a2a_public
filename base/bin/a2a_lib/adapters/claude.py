"""Claude Code adapter."""
import json
import os
from pathlib import Path

from a2a_lib.adapters import AgentAdapter
from a2a_lib.store import default_local_dir


class ClaudeAdapter(AgentAdapter):
    key = "claude"
    DEFAULTS = {
        "command_bin": "claude",
        "command": ("{command_bin} {model_arg} {perm_arg} --setting-sources project,local --strict-mcp-config "
                    "--settings {ws}/.a2a/claude_settings.json {mcp_arg}"),
        "model_arg": "--model {model}",
        "perm_arg": {"ask": "", "auto": "--dangerously-skip-permissions"},
        "skills_dirs": [".claude/skills"],
        "mcp": {
            "file": ".a2a/claude_mcp.json",
            "format": "mcpServers",
            "arg": "--mcp-config {mcp_file}",
        },
        "session": {"id_from": "herdr", "copy": "{session_root}/{cwd_slug}/{session_id}.jsonl"},
        "session_files": {".a2a/claude_settings.json": '{"permissions": {"deny": []}}'},
        # Role packages: Edit covers Write; the shell rules stop commands that name a package file
        # (verified 2026-12-12: denied even with --dangerously-skip-permissions; Claude on Windows uses the
        # PowerShell tool). assets/ is left to the shell so role tools and databases keep working.
        "pkg_deny": {
            "file": ".a2a/claude_settings.json",
            "key": "permissions.deny",
            "write_items": ['"Edit({pat_claude})"'],
            "shell_items": ['"Bash(*{pat_json}*)"', '"PowerShell(*{pat_json}*)"',
                            '"Bash(*{pat_native_json}*)"', '"PowerShell(*{pat_native_json}*)"'],
        },
        "asset_deny": {
            "file": ".a2a/claude_settings.json",
            "key": "permissions.deny",
            "item": '"Edit({pat_claude})"',
        },
    }

    def user_settings(self, env=None):
        """The user's own settings.json ({} when missing or broken). Read only."""
        d = (env or {}).get("CLAUDE_CONFIG_DIR") or os.environ.get("CLAUDE_CONFIG_DIR")
        f = (Path(d) if d else Path.home() / ".claude") / "settings.json"
        try:
            data = json.loads(f.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def carried_settings(self, env=None):
        """`--setting-sources project,local` leaves the user settings out. A worker still needs two of
        them, and only these are copied: the user's own acceptance of bypass mode (never set by the
        engine itself) and Herdr's SessionStart hook, which reports the session id."""
        user = self.user_settings(env)
        out = {}
        if user.get("skipDangerousModePermissionPrompt") is True:
            out["skipDangerousModePermissionPrompt"] = True
        groups = []
        try:
            for g in user["hooks"]["SessionStart"]:
                keep = [h for h in g["hooks"] if "herdr-agent-state" in str(h.get("command", ""))]
                if keep:
                    groups.append({**g, "hooks": keep})
        except (KeyError, TypeError, AttributeError):
            pass
        if groups:
            out["hooks"] = {"SessionStart": groups}
        return out

    def _write_session_files(self, cwd, sub):
        super()._write_session_files(cwd, sub)
        extra = self.carried_settings(self.env)
        if not extra:
            return
        f = Path(cwd) / ".a2a" / "claude_settings.json"
        data = json.loads(f.read_text(encoding="utf-8"))
        data.update(extra)  # permissions.deny is merged into this file afterwards
        f.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def inherit_markers(self):
        return [".claude", "CLAUDE.md"]

    def build_env(self, profile, vars_cfg):
        if profile == "minimal":
            p = (vars_cfg or {}).get("minimal_claude_dir") or default_local_dir("a2a_profiles", "minimal", "claude")
            return {"CLAUDE_CONFIG_DIR": Path(str(p)).as_posix()}
        return {}

    def _session_root(self, att):
        cfg_dir = ((att or {}).get("env") or {}).get("CLAUDE_CONFIG_DIR")
        if cfg_dir:
            return (Path(cfg_dir) / "projects").as_posix()
        return super()._session_root(att)

    def setup_master_project(self, proj_dir, tool, slash_body=None, slash_mark=None):
        if not slash_body:
            return []
        written = self._write_slash_file(proj_dir, ".claude/commands/a2a.md", slash_body, slash_mark)
        return [written] if written else []
