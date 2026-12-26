"""Claude Code adapter."""
import json
import uuid
from pathlib import Path

from a2a_lib.adapters import AgentAdapter
from a2a_lib.store import parse_front_matter


class ClaudeAdapter(AgentAdapter):
    key = "claude"
    DEFAULTS = {
        "command_bin": "claude",
        "command": "{command_bin} --session-id {session_id} --setting-sources project,local --strict-mcp-config "
                   "--settings {ws}/.a2a/claude_settings.json {model_arg} {perm_arg} {mcp_arg}",
        "model_arg": "--model {model}",
        "perm_arg": {"ask": "", "auto": "--dangerously-skip-permissions"},
        "skills_dirs": [".claude/skills"],
        "mcp": {
            "file": ".a2a/claude_mcp.json",
            "format": "mcpServers",
            "arg": "--mcp-config {mcp_file}",
        },
        "session": {"id_from": "generate", "copy": "{session_root}/{cwd_slug}/{session_id}.jsonl"},
        "session_files": {".a2a/claude_settings.json": '{"skipDangerousModePermissionPrompt": true, '
                                                     '"autoMemoryEnabled": false, "permissions": {"deny": []}}'},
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

    def inherit_markers(self):
        return [".claude", "CLAUDE.md"]

    def isolate(self, cwd=None):
        return {}, None     # --setting-sources and --strict-mcp-config in the command; the login is kept

    def prepare_workspace(self, cwd, *args, **kw):
        ctx = super().prepare_workspace(cwd, *args, **kw)
        self._hide_parent_folders(cwd, ctx["skills"])
        return ctx

    def _hide_parent_folders(self, cwd, own_skills):
        """Claude also reads CLAUDE.md, skills, commands and subagents of every folder above the run."""
        parents = Path(cwd).resolve().parents
        f = Path(cwd) / ".a2a" / "claude_settings.json"
        data = json.loads(f.read_text(encoding="utf-8"))
        data["claudeMdExcludes"] = [(d / n).as_posix() for d in parents for n in (
            "CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", ".claude/CLAUDE.md", ".claude/rules/**")]
        skills, agents = set(), set()
        for d in parents:
            if d == Path.home().resolve():      # left out by --setting-sources; hiding by name could hit a built-in
                continue
            skills |= {p.parent.name for p in (d / ".claude" / "skills").glob("*/SKILL.md")}
            skills |= {p.stem for p in (d / ".claude" / "commands").glob("*.md")}
            for p in (d / ".claude" / "agents").glob("**/*.md"):
                head = parse_front_matter(p.read_text(encoding="utf-8", errors="replace"))[0] or {}
                agents.add(str(head.get("name") or p.stem))
        data["skillOverrides"] = {n: "off" for n in sorted(skills - set(own_skills))}
        data["permissions"]["deny"] += [f"Agent({n})" for n in sorted(agents)]
        f.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def prepare_session(self, cwd):
        return str(uuid.uuid4())

    def probe_argv(self, model, prompt):
        return super().probe_argv(model, prompt) + ["--setting-sources", "project,local", "--strict-mcp-config"]

    def _session_root(self, att):       # runs made before 2026-12-26 could have their own config folder
        cfg_dir = ((att or {}).get("env") or {}).get("CLAUDE_CONFIG_DIR")
        if cfg_dir:
            return (Path(cfg_dir) / "projects").as_posix()
        return super()._session_root(att)

    def setup_master_project(self, proj_dir, tool, slash_body=None, slash_mark=None):
        if not slash_body:
            return []
        written = self._write_slash_file(proj_dir, ".claude/commands/a2a.md", slash_body, slash_mark)
        return [written] if written else []
