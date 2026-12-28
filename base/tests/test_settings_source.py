"""Batch 5: where each setting of a run came from (E-27), and how to close it in the result doorbell (E-29)."""
import json
import re
import shutil
from pathlib import Path

import yaml

from fixtures import IsolatedA2A


def local(a2a, text):
    cfg = Path(a2a.env["HOME"]) / ".config" / "a2a" / "config.yaml"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(text, encoding="utf-8")


def role_yaml(pkg, **fields):
    f = pkg / "role.yaml"
    rc = {**yaml.safe_load(f.read_text(encoding="utf-8")), **fields}
    f.write_text(yaml.safe_dump(rc, sort_keys=False, allow_unicode=True), encoding="utf-8")


def settings(a2a, *args):
    """({setting: (value, source)}, {budget key: source}) of a new run."""
    p = a2a.run("call", "intern", "--no-launch", "--text", "x", *args)
    s = a2a.meta(Path(json.loads(p.stdout)["run_dir"]))["settings"]
    return {k: (v["value"], v["source"]) for k, v in s.items() if k != "budget"}, {k: v["source"] for k, v in s["budget"].items()}


def test_from_the_command_line_down_to_the_built_in_value(a2a, tmp_path):
    ws = (tmp_path / "ws").as_posix()
    local(a2a, f"workspace_fallback: {tmp_path.as_posix()}/local\nbudget: {{max_children: 4}}\n")
    role_yaml(a2a.repo / "roles" / "intern", runtime={"default": {"agent": "agy", "model": "neon"}, "allowed_agents": ["agy", "claude"]})
    got, budget = settings(a2a)
    assert got == {"agent": ("agy", "role.yaml"), "model": ("neon", "role.yaml"),
                   "workspace": (f"{tmp_path.as_posix()}/local/intern_temp", "local config")}
    assert budget == {"max_children": "local config", "max_tree_runs": "a2a.config.yaml", "max_tree_wall_s": "a2a.config.yaml"}

    team = tmp_path / "a2a_team.yaml"
    team.write_text("project: p\nroles: [intern]\noverrides: {intern: {agent: claude, model: sonnet}}\n"
                    "budget: {max_tree_runs: 9}\n", encoding="utf-8")
    a2a.env["A2A_TEAM"] = str(team)
    got, budget = settings(a2a, "--workspace", ws, "--budget", "max_depth=2")
    assert got == {"agent": ("claude", "a2a_team.yaml"), "model": ("sonnet", "a2a_team.yaml"), "workspace": (ws, "--workspace")}
    assert (budget["max_tree_runs"], budget["max_depth"]) == ("a2a_team.yaml", "--budget")
    got, _ = settings(a2a, "--agent", "claude", "--model", "haiku")
    assert got["agent"] == ("claude", "--agent") and got["model"] == ("haiku", "--model")


def test_model_nobody_named(a2a, tmp_path):
    local(a2a, f"workspace_fallback: {tmp_path.as_posix()}/local\n")
    role_yaml(a2a.repo / "roles" / "intern", runtime={"default": {"agent": "agy"}, "allowed_agents": ["agy", "opencode"]})
    assert settings(a2a)[0]["model"] == (None, "agent's own default")
    local(a2a, f"workspace_fallback: {tmp_path.as_posix()}/local\nagents: {{opencode: {{default_model: here/qwen}}}}\n")
    assert settings(a2a, "--agent", "opencode")[0]["model"] == ("here/qwen", "local config")


def test_candidate(a2a, tmp_path):
    local(a2a, f"workspace_fallback: {tmp_path.as_posix()}/local\n")
    copy = tmp_path / "copy"
    shutil.copytree(a2a.repo / "roles" / "intern", copy)
    role_yaml(copy, runtime={"default": {"agent": "claude", "model": "opus"}, "allowed_agents": ["claude"]})
    got, _ = settings(a2a, "--candidate", copy)
    assert got["model"] == ("opus", "candidate role.yaml") and got["workspace"][1] == "--candidate"


def test_attempts_and_the_result_doorbell():
    fx = IsolatedA2A().setup()
    try:
        with fx.activate() as a2a:
            fx.herdr.agents["w0:p1"] = {"pane_id": "w0:p1", "agent_name": None, "agent_status": "idle"}     # the caller
            run = json.loads(fx.run_cli(a2a, ["call", "intern", "--text", "x"])[0])
            fx.run_cli(a2a, ["retry", run["run_id"], "--fallback"])
            fx.run_cli(a2a, ["retry", run["run_id"], "--agent", "claude"])
            d = Path(run["run_dir"])
            meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
            assert [x["chosen_by"] for x in meta["attempts"]] == ["call", "retry --fallback", "retry --agent"]
            kid = json.loads(fx.run_cli(a2a, ["call", "runner", "--from-run", str(d), "--text", "x"])[0])
            assert "budget" not in json.loads((Path(kid["run_dir"]) / "meta.json").read_text(encoding="utf-8"))["settings"]

            def rings(target, *reply):
                n = len(fx.herdr.calls)
                (Path(target["run_dir"]) / "retro.md").write_text("x", encoding="utf-8")
                fx.run_cli(a2a, ["reply", "--run", target["run_dir"], *reply, "--text", "x"])
                return [c[3] for c in fx.herdr.calls[n:] if c[:2] == ["agent", "prompt"]]
            assert "close" not in rings(run, "--type", "question")[0]
            text = rings(run, "--type", "result")[0]
            assert "\n" not in text and f"a2a close {run['run_id']} --verdict accepted" in text
            # another worker has no `a2a` command of its own: it gets the full one, and that one runs
            tool = re.search(r"驗收後結案：(.*) close (\S+) --verdict accepted", rings(kid, "--type", "result")[0])
            assert tool.group(1).endswith("a2a.py") and tool.group(2) == kid["run_id"]
    finally:
        fx.cleanup()
