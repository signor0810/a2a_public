"""opencode 1.x and programs built on it: own config format, no choice of session id, output cut in pipes.
A small script plays the CLI; how the real 1.19.6 behaves is described in adapters/opencode.py."""
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest
import yaml

from fixtures import IsolatedA2A

TOKENS = {"input": 10, "output": 3, "reasoning": 2, "cache": {"read": 4, "write": 1}}

# sessions.json next to the script: [{id, directory, created, first, notice}]
FAKE_CLI = '''
import json, pathlib, sys
rows = json.loads((pathlib.Path(__file__).parent / "sessions.json").read_text(encoding="utf-8"))
args = sys.argv[1:]
if "--standalone" in args:
    sys.exit("unknown option --standalone")
if args[:2] == ["session", "list"]:
    print(json.dumps([{k: r[k] for k in ("id", "directory", "created")} for r in rows]))
elif args[:1] == ["export"]:
    r = next((r for r in rows if r["id"] == args[1]), None)
    if not r:
        sys.exit("Session not found: " + args[1])
    if r.get("broken"):
        print("something went wrong")
        sys.exit(0)
    print(r.get("notice", ""))
    print(json.dumps({"info": {"id": r["id"]}, "messages": [
        {"info": {"role": "user"}, "parts": [{"type": "text", "text": r["first"]}]},
        {"info": {"role": "assistant", "modelID": "m", "tokens": %s}, "parts": []}]}, indent=2))
''' % json.dumps(TOKENS)


class V1:
    def __init__(self, fx):
        self.fx = fx
        d = fx.tmp / "oc1"
        d.mkdir()
        (d / "cli.py").write_text(FAKE_CLI, encoding="utf-8")
        self.db = d / "sessions.json"
        self.rows = []
        self.save()
        cfg = fx.root / "a2a.config.yaml"
        c = yaml.safe_load(cfg.read_text(encoding="utf-8"))
        c["agents"]["opencode"] = {"format": "v1", "cwd_mode": "run",
                                   "command_bin": f'"{sys.executable}" "{(d / "cli.py").as_posix()}"'}
        cfg.write_text(yaml.safe_dump(c), encoding="utf-8")

    def save(self):
        self.db.write_text(json.dumps(self.rows), encoding="utf-8")

    def session(self, sid, folder, created=None, first=None, **kw):
        self.rows.append({"id": sid, "directory": str(folder), "created": int((created or real_now()) * 1000),
                          "first": first or f"[A2A] {(Path(folder) / 'BOOT.md').as_posix()}", **kw})
        self.save()


def real_now():
    """The fixture stops the engine's clock at this time."""
    return datetime.fromisoformat("2026-12-06T12:00:00+08:00").timestamp()


@pytest.fixture
def fx():
    f = IsolatedA2A().setup()
    yield f
    f.cleanup()


def call(fx, a2a, agent="opencode"):
    task = fx.proj_dir / "t.md"
    task.write_text("do it", encoding="utf-8")
    out, _ = fx.run_cli(a2a, ["call", "intern", "--agent", agent, "--file", str(task)])
    return Path(json.loads(out)["run_dir"])


def meta(run):
    return json.loads((run / "meta.json").read_text(encoding="utf-8"))


def no_herdr_ids(fx):
    """Herdr does not report session ids."""
    handle = fx.herdr.handle

    def quiet(args):
        rc, out = handle(args)
        for ag in fx.herdr.agents.values():
            ag.pop("agent_session", None)
        return rc, out
    fx.herdr.handle = quiet


def test_config_uses_the_1x_format_and_denies_last(fx):
    V1(fx)
    with fx.activate() as a2a:
        no_herdr_ids(fx)
        run = call(fx, a2a)
    att = meta(run)["attempts"][0]
    assert "--standalone" not in att["command"] and " -s " not in att["command"]
    conf = json.loads((run / "opencode.json").read_text(encoding="utf-8"))
    assert "permissions" not in conf and "model" not in conf
    assert conf["skills"] == {"paths": [(run / ".opencode" / "skills").as_posix()]}
    assert "OPENCODE_CONFIG_DIR" not in att["env"]      # 1.x would install packages into it for every run
    edit, bash = conf["permission"]["edit"], conf["permission"]["bash"]
    role_md = fx.roles_root / "intern" / "ROLE.md"
    assert list(edit)[0] == "*" and edit["*"] == "allow" and set(list(edit.values())[1:]) == {"deny"}
    # 1.x compares an edit by its path relative to the git root, or to / outside git
    assert role_md.as_posix() in edit and "/".join(role_md.parts[1:]) in edit
    assert list(bash)[0] == "*" and bash[f"*{role_md.as_posix()}*"] == "deny"
    own = json.loads((fx.tmp / "agent_home" / "opencode" / ".config" / "opencode" / "opencode.json").read_text(encoding="utf-8"))
    assert own["autoupdate"] is False and "update" not in own


def test_deny_paths_relative_to_a_git_root(fx):
    V1(fx)
    subprocess.run(["git", "init", "-q", str(fx.ws_root)], check=True)
    with fx.activate() as a2a:
        no_herdr_ids(fx)
        run = call(fx, a2a)
    edit = json.loads((run / "opencode.json").read_text(encoding="utf-8"))["permission"]["edit"]
    assert Path(os.path.relpath(fx.roles_root / "intern" / "ROLE.md", fx.ws_root)).as_posix() in edit


