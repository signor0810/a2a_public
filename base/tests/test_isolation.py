"""A worker loads only the role's settings, and a run never touches role packages (A17)."""
import json
import os
import subprocess
import sys

import pytest

posix_only = pytest.mark.skipif(os.name == "nt", reason="uses a script with a shebang line as the agent CLI")


def launch_plan(a2a, agent, tmp_path):
    """What launch() would run: the command, the worker's extra environment and the isolation problem."""
    cwd = tmp_path / "cwd"
    cwd.mkdir(exist_ok=True)
    return json.loads(a2a.python(f"""
import json, sys
from pathlib import Path
from a2a_lib.adapters import get_adapter
from a2a_lib.store import role_pkg
ad = get_adapter({agent!r})
env, problem = ad.isolate(sys.argv[1])
ctx = ad.prepare_workspace(Path(sys.argv[1]), role_pkg("intern"), {{}}, {{}}, {{}}, "auto", model="m")
ctx["session_id"] = ad.prepare_session(Path(sys.argv[1]))
print(json.dumps({{"cmd": ad.build_command({{}}, "m", "auto", ctx), "env": env, "problem": problem, "sid": ctx["session_id"]}}))
""", cwd))


def test_claude_ignores_user_settings(a2a, tmp_path):
    plan = launch_plan(a2a, "claude", tmp_path)
    assert "--setting-sources project,local" in plan["cmd"]
    assert "--strict-mcp-config" in plan["cmd"]              # also when the role has no MCP server
    assert f"--session-id {plan['sid']}" in plan["cmd"]      # the user's Herdr hook no longer reports it
    assert plan["problem"] is None
    settings = json.loads((tmp_path / "cwd" / ".a2a" / "claude_settings.json").read_text(encoding="utf-8"))
    assert settings["skipDangerousModePermissionPrompt"] is True
    assert settings["permissions"]["deny"]                   # role packages stay read-only for the worker


def test_claude_does_not_read_the_folders_above_the_run(a2a, tmp_path):
    above = tmp_path / ".claude"
    for name in ("skills/theirs/SKILL.md", "commands/cmd.md", "agents/x.md"):
        (above / name).parent.mkdir(parents=True)
        (above / name).write_text("---\nname: helper\n---\n", encoding="utf-8")
    personal = tmp_path / "home" / ".claude" / "skills" / "code-review"
    personal.mkdir(parents=True)
    (personal / "SKILL.md").write_text("x", encoding="utf-8")
    launch_plan(a2a, "claude", tmp_path)
    settings = json.loads((tmp_path / "cwd" / ".a2a" / "claude_settings.json").read_text(encoding="utf-8"))
    assert (tmp_path / "CLAUDE.md").as_posix() in settings["claudeMdExcludes"]
    assert not any((tmp_path / "cwd").as_posix() in p for p in settings["claudeMdExcludes"])
    assert {"theirs", "cmd"} <= set(settings["skillOverrides"])
    assert "code-review" not in settings["skillOverrides"]   # would also hide the built-in one
    assert "Agent(helper)" in settings["permissions"]["deny"]
    assert settings["autoMemoryEnabled"] is False


def test_opencode_gets_a_clean_home_with_only_the_providers(a2a, tmp_path):
    home = tmp_path / "home"
    conf = home / ".config" / "opencode"
    conf.mkdir(parents=True)
    (conf / "AGENTS.md").write_text("personal rule", encoding="utf-8")
    (conf / "opencode.json").write_text("""{
  // personal settings
  "model": "local/m",
  "providers": {"local": {"settings": {"apiKey": "{file:~/key}", "baseURL": "http://127.0.0.1:1/v1"}}},
  "mcp": {"servers": {"mail": {"type": "remote", "url": "https://example.com"}}},
  "instructions": ["~/my-rules.md"]
}""", encoding="utf-8")
    plan = launch_plan(a2a, "opencode", tmp_path)
    clean = home / "a2a" / "agent_home" / "opencode"
    assert plan["env"]["HOME"] == clean.as_posix()
    assert plan["env"]["XDG_CONFIG_HOME"] == (clean / ".config").as_posix()
    if os.name != "nt":
        assert plan["env"]["PATH"] == a2a.env["PATH"]        # the clean HOME has no ~/.bashrc to set it
    assert "--standalone" in plan["cmd"] and plan["problem"] is None
    # looking for project settings climbs to the root of the disk, so it is off and the run's own file is named
    cwd = tmp_path / "cwd"
    assert plan["env"]["OPENCODE_CONFIG_PROJECT_DISABLE"] == "1"
    assert plan["env"]["OPENCODE_CONFIG"] == (cwd / "opencode.json").as_posix()
    own = json.loads((cwd / "opencode.json").read_text(encoding="utf-8"))
    assert own["skills"] == [(cwd / ".opencode" / "skills").as_posix()]
    got = json.loads((clean / ".config" / "opencode" / "opencode.json").read_text(encoding="utf-8"))
    assert set(got) == {"$schema", "model", "providers", "share", "update"}
    assert got["providers"]["local"]["settings"]["apiKey"] == f"{{file:{home.as_posix()}/key}}"
    assert not (clean / ".config" / "opencode" / "AGENTS.md").exists()


