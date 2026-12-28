"""Batch 4: a flatter tree (E-22), the engine folder (E-23), notes of a run (E-24), project files (E-25)."""
import json
import shutil
from pathlib import Path

import pytest
import yaml

RETRO = """---
card: 1
made_new: {new}
skills_draft: []
validation_draft: [{checks}]
summary: "did it"
evidence: ""
---
"""


# ---------------------------------------------------------------- E-22
def chain(a2a, *budget):
    """(first run, second run, the refused or accepted third call)"""
    args = [x for b in budget for x in ("--budget", b)]
    one = a2a.call("intern", *args)
    two = a2a.call("intern", "--from-run", one)
    return one, two, a2a.call("intern", "--from-run", two, ok=False)


def test_tree_opened_flatter_than_the_global_limit(a2a):
    one, two, third = chain(a2a, "max_depth=2")
    assert third.returncode == 2 and "depth limit 2" in third.stderr
    assert a2a.meta(two)["depth"] == 2 and "budget" not in a2a.meta(two)
    assert "max_depth=2" in json.loads(a2a.run("budget", two).stdout)["summary"]
    a2a.run("budget", two, "--set", "max_depth=3")      # a person may give it back, up to the global limit
    assert isinstance(a2a.call("intern", "--from-run", two, ok=False), Path)
    assert a2a.run("budget", two, "--set", "max_depth=4", ok=False).returncode == 2


def test_without_it_the_global_limit_holds(a2a):
    third = chain(a2a)[2]
    assert isinstance(third, Path)
    assert "depth limit 3" in a2a.call("intern", "--from-run", third, ok=False).stderr


@pytest.mark.parametrize("n", ["5", "0", "x"])
def test_depth_that_is_refused(a2a, n):
    p = a2a.call("intern", "--budget", f"max_depth={n}", ok=False)
    assert p.returncode == 2 and "max_depth" in p.stderr
    assert not a2a.ws.exists()


# ---------------------------------------------------------------- E-23
DENY = ("import sys; from pathlib import Path; from a2a_lib.adapters import pkg_deny_paths; "
        "print('\\n'.join(p.as_posix() for p in pkg_deny_paths(cwd=Path(sys.argv[1]))[int(sys.argv[2])]))")


def denied(a2a, cwd, shell=0):
    return [Path(x) for x in a2a.python(DENY, cwd, str(shell)).splitlines()]


def covers(rules, p):
    return any(r == p or r in p.parents for r in rules)


def test_engine_folder_is_read_only_for_edit_tools(a2a):
    base, run = a2a.repo / "base", a2a.ws / "run1"
    rules = denied(a2a, run)
    assert covers(rules, base / "a2a.config.yaml") and covers(rules, base / "new.py")
    assert not covers(rules, run / "work" / "x")
    assert not covers(denied(a2a, run, shell=1), base / "bin" / "a2a.py")       # it must be able to run a2a


def test_a_workspace_inside_the_engine_folder_stays_writable(a2a):
    base = a2a.repo / "base"
    run = base / "scratch" / "intern_temp" / "run1"
    run.mkdir(parents=True)
    (base / "scratch" / "other").mkdir()
    rules = denied(a2a, run)
    assert not covers(rules, run / "work" / "x")
    for p in (base / "a2a.config.yaml", base / "bin" / "a2a.py", base / "scratch" / "other" / "x"):
        assert covers(rules, p), p


def test_a_workspace_around_the_engine_folder_does_not_open_it(a2a):
    assert covers(denied(a2a, a2a.repo.parent / "run1"), a2a.repo / "base" / "a2a.config.yaml")


def test_new_files_in_the_roles_folder_are_covered(a2a):
    roles = a2a.repo / "roles"
    rules = denied(a2a, a2a.ws / "run1")
    for p in ("intern/HACK.md", "intern/assets/new", "new_role/role.yaml"):
        assert covers(rules, roles / p), p
    assert not covers(denied(a2a, a2a.ws / "run1", shell=1), roles / "intern" / "assets" / "tool.py")


