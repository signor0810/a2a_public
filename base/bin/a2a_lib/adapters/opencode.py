"""OpenCode CLI adapter: v2 (default) and 1.x (`agents.opencode.format: v1` in the local config).

The version number cannot tell them apart: programs built on 1.x print their own. What differs in 1.x (1.19.6):
- `-s` with an unknown id fails (v2 creates it), so a2a finds the session afterwards from the run folder;
- `permission` maps patterns to actions, the last match wins, and edits are matched by the path relative to
  the git root, or to / outside git;
- there is no --standalone, and skills and MCP servers are written differently.
"""
import json
import os
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path, PurePath

from a2a_lib.adapters import AgentAdapter, pkg_deny_paths
from a2a_lib.frozen import tmp_dir
from a2a_lib.project_files import add_json
from a2a_lib.store import CFG, atomic_write_text, die, fill, session_vars
from a2a_lib.usage import is_export, json_in

# Taken over from the person's own config: which models exist and how to reach them. Nothing else.
PROVIDER_KEYS = ("providers", "provider", "model", "small_model", "enabled_providers", "disabled_providers")
START_SLACK_S = 2       # attempts are timed in whole seconds, sessions in milliseconds


def _relative_forms(p, cwd):
    """How 1.x may name path p when it checks an edit started from cwd."""
    p = Path(p)
    forms = [p.as_posix(), PurePath(*p.parts[1:]).as_posix()]
    root = next((d for d in (Path(cwd), *Path(cwd).parents) if (d / ".git").exists()), None)
    if root:
        try:
            forms.append(Path(os.path.relpath(p, root)).as_posix())
        except ValueError:      # another drive (Windows): 1.x then uses the full path
            pass
    return list(dict.fromkeys(forms))


