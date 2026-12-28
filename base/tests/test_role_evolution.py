"""Batch 3: cards that wait for a decision (E-17, E-18), candidate copies (E-19), runs nobody closed (E-20, E-21)."""
import json
import shutil
from datetime import datetime, timedelta
from pathlib import Path

import pytest

RETRO = """---
card: 1
made_new: false
skills_draft: []
validation_draft: []
summary: "did it"
evidence: ""
---
"""


@pytest.fixture
def usual(a2a, tmp_path):
    """The usual workspaces of all roles, inside the test folder. Returns the folder that holds them."""
    root = tmp_path / "scratch"
    cfg = Path(a2a.env["HOME"]) / ".config" / "a2a" / "config.yaml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(f"workspace_fallback: {root.as_posix()}\n", encoding="utf-8")
    return root


def start(a2a, *args, role="intern", ok=True):
    p = a2a.run("call", role, "--no-launch", "--text", "test task", *args, ok=ok)
    return Path(json.loads(p.stdout)["run_dir"]) if p.returncode == 0 else p


def closed(a2a, *args, verdict="accepted", role="intern"):
    run = start(a2a, *args, role=role)
    a2a.deliver(run, RETRO)
    a2a.run("close", run, "--verdict", verdict)
    return run


def cards(a2a, *args):
    return [c["run"] for c in json.loads(a2a.run("cards", "--json", *args).stdout)]


def index(ws, event):
    return [r for r in map(json.loads, (ws / "_index.jsonl").read_text(encoding="utf-8").splitlines()) if r["event"] == event]


def decide(a2a, *runs, version=None, decision="seen", ok=True, role="intern"):
    v = version or a2a.python("import sys; from a2a_lib.store import role_cfg; print(role_cfg(sys.argv[1])['version'])", role).strip()
    p = a2a.run("decide", role, *runs, "--version", v, "--decision", decision, "--reason", "why not", ok=ok)
    return p, (json.loads(p.stdout) if p.stdout.strip() else None)


def test_three_runs_two_decisions(a2a, usual):
    runs = [closed(a2a) for _ in range(3)]
    for r in runs:
        a2a.set_meta(r, closed="2000-01-01T00:00:00+00:00")
    assert sorted(cards(a2a, "intern")) == sorted(r.name for r in runs)
    before = (runs[0] / "meta.json").read_bytes()
    _, out = decide(a2a, f"intern/{runs[0].name}", runs[1], decision="adopted")
    assert out["recorded"] == [runs[0].name, runs[1].name] and out["waiting"] == 1
    assert cards(a2a) == [runs[2].name]
    rows = index(usual / "intern_temp", "decision")
    assert [(r["run"], r["decision"], r["reason"]) for r in rows] == [(r.name, "adopted", "why not") for r in runs[:2]]
    assert rows[0]["commit"] and rows[0]["card"]["card"]["summary"] == "did it" and rows[0]["card"]["files"]
    assert (runs[0] / "meta.json").read_bytes() == before
    rep = json.loads(a2a.run("prune", "--days", "30", "--yes").stdout)
    assert (rep["runs"], rep["kept_card_waiting"]) == ([r.as_posix() for r in runs[:2]], [runs[2].as_posix()])
    assert [r.exists() for r in runs] == [False, False, True]


def test_card_in_another_workspace_is_listed(a2a, usual, tmp_path):
    a, b = closed(a2a), closed(a2a, "--workspace", tmp_path / "elsewhere")
    assert sorted(cards(a2a)) == sorted([a.name, b.name])
    assert cards(a2a, "reporter") == []
    decide(a2a, b.name)
    assert cards(a2a) == [a.name]
    assert index(tmp_path / "elsewhere", "decision")[0]["run"] == b.name


def test_card_outlives_a_run_folder_deleted_by_hand(a2a, usual, tmp_path):
    run = closed(a2a, "--workspace", tmp_path / "elsewhere")
    shutil.rmtree(run)
    a2a.run("prune", "--yes")
    assert cards(a2a) == [run.name]
    assert decide(a2a, run.name)[1]["recorded"] == [run.name]


def test_what_cannot_be_decided_is_skipped(a2a, usual, tmp_path):
    good, still_open, other = closed(a2a), start(a2a), closed(a2a, role="reporter", verdict="rejected")
    trial = closed(a2a, "--candidate", copy_of(a2a, tmp_path))
    p, out = decide(a2a, still_open, trial, other, "nope", good)
    assert out["recorded"] == [good.name] and len(out["skipped"]) == 4
    for words in ("還沒結案", "候選版", "不是角色 intern", "找不到"):
        assert words in p.stderr
    p, out = decide(a2a, still_open, "nope", ok=False)
    assert p.returncode == 1 and out["recorded"] == []
    assert a2a.run("decide", "intern", good, "--version", "1", "--decision", "maybe", ok=False).returncode == 2


def test_run_id_with_a_backslash(a2a, usual):
    a, b = closed(a2a), closed(a2a, role="reporter", verdict="rejected")
    _, out = decide(a2a, f"intern\\{a.name}", f"intern/{a.name}")
    assert out["recorded"] == [a.name]          # the same run, written twice
    p, _ = decide(a2a, f"reporter\\{b.name}", ok=False)
    assert p.returncode == 1 and "不是角色 intern" in p.stderr