def test_a_writable_asset_opens_only_itself(a2a):
    pkg = a2a.repo / "roles" / "intern"
    (pkg / "assets").mkdir(exist_ok=True)
    for n in ("db.txt", "ref.txt"):
        (pkg / "assets" / n).write_text("x", encoding="utf-8")
    (a2a.repo / "roles" / "other").mkdir()
    code = ("import sys; from a2a_lib.adapters import pkg_deny_paths; "
            "print('\\n'.join(p.as_posix() for p in pkg_deny_paths([sys.argv[1]])[0]))")
    rules = [Path(x) for x in a2a.python(code, pkg / "assets" / "db.txt").splitlines()]
    assert not covers(rules, pkg / "assets" / "db.txt")
    for p in (pkg / "assets" / "ref.txt", pkg / "ROLE.md", a2a.repo / "roles" / "other" / "new.md"):
        assert covers(rules, p), p


@pytest.mark.parametrize("agent, file, rule", [
    ("claude", ".a2a/claude_settings.json", "Edit("),
    ("agy", ".a2a/agy_settings.json", "write_file("),
    ("opencode", "opencode.json", '"resource": "'),
])
def test_rule_reaches_the_agent(a2a, tmp_path, agent, file, rule):
    run = tmp_path / "run"
    run.mkdir()
    a2a.python("import sys; from pathlib import Path; from a2a_lib.adapters import get_adapter; from a2a_lib.store import role_pkg; "
               "get_adapter(sys.argv[1]).prepare_workspace(Path(sys.argv[2]), role_pkg('intern'), {}, {}, {}, 'auto', model='m', env={})",
               agent, run)
    text = (run / file).read_text(encoding="utf-8")
    base = (a2a.repo / "base").as_posix().split(":", 1)[-1]
    assert any(rule in line and f"{base}/**" in line for line in text.splitlines()), text


# ---------------------------------------------------------------- E-24
def card_of(a2a, run, new="false", checks=""):
    a2a.deliver(run, RETRO.format(new=new, checks=checks))
    a2a.run("close", run, "--verdict", "accepted")
    return json.loads((run / "card.json").read_text(encoding="utf-8"))


def test_a_run_starts_with_its_notes_and_untouched_ones_are_no_problem(a2a):
    run = a2a.call()
    assert (run / "validation_draft").is_dir() and (run / "progress.md").is_file() and (run / "todo.md").is_file()
    card = card_of(a2a, run)
    assert card["warnings"] == [] and {"progress.md", "todo.md"} <= set(card["files"])


@pytest.mark.parametrize("record, n", [(None, 1), ("  \n", 1), ("good input: ok; bad input: refused", 0)])
def test_check_without_a_test_record(a2a, record, n):
    run = a2a.call()
    d = run / "validation_draft" / "totals"
    d.mkdir()
    (d / "check.py").write_text("x", encoding="utf-8")
    if record is not None:
        (d / "TEST.md").write_text(record, encoding="utf-8")
    card = card_of(a2a, run, "true", "totals")
    assert a2a.meta(run)["verdict"] == "accepted"
    assert len(card["warnings"]) == n and all("測試紀錄" in w for w in card["warnings"])
    assert "validation_draft/totals/check.py" in card["files"]


def test_notes_that_do_not_match_the_card(a2a):
    run = a2a.call()
    (run / "validation_draft" / "unlisted").mkdir()
    (run / "validation_draft" / "unlisted" / "TEST.md").write_text("ok", encoding="utf-8")
    with (run / "todo.md").open("a", encoding="utf-8") as f:
        f.write("- [x] one\n- [ ] two\n  - [ ] three\n")
    w = card_of(a2a, run, "true", "missing")["warnings"]
    assert len(w) == 3
    for words in ("missing/ 不存在", "有 unlisted", "2 件沒勾"):
        assert any(words in x for x in w), w


