"""Hermes: every attempt has its own profile, and the hook that a2a gives it protects the role packages."""
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from fixtures import IsolatedA2A

GUARD = Path(__file__).resolve().parent.parent / "bin" / "a2a_lib" / "hermes_guard.py"


@pytest.fixture
def fx():
    f = IsolatedA2A().setup()
    f.herdr.screen_text = " ─ ready │ qwen │\n worker ❯ "
    yield f
    f.cleanup()


def person(fx, **conf):
    home = fx.tmp / "home" / ".hermes"
    home.mkdir(parents=True)
    (home / "config.yaml").write_text(yaml.safe_dump({
        "model": {"default": "qwen", "api_key": "k"}, "custom_providers": [{"name": "local"}], "agent": {"reasoning_effort": "low"},
        "discord": {"token": "private"}, "mcp_servers": {"mine": {"command": "no"}}, "hooks": {"x": []}, **conf}), encoding="utf-8")
    (home / ".env").write_text("OPENROUTER_API_KEY=abc\nDISCORD_BOT_TOKEN=private\nGEMINI_BASE_URL=http://g\n", encoding="utf-8")
    return home


def database(profile, prompt=None, answer="done"):
    with sqlite3.connect(profile / "state.db") as c:
        c.execute("CREATE TABLE sessions (id, started_at, model, system_prompt)")
        c.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id, role, content, tool_calls)")
        c.execute("CREATE TABLE session_model_usage (model, api_call_count, input_tokens, output_tokens, "
                  "cache_read_tokens, cache_write_tokens, first_seen)")
        c.execute("INSERT INTO sessions VALUES ('local-1', 1.0, 'qwen', 'long')")
        c.execute("INSERT INTO messages (session_id, role, content) VALUES ('local-1', 'user', ?)", (prompt or "hi",))
        c.execute("INSERT INTO messages (session_id, role, content) VALUES ('local-1', 'assistant', ?)", (answer,))
        c.executemany("INSERT INTO session_model_usage VALUES (?,?,?,?,?,?,?)", [("qwen", 3, 100, 20, 5, 0, 1), ("helper", 1, 10, 2, 0, 0, 2)])
    c.close()


def start(fx, a2a, monkeypatch, role="intern"):
    """A call whose first prompt shows up in the worker's own database, as with the real program."""
    real = fx.herdr.handle

    def handle(args):
        if args[:2] == ["agent", "prompt"]:
            for p in (fx.tmp / "agent_home" / "hermes" / ".hermes" / "profiles").iterdir():
                if not (p / "state.db").exists():
                    database(p, args[3])
        return real(args)
    monkeypatch.setattr(fx.herdr, "handle", handle)
    out = json.loads(fx.run_cli(a2a, ["call", role, "--agent", "hermes", "--text", "x"])[0])
    run = Path(out["run_dir"])
    return run, meta(run)["attempts"][-1], out


def meta(run):
    return json.loads((run / "meta.json").read_text(encoding="utf-8"))


def test_own_profile_with_only_the_models_of_the_person(fx, monkeypatch):
    person(fx)
    with fx.activate() as a2a:
        run, att, out = start(fx, a2a, monkeypatch)
        assert out["status"] == "working" and att["isolated"] is True and att["session_id"] == "local-1"
        assert "--tui" in att["command"] and "--yolo" in att["command"]
        profile = Path(att["env"]["HERMES_HOME"])
        conf = yaml.safe_load((profile / "config.yaml").read_text(encoding="utf-8"))
        assert conf["model"]["default"] == "qwen" and conf["custom_providers"] and conf["agent"]["reasoning_effort"] == "low"
        assert "discord" not in conf and not conf["mcp_servers"] and list(conf["hooks"]) == ["pre_tool_call"]
        assert conf["hooks"]["pre_tool_call"][0]["fail_closed"] is True
        assert conf["telemetry"]["shared_metrics"] == {"enabled": False, "send": False}
        assert {"A2A_RUN_DIR", "HERDR_PANE_ID"} <= set(conf["terminal"]["client_env_passthrough"])
        assert conf["skills"]["external_dirs"] == [(run / ".hermes" / "skills").as_posix()]
        assert (profile / ".env").read_text(encoding="utf-8") == "OPENROUTER_API_KEY=abc\nGEMINI_BASE_URL=http://g\n"
        if os.name != "nt":
            assert (profile / "config.yaml").stat().st_mode & 0o77 == 0 and (profile / ".env").stat().st_mode & 0o77 == 0
        # the shared background process must not start with the variables of one run
        cmd, home, env = next(c for c in fx.hermes_calls if c[0].startswith("gateway ensure"))
        assert home == profile.parent.parent and not [k for k in env if k.startswith(("A2A_", "HERDR_"))]


