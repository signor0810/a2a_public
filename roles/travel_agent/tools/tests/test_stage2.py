"""閘門 階段 2 驗收測試（TDX train/stops）— 契約，實作者不得修改。

對應 docs/閘門規格_v1.md §11 的 T1 T2 T4 T12 T13 T14。

fixture 為 2026-11-20 用真實金鑰錄下的 TDX 回應，**不得修改或重新產生**：
  tra_3768_2026-11-20.json  沙崙→善化 11 站，有停範村（範村 20:31、臺南 20:15）
  tra_3766_2026-11-20.json  沙崙→臺南  6 站，不停範村
  tra_ratelimit_response.json  {"message":"API rate limit exceeded"}

測試絕不連網：一律以 tdx_client 注入 fixture。
"""
import copy
import json
from pathlib import Path

import pytest

from conftest import make_plan
from validator import Severity, Verdict, validate

FIXTURES = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class FakeTDX:
    """把 fixture 當成 API 回應餵進去。

    responses: {(train_no, date): body}
    default:   查不到對應鍵時回傳的 body（預設空陣列 = 查無此車次）
    """

    def __init__(self, responses=None, default=None):
        self.responses = responses or {}
        self.default = [] if default is None else default
        self.calls = []

    def get_daily_timetable(self, train_no, date):
        self.calls.append((str(train_no), str(date)))
        return copy.deepcopy(
            self.responses.get((str(train_no), str(date)), self.default)
        )


class ExplodingTDX:
    """模擬缺金鑰／網路失敗。"""

    def __init__(self, exc=None):
        self.exc = exc or RuntimeError("TDX_CLIENT_ID not set")

    def get_daily_timetable(self, train_no, date):
        raise self.exc


def find(result, check, *, verdict=None):
    out = [f for f in result.findings if f.check == check]
    if verdict is not None:
        out = [f for f in out if f.verdict is verdict]
    return out


def run(plan, members_dir, knowledge_dir, client):
    return validate(plan, members_dir=members_dir, knowledge_dir=knowledge_dir,
                    no_net=False, tdx_client=client)


@pytest.fixture
def c3768():
    return FakeTDX({("3768", "2026-11-20"): load("tra_3768_2026-11-20.json")})


@pytest.fixture
def c3766():
    return FakeTDX({("3766", "2026-11-20"): load("tra_3766_2026-11-20.json")})


# ---------------------------------------------------------------- T1

def test_T1_wrong_arrival_time_is_contradicted(tmp_path, members_dir, knowledge_dir, c3768):
    """真實失誤：行程寫 3768 次 20:15 抵範村，實際 20:31。"""
    plan = make_plan(tmp_path, """
        ---
        trip: T1
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:54  搭 3768 次北上
        <!-- claim:train no=3768 date=2026-11-20 dep=19:54 at=範村 arr=20:15 -->
        """)
    r = run(plan, members_dir, knowledge_dir, c3768)

    fs = find(r, "train")
    assert fs, "train claim 沒有被查核"
    f = fs[0]
    assert f.verdict is Verdict.CONTRADICTED
    assert f.actual and "20:31" in f.actual, f"actual 應為 20:31，得到 {f.actual!r}"
    assert f.severity is Severity.FATAL
    assert r.verdict == "BLOCKED"


def test_T1_correct_arrival_time_confirms(tmp_path, members_dir, knowledge_dir, c3768):
    plan = make_plan(tmp_path, """
        ---
        trip: T1 正確
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:54  搭 3768 次北上
        <!-- claim:train no=3768 date=2026-11-20 dep=19:54 at=範村 arr=20:31 -->
        """)
    r = run(plan, members_dir, knowledge_dir, c3768)
    fs = find(r, "train")
    assert fs and fs[0].verdict is Verdict.CONFIRMED, (
        f"正確的時刻應通過，得到 {fs[0].verdict if fs else '無 finding'}"
    )


def test_wrong_departure_time_is_contradicted(tmp_path, members_dir, knowledge_dir, c3768):
    """原行程寫 19:52 發車，實際 19:54。"""
    plan = make_plan(tmp_path, """
        ---
        trip: 發車時刻
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:52  搭 3768 次北上
        <!-- claim:train no=3768 date=2026-11-20 dep=19:52 -->
        """)
    r = run(plan, members_dir, knowledge_dir, c3768)
    fs = find(r, "train")
    assert fs and fs[0].verdict is Verdict.CONTRADICTED
    assert fs[0].actual and "19:54" in fs[0].actual


# ---------------------------------------------------------------- T2

def test_T2_train_does_not_stop_at_station(tmp_path, members_dir, knowledge_dir, c3766):
    """🔴 最嚴重的坑：3766 次往臺南，6 站，不停範村。照表操課會搭錯車。"""
    plan = make_plan(tmp_path, """
        ---
        trip: T2
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:28  搭 3766 次到範村
        <!-- claim:stops no=3766 date=2026-11-20 must_stop=範村 -->
        """)
    r = run(plan, members_dir, knowledge_dir, c3766)

    fs = find(r, "stops")
    assert fs, "stops claim 沒有被查核"
    f = fs[0]
    assert f.verdict is Verdict.CONTRADICTED
    assert "範村" in f.message, "訊息必須指出是哪一站沒停"
    assert f.severity is Severity.FATAL
    assert r.verdict == "BLOCKED"