def test_run_from_before_5_7_0_has_nothing_to_complain_about(a2a):
    run = a2a.call()
    shutil.rmtree(run / "validation_draft")
    (run / "todo.md").unlink()
    (run / "progress.md").unlink()
    assert card_of(a2a, run)["warnings"] == []


# ---------------------------------------------------------------- E-25
MINE = {"theme": "dark", "permissions": [{"action": "shell", "resource": "ls *", "effect": "allow"}]}


@pytest.fixture
def proj(tmp_path):
    d = tmp_path / "proj"
    d.mkdir()
    return d


def init(a2a, proj, *args, ok=True):
    return a2a.run("team", "init", "--roles", "intern", "--dir", proj, *args, ok=ok)


def tree(proj):
    return {p.relative_to(proj).as_posix(): p.read_text(encoding="utf-8") for p in proj.rglob("*") if p.is_file()}


def test_remove_leaves_an_empty_project_empty(a2a, proj):
    init(a2a, proj)
    assert (proj / "A2A.md").is_file() and (proj / ".claude/commands/a2a.md").is_file()
    a2a.run("team", "remove", "--dir", proj)
    assert list(proj.iterdir()) == []


def test_what_the_person_added_to_the_same_file_stays(a2a, proj):
    f = proj / "opencode.json"
    f.write_text(json.dumps(MINE), encoding="utf-8")
    (proj / ".claude" / "commands").mkdir(parents=True)
    (proj / ".claude" / "commands" / "mine.md").write_text("mine", encoding="utf-8")
    init(a2a, proj)
    now = json.loads(f.read_text(encoding="utf-8"))
    assert len(now["permissions"]) == 2
    now["later"] = 1                                # added after a2a was installed
    now["permissions"].append({"action": "shell", "resource": "git *", "effect": "allow"})
    f.write_text(json.dumps(now), encoding="utf-8")
    a2a.run("team", "remove", "--dir", proj)
    left = json.loads(f.read_text(encoding="utf-8"))
    assert left["theme"] == "dark" and left["later"] == 1
    assert [x["resource"] for x in left["permissions"]] == ["ls *", "git *"]
    assert sorted(tree(proj)) == [".claude/commands/mine.md", "opencode.json"]


def test_an_entry_the_person_already_had_is_not_a2as_to_remove(a2a, proj):
    init(a2a, proj)
    text = (proj / "opencode.json").read_text(encoding="utf-8")
    a2a.run("team", "remove", "--dir", proj)
    (proj / "opencode.json").write_text(text, encoding="utf-8")     # now it is the person's own
    init(a2a, proj)
    a2a.run("team", "remove", "--dir", proj)
    assert json.loads((proj / "opencode.json").read_text(encoding="utf-8")) == json.loads(text)


def test_files_from_before_come_back(a2a, proj):
    (proj / "A2A.md").write_text("my own notes\n", encoding="utf-8")
    init(a2a, proj)
    a2a.run("team", "check", "--write-guide", "--dir", proj)        # written twice, still the same original
    init(a2a, proj, "--force")
    a2a.run("team", "remove", "--dir", proj)
    assert tree(proj) == {"A2A.md": "my own notes\n"}


def test_an_edited_file_is_kept_and_named(a2a, proj):
    init(a2a, proj)
    with (proj / "a2a_team.yaml").open("a", encoding="utf-8") as f:
        f.write("# my note\n")
    p = a2a.run("team", "remove", "--dir", proj)
    assert list(tree(proj)) == ["a2a_team.yaml"] and "a2a_team.yaml 之後被改過" in p.stdout


def test_writing_again_adds_nothing_twice(a2a, proj):
    init(a2a, proj)
    before = tree(proj)
    a2a.run("team", "check", "--write-guide", "--dir", proj)
    assert tree(proj) == before