def test_version_and_uncommitted_changes_only_warn(a2a, usual):
    run = closed(a2a)
    with (a2a.repo / "roles" / "intern" / "ROLE.md").open("a", encoding="utf-8") as f:
        f.write("\nchanged\n")
    p, out = decide(a2a, run, version="999")
    assert out["recorded"] == [run.name] and out["version"] == 999
    assert "不是 v999" in p.stderr and "還沒 commit" in p.stderr


def test_a_later_decision_replaces_the_first(a2a, usual):
    run = closed(a2a)
    decide(a2a, run, decision="adopted")
    p, out = decide(a2a, run, decision="regression")
    assert out["recorded"] == [run.name] and "先前記為 adopted" in p.stderr
    a2a.run("close", run, "--verdict", "accepted")      # closing again does not ask for a decision again
    assert cards(a2a) == []


def test_backfill_of_older_runs(a2a, usual):
    old, plain, decided, still_open = closed(a2a), closed(a2a), closed(a2a), start(a2a)
    decide(a2a, decided)
    shutil.rmtree(usual / "intern_temp" / "_cards")
    m = a2a.meta(old)
    (old / "card.json").write_text(json.dumps({     # what 5.2.0 to 5.4.0 wrote
        "card_version": 1, "run_id": m["run_id"],
        "facts": {"state": "closed", "verdict": "accepted", "role_version": 3, "role_sha": "abc", "agent": "agy", "model": "neon",
                  "switched_from": [{"agent": "claude", "model": "sonnet", "outcome": "replaced"}],
                  "feedback_rounds": 1, "human_interventions": 0, "verify_ok": True, "closed": m["closed"]},
        "worker": {"new": True, "new_skills": [], "new_checks": [], "summary": "old", "evidence": ["a", "b"]},
        "warnings": [], "absorbed_into": None}), encoding="utf-8")
    (plain / "card.json").unlink()                  # from before cards
    code = "import json, sys; from a2a_lib.card import read_card; print(json.dumps(read_card(sys.argv[1])))"
    card = json.loads(a2a.python(code, old))
    assert (card["card"]["summary"], card["card"]["evidence"], card["verify"]["ok"]) == ("old", "a、b", True)
    assert [x["model"] for x in card["attempts"]] == ["sonnet", "neon"]
    assert cards(a2a) == []
    out = json.loads(a2a.run("cards", "intern", "--backfill", "--json").stdout)
    assert sorted(c["run"] for c in out) == sorted([old.name, plain.name]) and all(c["backfilled"] for c in out)
    assert {c["run"]: c["verify"]["ok"] for c in out} == {old.name: True, plain.name: None}
    assert len(cards(a2a, "--backfill")) == 2       # nothing left to fill


# ---------------------------------------------------------------- candidate
def copy_of(a2a, tmp_path, role="intern"):
    dest = tmp_path / f"{role}_copy"
    if not dest.exists():
        shutil.copytree(a2a.repo / "roles" / role, dest)
    return dest


def test_candidate_uses_the_copy_and_leaves_the_role_alone(a2a, usual, tmp_path):
    copy = copy_of(a2a, tmp_path)
    (copy / "tools").mkdir(exist_ok=True)
    (copy / "tools" / "strict.py").write_text("import sys; print('strict'); sys.exit(1)", encoding="utf-8")
    with (copy / "role.yaml").open("a", encoding="utf-8") as f:
        f.write("\nverify: [tools/strict.py]\n")
    run = start(a2a, "--candidate", copy)
    assert run.parent == usual / "enhance_intern_temp"
    assert a2a.meta(run)["candidate"] == copy.as_posix()
    a2a.deliver(run, RETRO)
    p = a2a.run("close", run, "--verdict", "accepted", ok=False)
    assert p.returncode == 2 and "strict.py" in p.stderr
    a2a.run("close", run, "--verdict", "rejected")
    assert json.loads((run / "card.json").read_text(encoding="utf-8"))["candidate"] == copy.as_posix()
    assert cards(a2a) == [] and cards(a2a, "--backfill") == []
    assert not (usual / "intern_temp").exists()
    assert a2a.git("status", "--porcelain", "roles").strip() == ""
    assert run.name in a2a.run("history", "intern", "--candidate").stdout


