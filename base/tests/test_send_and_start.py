"""Typing into the pane when Herdr refuses, one alert per run, and settings lying in a workspace."""
import json
import time
from pathlib import Path

import pytest
import yaml

from fixtures import IsolatedA2A


@pytest.fixture
def fx():
    f = IsolatedA2A().setup()
    yield f
    f.cleanup()


def set_agent(fx, agent, **kw):
    f = fx.root / "a2a.config.yaml"
    c = yaml.safe_load(f.read_text(encoding="utf-8"))
    c["agents"][agent].update(kw)
    f.write_text(yaml.safe_dump(c), encoding="utf-8")


def call(fx, a2a, role="intern", agent="claude"):
    task = fx.proj_dir / "t.md"
    task.write_text("do it", encoding="utf-8")
    out = json.loads(fx.run_cli(a2a, ["call", role, "--agent", agent, "--file", str(task)])[0])
    return Path(out["run_dir"]), out


class Refusing:
    """Herdr answers `agent prompt` with an error; text typed into the pane shows up after `lost` tries."""

    def __init__(self, fx, code="agent_not_ready", state="idle", lost=0):
        self.h, self.code, self.state, self.lost, self.keys, self.typed = fx.herdr, code, state, lost, [], []
        self._handle = fx.herdr.handle
        fx.herdr.handle = self.handle

    def handle(self, args):
        cmd = tuple(args[:2])
        if cmd == ("agent", "prompt"):
            for ag in self.h.agents.values():
                ag["agent_status"] = self.state
            return self.h._err(self.code, "refused")
        if cmd == ("pane", "send-text"):
            self.typed.append(args[3])
            if len(self.typed) > self.lost:
                self.h.screen_text = "  ┃ " + args[3][:20] + "\n  ┃ " + args[3][20:]       # wrapped inside a box
            return 0, "{}"
        if cmd == ("pane", "send-keys"):
            self.keys.append(args[3])
            for ag in self.h.agents.values():
                ag["agent_status"] = "working"
            return 0, "{}"
        return self._handle(args)


