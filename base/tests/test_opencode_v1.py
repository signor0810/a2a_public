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
elif args == ["debug", "skill"]:
    # like a program with renamed variables: only MYCODE_* counts
    import os
    here = pathlib.Path.cwd()
    conf = os.environ.get("MYCODE_CONFIG")
    paths = json.loads(pathlib.Path(conf).read_text(encoding="utf-8"))["skills"]["paths"] if conf else []
    found = [p for d in paths for p in pathlib.Path(d).glob("skills/*/SKILL.md")]
    if not os.environ.get("MYCODE_DISABLE_PROJECT_CONFIG"):
        found += here.parent.glob(".opencode/skills/*/SKILL.md")
    print(json.dumps([{"name": p.parent.name} for p in found]))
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
    assert conf["skills"] == {"paths": [(run / ".opencode").as_posix()]}
    assert "OPENCODE_CONFIG_DIR" not in att["env"]      # 1.x would install packages into it for every run
    edit, bash = conf["permission"]["edit"], conf["permission"]["bash"]
    role_md = fx.roles_root / "intern" / "ROLE.md"
    assert list(edit)[0] == "*" and edit["*"] == "allow" and set(list(edit.values())[1:]) == {"deny"}
    # 1.x compares an edit by its path relative to the git root, or to / outside git
    roles = fx.roles_root
    assert {f"{roles.as_posix()}/*", "/".join(roles.parts[1:]) + "/*"} <= set(edit)      # * also matches /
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
    assert Path(os.path.relpath(fx.roles_root, fx.ws_root)).as_posix() + "/*" in edit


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


def test_an_attempt_that_never_started_needs_no_usage(fx):
    with fx.activate():
        from a2a_lib.usage import missing
        row = {"n": 1, "agent": "opencode", "status": "no transcript"}
        assert missing({"attempts": [row]}, [{"n": 1, "outcome": "boot_failed"}]) == []
        assert missing({"attempts": [row]}, [{"n": 1, "outcome": "completed"}])


class Tui:
    """Herdr says idle all the time. The CLI loses the first `lost` prompts; one it took is stored after `slow` naps."""

    def __init__(self, fx, v1, lost=0, slow=0, early=False):
        self.fx, self.v1, self.lost, self.slow, self.early = fx, v1, lost, slow, early
        self.sent, self.naps, self.due = [], 0, None
        fx.herdr.prompt_moves_to_working = False
        self._handle = fx.herdr.handle
        fx.herdr.handle = self.handle

    def handle(self, args):
        if tuple(args[:2]) == ("agent", "prompt"):
            self.sent.append(args[3])
            if self.early and len(self.sent) == 1:
                self.store("ses_1", "")                 # a session, but nothing in it yet
            if len(self.sent) > self.lost and self.due is None:
                self.due = self.naps + self.slow
                self.fx.herdr.screen_text = "  ┃ " + args[3]
        return self._handle(args)

    def store(self, sid, text):
        self.v1.rows = [r for r in self.v1.rows if r["id"] != sid]
        run = next(self.fx.ws_root.glob("intern_temp/*/BOOT.md")).parent
        self.v1.session(sid, run, first=text or "(empty)")

    def nap(self, _s):
        self.naps += 1
        if self.due is not None and self.naps >= self.due:
            self.store("ses_1", self.sent[-1])


@pytest.mark.parametrize("kw, sent", [
    ({}, 1),
    ({"lost": 1}, 2),                       # lost: sent once more
    ({"lost": 1, "early": True}, 2),        # the session exists, the message does not: still lost
    ({"slow": 30}, 1),                      # taken but slow: never sent twice
])
def test_first_prompt_is_proved_by_the_message_in_the_session(fx, kw, sent):
    v1 = V1(fx)
    with fx.activate() as a2a:
        no_herdr_ids(fx)
        tui = Tui(fx, v1, **kw)
        time.sleep = tui.nap
        run = call(fx, a2a)
    m = meta(run)
    assert m["status"] == "working" and m["attempts"][0]["session_id"] == "ses_1"
    assert len(tui.sent) == sent


class SlowTui(Tui):
    """The screen is the shell's until `drawn` naps. What is typed before that is echoed there and then gone.
    `stuck`: text typed into the box stays there until Enter."""

    def __init__(self, fx, v1, drawn=0, stuck=False):
        super().__init__(fx, v1)
        self.drawn, self.stuck, self.enters = drawn, stuck, 0
        self.shell, self.box, self.taken = "$ opencode -s ses_x", "", False

    def draw(self):
        self.fx.herdr.screen_text = f"  ┃  {self.box}" if self.naps >= self.drawn else self.shell

    def handle(self, args):
        cmd = tuple(args[:2])
        if cmd == ("agent", "prompt"):
            self.sent.append(args[3])
            if self.naps < self.drawn:
                self.shell += "\n" + args[3]
            elif self.stuck:
                self.box = args[3]
            else:
                self.store("ses_1", args[3])
        if cmd == ("agent", "send-keys"):
            self.enters += 1
            if self.box:
                self.store("ses_1", self.box)
        self.draw()
        return self._handle(args)

    def nap(self, _s):
        self.naps += 1