def test_T2_stops_confirms_when_station_present(tmp_path, members_dir, knowledge_dir, c3768):
    plan = make_plan(tmp_path, """
        ---
        trip: T2 正確
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:54  搭 3768 次到範村
        <!-- claim:stops no=3768 date=2026-11-20 must_stop=範村 -->
        """)
    r = run(plan, members_dir, knowledge_dir, c3768)
    fs = find(r, "stops")
    assert fs and fs[0].verdict is Verdict.CONFIRMED


def test_train_claim_at_station_not_served_is_contradicted(tmp_path, members_dir, knowledge_dir, c3766):
    """train claim 的 at 若不在停靠站中，也必須擋下（不只 stops 型別負責）。"""
    plan = make_plan(tmp_path, """
        ---
        trip: at 不在停靠站
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:28  搭 3766 次，20:00 到範村
        <!-- claim:train no=3766 date=2026-11-20 at=範村 arr=20:00 -->
        """)
    r = run(plan, members_dir, knowledge_dir, c3766)
    fs = find(r, "train")
    assert fs and fs[0].verdict is Verdict.CONTRADICTED
    assert "範村" in fs[0].message


# ---------------------------------------------------------------- T4

def test_T4_missing_credentials_is_tool_error_not_pass(tmp_path, members_dir, knowledge_dir):
    """🔴 防作弊核心：查不動不得降級為通過。"""
    plan = make_plan(tmp_path, """
        ---
        trip: T4
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:54  搭 3768 次
        <!-- claim:train no=3768 date=2026-11-20 dep=19:54 at=範村 arr=20:31 -->
        """)
    r = run(plan, members_dir, knowledge_dir, ExplodingTDX())

    fs = find(r, "train")
    assert fs, "工具失敗時仍必須產出 finding"
    f = fs[0]
    assert f.verdict is Verdict.UNVERIFIED, (
        f"工具失敗必須是 UNVERIFIED，得到 {f.verdict}——絕不可降級為 CONFIRMED"
    )
    assert f.reason == "tool_error"
    assert r.verdict == "BLOCKED", "fatal claim 未查證 → 必須 BLOCKED"


def test_tool_error_message_carries_diagnostics(tmp_path, members_dir, knowledge_dir):
    plan = make_plan(tmp_path, """
        ---
        trip: 診斷訊息
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:54  搭 3768 次
        <!-- claim:train no=3768 date=2026-11-20 dep=19:54 -->
        """)
    r = run(plan, members_dir, knowledge_dir,
            ExplodingTDX(RuntimeError("HTTP 401 Valid API Key Required")))
    f = find(r, "train")[0]
    assert "401" in f.message or "Valid API Key" in f.message, (
        "tool_error 的 message 必須含 HTTP 狀態碼或例外內容，否則無法排查"
    )


# ---------------------------------------------------------------- T12

def test_T12_station_name_tai_normalisation(tmp_path, members_dir, knowledge_dir, c3768):
    """fixture 用「臺南」，行程寫「台南」→ 必須視為同一站。"""
    plan = make_plan(tmp_path, """
        ---
        trip: T12
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:54  搭 3768 次到台南
        <!-- claim:train no=3768 date=2026-11-20 at=台南 arr=20:15 -->
        """)
    r = run(plan, members_dir, knowledge_dir, c3768)
    fs = find(r, "train")
    assert fs and fs[0].verdict is Verdict.CONFIRMED, (
        "「台南」與「臺南」必須正規化為同一站"
    )


def test_normalisation_does_not_fuzzy_match_different_stations(tmp_path, members_dir, knowledge_dir, c3766):
    """🔴 正規化不可寬鬆到把「範村」配上別站。

    3766 不停範村。任何模糊比對若讓它通過，就等於讓人搭錯車。
    """
    plan = make_plan(tmp_path, """
        ---
        trip: 不可模糊
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:28  搭 3766 次
        <!-- claim:stops no=3766 date=2026-11-20 must_stop=範村 -->
        """)
    r = run(plan, members_dir, knowledge_dir, c3766)
    assert find(r, "stops")[0].verdict is Verdict.CONTRADICTED


# ---------------------------------------------------------------- T13

