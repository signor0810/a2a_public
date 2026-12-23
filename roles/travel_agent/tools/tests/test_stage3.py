"""閘門 階段 3 測試（Google Places：hours / place / rating）。

對應 docs/閘門規格_v1.md §5.2、§5.4。測試絕不連網：一律注入 FakePlaces。
2026-10-04 為週日（Places 的 day: 0 = 週日）。
"""
from pathlib import Path

import pytest
import yaml

from conftest import make_plan
from validator import Severity, Verdict, validate

TOY = "兒童示範館"
TOY_ADDR = "範例市示範區樣本街36號"


def period(day, oh, om, ch, cm, date=None):
    o = {"day": day, "hour": oh, "minute": om}
    c = {"day": day, "hour": ch, "minute": cm}
    if date:
        o["date"] = c["date"] = {"year": date[0], "month": date[1], "day": date[2]}
    return {"open": o, "close": c}


SUNDAY_SPLIT = [period(0, 9, 0, 12, 0), period(0, 13, 0, 17, 0)]


def details(**kw):
    d = {
        "id": "pid-toy",
        "displayName": {"text": TOY},
        "formattedAddress": "334台灣範例市示範區樣本街36號",
        "businessStatus": "OPERATIONAL",
        "regularOpeningHours": {"periods": SUNDAY_SPLIT},
        "rating": 4.6,
        "userRatingCount": 812,
    }
    d.update(kw)
    return d


class FakePlaces:
    def __init__(self, search=None, details_by_id=None, error=None):
        self.search = search if search is not None else [
            {"id": "pid-toy", "displayName": {"text": TOY}, "formattedAddress": "334台灣範例市示範區樣本街36號"}]
        self.details_by_id = details_by_id or {"pid-toy": details()}
        self.error = error
        self.search_calls, self.detail_calls = [], []

    def search_text(self, query):
        self.search_calls.append(query)
        if self.error:
            raise self.error
        return self.search

    def get_details(self, place_id, with_reviews=False):
        self.detail_calls.append((place_id, with_reviews))
        if self.error:
            raise self.error
        return self.details_by_id[place_id]


def plan(tmp_path, line, claim):
    return make_plan(tmp_path, f"""
        ---
        trip: 測試
        dates: 2026-10-04 .. 2026-10-04
        participants: [m_adult]
        transport: [自駕]
        ---
        {line}
        {claim}
        """)


def run(tmp_path, members_dir, knowledge_dir, line, claim, client):
    p = plan(tmp_path, line, claim)
    return validate(p, members_dir=members_dir, knowledge_dir=knowledge_dir, places_client=client, cache_dir=tmp_path / "cache")


def find(r, check):
    return [f for f in r.findings if f.check == check]


HOURS_CLAIM = f'<!-- claim:hours name="{TOY}" addr="{TOY_ADDR}" open=13:00 close=17:00 -->'


# ── hours ──────────────────────────────────────────────────────────────

def test_hours_confirmed_when_visit_inside_open_period(tmp_path, members_dir, knowledge_dir):
    r = run(tmp_path, members_dir, knowledge_dir, f"| 15:30–16:45 | {TOY} |", HOURS_CLAIM, FakePlaces())
    [f] = find(r, "hours")
    assert f.verdict == Verdict.CONFIRMED
    assert f.source.startswith("places")


def test_hours_contradicted_when_visit_runs_past_close(tmp_path, members_dir, knowledge_dir):
    r = run(tmp_path, members_dir, knowledge_dir, f"| 16:30–17:30 | {TOY} |", HOURS_CLAIM, FakePlaces())
    fs = find(r, "hours")
    assert any(f.verdict == Verdict.CONTRADICTED and "17:00" in (f.actual or "") for f in fs)


def test_hours_contradicted_when_claimed_close_later_than_actual(tmp_path, members_dir, knowledge_dir):
    claim = f'<!-- claim:hours name="{TOY}" open=13:00 close=21:00 -->'
    r = run(tmp_path, members_dir, knowledge_dir, f"| 15:30–16:45 | {TOY} |", claim, FakePlaces())
    assert any(f.verdict == Verdict.CONTRADICTED for f in find(r, "hours"))