def test_refused_while_a_run_is_open(a2a, proj):
    init(a2a, proj)
    a2a.env["A2A_TEAM"] = str(proj / "a2a_team.yaml")
    run = a2a.call()
    before = tree(proj)
    for args in (["remove"], ["init", "--roles", "intern", "--force"]):
        p = a2a.run("team", *args, "--dir", proj, ok=False)
        assert p.returncode == 2 and run.name in p.stderr
    assert tree(proj) == before
    a2a.run("close", run, "--verdict", "abandoned")
    a2a.run("team", "remove", "--dir", proj)
    assert list(proj.iterdir()) == []


def test_project_installed_before_5_7_0(a2a, proj):
    init(a2a, proj)
    (proj / ".a2a" / "project_files.json").unlink()
    before = tree(proj)
    p = a2a.run("team", "remove", "--dir", proj, ok=False)
    assert p.returncode == 2 and "--write-guide" in p.stderr and tree(proj) == before


def test_record_that_points_outside_is_ignored(a2a, proj, tmp_path):
    victim = tmp_path / "victim.txt"
    victim.write_text("x", encoding="utf-8")
    init(a2a, proj)
    f = proj / ".a2a" / "project_files.json"
    rec = json.loads(f.read_text(encoding="utf-8"))
    rec["files"]["../victim.txt"] = {"sha": "2d711642b726b04401627ca9fbac32f5c8530fb1903cc4db02258717921a4881", "before": None}
    f.write_text(json.dumps(rec), encoding="utf-8")
    assert a2a.run("team", "remove", "--dir", proj, ok=False).returncode == 2
    assert victim.is_file()


# ---------------------------------------------------------------- only coach may change a role package
EDITS = ("import sys; from pathlib import Path; from a2a_lib import frozen; from a2a_lib.adapters import pkg_deny_paths; "
         "e = frozen.edits_of(Path(sys.argv[1])); w, s = pkg_deny_paths(cwd=Path(sys.argv[1]), edits=e); "
         "print('\\n'.join(['w ' + p.as_posix() for p in w] + ['s ' + p.as_posix() for p in s]))")


def rules_of(a2a, run):
    lines = a2a.python(EDITS, run).splitlines()
    return [[Path(x[2:]) for x in lines if x[0] == k] for k in "ws"]


def test_coach_may_change_the_named_role_only(a2a):
    run = a2a.call("coach", "--var", "edit_role=reporter")
    roles = a2a.repo / "roles"
    write, shell = rules_of(a2a, run)
    for p in ("ROLE.md", "role.yaml", "skills/new/SKILL.md"):
        assert not covers(write, roles / "reporter" / p), p
        assert not covers(shell, roles / "reporter" / p), p
    for p in ("reporter/assets/db", "intern/ROLE.md", "intern/new.md", "coach/ROLE.md", "DEV.md"):
        assert covers(write, roles / p), p
    assert covers(shell, roles / "intern" / "ROLE.md")
    assert covers(write, a2a.repo / "base" / "a2a.config.yaml")


def test_coach_without_it_may_change_nothing(a2a):
    write, shell = rules_of(a2a, a2a.call("coach"))
    assert covers(write, a2a.repo / "roles" / "reporter" / "new.md")
    assert covers(shell, a2a.repo / "roles" / "reporter" / "ROLE.md")


def test_a_worker_cannot_open_another_role_by_its_own_meta(a2a):
    run = a2a.call("coach", "--var", "edit_role=reporter")
    a2a.set_meta(run, vars={"edit_role": {"value": "intern", "source": "call"}}, role="intern")
    assert covers(rules_of(a2a, run)[0], a2a.repo / "roles" / "intern" / "ROLE.md")