class OpenCodeAdapter(AgentAdapter):
    key = "opencode"
    DEFAULTS = {
        "command_bin": "opencode",
        "input_box": "┃",       # on the screen once the input box is drawn; the same in v2 and 1.x
        "command": "{command_bin} --standalone -s {session_id} {perm_arg}",
        "default_model": "opencode/big-pickle",
        "perm_arg": {"ask": "", "auto": "--auto"},
        "skills_dirs": [".opencode/skills"],
        "mcp": {"file": "opencode.json", "format": "opencode", "merge_key": "mcp"},
        "session": {
            "id_from": "generate",
            "id_format": "ses_a2a{stamp}",
            "list": "{command_bin} session list --standalone --format json",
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

    V1 = {
        "command": "{command_bin} {perm_arg}",
        "default_model": None,          # the model of the person's own config
        "perm_arg": {},                 # the permission map in opencode.json says it
        "session": {
            "list": "{command_bin} session list --format json",
            "export": "{command_bin} export {session_id}",
            "skills": "{command_bin} debug skill",      # what a worker would load, as JSON; for doctor --agent
        },
        "session_files": {},            # written by _write_session_files
    }

    def v1(self):
        fmt = str((CFG.get("agents", {}).get(self.key) or {}).get("format", "v2"))
        if fmt not in ("v1", "v2"):
            die(f"agents.opencode.format 要寫 v1 或 v2，不是 {fmt!r}")
        return fmt == "v1"

    def cfg(self):
        own = CFG.get("agents", {}).get(self.key) or {}
        return {**super().cfg(), **(self.V1 if self.v1() else {}), **own}

    def probe_argv(self, model, prompt):
        argv = [self.cfg()["command_bin"], "run"] + ([] if self.v1() else ["--standalone"])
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
        """Own HOME, plus (v2) --standalone in every command: the shared background service has its own environment.

        Project discovery is off because it climbs to the filesystem root: a workspace below the person's home
        would load ~/.claude/skills and ~/.agents/skills again. The run's own config is named explicitly."""
        src_dir = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "opencode"
        v1 = self.v1()
        conf, problem = {"$schema": "https://opencode.ai/config.json"}, None
        for name in ("opencode.json", "opencode.jsonc"):
            f = src_dir / name
            if not f.is_file():
                continue
            text = re.sub(r"^\s*//.*$", "", f.read_text(encoding="utf-8"), flags=re.M)
            text = text.replace("{file:~/", f"{{file:{Path.home().as_posix()}/").replace("{file:./", f"{{file:{src_dir.as_posix()}/")
            try:
                conf.update({k: v for k, v in json.loads(text).items() if k in PROVIDER_KEYS
                             and not (v1 and k == "providers")})      # 1.x refuses a file with unknown keys
            except ValueError as e:
                problem = f"讀不懂 {f.as_posix()}（{e}），worker 用不到裡面設定的模型"
        conf.update({"share": "disabled", **({"autoupdate": False} if v1 else {"update": "disable"})})
        out = self.agent_home() / ".config" / "opencode" / "opencode.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(out, json.dumps(conf, ensure_ascii=False, indent=2) + "\n")
        if os.name != "nt":
            out.chmod(0o600)     # a provider entry may hold a key
        env = self.home_env()
        if v1:      # not OPENCODE_CONFIG_DIR: 1.x runs `npm install` in it, for every run, before the first prompt
            env.update({k: "1" for k in ("OPENCODE_DISABLE_PROJECT_CONFIG", "OPENCODE_DISABLE_EXTERNAL_SKILLS",
                                         "OPENCODE_DISABLE_CLAUDE_CODE", "OPENCODE_DISABLE_AUTOUPDATE")})
        else:
            env["OPENCODE_CONFIG_PROJECT_DISABLE"] = "1"
        if cwd:
            env["OPENCODE_CONFIG"] = (Path(cwd) / "opencode.json").as_posix()
        env.update(self._fork_env(cwd))
        return env, problem

    def _fork_env(self, cwd):
        """agents.opencode.isolate_env: a program built on opencode may have renamed the variables above."""
        own = self.cfg().get("isolate_env") or {}
        if not isinstance(own, dict):
            die("agents.opencode.isolate_env 要寫成 {變數名稱: 值}")
        return {str(k): fill(str(v), {"run_config": (Path(cwd) / "opencode.json").as_posix()}) for k, v in own.items()
                if cwd or "{run_config}" not in str(v)}

    def check_worker(self, att, expected, outside):
        """1.x only: asks the program itself which skills a worker gets, see _doctor_agent."""
        if not self.v1() or not self.cfg()["session"].get("skills"):
            return None, None, None
        text, problem = self._session_cmd("skills", att)
        rows = None if problem else json_in(text, lambda v: isinstance(v, list) and all(isinstance(x, dict) for x in v))
        if rows is None:
            return None, None, ("沒辦法檢查 worker 載入了哪些 skill（隔離也沒驗到），"
                                f"請自己照 MACHINE_SETUP 第 4 節的暗號法試一次：{problem or '輸出不是 JSON'}")
        names = {r.get("name") for r in rows}
        missing = sorted(set(expected) - names)
        return ("worker 讀得到上層資料夾的 skill，隔離沒有生效。衍生版改了環境變數名稱時，設 agents.opencode.isolate_env"
                if outside in names else None), (f"worker 沒有載入角色的 skill：{missing}" if missing else None), None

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
        return conv if self.v1() else {"servers": conv}

    # ---- 1.x permission map
    def _write_session_files(self, cwd, sub):
        if not self.v1():
            return super()._write_session_files(cwd, sub)
        act = "allow" if self._perm == "auto" else "ask"
        conf = {"$schema": "https://opencode.ai/config.json", **({"model": sub["model"]} if sub["model"] else {}),
                "permission": {**({"*": "allow"} if act == "allow" else {}), "edit": {"*": act}, "bash": {"*": act}}}
        if self._isolated:      # project discovery is off, so it does not look in .opencode by itself
            # the folder above skills/: 1.19.6 searches any depth, a program built on it only looked for skills/ in here
            conf["skills"] = {"paths": [f"{sub['ws']}/.opencode"]}
        (Path(cwd) / "opencode.json").write_text(json.dumps(conf, ensure_ascii=False, indent=2), encoding="utf-8")

    def prepare_workspace(self, cwd, role_snap, mcp, ro_assets, vars_cfg, perm, env=None, **kw):
        self._perm, self._isolated = perm, bool(env)
        return super().prepare_workspace(cwd, role_snap, mcp, ro_assets, vars_cfg, perm, env=env, **kw)

    def _deny_v1(self, cwd, write, shell=()):
        """After the allow rules, because the last match wins. A shell command that names a protected path is refused."""
        f = Path(cwd) / "opencode.json"
        data = json.loads(f.read_text(encoding="utf-8"))
        perm = data["permission"]
        for p in write:
            for form in _relative_forms(p, cwd):
                perm["edit"][form] = "deny"
                if Path(p).is_dir():
                    perm["edit"][form + "/*"] = "deny"      # * also matches /
        for p in shell:
            for form in dict.fromkeys((Path(p).as_posix(), str(Path(p)))):
                perm["bash"][f"*{form}*"] = "deny"
        f.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _apply_asset_deny(self, cwd, assets):
        if not self.v1():
            return super()._apply_asset_deny(cwd, assets)
        self._deny_v1(cwd, [a["path"] for a in (assets or {}).values() if not a.get("write") and not a.get("unresolved")])

    def _apply_pkg_deny(self, cwd, assets, edits=None):
        if not self.v1():
            return super()._apply_pkg_deny(cwd, assets, edits)
        writable = [a["path"] for a in (assets or {}).values() if a.get("write") and not a.get("unresolved")]
        self._deny_v1(cwd, *pkg_deny_paths(writable, cwd, edits))

    def prepare_session(self, cwd):
        sc = self.cfg().get("session") or {}
        if sc.get("id_from") != "generate":
            return None
        return fill(sc.get("id_format", "a2a{stamp}"), session_vars(cwd, None))

    def send_first_prompt(self, herdr_mod, target, pane, text, att, wait_s=8):
        """Herdr says idle before opencode has drawn its input box, and a prompt sent then is lost (v2.4.4 on a busy
        computer). Proof is the text in a session of this attempt; that a session exists is not (v2 makes it early).
        When the session commands do not work, an agent that stays at work counts too, so nothing is sent twice.
        Sent only once the input box is drawn; typed earlier, the text lands in the shell's terminal and is gone.
        A program that never shows `input_box` gets the prompt after launch_timeout_s anyway."""
        mark, working = self.cfg().get("input_box"), 0

        def box():
            return mark in herdr_mod.screen(pane)
        if mark:
            for _ in range(int(CFG.get("launch_timeout_s", 90))):
                if box():
                    break
                time.sleep(1)
            else:
                mark = None

        def received():
            nonlocal working
            known = [att["session_id"]] if att.get("session_id") else []
            held = self._told(att, known, text) or self._told(att, self._candidates(att)[0], text)
            if held:
                return True, held[0]
            working = working + 1 if herdr_mod.agent_state(target) == "working" else 0
            return working >= 5, None
        ok, res, sid = herdr_mod.prompt_with_proof(target, pane, text, received, box=box if mark else None)
        if not mark and self.cfg().get("input_box"):
            res = f"{res}; its input box was never seen (agents.opencode.input_box)"
        return ok, res, sid

    def answer_problem(self, session_file):
        data = json_in(Path(session_file).read_text(encoding="utf-8", errors="replace"), is_export) or {"messages": []}
        why = None
        for m in data["messages"]:
            m = m.get("info") or m
            if "assistant" not in (m.get("role"), m.get("type")):
                continue
            err = m.get("error")
            if not err and (m.get("tokens") or {}).get("output"):
                return None
            if err:
                why = err.get("message") or (err.get("data") or {}).get("message") or err.get("name") or str(err)[:200]
        return f"模型沒有回答：{why or '沒有錯誤訊息，可能還在重試（看 screen）'}"

    # ---- which session belongs to an attempt
    def _session_cmd(self, name, att, sid=""):
        """(stdout or None, problem) of one of the session commands, run the way the worker ran.
        Its output goes to a file: 1.x exits before a pipe is empty, and a long export was cut at 128 KiB."""
        a = self.cfg()
        cwd = str(att["cwd"])
        v = {**session_vars(Path(cwd), sid), "command_bin": a["command_bin"]}
        try:
            with tmp_dir() as d:
                with (d / "out").open("wb") as f:
                    p = subprocess.run(fill(a["session"][name], v), shell=True, cwd=cwd, stdout=f, stderr=subprocess.PIPE,
                                       text=True, encoding="utf-8", errors="replace", timeout=120,
                                       stdin=subprocess.DEVNULL, env={**os.environ, **(att.get("env") or {})})
                text = (d / "out").read_text(encoding="utf-8", errors="replace")
        except (OSError, subprocess.TimeoutExpired) as e:
            return None, str(e)[:200]
        if p.returncode != 0 or not text.strip():
            return None, (p.stderr or "no output").strip()[:200]
        return text, None

    def _export(self, att, sid):
        """(session data, problem). The program may print other lines around the JSON."""
        text, problem = self._session_cmd("export", att, sid)
        if problem:
            return None, f"export failed: {problem}"
        data = json_in(text, is_export)
        return (data, None) if data is not None else (None, f"export failed: the output is not JSON: {text.strip()[:80]!r}")

    def _candidates(self, att):
        """(ids, problem): sessions made in the attempt's folder while the attempt ran."""
        text, problem = self._session_cmd("list", att)
        rows = [] if text is None else json_in(text, lambda v: isinstance(v, list) and all(isinstance(x, dict) for x in v))
        if rows is None:
            return [], f"cannot read the session list: {text.strip()[:80]!r}"
        cwd = os.path.normcase(Path(att["cwd"]).resolve())
        start = datetime.fromisoformat(att["started"]).timestamp() - START_SLACK_S
        end = datetime.fromisoformat(att["ended"]).timestamp() + START_SLACK_S if att.get("ended") else float("inf")
        fits = [r["id"] for r in rows if r.get("id") and r.get("directory")
                and not (r.get("parentID") or r.get("parentId"))
                and os.path.normcase(Path(r["directory"]).resolve()) == cwd
                and start <= (r.get("created") or 0) / 1000 <= end]
        return fits, None if fits else (problem or "no session of this folder fits the time of the attempt")

    def _told(self, att, sids, text):
        """Those of `sids` whose messages contain text."""
        needle = json.dumps(text, ensure_ascii=False)[1:-1]
        return [sid for sid in sids
                if needle in json.dumps((self._export(att, sid)[0] or {}).get("messages"), ensure_ascii=False)]

    def find_session(self, att, run=None):
        """(id or None, problem): the session made in the attempt's folder while the attempt ran.

        Each attempt of a retried run has its own time window. When several sessions fit, only the one that was
        given this run's BOOT.md counts; otherwise nothing is chosen. The same check always applies when the agent
        works in the shared workspace folder (cwd_mode ws), where another run may be the one that fits."""
        run = Path(run or att["cwd"])
        fits, problem = self._candidates(att)
        if len(fits) > 1 or (fits and run.resolve() != Path(att["cwd"]).resolve()):
            told = self._told(att, fits, (run / "BOOT.md").as_posix())
            if len(told) != 1:
                return None, f"cannot tell which session is this attempt's: {fits}"
            fits = told
        return (fits[0], None) if fits else (None, problem)

    def discover_session_id(self, att):
        return self.find_session(att, att.get("run"))[0] if att.get("cwd") else None

    def collect_session(self, cfg, att, out_dir):
        """Corrects att["session_id"] when the id a2a knew is not the one the program used."""
        att = att if att.get("cwd") else {**att, "cwd": cfg.get("ws")}
        sid, data, problem = att.get("session_id"), None, None
        if sid:
            data, problem = self._export(att, sid)
        if data is None:
            found, why = self.find_session(att, Path(out_dir).parent)
            if not found or found == sid:
                return f"{problem}; {why}" if problem and why else problem or f"session not found: {why}"
            data, problem = self._export(att, found)
            if data is None:
                return problem
            att["session_id"] = sid = found
        out = Path(out_dir) / f"a{att['n']}_{att['agent']}_{sid}.json"
        try:
            out.parent.mkdir(exist_ok=True)
            out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except OSError as e:
            return f"copy failed: {e}"
        return out.as_posix()

    def setup_master_project(self, proj_dir, tool, slash_body=None, slash_mark=None):
        out = []
        if slash_body:
            written = self._write_slash_file(proj_dir, ".opencode/commands/a2a.md", slash_body, slash_mark)
            if written:
                out.append(written)
        oc_json = Path(proj_dir) / "opencode.json"
        if self.v1():
            add_json(oc_json, ["permission", "bash"], {f"{tool} *": "allow"})
        else:
            add_json(oc_json, ["permissions"], [{"action": "shell", "resource": f"{tool} *", "effect": "allow"}])
        out.append(f"{oc_json.as_posix()}（shell 放行 `{tool} *`）")
        return out
