"""A run keeps the role it started with: retry, limits and checks do not follow later edits of the role package."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from fixtures import IsolatedA2A


@pytest.fixture
def fx():
    f = IsolatedA2A().setup()
    yield f
    f.cleanup()


def edit_role(pkg, **fields):
    f = pkg / "role.yaml"
    rc = yaml.safe_load(f.read_text(encoding="utf-8"))
    rc.update(fields)
    f.write_text(yaml.safe_dump(rc, sort_keys=False, allow_unicode=True), encoding="utf-8")


def commit(pkg, msg="change"):
    for args in (["add", "-A"], ["commit", "-q", "-m", msg]):
        subprocess.run(["git", "-C", str(pkg), *args], check=True, capture_output=True)


def meta(run):
    return json.loads((Path(run) / "meta.json").read_text(encoding="utf-8"))


def call(fx, a2a, role="runner", *extra):
    out, _ = fx.run_cli(a2a, ["call", role, "--agent", "claude", "--text", "do it", *extra])
    return Path(json.loads(out)["run_dir"])


def frozen_dirs(fx):
    d = fx.root / "state" / "frozen" / "pkg"
    return sorted(p.name for p in d.iterdir()) if d.exists() else []


def records(fx):
    return sorted((fx.root / "state" / "frozen" / "runs").glob("*.json"))


@pytest.mark.parametrize("state", ["committed", "uncommitted", "no git"])
def test_retry_uses_the_role_from_the_start(fx, state):
    pkg = fx.roles_root / "runner"
    (pkg / "ROLE.md").write_text("# version one\n", encoding="utf-8")
    if state == "committed":
        commit(pkg)
    elif state == "no git":
        shutil.rmtree(pkg / ".git")
    with fx.activate() as a2a:
        run = call(fx, a2a)
        first = meta(run)
        # the role changes, and no longer allows the agent the run is retried with
        (pkg / "ROLE.md").write_text("# version two\n", encoding="utf-8")
        edit_role(pkg, version=3, runtime={"default": {"agent": "claude"}, "allowed_agents": ["claude"]})
        if state == "committed":
            commit(pkg)
        (run / "role" / "ROLE.md").write_text("# edited by the worker\n", encoding="utf-8")
        fx.run_cli(a2a, ["retry", str(run), "--agent", "agy"])
    m = meta(run)
    assert (run / "role" / "ROLE.md").read_text(encoding="utf-8") == "# version one\n"
    for key in ("role_version", "role_sha", "role_dirty"):
        assert m[key] == first[key], key
    assert m["role_version"] == 2
    assert (m["attempts"][-1]["agent"], m["status"]) == ("agy", "working")


def test_retry_fallback_comes_from_the_start(fx):
    with fx.activate() as a2a:
        run = call(fx, a2a, "intern")
        edit_role(fx.roles_root / "intern", runtime={"default": {"agent": "claude", "model": "sonnet"}, "fallbacks": []})
        fx.run_cli(a2a, ["retry", str(run), "--fallback"])
    assert meta(run)["attempts"][-1]["agent"] == "agy"


def test_limits_and_can_call_come_from_the_start(fx):
    intern = fx.roles_root / "intern"
    with fx.activate() as a2a:
        run = call(fx, a2a, "intern")
        edit_role(intern, can_call=[], limits={"max_feedback_rounds": 99})
        fx.run_cli(a2a, ["send", str(run), "--type", "feedback", "--text", "again"])
        assert "上限 3]" in sorted((run / "msgs").glob("*feedback*"))[-1].read_text(encoding="utf-8")
        call(fx, a2a, "runner", "--from-run", str(run))      # the old role may still call anyone


def test_runs_share_one_copy_until_the_last_is_pruned(fx):
    with fx.activate() as a2a:
        a, b = call(fx, a2a), call(fx, a2a)
        (fx.roles_root / "runner" / "ROLE.md").write_text("# new\n", encoding="utf-8")
        c = call(fx, a2a)
        shared = json.loads(next(f for f in records(fx) if json.loads(f.read_text())["run"] == a.as_posix()).read_text())["hash"]
        assert len(frozen_dirs(fx)) == 2 and len(records(fx)) == 3

        def close_and_prune(run):
            fx.run_cli(a2a, ["close", str(run), "--verdict", "abandoned"])
            fx.run_cli(a2a, ["prune", "--days", "-1", "--yes"])
        close_and_prune(a)
        assert not a.exists() and b.exists()
        assert shared in frozen_dirs(fx) and len(records(fx)) == 2
        close_and_prune(b)
        assert shared not in frozen_dirs(fx) and len(records(fx)) == 1
        shutil.rmtree(c)                                # deleted by hand: the next prune notices
        fx.run_cli(a2a, ["prune", "--days", "-1", "--yes"])
        assert frozen_dirs(fx) == [] and records(fx) == []


def test_changed_copy_is_not_used_for_a_retry(fx):
    with fx.activate() as a2a:
        run = call(fx, a2a)
        (fx.root / "state" / "frozen" / "pkg" / frozen_dirs(fx)[0] / "ROLE.md").write_text("# tampered\n", encoding="utf-8")
        with pytest.raises(SystemExit) as e:
            fx.run_cli(a2a, ["retry", str(run), "--agent", "agy"])
        assert e.value.code == 2 and len(meta(run)["attempts"]) == 1
        call(fx, a2a)           # a new run of the same role puts the right content back
        fx.run_cli(a2a, ["retry", str(run), "--agent", "agy"])
        assert len(meta(run)["attempts"]) == 2


def make_old(fx, run):
    """Turn a run into one from before 5.3.0: nothing frozen."""
    shutil.rmtree(fx.root / "state" / "frozen")
    m = meta(run)
    m.pop("role_frozen")
    (run / "meta.json").write_text(json.dumps(m), encoding="utf-8")


def test_old_run_retries_with_the_current_role_and_warns(fx):
    with fx.activate() as a2a:
        run = call(fx, a2a)
        make_old(fx, run)
        edit_role(fx.roles_root / "runner", version=3)
        _, err = fx.run_cli(a2a, ["retry", str(run), "--agent", "agy"])
    assert "沒有凍結的角色" in err
    assert meta(run)["role_version"] == 3


@pytest.mark.parametrize("agent,file", [("claude", ".a2a/claude_settings.json"), ("agy", ".a2a/agy_settings.json"),
                                        ("opencode", "opencode.json")])
def test_workers_get_deny_rules_for_the_frozen_roles(fx, agent, file):
    with fx.activate() as a2a:
        out, _ = fx.run_cli(a2a, ["call", "runner", "--agent", agent, "--text", "x"])
        ws = Path(meta(json.loads(out)["run_dir"])["attempts"][0]["cwd"])
    where = (fx.root / "state" / "frozen").as_posix().split(":", 1)[-1]
    assert where in (ws / file).read_text(encoding="utf-8")
