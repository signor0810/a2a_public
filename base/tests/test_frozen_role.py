"""A run keeps the role it started with: retry, limits and checks do not follow later edits of the role package."""
import json
import os
import shutil
import subprocess
import tempfile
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
        (pkg / ".git").rename(fx.root / "removed.git")     # not rmtree: git objects are read-only on Windows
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


def test_run_has_no_regression_answers(fx):
    pkg = fx.roles_root / "runner"
    answer = pkg / "evals" / "cases" / "c1" / "result.md"
    answer.parent.mkdir(parents=True)
    answer.write_text("THE ANSWER", encoding="utf-8")
    (pkg / "skills" / "run-and-capture" / "evals").mkdir()      # only the top-level folder is left out
    (pkg / "skills" / "run-and-capture" / "evals" / "x.md").write_text("part of the skill", encoding="utf-8")
    with fx.activate() as a2a:
        run = call(fx, a2a)
        copy = fx.root / "state" / "frozen" / "pkg" / frozen_dirs(fx)[0]
        for root in (run, copy):
            assert not [p for p in root.rglob("*") if p.is_file() and "THE ANSWER" in p.read_text(encoding="utf-8", errors="replace")]
        assert (run / "role" / "skills" / "run-and-capture" / "evals" / "x.md").is_file()


def test_eval_cases_do_not_change_the_role_version(fx):
    pkg = fx.roles_root / "runner"
    with fx.activate() as a2a:
        before = meta(call(fx, a2a))
        (pkg / "evals").mkdir(exist_ok=True)
        (pkg / "evals" / "case.md").write_text("x", encoding="utf-8")
        after = meta(call(fx, a2a))
        commit(pkg)
        committed = meta(call(fx, a2a))
    for m in (after, committed):
        assert (m["role_sha"], m["role_dirty"]) == (before["role_sha"], False)


def test_new_role_still_gets_evals_without_the_cases(fx):
    src = fx.roles_root / "runner" / "evals"
    for rel in ("bench/b1.md", "cases/c1/result.md"):
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text("x", encoding="utf-8")
    with fx.activate() as a2a:
        fx.run_cli(a2a, ["new-role", "demo", "--from", "runner"])
    new = fx.roles_root / "demo" / "evals"
    assert (new / "bench" / "b1.md").is_file() and not (new / "cases" / "c1").exists()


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
        shared = json.loads(next(f for f in records(fx) if json.loads(f.read_text())["run"] == a.as_posix()).read_text())["hash"][:32]
        assert len(frozen_dirs(fx)) == 2 and len(records(fx)) == 3

        def close_and_prune(run):
            fx.run_cli(a2a, ["close", str(run), "--verdict", "abandoned"])
            fx.run_cli(a2a, ["decide", "runner", str(run), "--version", "2", "--decision", "seen"])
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


# ---- verify
CHECK = "import pathlib, sys\nsys.exit(0 if pathlib.Path(sys.argv[1], {name!r}).exists() else 3)\n"


def add_check(pkg, *names):
    (pkg / "tools").mkdir(exist_ok=True)
    for n in names:
        (pkg / "tools" / f"{n}.py").write_text(CHECK.format(name=n), encoding="utf-8")
    edit_role(pkg, verify=[f"tools/{n}.py {{work}}" for n in names])


def verify(fx, a2a, run):
    """(exit code, verify.json or None)"""
    f = Path(run) / "verify.json"
    f.unlink(missing_ok=True)
    try:
        fx.run_cli(a2a, ["verify", str(run)])
        code = 0
    except SystemExit as e:
        code = e.code
    return code, json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def test_verify_runs_only_the_checks_of_the_start(fx):
    pkg = fx.roles_root / "runner"
    add_check(pkg, "one")
    commit(pkg)
    with fx.activate() as a2a:
        run = call(fx, a2a)
        (run / "work" / "one").write_text("", encoding="utf-8")
        edit_role(pkg, version=3)
        add_check(pkg, "one", "two")
        commit(pkg)
        code, rec = verify(fx, a2a, run)
        assert code == 0 and [r["cmd"] for r in rec["results"]] == ["tools/one.py {work}"]
        assert (rec["role"]["from"], rec["role"]["version"], rec["role"]["sha"]) == ("run start", 2, meta(run)["role_sha"])
        assert meta(run)["verify"]["role_version"] == 2
        assert verify(fx, a2a, call(fx, a2a))[0] == 1       # a new run gets the new checks