def test_hours_contradicted_when_closed_that_weekday(tmp_path, members_dir, knowledge_dir):
    fp = FakePlaces(details_by_id={"pid-toy": details(regularOpeningHours={"periods": [period(1, 9, 0, 17, 0)]})})
    r = run(tmp_path, members_dir, knowledge_dir, f"| 15:30–16:45 | {TOY} |", HOURS_CLAIM, fp)
    fs = find(r, "hours")
    assert fs and all(f.verdict == Verdict.CONTRADICTED for f in fs)
    assert any("公休" in f.message for f in fs)


def test_hours_uses_current_opening_hours_for_special_closure(tmp_path, members_dir, knowledge_dir):
    # 一般週日有開，但 currentOpeningHours 涵蓋 10/4–10/10 且 10/4 沒有時段（特殊休館）
    current = {"periods": [period(1, 9, 0, 17, 0, (2026, 10, 5)), period(2, 9, 0, 17, 0, (2026, 10, 6))]}
    fp = FakePlaces(details_by_id={"pid-toy": details(currentOpeningHours=current)})
    r = run(tmp_path, members_dir, knowledge_dir, f"| 15:30–16:45 | {TOY} |", HOURS_CLAIM, fp)
    assert all(f.verdict == Verdict.CONTRADICTED for f in find(r, "hours"))


def test_hours_open_24h_period_without_close(tmp_path, members_dir, knowledge_dir):
    fp = FakePlaces(details_by_id={"pid-toy": details(regularOpeningHours={"periods": [{"open": {"day": 0, "hour": 0, "minute": 0}}]})})
    r = run(tmp_path, members_dir, knowledge_dir, f"| 22:00–23:00 | {TOY} |", f'<!-- claim:hours name="{TOY}" -->', fp)
    assert all(f.verdict == Verdict.CONFIRMED for f in find(r, "hours"))


def test_permanently_closed_is_contradicted(tmp_path, members_dir, knowledge_dir):
    fp = FakePlaces(details_by_id={"pid-toy": details(businessStatus="CLOSED_PERMANENTLY")})
    r = run(tmp_path, members_dir, knowledge_dir, f"| 15:30–16:45 | {TOY} |", HOURS_CLAIM, fp)
    fs = find(r, "hours")
    assert fs and all(f.verdict == Verdict.CONTRADICTED for f in fs)
    assert any("歇業" in f.message for f in fs)


def test_hours_does_not_request_reviews(tmp_path, members_dir, knowledge_dir):
    fp = FakePlaces()
    run(tmp_path, members_dir, knowledge_dir, f"| 15:30–16:45 | {TOY} |", HOURS_CLAIM, fp)
    assert fp.detail_calls and all(w is False for _, w in fp.detail_calls)  # 不觸發 Atmosphere 計費


# ── 比對與失敗 ─────────────────────────────────────────────────────────

def test_search_result_with_different_name_is_unverified_not_confirmed(tmp_path, members_dir, knowledge_dir):
    fp = FakePlaces(search=[{"id": "x", "displayName": {"text": "示範森林公園"}, "formattedAddress": "示範區"}])
    r = run(tmp_path, members_dir, knowledge_dir, f"| 15:30–16:45 | {TOY} |", HOURS_CLAIM, fp)
    [f] = find(r, "hours")
    assert f.verdict == Verdict.UNVERIFIED and f.reason == "no_match"


def test_tool_error_is_unverified_with_exception_type(tmp_path, members_dir, knowledge_dir):
    fp = FakePlaces(error=RuntimeError("HTTP 403 PERMISSION_DENIED"))
    r = run(tmp_path, members_dir, knowledge_dir, f"| 15:30–16:45 | {TOY} |", HOURS_CLAIM, fp)
    [f] = find(r, "hours")
    assert f.verdict == Verdict.UNVERIFIED and f.reason == "tool_error"
    assert "403" in f.message


