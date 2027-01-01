"""check_summary.py: the largest value must say where it is and what was read; replaced text must be gone."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_summary as cs  # noqa: E402

URL = "https://example.org/paper"
FULL = f"- M1 論文甲：33,613,387 個權重（附錄 C Table 5，{URL}）；已查：表 5/5，附錄 7/7"


def result(largest=FULL, answer="33,613,387 個權重", revision=0, extra=""):
    return f"""---
run_id: r
status: succeeded
revision: {revision}
---
## 結論與需要 caller 決定的事
- 做到 {answer}（Q1）
## 問題與答案
- Q1 能做到多大：{answer}（{URL}）
## 最大值
{largest}
## 事實（附出處）
- F1 迷宮網路在測試題全對（{URL}）
## 推測
無
## 未解問題
無
{extra}"""


def test_complete_result_passes():
    assert cs.check(result()) == []


def test_v3_style_result_without_the_section_fails():
    """Run 6b56: the headline number of the body, no word about the tables that were not read."""
    text = result(answer="19,936 個權重").replace(f"## 最大值\n{FULL}\n", "")
    assert cs.check(text) == ["缺章節：## 最大值"]


@pytest.mark.parametrize("largest, problem", [
    (f"- M1 論文甲：19,936 個權重（§1，{URL}）", "沒寫「已查"),
    (f"- M1 論文甲：19,936 個權重（§1，{URL}）；已查：表 4/5，附錄 7/7", "沒看完"),
    (f"- M1 論文甲：19,936 個權重（§1，{URL}）；已查：表 5/5，附錄 3/7", "沒看完"),
    (f"- M1 論文甲：19,936 個權重（§1，{URL}）；已查：表 6/5，附錄 7/7", "比全部還多"),
    (f"- M1 論文甲：19,936 個權重（{URL}）；已查：表 5/5，附錄 7/7", "在哪個表"),
    ("- M1 論文甲：19,936 個權重（§1）；已查：表 5/5，附錄 7/7", "沒有出處"),
    (f"- 論文甲：19,936 個權重（§1，{URL}）；已查：表 5/5，附錄 7/7", "M<n> 開頭"),
    ("無", "不適用——<理由>"),
    ("不適用", "不適用——<理由>"),
])
def test_incomplete_largest_value_fails(largest, problem):
    out = cs.check(result(largest))
    assert len(out) == 1 and problem in out[0], out


@pytest.mark.parametrize("largest", [
    f"- M1 論文甲：已查範圍內最大 19,936 個權重（§1，{URL}）；已查：表 4/5，附錄 3/7",
    f"- M1 論文甲：論文未提供（{URL}）；已查：表 5/5，附錄 7/7",
    "- M1 設定檔：3（a2a.config.yaml:3）；已查：表 0/0，附錄 0/0",
    "不適用——任務只問日期",
])
def test_honest_forms_pass(largest):
    assert cs.check(result(largest)) == []


def test_not_applicable_is_refused_when_the_answer_talks_about_the_largest():
    out = cs.check(result("不適用——沒問", answer="最大 19,936 個權重"))
    assert len(out) == 2 and all("不適用" in x for x in out)


CHANGE = "## 修訂\n- 「19,936 個權重」→「33,613,387 個權重」（結論、Q1、附錄）\n"


def test_old_text_left_in_the_appendix_fails():
    out = cs.check(result(revision=1, extra="## 附錄\n| 規模 | 19,936  個權重 |\n" + CHANGE))
    assert len(out) == 1 and "還留在別處" in out[0], out


def test_old_text_inside_a_code_block_is_found_too():
    assert cs.check(result(revision=1, extra="## 附錄\n```\n19,936 個權重\n```\n" + CHANGE))


def test_revision_with_every_place_updated_passes():
    assert cs.check(result(revision=1, extra="## 附錄\n| 規模 | 33,613,387 個權重 |\n" + CHANGE)) == []
    assert cs.check(result(revision=1, extra="## 修訂\n- 新增：補上論文甲的日期\n")) == []


def test_new_text_may_contain_the_old_one():
    extra = "## 修訂\n- 「迷宮網路」→「最小的迷宮網路」（F1）\n"
    assert cs.check(result(revision=1, extra=extra).replace("F1 迷宮網路", "F1 最小的迷宮網路")) == []


def test_old_number_is_not_found_inside_a_longer_number():
    extra = "## 附錄\n- 共 11,000 題，1,000,000 步\n## 修訂\n- 「1,000」→「2,000」\n"
    assert cs.check(result(revision=1, extra=extra)) == []


def test_revision_without_the_list_fails():
    assert "## 修訂" in cs.check(result(revision=1))[0]
    assert "「舊」→「新」" in cs.check(result(revision=1, extra="## 修訂\n- 改了附錄\n"))[0]


@pytest.mark.parametrize("name", ["result.md", "work/result.md"])
def test_feedback_in_the_run_folder_requires_a_revision(tmp_path, capsys, name):
    (tmp_path / "work").mkdir()
    (tmp_path / "msgs").mkdir()
    f = tmp_path / name
    f.write_text(result(), encoding="utf-8")
    assert cs.main([str(f)]) == 0
    (tmp_path / "msgs" / "003-feedback.md").write_text("x", encoding="utf-8")
    assert cs.main([str(f)]) == 1
    assert "revision 還是 0" in capsys.readouterr().out