@pytest.mark.parametrize("lost, typed", [(0, 1), (1, 2)])
def test_first_prompt_is_typed_when_herdr_says_not_ready(fx, lost, typed):
    with fx.activate() as a2a:
        r = Refusing(fx, lost=lost)
        run, out = call(fx, a2a)
    assert out["status"] == "working" and len(r.typed) == typed and r.keys == ["enter"]
    assert "typed into the pane" in (run / "journal.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("kw", [{"state": "blocked"}, {"state": "unknown"}, {"code": "agent_blocked"}])
def test_nothing_is_typed_at_a_dialog_or_in_an_unknown_state(fx, kw):
    with fx.activate() as a2a:
        r = Refusing(fx, **kw)
        _, out = call(fx, a2a)
    assert out["status"] == "boot_failed" and r.typed == [] and r.keys == []


@pytest.mark.parametrize("screen", ["Trust this folder?\n ❯ No, exit\n   Yes, I trust this folder",
                                    "Allow this command?\n ❯ 1. Yes\n   2. No"])
def test_nothing_is_typed_at_a_question_herdr_calls_idle(fx, screen):
    with fx.activate() as a2a:
        call(fx, a2a)
        from a2a_lib import herdr
        r = Refusing(fx)
        fx.herdr.screen_text = screen
        assert not herdr.prompt_confirmed(next(iter(fx.herdr.agents)), "hello")[0]
    assert r.typed == [] and r.keys == []


def test_enter_is_not_pressed_when_the_text_never_shows(fx):
    with fx.activate() as a2a:
        r = Refusing(fx, lost=9)
        _, out = call(fx, a2a)
    assert out["status"] == "boot_failed" and len(r.typed) == 2 and r.keys == []


def test_a_doorbell_is_typed_too_and_never_twice(fx):
    with fx.activate() as a2a:
        call(fx, a2a)
        from a2a_lib import herdr
        r = Refusing(fx, state="working")
        name = next(iter(fx.herdr.agents.values()))["agent_name"]
        assert herdr.ring(name, "[A2A] message one two three")[0]
        assert herdr.ring(name, "[A2A] message one two three")[0]       # still on the screen: only Enter
    assert len(r.typed) == 1


def test_each_run_reports_a_changed_shared_asset_to_its_own_caller(fx):
    shared = fx.tmp / "shared.txt"
    shared.write_text("v1", encoding="utf-8")
    rc = fx.roles_root / "intern" / "role.yaml"
    c = yaml.safe_load(rc.read_text(encoding="utf-8"))
    c["assets"] = {"shared": {"path": shared.as_posix(), "desc": "x"}}
    rc.write_text(yaml.safe_dump(c), encoding="utf-8")
    with fx.activate() as a2a:
        runs = [call(fx, a2a)[0] for _ in range(3)]
        shared.write_text("v2 longer", encoding="utf-8")

        def told():
            return [a[3] for a in fx.herdr.calls if a[:2] == ["agent", "prompt"] and "alert" in a[3]]
        fx.herdr.agents["w0:p1"] = {"pane_id": "w0:p1", "agent_name": "caller", "agent_status": "working"}
        fx.run_cli(a2a, ["watch", "--once"])
        first = told()
        fx.run_cli(a2a, ["watch", "--once"])
    assert len(first) == 3 and all(any(r.name in t for t in first) for r in runs)
    assert told() == first


def test_settings_in_the_workspace_stop_an_agent_that_would_read_them(fx):
    set_agent(fx, "cursor", cwd_mode="run")
    set_agent(fx, "claude", cwd_mode="run")
    ws = fx.ws_root / "intern_temp"
    ws.mkdir()
    (ws / "AGENTS.md").write_text("someone else's rules", encoding="utf-8")
    with fx.activate() as a2a:
        run, out = call(fx, a2a, agent="cursor")
        assert out["status"] == "launch_failed" and "doctor --clean-ws intern" in out["note"]
        assert json.loads((run / "meta.json").read_text(encoding="utf-8"))["attempts"] == []
        assert call(fx, a2a, agent="claude")[1]["status"] == "working"          # isolated: does not read it
        fx.run_cli(a2a, ["doctor", "--clean-ws", "intern"])
        assert call(fx, a2a, agent="cursor")[1]["status"] == "working"


def test_clean_ws_reaches_the_folder_given_with_workspace(fx):
    set_agent(fx, "cursor", cwd_mode="run")
    other = fx.tmp / "other place"
    other.mkdir()
    (other / "AGENTS.md").write_text("x", encoding="utf-8")
    task = fx.proj_dir / "t.md"
    task.write_text("do it", encoding="utf-8")
    argv = ["call", "intern", "--agent", "cursor", "--file", str(task), "--workspace", str(other)]
    with fx.activate() as a2a:
        note = json.loads(fx.run_cli(a2a, argv)[0])["note"]
        assert f'doctor --clean-ws intern --workspace "{other.as_posix()}"' in note
        fx.run_cli(a2a, ["doctor", "--clean-ws", "intern", "--workspace", str(other)])
        assert not (other / "AGENTS.md").exists() and list(other.glob("_legacy/*/AGENTS.md"))
        assert json.loads(fx.run_cli(a2a, argv)[0])["status"] == "working"


def test_workspace_mode_only_warns(fx):
    """There a2a writes such files itself, so they say nothing about a stranger's settings."""
    set_agent(fx, "cursor", cwd_mode="ws")
    with fx.activate() as a2a:
        assert call(fx, a2a, agent="cursor")[1]["status"] == "working"
        assert call(fx, a2a, agent="cursor")[1]["status"] == "working"


def test_isolation_can_be_turned_off_per_computer(fx):
    set_agent(fx, "opencode", cwd_mode="run", isolate=False)
    with fx.activate() as a2a:
        run, out = call(fx, a2a, agent="opencode")
        att = json.loads((run / "meta.json").read_text(encoding="utf-8"))["attempts"][0]
        assert out["status"] == "working" and att["isolated"] is False and "env" not in att
        assert "關閉了 opencode 的隔離" in (run / "journal.md").read_text(encoding="utf-8")
        (fx.ws_root / "intern_temp" / "AGENTS.md").write_text("x", encoding="utf-8")
        assert call(fx, a2a, agent="opencode")[1]["status"] == "launch_failed"