def test_place_id_registry_avoids_repeat_search(tmp_path, members_dir, knowledge_dir):
    fp = FakePlaces()
    run(tmp_path, members_dir, knowledge_dir, f"| 15:30–16:45 | {TOY} |", HOURS_CLAIM, fp)
    assert not (knowledge_dir / "venues" / "registry.yaml").exists(), "knowledge/ must stay read only"
    reg = yaml.safe_load((tmp_path / "cache" / "registry.yaml").read_text(encoding="utf-8"))
    assert reg[TOY]["place_id"] == "pid-toy"
    fp2 = FakePlaces()
    run(tmp_path, members_dir, knowledge_dir, f"| 15:30–16:45 | {TOY} |", HOURS_CLAIM, fp2)
    assert fp2.search_calls == []


def test_quota_reports_places_calls(tmp_path, members_dir, knowledge_dir):
    r = run(tmp_path, members_dir, knowledge_dir, f"| 15:30–16:45 | {TOY} |", HOURS_CLAIM, FakePlaces())
    assert r.quota["places"]["calls"] >= 1


# ── place ──────────────────────────────────────────────────────────────

def test_place_address_match_confirmed(tmp_path, members_dir, knowledge_dir):
    claim = f'<!-- claim:place name="{TOY}" addr="範例市示範區樣本街36號" -->'
    r = run(tmp_path, members_dir, knowledge_dir, f"| 15:30 | {TOY} |", claim, FakePlaces())
    [f] = find(r, "place")
    assert f.verdict == Verdict.CONFIRMED


def test_place_address_number_mismatch_contradicted(tmp_path, members_dir, knowledge_dir):
    claim = f'<!-- claim:place name="{TOY}" addr="別市別區樣本街62號" -->'
    r = run(tmp_path, members_dir, knowledge_dir, f"| 15:30 | {TOY} |", claim, FakePlaces())
    [f] = find(r, "place")
    assert f.verdict == Verdict.CONTRADICTED


# ── rating ─────────────────────────────────────────────────────────────

def test_rating_below_min_contradicted_and_requests_reviews(tmp_path, members_dir, knowledge_dir):
    fp = FakePlaces(details_by_id={"pid-toy": details(rating=3.2, reviews=[
        {"publishTime": "2026-09-30T10:00:00Z", "rating": 1}, {"publishTime": "2026-08-01T10:00:00Z", "rating": 2}])})
    claim = f'<!-- claim:rating name="{TOY}" min=4.0 -->'
    r = run(tmp_path, members_dir, knowledge_dir, f"| 15:30 | {TOY} |", claim, fp)
    [f] = find(r, "rating")
    assert f.verdict == Verdict.CONTRADICTED and f.severity == Severity.MAJOR
    assert "2026-08-01" in f.message and "2026-09-30" in f.message
    assert ("pid-toy", True) in fp.detail_calls


def test_rating_stale_reviews_noted(tmp_path, members_dir, knowledge_dir):
    fp = FakePlaces(details_by_id={"pid-toy": details(rating=4.5, reviews=[{"publishTime": "2024-01-01T00:00:00Z", "rating": 5}])})
    claim = f'<!-- claim:rating name="{TOY}" min=4.0 -->'
    r = run(tmp_path, members_dir, knowledge_dir, f"| 15:30 | {TOY} |", claim, fp)
    [f] = find(r, "rating")
    assert f.verdict == Verdict.CONFIRMED and "近期訊號不足" in f.message


def test_name_parts_match_with_extra_words_but_reject_other_branch(tmp_path, members_dir, knowledge_dir):
    # 2026-10-04 實測：Google 名稱「スシロー示範壽司 範例甲園店」，連續子字串比對會漏掉
    sushi = "示範壽司 甲園店"
    fp = FakePlaces(
        search=[{"id": "other", "displayName": {"text": "スシロー示範壽司 範例國際路店"}, "formattedAddress": "中區"},
                {"id": "pid-sushi", "displayName": {"text": "スシロー示範壽司 範例甲園店"}, "formattedAddress": "示範區樣本路一段728號"}],
        details_by_id={"pid-sushi": details(id="pid-sushi", regularOpeningHours={"periods": [period(0, 11, 0, 22, 0)]})})
    claim = f'<!-- claim:hours name="{sushi}" open=11:00 close=22:00 -->'
    r = run(tmp_path, members_dir, knowledge_dir, f"| 17:00–18:15 | {sushi} |", claim, fp)
    [f] = find(r, "hours")
    assert f.verdict == Verdict.CONFIRMED and f.source == "places:pid-sushi"
