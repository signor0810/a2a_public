"""Locks in the current behaviour of a run's life cycle and of role package copies."""


def files_in(root):
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


def test_call_reply_close_accepted(a2a):
    run = a2a.call()
    a2a.deliver(run)
    a2a.run("close", run, "--verdict", "accepted")

    m = a2a.meta(run)
    assert (m["status"], m["verdict"]) == ("closed", "accepted")
    rows = a2a.ws_index()
    assert [r["event"] for r in rows] == ["start", "close"]
    assert {r["run"] for r in rows} == {run.name}
    assert rows[1]["verdict"] == "accepted"


def test_result_without_retro_is_refused(a2a):
    run = a2a.call()
    p = a2a.run("reply", "--run", run, "--type", "result", "--text", "done", ok=False)

    assert p.returncode == 2
    assert "retro.md" in p.stderr
    assert a2a.meta(run)["status"] == "pending_launch"
    assert not (run / "result.md").exists()


def test_delivered_but_not_closed_stays_done(a2a):
    run = a2a.call()
    a2a.deliver(run)

    m = a2a.meta(run)
    assert (m["status"], m["verdict"]) == ("done", None)
    assert [r["event"] for r in a2a.ws_index()] == ["start"]


def test_max_depth_is_enforced(a2a):
    run = a2a.call()
    for _ in range(2):                          # max_depth is 3 in a2a.config.yaml
        run = a2a.call("intern", "--from-run", run)
    assert a2a.meta(run)["depth"] == 3

    p = a2a.call("intern", "--from-run", run, ok=False)
    assert p.returncode == 2
    assert "depth limit 3" in p.stderr
    assert a2a.meta(run)["children"] == []


def test_snapshot_leaves_out_improve_folder(a2a, tmp_path):
    pkg = a2a.repo / "roles" / "intern"
    expected = {f for f in files_in(pkg) if not f.startswith("evals/")} - {"DEV.md", "DEV_PENDING.md"}
    scratch = pkg / "_improve" / "scratch" / "x.md"
    scratch.parent.mkdir(parents=True)
    scratch.write_text("draft", encoding="utf-8")
    assert a2a.git("status", "--short") == ""

    # Called directly: `call --no-launch` never takes a snapshot.
    a2a.python("import sys; from pathlib import Path; from a2a_lib.protocol import snapshot; "
               "snapshot('intern', Path(sys.argv[1]))", tmp_path / "snap")
    assert files_in(tmp_path / "snap") == expected | {".a2a_snapshot.json"}


def test_new_role_leaves_out_improve_folder(a2a):
    scratch = a2a.repo / "roles" / "intern" / "_improve" / "x.md"
    scratch.parent.mkdir()
    scratch.write_text("draft", encoding="utf-8")

    a2a.run("new-role", "demo")
    new = a2a.repo / "roles" / "demo"
    assert (new / "role.yaml").exists()
    assert not (new / "_improve").exists()


def test_watch_when_the_pane_is_gone(a2a, fake_herdr):
    """Undelivered work becomes stalled; delivered work is left at `done` without a verdict."""
    undelivered, delivered = a2a.call(), a2a.call()
    a2a.deliver(delivered)
    a2a.set_meta(undelivered, status="working", agent="w-1", pane="p:1")
    a2a.set_meta(delivered, agent="w-2", pane="p:2")

    fake_herdr.set(unreachable=True)            # no answer is not the same as "gone"
    a2a.run("watch", "--once")
    assert a2a.meta(undelivered)["status"] == "working"

    fake_herdr.set(panes=["p:1", "p:2"], agents={
        "w-1": {"pane_id": "p:1", "agent_status": "working"},
        "w-2": {"pane_id": "p:2", "agent_status": "idle"},
    })
    a2a.run("watch", "--once")
    assert a2a.meta(undelivered)["status"] == "working"

    fake_herdr.set()
    a2a.run("watch", "--once")
    assert a2a.meta(undelivered)["status"] == "stalled"
    m = a2a.meta(delivered)
    assert (m["status"], m["verdict"]) == ("done", None)


def test_worker_rules_cover_exit_codes_and_long_waits(a2a):
    """Both rules are in BASE_AGENT.md, which BOOT.md lists first, and the command in it is accepted."""
    rules = (a2a.repo / "base" / "BASE_AGENT.md").read_text(encoding="utf-8")
    assert 'echo "exit=$?"' in rules and "$LASTEXITCODE" in rules
    assert "a2a notify --project <專案資料夾> --source <工作名稱> --text" in rules
    p = a2a.run("notify", "--project", a2a.repo, "--source", "training job", "--text", "failed, see log")
    assert "training-job" in p.stdout