def test_closing_keeps_the_session_and_stops_the_work(fx, monkeypatch):
    person(fx)
    with fx.activate() as a2a:
        one, att1, _ = start(fx, a2a, monkeypatch)
        two, att2, _ = start(fx, a2a, monkeypatch)
        assert att1["env"]["HERMES_HOME"] != att2["env"]["HERMES_HOME"]
        fx.hermes_calls.clear()
        fx.run_cli(a2a, ["close", str(one), "--verdict", "accepted", "--no-verify"])
        root = Path(att1["env"]["HERMES_HOME"]).parent.parent
        assert not Path(att1["env"]["HERMES_HOME"]).exists() and Path(att2["env"]["HERMES_HOME"]).is_dir()
        assert ("gateway stop", root) not in [c[:2] for c in fx.hermes_calls]       # the other worker needs it
        m = meta(one)
        saved = json.loads(Path(m["attempts"][0]["session_file"]).read_text(encoding="utf-8"))
        assert saved["messages"][-1]["content"] == "done" and "system_prompt" not in saved["sessions"][0]
        total = m["usage"]["total"]
        assert (total["calls"], total["input"], total["output"], total["cache_read"]) == (4, 110, 22, 5)
        assert total["peak_context"] is None and total["models"] == ["qwen", "helper"]
        fx.run_cli(a2a, ["usage", str(one)])        # prints without a number for peak_context
        fx.run_cli(a2a, ["close", str(two), "--verdict", "accepted", "--no-verify"])
        assert ("gateway stop", root) in [c[:2] for c in fx.hermes_calls]


def test_a_profile_in_use_goes_once_the_gateway_has_stopped(fx, monkeypatch):
    """Windows: the gateway keeps state.db open, so the profile can only be deleted after it."""
    person(fx)
    real, up = fx.hermes, {"gateway": True}

    def held(args, env):
        if args[:2] == ["gateway", "stop"] and Path(env["HERMES_HOME"]).name == ".hermes":
            up["gateway"] = False
        if args[:2] == ["profile", "delete"] and up["gateway"]:
            return "WinError 32"
        return real(args, env)
    monkeypatch.setattr(fx, "hermes", held)
    with fx.activate() as a2a:
        one, att1, _ = start(fx, a2a, monkeypatch)
        two, att2, _ = start(fx, a2a, monkeypatch)
        fx.run_cli(a2a, ["close", str(one), "--verdict", "accepted", "--no-verify"])
        assert up["gateway"] and Path(att1["env"]["HERMES_HOME"]).is_dir()      # the other worker needs the gateway
        fx.run_cli(a2a, ["close", str(two), "--verdict", "accepted", "--no-verify"])
        assert not up["gateway"]
        assert not Path(att1["env"]["HERMES_HOME"]).exists() and not Path(att2["env"]["HERMES_HOME"]).exists()


def test_gateway_that_may_not_start_from_this_shell_starts_from_a_pane(fx, monkeypatch):
    person(fx)
    with fx.activate() as a2a:
        from a2a_lib.adapters.hermes import HermesAdapter
        said = iter([(False, "windows_breakaway_unavailable"), (True, "running")])
        run_ = HermesAdapter._run
        monkeypatch.setattr(HermesAdapter, "_run", lambda self, *a, **k: next(said) if a[:2] == ("gateway", "ensure") else run_(self, *a, **k))
        herdr, cmds = fx.herdr.handle, []

        def handle(args):
            if args[:2] == ["pane", "run"] and "hermes_gateway.py" in args[3]:
                cmds.append(args)
                ask = json.loads(Path(args[3].split('"')[3]).read_text(encoding="utf-8"))
                assert ask["argv"][1:3] == ["gateway", "ensure"]
                Path(ask["out"]).write_text("started", encoding="utf-8")
            return herdr(args)
        monkeypatch.setattr(fx.herdr, "handle", handle)
        _, att, _ = start(fx, a2a, monkeypatch)
        assert att["isolated"] is True and len(cmds) == 1
        assert ["pane", "close", cmds[0][2]] in [list(c) for c in fx.herdr.calls]