def test_session_is_found_by_folder_and_usage_is_counted(fx):
    v1 = V1(fx)
    with fx.activate() as a2a:
        no_herdr_ids(fx)
        run = call(fx, a2a)
        assert meta(run)["attempts"][0]["session_id"] is None
        v1.session("ses_other", fx.ws_root)
        v1.session("ses_mine", run, notice="a notice before the JSON")
        out, _ = fx.run_cli(a2a, ["close", str(run), "--verdict", "abandoned"])
    m = meta(run)
    assert m["attempts"][0]["session_id"] == "ses_mine" and Path(m["attempts"][0]["session_file"]).is_file()
    assert (m["usage"]["total"]["calls"], m["usage"]["total"]["output"]) == (1, 5)
    assert "warnings" not in json.loads(out)


def test_an_id_the_program_ignored_is_replaced(fx):
    v1 = V1(fx)
    with fx.activate() as a2a:
        run = call(fx, a2a)                                     # the mock reports an id the CLI does not know
        assert meta(run)["attempts"][0]["session_id"].startswith("sess-")
        v1.session("ses_real", run)
        fx.run_cli(a2a, ["close", str(run), "--verdict", "abandoned"])
    assert meta(run)["attempts"][0]["session_id"] == "ses_real"


def test_two_sessions_in_the_folder(fx):
    """The one that was given BOOT.md is the attempt's; without that, warn and choose nothing."""
    v1 = V1(fx)
    with fx.activate() as a2a:
        no_herdr_ids(fx)
        run, unclear = call(fx, a2a), call(fx, a2a)
        v1.session("ses_side", run, first="a side question")
        v1.session("ses_main", run)
        v1.session("ses_x", unclear, first="x")
        v1.session("ses_y", unclear, first="y")
        fx.run_cli(a2a, ["close", str(run), "--verdict", "abandoned"])
        out, err = fx.run_cli(a2a, ["close", str(unclear), "--verdict", "abandoned"])
    assert meta(run)["attempts"][0]["session_id"] == "ses_main"
    assert meta(unclear)["attempts"][0]["session_id"] is None
    warning = json.loads(out)["warnings"][0]
    assert "token 用量讀不到" in warning and "ses_x" in warning and "ses_y" in warning
    assert warning in json.loads((unclear / "card.json").read_text(encoding="utf-8"))["warnings"]


def test_each_attempt_of_a_retry_gets_its_own_session(fx):
    v1 = V1(fx)
    with fx.activate() as a2a:
        no_herdr_ids(fx)
        run = call(fx, a2a)
        t = real_now()
        v1.session("ses_first", run, t)
        fx.run_cli(a2a, ["retry", str(run), "--agent", "opencode"])
        fx.run_cli(a2a, ["close", str(run), "--verdict", "abandoned"])
        # the clock stands still in tests, so set the times the attempts would have had
        m = meta(run)
        iso = lambda s: datetime.fromtimestamp(t + s).astimezone().isoformat()
        for a, start, end in zip(m["attempts"], (0, 100), (90, 200)):
            a.update({"started": iso(start), "ended": iso(end), "session_id": None, "session_file": None})
        m["usage"] = None
        (run / "meta.json").write_text(json.dumps(m), encoding="utf-8")
        v1.session("ses_second", run, t + 105)
        out, _ = fx.run_cli(a2a, ["usage", str(run), "--recollect"])
    assert json.loads(out)[0]["filled"] == 2
    m = meta(run)
    assert [a["session_id"] for a in m["attempts"]] == ["ses_first", "ses_second"]
    assert m["usage"]["total"]["calls"] == 2


def test_missing_usage_is_a_warning_and_can_be_filled_later(fx):
    v1 = V1(fx)
    with fx.activate() as a2a:
        no_herdr_ids(fx)
        run = call(fx, a2a)
        v1.session("ses_a", run, broken=True)
        out, _ = fx.run_cli(a2a, ["close", str(run), "--verdict", "abandoned"])
        assert "not JSON" in json.loads(out)["warnings"][0]
        v1.rows[0].pop("broken")
        v1.save()
        assert json.loads(fx.run_cli(a2a, ["usage", "--recollect"])[0])[0]["filled"] == 1     # all closed runs
        assert json.loads(fx.run_cli(a2a, ["usage", "--recollect"])[0]) == []                 # nothing left to do
    assert meta(run)["usage"]["total"]["calls"] == 1
    assert not any("token 用量" in w for w in json.loads((run / "card.json").read_text(encoding="utf-8"))["warnings"])


def test_a_new_session_proves_the_first_prompt_arrived(fx):
    v1 = V1(fx)
    with fx.activate() as a2a:
        no_herdr_ids(fx)
        fx.herdr.prompt_moves_to_working = False
        naps = []

        def nap(_s):        # Herdr keeps saying idle; the session appears after a while
            naps.append(1)
            if len(naps) == 20:
                v1.session("ses_late", next(fx.ws_root.glob("intern_temp/*/BOOT.md")).parent)
        time.sleep = nap
        run = call(fx, a2a)
    assert meta(run)["status"] == "working" and meta(run)["attempts"][0]["session_id"] == "ses_late"
