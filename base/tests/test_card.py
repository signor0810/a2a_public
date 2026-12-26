"""Every closed run gets a card.json; a missing or wrong retro header is a warning, never a failed close."""
import json

import pytest

GOOD = """---
new: true
new_skills: [foo]
new_checks: []
summary: "added foo"
evidence: [work/compare.md]
---
## what
"""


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
    assert card == {
        "card_version": 1,
        "run_id": m["run_id"],
        "facts": {
            "state": "closed", "verdict": "accepted", "role_version": 8, "role_sha": "abc",
            "agent": None, "model": None, "switched_from": [],
            "feedback_rounds": 0, "human_interventions": 0, "verify_ok": None,
            "created": m["created"], "closed": m["closed"],
        },
        "worker": {"new": True, "new_skills": ["foo"], "new_checks": [], "summary": "added foo",
                   "evidence": ["work/compare.md"]},
        "warnings": [],
        "absorbed_into": None,
    }
    row = a2a.ws_index()[-1]                    # still there after `a2a prune` deletes the run folder
    assert (row["event"], row["worker"], row["warnings"]) == ("close", card["worker"], [])


@pytest.mark.parametrize("retro", ["# retro\n", "# title first\n" + GOOD, "---\nother: 1\n---\n"])
def test_retro_without_the_header_still_closes(a2a, retro):
    card, _ = close(a2a, delivered(a2a, retro, skill=None))
    assert card["worker"] is None
    assert len(card["warnings"]) == 1 and "五欄" in card["warnings"][0]


def test_unlisted_draft_is_reported_even_without_a_header(a2a):
    card, _ = close(a2a, delivered(a2a, "# retro\n"))
    assert card["worker"] is None and len(card["warnings"]) == 2


@pytest.mark.parametrize("kw, words", [
    ({"skill": None}, "SKILL.md 不存在"),
    ({"retro": GOOD.replace("[foo]", "[]")}, "但五欄沒寫"),
    ({"evidence": False}, "work/compare.md"),
    ({"retro": GOOD.replace("[foo]", "[foo")}, "格式壞掉"),
    ({"retro": GOOD.replace("work/compare.md", "../../outside.md")}, "outside.md"),
    ({"retro": GOOD.replace("new: true", "new: maybe")}, "true 或 false"),
    ({"retro": GOOD.replace('summary: "added foo"\n', "")}, "缺欄位"),
])
def test_mismatch_is_a_warning(a2a, kw, words):
    card, _ = close(a2a, delivered(a2a, **kw))
    assert any(words in w for w in card["warnings"]), card["warnings"]
    assert a2a.ws_index()[-1]["warnings"] == card["warnings"]


def test_takeover_by_another_model(a2a):
    """The card names the last model and says which ones worked on the run before it."""
    code = ("import json, sys; from a2a_lib.card import build_card; "
            "print(json.dumps(build_card(sys.argv[1], json.loads(sys.argv[2]))['facts']))")
    run = delivered(a2a)
    first = {"agent": "claude", "model": "sonnet", "outcome": "replaced (stalled)"}
    last = {"agent": "agy", "model": "neon", "outcome": "completed"}
    facts = json.loads(a2a.python(code, run, json.dumps({"run_id": "r", "attempts": [first, last]})))
    assert (facts["agent"], facts["model"], facts["switched_from"]) == ("agy", "neon", [first])
    again = json.loads(a2a.python(code, run, json.dumps({"run_id": "r", "attempts": [last, last]})))
    assert again["switched_from"] == []         # restarted, not switched


def test_verify_result(a2a):
    pkg = a2a.repo / "roles" / "intern"
    (pkg / "tools").mkdir(exist_ok=True)
    (pkg / "tools" / "ok.py").write_text("", encoding="utf-8")
    with (pkg / "role.yaml").open("a", encoding="utf-8") as f:
        f.write("\nverify: [tools/ok.py]\n")
    assert close(a2a, delivered(a2a))[0]["facts"]["verify_ok"] is True
    skipped = delivered(a2a)
    a2a.set_meta(skipped, verify={"ok": True})
    assert close(a2a, skipped, "--no-verify")[0]["facts"]["verify_ok"] is None


def test_absorbed_into_survives_a_second_close_only(a2a):
    run = delivered(a2a)
    (run / "card.json").write_text('{"absorbed_into": 9}', encoding="utf-8")     # not the engine's
    card, _ = close(a2a, run)
    assert card["absorbed_into"] is None
    card["absorbed_into"] = 8
    (run / "card.json").write_text(json.dumps(card), encoding="utf-8")
    assert close(a2a, run)[0]["absorbed_into"] == 8


def test_card_that_cannot_be_written(a2a):
    run = delivered(a2a)
    (run / "card.json").mkdir()                 # a folder in the way
    card, _ = close(a2a, run)
    assert card is None
    assert "run 卡寫入失敗" in (run / "journal.md").read_text(encoding="utf-8")
    assert a2a.ws_index()[-1]["worker"]["new"] is True