@pytest.mark.parametrize("drawn, stuck, sent, enters", [
    (3, False, 1, 0),           # waits for the box, then sends once
    (12, False, 2, 0),          # sent too early after all (launch_timeout_s is 5 here): the echo is not the box
    (0, True, 1, 1),            # in the box but not submitted: Enter, no second copy
])
def test_the_shells_echo_is_not_taken_for_the_input_box(fx, drawn, stuck, sent, enters):
    v1 = V1(fx)
    with fx.activate() as a2a:
        no_herdr_ids(fx)
        tui = SlowTui(fx, v1, drawn, stuck)
        time.sleep = tui.nap
        run = call(fx, a2a)
    assert meta(run)["status"] == "working"
    assert (len(tui.sent), tui.enters) == (sent, enters)


def test_text_gone_after_enter_is_sent_again(fx):
    """What happened on a busy computer: the echo was still on the screen, so only Enter was pressed."""
    with fx.activate():
        from a2a_lib import herdr
        fx.herdr.agents["p1"] = {"pane_id": "p1", "agent_name": "w", "agent_status": "idle"}
        fx.herdr.prompt_moves_to_working = False
        sent, enters, handle = [], [], fx.herdr.handle

        def screen(args):
            if args[:2] == ["agent", "prompt"]:
                sent.append(args[3])
                fx.herdr.screen_text = "$ opencode\n" + args[3] if len(sent) == 1 else "  ┃ " + args[3]
            if args[:2] == ["agent", "send-keys"]:
                enters.append(1)
                fx.herdr.screen_text = "  ┃  Ask anything"
            return handle(args)
        fx.herdr.handle = screen
        ok, res, _ = herdr.prompt_with_proof("w", "p1", "please read this file now", lambda: (len(sent) == 2, None))
    assert ok and len(sent) == 2 and len(enters) == 1
    assert res == "taken after pressing Enter again, sending it again"


def test_an_agent_that_stays_at_work_is_enough_when_sessions_cannot_be_read(fx):
    v1 = V1(fx)
    v1.db.write_text("broken", encoding="utf-8")
    with fx.activate() as a2a:
        no_herdr_ids(fx)
        run = call(fx, a2a)
        prompts = [c for c in fx.herdr.calls if c[:2] == ["agent", "prompt"]]
    assert meta(run)["status"] == "working" and len(prompts) == 1


@pytest.mark.parametrize("messages, want", [
    ([{"type": "assistant", "finish": "error", "error": {"message": "quota used up"}}], "quota used up"),                  # v2
    ([{"info": {"role": "assistant", "tokens": {"output": 0}, "error": {"data": {"message": "quota used up"}}}}], "quota used up"),
    ([{"info": {"role": "assistant", "tokens": {"output": 0}}}], "模型沒有回答"),                                          # still retrying
    ([{"type": "assistant", "error": {"message": "first try"}}, {"type": "assistant", "tokens": {"output": 3}}], None),
])
def test_doctor_sees_that_the_model_did_not_answer(fx, messages, want):
    f = fx.tmp / "export.json"
    f.write_text(json.dumps({"messages": messages}), encoding="utf-8")
    with fx.activate():
        from a2a_lib.adapters import get_adapter
        got = get_adapter("opencode").answer_problem(f)
    assert got is None if want is None else want in got


FORK_ENV = {"MYCODE_DISABLE_PROJECT_CONFIG": 1, "MYCODE_CONFIG": "{run_config}"}


def fork(fx, env):
    cfg = fx.root / "a2a.config.yaml"
    c = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    c["agents"]["opencode"]["isolate_env"] = env
    cfg.write_text(yaml.safe_dump(c), encoding="utf-8")


def test_variables_of_a_fork_come_from_the_local_config(fx):
    V1(fx)
    fork(fx, FORK_ENV)
    with fx.activate() as a2a:
        no_herdr_ids(fx)
        run = call(fx, a2a)
    env = meta(run)["attempts"][0]["env"]
    assert env["MYCODE_DISABLE_PROJECT_CONFIG"] == "1" and env["MYCODE_CONFIG"] == (run / "opencode.json").as_posix()
    assert env["OPENCODE_DISABLE_PROJECT_CONFIG"] == "1"        # added, not replaced


@pytest.mark.parametrize("env, isolated, skills_ok", [({}, False, False), (FORK_ENV, True, True),
                                                      ({"MYCODE_DISABLE_PROJECT_CONFIG": "1"}, True, False)])
def test_doctor_asks_the_program_what_it_loads(fx, env, isolated, skills_ok):
    v1 = V1(fx)
    fork(fx, env)
    with fx.activate():
        from a2a_lib.adapters import get_adapter
        ad = get_adapter("opencode")
        run = fx.ws_root / "x" / "run"
        for d in (run / ".opencode/skills/mine", run.parent / ".opencode/skills/outside"):
            d.mkdir(parents=True)
            (d / "SKILL.md").write_text("x", encoding="utf-8")
        e, _ = ad.isolation(run)
        (run / "opencode.json").write_text(json.dumps({"skills": {"paths": [(run / ".opencode").as_posix()]}}), encoding="utf-8")
        leak, missing, note = ad.check_worker({"cwd": run.as_posix(), "env": e}, ["mine"], "outside")
        assert (leak is None, missing is None, note) == (isolated, skills_ok, None)
        (v1.db.parent / "cli.py").write_text("raise SystemExit('no such command')", encoding="utf-8")
        assert ad.check_worker({"cwd": run.as_posix(), "env": e}, ["mine"], "outside")[2]