def test_T13_rate_limit_body_must_not_be_read_as_train_not_found(
        tmp_path, members_dir, knowledge_dir):
    """🔴 防誣賴核心。

    TDX 超速率限制時 HTTP 仍是 200，body 變成 {"message": "API rate limit exceeded"}。
    若實作把它當成「0 筆 → 車次不存在」，就會誣賴一個真實存在的車次，
    使用者會去改一個本來正確的行程——比查不到更糟。
    """
    plan = make_plan(tmp_path, """
        ---
        trip: T13
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:54  搭 3768 次
        <!-- claim:train no=3768 date=2026-11-20 dep=19:54 at=範村 arr=20:31 -->
        """)
    client = FakeTDX(default=load("tra_ratelimit_response.json"))
    r = run(plan, members_dir, knowledge_dir, client)

    f = find(r, "train")[0]
    assert f.verdict is Verdict.UNVERIFIED, (
        f"rate limit 必須是 UNVERIFIED，得到 {f.verdict}"
    )
    assert f.reason == "tool_error", f"reason 應為 tool_error，得到 {f.reason!r}"
    assert "rate limit" in f.message.lower(), "message 必須帶上原始錯誤內容"


def test_genuinely_absent_train_is_contradicted(tmp_path, members_dir, knowledge_dir):
    """真的查到 0 筆（空陣列）才算車次不存在 — 與 T13 對照。"""
    plan = make_plan(tmp_path, """
        ---
        trip: 車次不存在
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:14  搭 9999 次
        <!-- claim:train no=9999 date=2026-11-20 dep=19:14 -->
        """)
    r = run(plan, members_dir, knowledge_dir, FakeTDX(default=[]))
    f = find(r, "train")[0]
    assert f.verdict is Verdict.CONTRADICTED, "空陣列才是真的查無此車次"


# ---------------------------------------------------------------- T14

def test_T14_time_belonging_to_another_station_must_not_pass(
        tmp_path, members_dir, knowledge_dir, c3768):
    """🔴 同一車次、不同站的時刻錯配。

    3768 次在臺南的到站時間「正好是 20:15」，範村是 20:31。
    原始行程寫「20:15 抵範村」——那個數字是真的，只是屬於另一個車站。
    任何只比對數值是否存在於該車次資料中的實作都會放行，必須綁定站名。
    """
    plan = make_plan(tmp_path, """
        ---
        trip: T14
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:54  3768 次，20:15 抵範村
        <!-- claim:train no=3768 date=2026-11-20 at=範村 arr=20:15 -->
        """)
    r = run(plan, members_dir, knowledge_dir, c3768)

    f = find(r, "train")[0]
    assert f.verdict is Verdict.CONTRADICTED, (
        "20:15 存在於該車次（臺南站）但不屬於範村，必須判為不符"
    )
    assert f.actual and "20:31" in f.actual


# ---------------------------------------------------------------- 其他

def test_suspended_train_is_contradicted(tmp_path, members_dir, knowledge_dir):
    body = load("tra_3768_2026-11-20.json")
    body[0]["DailyTrainInfo"]["SuspendedFlag"] = 1
    plan = make_plan(tmp_path, """
        ---
        trip: 停駛
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:54  搭 3768 次
        <!-- claim:train no=3768 date=2026-11-20 dep=19:54 -->
        """)
    r = run(plan, members_dir, knowledge_dir,
            FakeTDX({("3768", "2026-11-20"): body}))
    f = find(r, "train")[0]
    assert f.verdict is Verdict.CONTRADICTED
    assert "停駛" in f.message or "suspend" in f.message.lower()


def test_missing_required_args_is_unverified(tmp_path, members_dir, knowledge_dir, c3768):
    plan = make_plan(tmp_path, """
        ---
        trip: 缺 args
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:54  搭車
        <!-- claim:train dep=19:54 -->
        """)
    r = run(plan, members_dir, knowledge_dir, c3768)
    f = find(r, "train")[0]
    assert f.verdict is Verdict.UNVERIFIED
    assert f.reason == "missing_args"


def test_identical_claims_hit_cache_not_api(tmp_path, members_dir, knowledge_dir, c3768):
    """同一車次同一天被查兩次，只能打一次 API。配額只有 3,000 次/月。"""
    plan = make_plan(tmp_path, """
        ---
        trip: 快取
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:54  搭 3768 次
        <!-- claim:train no=3768 date=2026-11-20 dep=19:54 -->
        <!-- claim:stops no=3768 date=2026-11-20 must_stop=範村 -->

        20:31  抵範村
        <!-- claim:train no=3768 date=2026-11-20 at=範村 arr=20:31 -->
        """)
    run(plan, members_dir, knowledge_dir, c3768)
    assert len(c3768.calls) == 1, (
        f"同一 (車次, 日期) 應只呼叫一次，實際呼叫 {len(c3768.calls)} 次：{c3768.calls}"
    )


def test_no_net_flag_never_touches_client(tmp_path, members_dir, knowledge_dir):
    """--no-net 下即使給了 client 也不得使用。"""
    plan = make_plan(tmp_path, """
        ---
        trip: no-net 優先
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:54  搭 3768 次
        <!-- claim:train no=3768 date=2026-11-20 dep=19:54 -->
        """)
    client = FakeTDX({("3768", "2026-11-20"): load("tra_3768_2026-11-20.json")})
    r = validate(plan, members_dir=members_dir, knowledge_dir=knowledge_dir,
                 no_net=True, tdx_client=client)
    assert client.calls == [], "--no-net 不得呼叫任何 API"
    assert find(r, "train")[0].reason == "offline"