def test_a2a_inside_an_isolated_worker_uses_the_real_home(a2a, tmp_path):
    (tmp_path / "home" / ".config" / "a2a").mkdir(parents=True)
    (tmp_path / "home" / ".config" / "a2a" / "config.yaml").write_text("max_depth: 7\n", encoding="utf-8")
    a2a.env.update(launch_plan(a2a, "opencode", tmp_path)["env"])
    out = a2a.python("import json, os; from a2a_lib.store import CFG; "
                     "print(json.dumps([CFG['max_depth'], CFG['workspace_fallback'], os.environ['HOME'], 'XDG_CONFIG_HOME' in os.environ]))")
    home = tmp_path / "home"
    assert json.loads(out) == [7, (home / "a2a" / "scratch").as_posix(), home.as_posix(), False]


@posix_only
def test_agy_is_isolated_once_its_own_home_is_logged_in(a2a, tmp_path):
    exe = tmp_path / "bin" / "agy"
    exe.parent.mkdir()
    exe.write_text(f"#!{sys.executable}\nimport os\nfrom pathlib import Path\n"
                   "if (Path(os.environ['HOME']) / 'logged_in').exists(): print('m\\tModel')\n", encoding="utf-8")
    exe.chmod(0o755)
    a2a.env["PATH"] = f"{exe.parent}{os.pathsep}{a2a.env['PATH']}"
    plan = launch_plan(a2a, "agy", tmp_path)
    assert plan["env"] == {} and "登入" in plan["problem"]     # still runs, but says so

    clean = tmp_path / "home" / "a2a" / "agent_home" / "agy"
    (clean / ".gemini").mkdir(parents=True)
    assert launch_plan(a2a, "agy", tmp_path)["problem"]
    (clean / "logged_in").touch()
    plan = launch_plan(a2a, "agy", tmp_path)
    assert plan["env"]["HOME"] == clean.as_posix() and plan["problem"] is None


def test_agy_stops_at_the_run_folder_but_git_does_not(a2a, tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    launch_plan(a2a, "agy", tmp_path)
    assert (tmp_path / "cwd" / ".hg").is_dir()
    top = subprocess.run(["git", "-C", str(tmp_path / "cwd"), "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True, check=True).stdout.strip()
    assert os.path.samefile(top, tmp_path)


def test_improving_a_role_while_its_run_is_active(a2a):
    """The run works from its snapshot; edits and commits in roles/ are nobody's business but the editor's."""
    run = a2a.call()
    a2a.set_meta(run, status="working")
    pkg = a2a.repo / "roles" / "intern"
    with (pkg / "LESSONS.md").open("a", encoding="utf-8") as f:
        f.write("- new lesson\n")
    (pkg / "skills" / "new").mkdir()
    (pkg / "skills" / "new" / "SKILL.md").write_text("draft", encoding="utf-8")
    before = a2a.git("status", "--short")

    a2a.run("watch", "--once")
    a2a.deliver(run)
    a2a.run("close", run, "--verdict", "accepted")

    assert a2a.git("status", "--short") == before != ""
    assert a2a.git("stash", "list") == ""
    assert not a2a.meta(run).get("violations")


def test_changed_read_only_asset_is_still_reported(a2a, tmp_path):
    asset = tmp_path / "data.txt"
    asset.write_text("one", encoding="utf-8")
    run = a2a.call()
    fp = a2a.python("import sys; from a2a_lib.store import asset_fingerprint; print(asset_fingerprint(sys.argv[1]))", asset).strip()
    a2a.set_meta(run, assets={"data": {"path": asset.as_posix(), "write": False, "desc": "", "fingerprint": fp}})
    asset.write_text("changed content", encoding="utf-8")
    a2a.deliver(run)
    p = a2a.run("close", run, "--verdict", "accepted")
    assert [v["kind"] for v in a2a.meta(run)["violations"]] == ["asset"]
    assert "read-only assets changed" in p.stderr and a2a.meta(run)["verdict"] == "accepted"


def test_old_run_with_role_package_violations_can_be_closed(a2a):
    run = a2a.call()
    a2a.deliver(run)
    a2a.set_meta(run, violations=[{"kind": "stashed", "package": "x", "changes": "y", "stashed": True}],
                 pkg_baseline={"/gone": ["abc", ""]})
    a2a.run("close", run, "--verdict", "accepted")
    assert a2a.ws_index()[-1]["violations"] == 1


def test_opencode_token_usage_of_both_export_formats(a2a, tmp_path):
    tokens = {"input": 10, "output": 3, "reasoning": 2, "cache": {"read": 4, "write": 1}}
    for i, msg in enumerate((
        {"type": "assistant", "model": {"id": "m", "providerID": "p"}, "tokens": tokens},          # v2
        {"info": {"role": "assistant", "modelID": "m", "tokens": tokens}},                         # v1
    )):
        f = tmp_path / f"{i}.json"
        f.write_text(json.dumps({"info": {}, "messages": [{"type": "user", "text": "x"}, msg]}), encoding="utf-8")
        got = json.loads(a2a.run("usage", "--file", f, "--json").stdout)
        assert (got["calls"], got["input"], got["output"], got["cache_read"], got["models"]) == (1, 10, 5, 4, ["m"])
