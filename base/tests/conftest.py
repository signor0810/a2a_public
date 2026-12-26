"""Shared fixtures. Every test works on its own copy of the repo, because the engine writes base/state and base/logs."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
COPY_IGNORE = shutil.ignore_patterns(".git", "state", "logs", "_improve", "assets", "__pycache__", ".pytest_cache")

# Tests are often started from inside a Herdr pane or an a2a run, on a machine with its own settings: none of that may
# leak in. Done once for the whole test process, so child processes started by any test are clean too.
for _k in list(os.environ):
    if _k.startswith(("A2A_", "HERDR_", "XDG_")) and _k != "A2A_RECORD_GOLDEN" or _k == "CLAUDE_CONFIG_DIR":
        del os.environ[_k]

# Only the commands the engine reads an answer from are modelled; everything else succeeds with an empty result.
FAKE_HERDR = '''#!{python}
import json, os, sys
from pathlib import Path

state_file = Path(os.environ["FAKE_HERDR_STATE"])
state = json.loads(state_file.read_text(encoding="utf-8"))
cmd, rest = tuple(sys.argv[1:3]), sys.argv[3:]


def answer(result):
    print(json.dumps({{"id": "fake", "result": result}}))
    sys.exit(0)


def error(code):
    print(json.dumps({{"id": "fake", "error": {{"code": code, "message": code}}}}), file=sys.stderr)
    sys.exit(1)


if state.get("unreachable"):
    error("connection_failed")
agents = [{{"name": n, "pane_id": a["pane_id"], "agent_status": a["agent_status"]}} for n, a in state["agents"].items()]
if cmd == ("pane", "list"):
    answer({{"panes": [{{"pane_id": p}} for p in state["panes"]]}})
if cmd == ("agent", "list"):
    answer({{"agents": agents}})
if cmd == ("agent", "get"):
    hit = [a for a in agents if rest[0] in (a["name"], a["pane_id"])]
    answer({{"agent": hit[0]}}) if hit else error("agent_not_found")
if cmd == ("pane", "close"):
    if rest[0] not in state["panes"]:
        error("pane_not_found")
    state["panes"].remove(rest[0])
    state["agents"] = {{n: a for n, a in state["agents"].items() if a["pane_id"] != rest[0]}}
    state_file.write_text(json.dumps(state), encoding="utf-8")
answer({{}})
'''


class A2A:
    """One isolated copy of the repo plus helpers to drive the CLI in it."""

    def __init__(self, tmp):
        self.repo = tmp / "repo"
        self.ws = tmp / "ws"
        self._tmp = tmp
        home = tmp / "home"
        home.mkdir()
        shutil.copytree(REPO, self.repo, ignore=COPY_IGNORE)
        self.env = dict(os.environ)
        self.env.update({
            "HOME": str(home), "USERPROFILE": str(home),
            "A2A_DRY_HERDR": "1",                       # "Herdr cannot be asked", not "the pane is gone"
            "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8",
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "test", "GIT_COMMITTER_EMAIL": "test@example.invalid",
        })
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "baseline")

    def _exec(self, args, ok):
        p = subprocess.run([str(a) for a in args], cwd=self.repo, env=self.env, capture_output=True,
                           text=True, encoding="utf-8", timeout=60)
        if ok:
            assert p.returncode == 0, f"{args}\n{p.stdout}\n{p.stderr}"
        return p

    def git(self, *args):
        return self._exec(["git", *args], ok=True).stdout

    def run(self, *args, ok=True):
        """Run one a2a command. ok=False: do not assert success (for commands expected to be refused)."""
        return self._exec([sys.executable, self.repo / "base" / "bin" / "a2a.py", *args], ok)

    def python(self, code, *args):
        """Run code that imports a2a_lib from the copy."""
        self.env["PYTHONPATH"] = str(self.repo / "base" / "bin")
        try:
            return self._exec([sys.executable, "-c", code, *args], ok=True).stdout
        finally:
            del self.env["PYTHONPATH"]

    def call(self, role="intern", *args, ok=True):
        """a2a call --no-launch; returns the run folder (or the failed process when ok=False)."""
        p = self.run("call", role, "--no-launch", "--workspace", self.ws, "--text", "test task", *args, ok=ok)
        return Path(json.loads(p.stdout)["run_dir"]) if p.returncode == 0 else p

    def deliver(self, run, retro="# retro\n"):
        """Write retro.md and send the result."""
        (run / "retro.md").write_text(retro, encoding="utf-8")
        return self.run("reply", "--run", run, "--type", "result", "--text", "done")

    def meta(self, run):
        return json.loads((run / "meta.json").read_text(encoding="utf-8"))

    def set_meta(self, run, **fields):
        m = self.meta(run)
        m.update(fields)
        (run / "meta.json").write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")

    def ws_index(self):
        text = (self.ws / "_index.jsonl").read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines()]


class FakeHerdr:
    def __init__(self, state_file):
        self._f = state_file
        self.set()

    def set(self, panes=(), agents=None, unreachable=False):
        """agents: {name: {"pane_id": ..., "agent_status": ...}}"""
        self._f.write_text(json.dumps({"panes": list(panes), "agents": agents or {}, "unreachable": unreachable}),
                           encoding="utf-8")


@pytest.fixture
def a2a(tmp_path):
    return A2A(tmp_path)


@pytest.fixture
def fake_herdr(a2a, tmp_path):
    """Put a fake `herdr` first in PATH, so tests can say which panes exist."""
    if os.name == "nt":
        pytest.skip("the fake herdr is a script with a shebang line; not available on Windows")
    exe = tmp_path / "fakebin" / "herdr"
    exe.parent.mkdir()
    exe.write_text(FAKE_HERDR.format(python=sys.executable), encoding="utf-8")
    exe.chmod(0o755)
    state = tmp_path / "herdr_state.json"
    a2a.env.pop("A2A_DRY_HERDR")
    a2a.env.update({"PATH": f"{exe.parent}{os.pathsep}{a2a.env['PATH']}", "FAKE_HERDR_STATE": str(state)})
    return FakeHerdr(state)