def test_candidate_in_a_named_workspace_stays_out_of_history(a2a, usual, tmp_path):
    normal = closed(a2a)
    p = start(a2a, "--candidate", copy_of(a2a, tmp_path), "--workspace", usual / "intern_temp", ok=False)
    assert p.returncode == 2
    with (usual / "intern_temp" / "_index.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"event": "start", "run": "trial", "agent": "claude", "candidate": "x"}) + "\n")
    out = a2a.run("history", "intern").stdout
    assert normal.name in out and "trial" not in out


def test_candidate_never_becomes_a_case_of_the_role(a2a, usual, tmp_path):
    run = start(a2a, "--candidate", copy_of(a2a, tmp_path))
    a2a.deliver(run, RETRO)
    p = a2a.run("close", run, "--verdict", "accepted", "--save-eval")
    assert "candidate" in p.stderr
    assert a2a.run("save-eval", run, ok=False).returncode == 2
    assert a2a.git("status", "--porcelain", "roles").strip() == ""


def test_candidate_is_refused(a2a, usual, tmp_path):
    copy, parent = copy_of(a2a, tmp_path), start(a2a)
    for args in (["--candidate", tmp_path / "nothing"], ["--candidate", a2a.repo / "roles" / "intern"],
                 ["--candidate", copy_of(a2a, tmp_path, "reporter")], ["--candidate", copy, "--from-run", parent]):
        assert start(a2a, *args, ok=False).returncode == 2, args


def test_candidate_assets(a2a, usual, tmp_path):
    """A read-only asset the copy lacks comes from the registered role; a writable one must be in the copy."""
    pkg = a2a.repo / "roles" / "intern"
    (pkg / "assets").mkdir(exist_ok=True)
    (pkg / "assets" / "ref.txt").write_text("x", encoding="utf-8")
    (pkg / "assets" / "db.txt").write_text("x", encoding="utf-8")
    copy = copy_of(a2a, tmp_path)
    shutil.rmtree(copy / "assets")
    code = ("import json, sys; from a2a_lib.store import run_assets; "
            "print(json.dumps({n: a['path'] for n, a in run_assets(json.loads(sys.argv[1]), 'intern', sys.argv[2]).items()}))")
    rc = {"name": "intern", "assets": {"ref": "assets/ref.txt", "db": {"path": "assets/db.txt", "write": True}}}
    # the registered role is read through the same role.yaml text here
    paths = json.loads(a2a.python(code, json.dumps(rc), copy))
    assert paths == {"ref": (pkg / "assets/ref.txt").as_posix(), "db": (copy / "assets/db.txt").as_posix()}


def test_workers_may_not_write_to_the_copy_while_it_is_tried(a2a, usual, tmp_path):
    copy = copy_of(a2a, tmp_path)
    code = "from a2a_lib.adapters import pkg_deny_paths; print('\\n'.join(p.as_posix() for p in pkg_deny_paths()[0]))"
    folder = copy.as_posix()
    assert folder not in a2a.python(code).splitlines()
    run = start(a2a, "--candidate", copy)
    assert folder in a2a.python(code).splitlines()
    a2a.run("close", run, "--verdict", "abandoned")
    assert folder not in a2a.python(code).splitlines()


# ---------------------------------------------------------------- finished but not closed
def unclosed(a2a, *args):
    return [r["run_id"].split("/")[1] for r in json.loads(a2a.run("unclosed", "--json", *args).stdout)]


def hours_ago(h):
    return (datetime.now().astimezone() - timedelta(hours=h)).isoformat(timespec="seconds")


def test_unclosed(a2a, usual):
    run = start(a2a)
    assert unclosed(a2a) == []
    a2a.deliver(run, RETRO)
    assert unclosed(a2a) == [run.name] == unclosed(a2a, "intern")
    assert unclosed(a2a, "reporter") == [] == unclosed(a2a, "--hours", "3")
    a2a.set_meta(run, status_since=hours_ago(4))
    assert unclosed(a2a, "--hours", "3") == [run.name]
    a2a.run("close", run, "--verdict", "accepted")
    assert unclosed(a2a) == []
    stuck = [start(a2a) for _ in range(2)]
    for r, status in zip(stuck, ("failed", "stalled")):
        a2a.set_meta(r, status=status)
    assert sorted(unclosed(a2a)) == sorted(r.name for r in stuck)


def reminders(run):
    text = (run / "messages.jsonl").read_text(encoding="utf-8") if (run / "messages.jsonl").is_file() else ""
    return [m for m in (run / "msgs").glob("*alert*") if "unclosed" in m.read_text(encoding="utf-8")], text


def test_reminded_once(a2a, usual):
    run, fresh, old = start(a2a), start(a2a), start(a2a)
    for r in (run, fresh, old):
        a2a.deliver(r, RETRO)
    a2a.set_meta(run, status_since=hours_ago(25))
    a2a.set_meta(fresh, status_since=hours_ago(23))
    a2a.set_meta(old, status_since=None, updated=hours_ago(500))    # from before 5.6.0
    assert "not closed" in a2a.run("watch", "--once").stdout
    assert "not closed" not in a2a.run("watch", "--once").stdout
    assert [len(reminders(r)[0]) for r in (run, fresh, old)] == [1, 0, 0]


def test_reminder_can_be_turned_off(a2a, usual):
    cfg = Path(a2a.env["HOME"]) / ".config" / "a2a" / "config.yaml"
    with cfg.open("a", encoding="utf-8") as f:
        f.write("watch: {unclosed_alert_h: 0}\n")
    run = start(a2a)
    a2a.deliver(run, RETRO)
    a2a.set_meta(run, status_since=hours_ago(25))
    a2a.run("watch", "--once")
    assert reminders(run)[0] == []