def test_another_role_gets_nothing_from_the_same_var(a2a):
    f = a2a.repo / "roles" / "intern" / "role.yaml"
    f.write_text(f.read_text(encoding="utf-8").replace("vars: {}", "vars: {edit_role: null}"), encoding="utf-8")
    run = a2a.call("intern", "--var", "edit_role=reporter")
    assert covers(rules_of(a2a, run)[0], a2a.repo / "roles" / "reporter" / "ROLE.md")


def test_edit_role_that_is_refused(a2a, tmp_path):
    def refused(*args, words):
        p = a2a.call("coach", *args, ok=False)
        assert not isinstance(p, Path) and p.returncode == 2 and words in p.stderr, p
    refused("--var", "edit_role=nobody", words="not registered")
    refused("--var", "edit_role=reporter", "--from-run", a2a.call("intern"), words="top-level pane")
    copy = tmp_path / "copy"
    shutil.copytree(a2a.repo / "roles" / "coach", copy)
    p = a2a.run("call", "coach", "--no-launch", "--text", "t", "--candidate", copy, "--var", "edit_role=reporter", ok=False)
    assert p.returncode == 2 and "--candidate" in p.stderr
    f = a2a.repo / "roles" / "coach" / "role.yaml"
    f.write_text(f.read_text(encoding="utf-8").replace("edit_role: null", "edit_role: reporter"), encoding="utf-8")
    refused(words="on the call itself")


@pytest.mark.parametrize("agent, file", [("claude", ".a2a/claude_settings.json"), ("agy", ".a2a/agy_settings.json"),
                                         ("opencode", "opencode.json")])
def test_the_open_package_reaches_the_agent(a2a, tmp_path, agent, file):
    run = tmp_path / "run"
    run.mkdir()
    a2a.python("import sys; from pathlib import Path; from a2a_lib.adapters import get_adapter; from a2a_lib.store import role_pkg; "
               "get_adapter(sys.argv[1]).prepare_workspace(Path(sys.argv[2]), role_pkg('coach'), {}, {}, {}, 'auto', model='m', "
               "env={}, edits=role_pkg('reporter'))", agent, run)
    text = (run / file).read_text(encoding="utf-8")
    assert "roles/reporter/assets" in text and "roles/reporter/ROLE.md" not in text and "roles/reporter/**" not in text
    assert "roles/intern/**" in text


# ---------------------------------------------------------------- team init --force keeps what the person set
def team(proj):
    return yaml.safe_load((proj / "a2a_team.yaml").read_text(encoding="utf-8"))


@pytest.mark.parametrize("args, roles", [([], ["intern", "reporter"]), (["--roles", "intern"], ["intern"])])
def test_installing_again_keeps_overrides_and_budget(a2a, proj, args, roles):
    init(a2a, proj)
    text = ("project: mine\nroles: [intern, reporter]\noverrides:\n  intern: {agent: agy, model: 模型}\n"
            "budget: {max_children: 3}\nnote: x\n")
    (proj / "a2a_team.yaml").write_text(text, encoding="utf-8")
    p = a2a.run("team", "init", "--force", *args, "--dir", proj)
    assert team(proj) == {**yaml.safe_load(text), "roles": roles}
    baks = list(proj.glob("a2a_team.yaml.bak-*"))
    assert [b.read_text(encoding="utf-8") for b in baks] == [text] and baks[0].name in p.stdout
    before = (proj / "a2a_team.yaml").read_text(encoding="utf-8")
    a2a.run("team", "init", "--force", "--dir", proj)       # nothing new to save
    assert (proj / "a2a_team.yaml").read_text(encoding="utf-8") == before and len(list(proj.glob("*.bak-*"))) == 1


def test_a_team_file_that_cannot_be_read_is_saved(a2a, proj):
    init(a2a, proj)
    (proj / "a2a_team.yaml").write_text("roles: [", encoding="utf-8")
    p = a2a.run("team", "init", "--force", "--roles", "intern", "--dir", proj)
    assert team(proj)["roles"] == ["intern"] and "讀不懂" in p.stdout and len(list(proj.glob("*.bak-*"))) == 1
