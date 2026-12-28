"""Every closed run gets a card.json; a missing or wrong retro header is a warning, never a failed close."""
import json

import pytest

GOOD = """---
card: 1
made_new: true
skills_draft: [foo]
validation_draft: []
summary: "added foo"
evidence: "work/compare.md: 3 of 3 cases right"
---
## what
"""
OLD = """---
new: true
new_skills: [foo]
new_checks: []
summary: "added foo"
evidence: [work/compare.md]
---
## what
"""                         # the header workers wrote before 5.6.0


def close(a2a, run, *args):
    p = a2a.run("close", run, "--verdict", "accepted", *args)
    assert a2a.meta(run)["status"] == "closed"
    f = run / "card.json"
    return (json.loads(f.read_text(encoding="utf-8")) if f.is_file() else None), p


def add_skill(run, name="foo"):
    d = run / "skills_draft" / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("x", encoding="utf-8")


def delivered(a2a, retro=GOOD, skill="foo", evidence=True):
    run = a2a.call()
    if skill:
        add_skill(run, skill)
    if evidence:
        (run / "work").mkdir(exist_ok=True)
        (run / "work" / "compare.md").write_text("x", encoding="utf-8")
    a2a.deliver(run, retro)
    return run


def test_complete_header(a2a):
    run = delivered(a2a)
    a2a.set_meta(run, role_version=8, role_sha="abc", attempts=[])
    card, _ = close(a2a, run)
    m = a2a.meta(run)
    record = {
        "run": run.name, "closed": m["closed"], "verdict": "accepted", "duration_s": m["duration_s"],
        "feedback_rounds": 0, "human_interventions": 0, "autonomous_decisions": 0, "violations": 0,
        "role_version": 8, "role_sha": "abc", "usage": None, "drafts": ["foo"], "warnings": [], "attempts": [],
        "verify": {"ok": None, "verify_sha": None, "ts": None},
    }
    worker = {"card": 1, "made_new": True, "skills_draft": ["foo"], "validation_draft": [], "summary": "added foo",
              "evidence": "work/compare.md: 3 of 3 cases right"}
    assert card == {
        "card_version": 2, "role": "intern", "path": run.as_posix(), **record,
        "files": ["task.md", "result.md", "retro.md", "journal.md", "progress.md", "todo.md", "skills_draft/foo/SKILL.md"], "card": worker,
    }
    assert json.loads((a2a.ws / "_cards" / f"{run.name}.json").read_text(encoding="utf-8")) == card
    # still there after `a2a prune` deletes the run folder
    assert a2a.ws_index()[-1] == {"event": "close", **record, "card": worker}


def test_header_from_before_5_6_0(a2a):
    card, _ = close(a2a, delivered(a2a, OLD))
    assert card["warnings"] == []
    assert card["card"] == {"card": 1, "made_new": True, "skills_draft": ["foo"], "validation_draft": [],
                            "summary": "added foo", "evidence": "work/compare.md"}


@pytest.mark.parametrize("retro", ["# retro\n", "# title first\n" + GOOD, "---\nother: 1\n---\n"])
def test_retro_without_the_header_still_closes(a2a, retro):
    card, _ = close(a2a, delivered(a2a, retro, skill=None))
    assert card["card"] is None
    assert len(card["warnings"]) == 1 and "小卡" in card["warnings"][0]


def test_unlisted_draft_is_reported_even_without_a_header(a2a):
    card, _ = close(a2a, delivered(a2a, "# retro\n"))
    assert card["card"] is None and len(card["warnings"]) == 2


@pytest.mark.parametrize("kw, words", [
    ({"skill": None}, "SKILL.md 不存在"),
    ({"retro": GOOD.replace("[foo]", "[]")}, "但小卡沒寫"),
    ({"retro": OLD, "evidence": False}, "work/compare.md"),
    ({"retro": GOOD.replace("[foo]", "[foo")}, "格式壞掉"),
    ({"retro": OLD.replace("work/compare.md", "../../outside.md")}, "outside.md"),
    ({"retro": GOOD.replace("made_new: true", "made_new: maybe")}, "true 或 false"),
    ({"retro": GOOD.replace('summary: "added foo"\n', "")}, "缺欄位"),
    ({"retro": GOOD.replace("card: 1", "card: 7")}, "card 要寫 1"),
])
def test_mismatch_is_a_warning(a2a, kw, words):
    card, _ = close(a2a, delivered(a2a, **kw))
    assert any(words in w for w in card["warnings"]), card["warnings"]
    assert a2a.ws_index()[-1]["warnings"] == card["warnings"]


def test_every_attempt_is_on_the_card(a2a):
    """Which model did the work must be readable, also when none was asked for by name."""
    code = ("import json, sys; from a2a_lib.card import closing_record; "
            "print(json.dumps(closing_record(sys.argv[1], json.loads(sys.argv[2]))['attempts']))")
    run = delivered(a2a)
    meta = {"role": "intern", "attempts": [
        {"n": 1, "agent": "claude", "model": "sonnet", "outcome": "replaced (stalled)", "session_id": "s1"},
        {"n": 2, "agent": "agy", "model": None, "outcome": "completed", "session_id": "s2"}],
        "usage": {"total": {}, "attempts": [{"n": 1}, {"n": 2, "models": ["neon"]}]}}
    first, last = json.loads(a2a.python(code, run, json.dumps(meta)))
    assert (first["model"], first["models_used"], first["outcome"]) == ("sonnet", [], "replaced (stalled)")
    assert (last["agent"], last["model"], last["models_used"]) == ("agy", None, ["neon"])


def test_verify_result(a2a):
    pkg = a2a.repo / "roles" / "intern"
    (pkg / "tools").mkdir(exist_ok=True)
    (pkg / "tools" / "ok.py").write_text("", encoding="utf-8")
    with (pkg / "role.yaml").open("a", encoding="utf-8") as f:
        f.write("\nverify: [tools/ok.py]\n")
    v = close(a2a, delivered(a2a))[0]["verify"]
    assert v["ok"] is True and len(v["verify_sha"]) == 12 and v["ts"]
    skipped = delivered(a2a)
    a2a.set_meta(skipped, verify={"ok": True})
    assert close(a2a, skipped, "--no-verify")[0]["verify"]["ok"] is None


@pytest.mark.parametrize("lines, n", [
    ([], 0),
    (["- [自主決定] kept the old name", "- 2026-12-28T10:00:00+08:00 [自主決定] skipped the second table"], 2),
    (["the rule says to write `[自主決定]` here"], 0),
])
def test_autonomous_decisions_are_counted(a2a, lines, n):
    run = delivered(a2a)
    with (run / "journal.md").open("a", encoding="utf-8") as f:
        f.write("\n".join(["", *lines, ""]))
    if n:
        a2a.run("note", "[自主決定] picked CSV", "--run", run)
        n += 1
    assert close(a2a, run)[0]["autonomous_decisions"] == n
    assert a2a.ws_index()[-1]["autonomous_decisions"] == n


def test_card_that_cannot_be_written(a2a):
    run = delivered(a2a)
    (run / "card.json").mkdir()                 # a folder in the way
    card, _ = close(a2a, run)
    assert card is None
    assert "run 卡寫入失敗" in (run / "journal.md").read_text(encoding="utf-8")
    assert a2a.ws_index()[-1]["card"]["made_new"] is True
    assert (a2a.ws / "_cards" / f"{run.name}.json").is_file()