def test_worker_cannot_point_verify_at_another_role(fx):
    add_check(fx.roles_root / "runner", "one")
    with fx.activate() as a2a:
        run = call(fx, a2a)
        m = meta(run)
        m.update(role="intern")                             # intern has no verify: at all
        (run / "meta.json").write_text(json.dumps(m), encoding="utf-8")
        code, rec = verify(fx, a2a, run)
        assert code == 1 and rec["role"]["role"] == "runner"
        with pytest.raises(SystemExit) as e:
            fx.run_cli(a2a, ["close", str(run), "--verdict", "accepted"])
        assert e.value.code == 2 and meta(run)["status"] != "closed"


def test_changed_or_missing_copy_is_never_verified(fx):
    add_check(fx.roles_root / "runner", "one")
    with fx.activate() as a2a:
        run = call(fx, a2a)
        (run / "work" / "one").write_text("", encoding="utf-8")
        copy = fx.root / "state" / "frozen" / "pkg" / frozen_dirs(fx)[0]
        edit_role(copy, verify=[])                          # the check is gone: must not read as "nothing to check"
        assert verify(fx, a2a, run) == (2, None)
        with pytest.raises(SystemExit) as e:
            fx.run_cli(a2a, ["close", str(run), "--verdict", "accepted"])
        assert e.value.code == 2
        shutil.rmtree(copy)
        assert verify(fx, a2a, run) == (2, None)
        records(fx)[0].unlink()
        assert verify(fx, a2a, run) == (2, None)
        fx.run_cli(a2a, ["close", str(run), "--verdict", "accepted", "--no-verify"])
        assert meta(run)["status"] == "closed"


def test_check_that_writes_next_to_itself_does_not_spoil_the_copy(fx):
    pkg = fx.roles_root / "runner"
    add_check(pkg, "one")
    body = "import pathlib\npathlib.Path(__file__).with_name('cache.txt').write_text('x')\n"
    (pkg / "tools" / "one.py").write_text(body, encoding="utf-8")
    with fx.activate() as a2a:
        run = call(fx, a2a)
        assert [verify(fx, a2a, run)[0] for _ in range(2)] == [0, 0]


def test_verify_leaves_nothing_behind_and_stays_in_state(fx, tmp_path, monkeypatch):
    """The system temp folder may be on a drive the user does not want written to."""
    pkg = fx.roles_root / "runner"
    add_check(pkg, "one")
    (pkg / "tools" / "one.py").write_text(
        "import pathlib, sys\npathlib.Path(sys.argv[1], 'where').write_text(pathlib.Path(__file__).as_posix(), encoding='utf-8')\n",
        encoding="utf-8")
    system_tmp = tmp_path / "system_tmp"
    system_tmp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(system_tmp))
    for k in ("TMPDIR", "TEMP", "TMP"):
        monkeypatch.setenv(k, str(system_tmp))
    with fx.activate() as a2a:
        run = call(fx, a2a)
        assert verify(fx, a2a, run)[0] == 0
    frozen_tmp = fx.root / "state" / "frozen" / "tmp"
    assert (run / "work" / "where").read_text(encoding="utf-8").startswith(frozen_tmp.as_posix() + "/")
    assert list(system_tmp.iterdir()) == [] and list(frozen_tmp.iterdir()) == []


def test_prune_removes_only_forgotten_temporary_copies(fx):
    with fx.activate() as a2a:
        call(fx, a2a)
        tmp = fx.root / "state" / "frozen" / "tmp"
        for name in ("old", "in_use"):
            (tmp / name / "role").mkdir(parents=True)
        two_days_ago = time.time() - 2 * 86400
        os.utime(tmp / "in_use" / "role", (two_days_ago, two_days_ago))     # a copied role folder keeps its old date
        os.utime(tmp / "old", (two_days_ago, two_days_ago))
        fx.run_cli(a2a, ["prune", "--days", "30"])
        assert (tmp / "old").exists()                       # a dry run deletes nothing
        fx.run_cli(a2a, ["prune", "--days", "30", "--yes"])
    assert [p.name for p in tmp.iterdir()] == ["in_use"]


def test_folder_name_is_short_and_the_whole_hash_is_kept(fx):
    with fx.activate() as a2a:
        call(fx, a2a)
    rec = json.loads(records(fx)[0].read_text(encoding="utf-8"))
    assert len(rec["hash"]) == 64 and frozen_dirs(fx) == [rec["hash"][:32]]


def test_old_run_is_verified_with_the_current_role_and_warns(fx):
    pkg = fx.roles_root / "runner"
    with fx.activate() as a2a:
        run = call(fx, a2a)
        make_old(fx, run)
        add_check(pkg, "one")
        (run / "work" / "one").write_text("", encoding="utf-8")
        _, err = fx.run_cli(a2a, ["verify", str(run)])
    assert "沒有凍結的角色" in err
    assert json.loads((run / "verify.json").read_text(encoding="utf-8"))["role"]["from"] == "registered now"