@pytest.mark.skipif(os.name != "nt", reason="job objects exist only on Windows")
def test_background_programs_are_allowed_on_windows():
    code = ("import subprocess, sys; sys.path.insert(0, sys.argv[1]); import hermes_gateway as g; assert g.allow_background() is None; "
            "subprocess.run([sys.executable, '-c', ''], check=True, creationflags=subprocess.CREATE_BREAKAWAY_FROM_JOB)")
    p = subprocess.run([sys.executable, "-c", code, str(GUARD.parent)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr


def test_the_pane_that_starts_the_gateway_passes_nothing_on(tmp_path):
    ask, out = tmp_path / "a.json", tmp_path / "out"
    ask.write_text(json.dumps({"argv": [sys.executable, "-c", "import json, os; print(json.dumps(dict(os.environ)))"],
                               "home": "H", "out": str(out)}), encoding="utf-8")
    subprocess.run([sys.executable, str(GUARD.with_name("hermes_gateway.py")), str(ask)], check=True,
                   env={**os.environ, "A2A_RUN_DIR": "x", "HERDR_PANE_ID": "y", "HERMES_X": "z"})
    env = json.loads(out.read_text(encoding="utf-8"))
    assert env["HERMES_HOME"] == "H" and not {"A2A_RUN_DIR", "HERDR_PANE_ID", "HERMES_X"} & set(env)


def test_retry_starts_a_new_profile(fx, monkeypatch):
    person(fx)
    with fx.activate() as a2a:
        run, att, _ = start(fx, a2a, monkeypatch)
        fx.run_cli(a2a, ["retry", str(run), "--agent", "hermes"])
        first, second = meta(run)["attempts"]
        assert Path(first["session_file"]).is_file() and not Path(first["env"]["HERMES_HOME"]).exists()
        assert Path(second["env"]["HERMES_HOME"]).is_dir()


def test_the_active_profile_is_the_source(fx, monkeypatch):
    home = person(fx)
    (home / "profiles" / "p2").mkdir(parents=True)
    (home / "profiles" / "p2" / "config.yaml").write_text("model: {default: other}\n", encoding="utf-8")
    (home / "active_profile").write_text("p2\n", encoding="utf-8")
    with fx.activate() as a2a:
        _, att, _ = start(fx, a2a, monkeypatch)
        assert yaml.safe_load((Path(att["env"]["HERMES_HOME"]) / "config.yaml").read_text(encoding="utf-8"))["model"] == {"default": "other"}


def test_mcp_servers_and_deny_rules(fx, monkeypatch):
    person(fx)
    with fx.activate() as a2a:
        run, att, _ = start(fx, a2a, monkeypatch, "stock_data_collector")
        conf = yaml.safe_load((Path(att["env"]["HERMES_HOME"]) / "config.yaml").read_text(encoding="utf-8"))
        assert conf["mcp_servers"]["twse-local"]["env"] == {"TWSE_MODE": "test"}
        deny = json.loads((run / ".a2a" / "hermes.json").read_text(encoding="utf-8"))["deny"]
        pkg = (fx.roles_root / "stock_data_collector").as_posix()
        assert {"for": "shell", "path": f"{pkg}/ROLE.md"} in deny
        assert [d["for"] for d in deny if "facts.sqlite" in d["path"]] == ["keep"]
        from a2a_lib.hermes_guard import check
        rules = {k: [d["path"] for d in deny if d["for"] == k] for k in ("write", "keep", "shell")}

        def refused(p):
            return check("write_file", {"path": str(p)}, rules, str(run)).get("action") == "block"
        for p in ("ROLE.md", "HACK.md", "assets/new.txt", "assets/bin/facts_db.py", "assets/bin/new.py", "../new_role/role.yaml"):
            assert refused(f"{pkg}/{p}"), p
        assert not refused(f"{pkg}/assets/facts.sqlite") and not refused(run / "work" / "x")


# ---------------------------------------------------------------- the hook
@pytest.fixture
def ask(tmp_path):
    locked, run = tmp_path / "roles" / "r", tmp_path / "run"
    locked.mkdir(parents=True)
    run.mkdir()
    rules = run / "rules.json"
    rules.write_text(json.dumps({"deny": [{"for": "write", "path": locked.as_posix()},
                                          {"for": "shell", "path": (locked / "ROLE.md").as_posix()}]}), encoding="utf-8")

    def call(tool, **args):
        p = subprocess.run([sys.executable, str(GUARD), str(rules), str(run)], capture_output=True, text=True, encoding="utf-8",
                           input=json.dumps({"tool_name": tool, "tool_input": args, "cwd": "/elsewhere"}), check=True)
        return json.loads(p.stdout)
    call.locked, call.run, call.rules = locked, run, rules
    return call


def test_hook_refuses_edits_of_protected_files(ask):
    role = ask.locked / "ROLE.md"
    assert ask("write_file", path=str(role), content="x")["action"] == "block"
    assert ask("patch", path="../roles/r/new.md", old_string="a", new_string="b")["action"] == "block"
    assert ask("patch", mode="patch", patch=f"*** Begin Patch\n*** Update File: {role}\n+x\n*** End Patch")["action"] == "block"
    assert ask("patch", mode="patch", patch=f"*** Update File: ok.md\n*** Move to: {role}\n")["action"] == "block"
    assert ask("write_file", path=str(ask.rules), content="{}")["action"] == "block"        # its own list
    assert ask("skill_manage", action="create", name="x")["action"] == "block"
    assert ask("write_file", path=str(ask.locked) + "2/a.md", content="x") == {}            # only the same start


def test_hook_refuses_commands_that_name_them(ask):
    role = ask.locked / "ROLE.md"
    assert ask("terminal", command=f"echo x >> {role}")["action"] == "block"
    assert ask("terminal", command=f"echo x >> {str(role).replace('/', '//')}")["action"] == "block"
    assert ask("execute_code", code=f"open({str(role)!r}, 'w')")["action"] == "block"
    assert ask("some_new_tool", steps=[{"run": str(role)}])["action"] == "block"
    assert ask("read_file", path=str(role)) == {} and ask("terminal", command="ls") == {}


def test_a_relative_path_is_pinned_to_the_run_folder(ask):
    """Hermes takes it from wherever the last `cd` went, which the hook cannot know."""
    got = ask("write_file", path="work/ok.txt", content="ok")
    assert got == {"action": "modify", "args": {"path": os.path.join(str(ask.run), "work/ok.txt"), "content": "ok"}}
    got = ask("patch", mode="patch", patch="*** Add File: a.md\n+x\n")
    assert got["args"]["patch"] == f"*** Add File: {os.path.join(str(ask.run), 'a.md')}\n+x\n"


def test_hook_that_cannot_work_does_not_answer(ask):
    p = subprocess.run([sys.executable, str(GUARD), str(ask.run / "none.json"), str(ask.run)], capture_output=True, input="{}", text=True)
    assert p.returncode != 0        # with fail_closed Hermes then refuses the call


def test_a_person_is_told_what_hermes_needs_to_call_from(fx, monkeypatch, capsys):
    home = person(fx)
    with fx.activate():
        from a2a_lib.adapters import get_adapter
        import a2a_lib.adapters.hermes as mod
        monkeypatch.setattr(mod.shutil, "which", lambda x: x)
        get_adapter("hermes").setup_master_project(fx.proj_dir, "a2a")
        assert "HERDR_PANE_ID" in capsys.readouterr().out
        person_conf = {"terminal": {"client_env_passthrough": mod.PANE_NAMES}}
        (home / "config.yaml").write_text(yaml.safe_dump(person_conf), encoding="utf-8")
        get_adapter("hermes").setup_master_project(fx.proj_dir, "a2a")
        assert "HERDR_PANE_ID" not in capsys.readouterr().out


def test_no_doorbell_ends_with_a_path(fx, monkeypatch):
    """Hermes offers to complete a path at the end of its input box, and the Enter that should send picks from that list."""
    person(fx)
    fx.herdr.agents["w0:p1"] = {"pane_id": "w0:p1", "agent_name": None, "agent_status": "idle"}
    with fx.activate() as a2a:
        run, _, _ = start(fx, a2a, monkeypatch)
        (run / "retro.md").write_text("x", encoding="utf-8")
        fx.run_cli(a2a, ["reply", "--run", str(run), "--type", "question", "--text", "x"])
        fx.run_cli(a2a, ["send", str(run), "--type", "answer", "--text", "x"])
        fx.run_cli(a2a, ["reply", "--run", str(run), "--type", "result", "--text", "x"])
        texts = [c[3] for c in fx.herdr.calls if c[:2] == ["agent", "prompt"]]
        assert len(texts) == 4 and not [t for t in texts if t.endswith(".md")]
