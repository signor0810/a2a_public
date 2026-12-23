"""nap: null = unknown (blocks); false / [] = confirmed none; a time window always wins the merge."""
import pytest

from validator.constraints import check_nap_window
from validator.members import load_and_merge_members
from validator.models import Verdict


def merged(tmp_path, *members):
    """members: (role, yaml value of nap)."""
    ids = []
    for i, (role, nap) in enumerate(members):
        ids.append(f"m{i}")
        (tmp_path / f"m{i}.md").write_text(
            f"---\nid: m{i}\nrole: {role}\nconstraints:\n  nap: {nap}\n---\n", encoding="utf-8")
    return load_and_merge_members(ids, tmp_path)[1]["nap"]


@pytest.mark.parametrize("value", [False, []])
def test_confirmed_no_nap_passes(value):
    (f,) = check_nap_window([], {"nap": value})
    assert f.verdict is Verdict.CONFIRMED


def test_unknown_nap_still_blocks():
    (f,) = check_nap_window([], {"nap": None})
    assert f.verdict is Verdict.UNVERIFIED and f.reason == "null_constraint"


def test_merge_all_confirmed_none(tmp_path):
    assert merged(tmp_path, ("adult", "false"), ("child", "[]")) is False


def test_merge_time_wins_over_confirmed_none(tmp_path):
    assert merged(tmp_path, ("adult", "false"), ("child", '"13:00-15:00"')) == "13:00-15:00"


@pytest.mark.parametrize("members", [
    [("adult", "false"), ("adult", "null")],
    [("adult", "false"), ("child", "null")],
    [("adult", "null"), ("child", "false")],
    [("adult", "null")],
])
def test_merge_null_is_not_relaxed(tmp_path, members):
    assert merged(tmp_path, *members) is None
