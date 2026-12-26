"""Machine-specific settings live outside the repo (A15)."""
import json
import os

import pytest

from conftest import REPO

linux_only = pytest.mark.skipif(os.name == "nt", reason="drive paths are valid on Windows")


def local_config(a2a, text, tmp_path):
    f = tmp_path / "home" / ".config" / "a2a" / "config.yaml"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")
    return f


def cfg(a2a):
    return json.loads(a2a.python("import json; from a2a_lib.store import CFG; print(json.dumps(CFG))"))


def doctor(a2a):
    return json.loads(a2a.run("doctor", ok=False).stdout)


def edit_role(a2a, extra):
    f = a2a.repo / "roles" / "intern" / "role.yaml"
    f.write_text(f.read_text(encoding="utf-8") + "\n" + extra, encoding="utf-8")


def test_without_local_config(a2a, tmp_path):
    c = cfg(a2a)
    assert c["workspace_fallback"] == (tmp_path / "home" / "a2a" / "scratch").as_posix()
    assert c["agents"]["claude"]["session_root"] == (tmp_path / "home" / ".claude" / "projects").as_posix()
    d = doctor(a2a)
    assert d["local_config"] == {"file": None, "sets": []}
    assert not [p for p in d["problems"] if "herdr" not in p]


def test_local_config_only_changes_what_it_sets(a2a, tmp_path):
    before = cfg(a2a)
    f = local_config(a2a, "vars: {mcp_root: ~/mcp}\nagents: {claude: {command_bin: /opt/claude}}\n"
                          "trust_dialog: {detect: [only this]}\n", tmp_path)
    after = cfg(a2a)
    assert after["vars"] == {**before["vars"], "mcp_root": (tmp_path / "home" / "mcp").as_posix()}
    assert after["agents"]["claude"] == {**before["agents"]["claude"], "command_bin": "/opt/claude"}
    assert after["agents"]["agy"] == before["agents"]["agy"]
    assert after["trust_dialog"] == {**before["trust_dialog"], "detect": ["only this"]}
    lc = doctor(a2a)["local_config"]
    assert lc == {"file": f.as_posix(), "sets": ["vars.mcp_root", "agents.claude.command_bin", "trust_dialog.detect"]}


def test_env_variable_wins_and_must_exist(a2a, tmp_path):
    local_config(a2a, "max_depth: 7\n", tmp_path)
    other = tmp_path / "other.yaml"
    other.write_text("max_depth: 9\n", encoding="utf-8")
    a2a.env["A2A_LOCAL_CONFIG"] = str(other)
    assert cfg(a2a)["max_depth"] == 9

    a2a.env["A2A_LOCAL_CONFIG"] = str(tmp_path / "missing.yaml")
    p = a2a.run("roles", ok=False)
    assert p.returncode == 2
    assert "missing.yaml" in p.stderr and "Traceback" not in p.stderr


@pytest.mark.parametrize("text", ["a: [1\n", "- just\n- a list\n"])
def test_broken_local_config_is_a_clear_error(a2a, tmp_path, text):
    f = local_config(a2a, text, tmp_path)
    p = a2a.run("roles", ok=False)
    assert p.returncode == 2
    assert f.as_posix() in p.stderr and "Traceback" not in p.stderr


def test_call_without_workspace_stays_out_of_the_repo(a2a, tmp_path):
    local_config(a2a, f"workspace_fallback: {(tmp_path / 'scratch').as_posix()}\n", tmp_path)
    out = json.loads(a2a.run("call", "intern", "--no-launch", "--text", "x").stdout)
    assert out["run_dir"].startswith((tmp_path / "scratch" / "intern_temp").as_posix())
    assert a2a.git("status", "--short") == ""


def test_worktree_reads_the_same_local_config(a2a, tmp_path):
    local_config(a2a, "max_depth: 7\n", tmp_path)
    a2a.git("worktree", "add", "-q", tmp_path / "wt")
    a2a.repo = tmp_path / "wt"
    assert cfg(a2a)["max_depth"] == 7


@linux_only
def test_windows_paths_are_refused_elsewhere(a2a, tmp_path):
    local_config(a2a, "workspace_fallback: D:/scratch\nvars: {mcp_root: 'C:/mcp'}\n", tmp_path)
    p = a2a.run("call", "intern", "--no-launch", "--text", "x", ok=False)
    assert p.returncode == 2 and "D:/scratch" in p.stderr
    assert not (a2a.repo / "D:").exists()
    problems = "\n".join(doctor(a2a)["problems"])
    assert "workspace_fallback" in problems and "vars.mcp_root" in problems


def test_role_for_another_platform_is_refused(a2a):
    other = "windows" if os.name != "nt" else "linux"
    edit_role(a2a, f"platforms: [{other}]\n")
    p = a2a.call(ok=False)
    assert p.returncode == 2 and other in p.stderr
    d = doctor(a2a)
    assert any("intern" in w and other in w for w in d["warnings"])
    assert not any("intern" in x for x in d["problems"])


def test_new_role_has_no_machine_path(a2a, tmp_path):
    edit_role(a2a, "workspace: D:/somewhere\n")
    a2a.run("new-role", "demo")
    text = (a2a.repo / "roles" / "demo" / "role.yaml").read_text(encoding="utf-8")
    assert "workspace: " not in text and "D:/" not in text and tmp_path.as_posix() not in text


@linux_only
def test_worker_pane_gets_the_local_config(a2a, fake_herdr, tmp_path):
    """The pane does not inherit the caller's environment, so launch must pass the file on."""
    f = local_config(a2a, "preflight: {model_check: false}\n", tmp_path)
    a2a.run("call", "intern", "--workspace", a2a.ws, "--text", "x", ok=False)   # the fake cannot open a pane
    log = "\n".join(p.read_text(encoding="utf-8") for p in (a2a.repo / "base" / "logs").glob("herdr-*.log"))
    assert f"--env A2A_LOCAL_CONFIG={f.as_posix()}"[:60] in log


def test_no_machine_paths_in_shared_settings():
    for f in [REPO / "base" / "a2a.config.yaml", *REPO.glob("roles/*/role.yaml")]:
        text = f.read_text(encoding="utf-8")
        assert "D:/" not in text and "C:/" not in text, f


def test_example_config_is_valid(a2a, tmp_path):
    local_config(a2a, (REPO / "base" / "config.local.example.yaml").read_text(encoding="utf-8"), tmp_path)
    assert cfg(a2a)["workspace_fallback"] == (tmp_path / "home" / "a2a" / "scratch").as_posix()
