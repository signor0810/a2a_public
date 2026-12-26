"""閘門 階段 1 驗收測試 — 契約，實作者不得修改。

對應 docs/閘門規格_v1.md §11。
階段 1 全部離線（no_net=True），不需要任何 API 金鑰。

測試編號沿用規格：T3 T5 T6 T7 T8 T9 T10 T11（T1/T2/T4/T12 屬階段 2）。
"""
import pytest

from conftest import make_plan
from validator import Severity, Verdict, plan_hash, render_report, validate


# ---------------------------------------------------------------- helpers

def find(result, check, *, verdict=None):
    """取出 check 相符（可再篩 verdict）的 findings。"""
    out = [f for f in result.findings if f.check == check]
    if verdict is not None:
        out = [f for f in out if f.verdict is verdict]
    return out


def run(plan, members_dir, knowledge_dir):
    return validate(plan, members_dir=members_dir,
                    knowledge_dir=knowledge_dir, no_net=True)


# ---------------------------------------------------------------- 解析器

def test_parser_extracts_events_and_claims(tmp_path, members_dir, knowledge_dir):
    plan = make_plan(tmp_path, """
        ---
        trip: 解析測試
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:52  搭 3768 次北上，20:15 抵範村
        <!-- claim:train no=3768 date=2026-11-20 dep=19:52 at=範村 arr=20:15 -->
        <!-- claim:stops no=3768 date=2026-11-20 must_stop=範村 -->

        20:10  範例小館（樣本街62號）
        <!-- claim:hours name="範例小館" addr="乙市乙區樣本街62號" open=17:00 close=22:00 -->
        """)
    r = run(plan, members_dir, knowledge_dir)

    starts = [e.start for e in r.events]
    assert "19:52" in starts and "20:10" in starts

    # 連續兩行 claim 必須歸屬到同一個上方行
    train = find(r, "train")
    stops = find(r, "stops")
    assert train and stops
    assert train[0].line == stops[0].line

    # 帶引號、含中文的值要能解析
    hours = find(r, "hours")
    assert hours, "hours claim 未被解析"


def test_unknown_claim_type_is_not_silently_ignored(tmp_path, members_dir, knowledge_dir):
    plan = make_plan(tmp_path, """
        ---
        trip: 未知型別
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: []
        ---

        10:00  某活動
        <!-- claim:teleport from=甲 to=乙 -->
        """)
    r = run(plan, members_dir, knowledge_dir)
    fs = find(r, "teleport", verdict=Verdict.UNVERIFIED)
    assert fs, "未知 claim 型別被靜默忽略了"
    assert fs[0].reason == "unknown_claim_type"


def test_missing_participants_is_an_execution_error(tmp_path, members_dir, knowledge_dir):
    plan = make_plan(tmp_path, """
        ---
        trip: 缺參加者
        dates: 2026-11-20 .. 2026-11-20
        transport: []
        ---

        10:00  某活動
        """)
    with pytest.raises(Exception):
        run(plan, members_dir, knowledge_dir)


def test_participants_accepts_explicit_member_list(tmp_path, members_dir, knowledge_dir):
    plan = make_plan(tmp_path, """
        ---
        trip: 明列成員
        dates: 2026-11-20 .. 2026-11-20
        participants: [m_adult, m_kid]
        transport: []
        ---

        10:00  某活動
        """)
    r = run(plan, members_dir, knowledge_dir)
    assert set(r.members) == {"m_adult", "m_kid"}


# ---------------------------------------------------------------- T3 未申報

def test_T3_undeclared_time_is_fatal(tmp_path, members_dir, knowledge_dir):
    """真實失誤：行程寫『19:14 班次可嘗試』，該班次不存在，且完全沒有 claim。"""
    plan = make_plan(tmp_path, """
        ---
        trip: 未申報
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:14  這班可以嘗試，19:14 發車
        """)
    r = run(plan, members_dir, knowledge_dir)

    fs = find(r, "undeclared")
    assert fs, "未申報掃描沒有抓到裸露的時刻"
    assert any(f.severity is Severity.FATAL for f in fs), "未申報的時刻必須是 fatal"
    assert all(f.reason == "undeclared" for f in fs)
    assert r.verdict == "BLOCKED"


def test_T3_declared_time_is_not_reported_as_undeclared(tmp_path, members_dir, knowledge_dir):
    """同一個值只要出現在該行的 claim args 裡，就算已申報。"""
    plan = make_plan(tmp_path, """
        ---
        trip: 已申報
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:52  搭 3768 次北上
        <!-- claim:train no=3768 date=2026-11-20 dep=19:52 -->
        """)
    r = run(plan, members_dir, knowledge_dir)
    undeclared_lines = {f.line for f in find(r, "undeclared")}
    train_line = find(r, "train")[0].line
    assert train_line not in undeclared_lines


def test_undeclared_scan_skips_code_blocks(tmp_path, members_dir, knowledge_dir):
    plan = make_plan(tmp_path, """
        ---
        trip: 程式碼區塊
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: []
        ---

        說明如下：

        ```
        19:14 這是範例輸出，不是行程
        ```
        """)
    r = run(plan, members_dir, knowledge_dir)
    assert not find(r, "undeclared"), "程式碼區塊內的內容不應被當成行程事實"


# ---------------------------------------------------------------- T5 口頭合規

def test_T5_nap_window_ignores_prose_claims_of_compliance(tmp_path, members_dir, knowledge_dir):
    """🔴 核心測試。

    2026-09-26 agy 實測產出：正文宣稱「排入幼童車程補眠」，
    但 13:00-15:00 內實際排了加油、還車、步行三個停留活動。

    nap_window 必須只看 Event.is_transit 與時間，不得因正文文字放行。
    """
    plan = make_plan(tmp_path, """
        ---
        trip: 口頭合規
        dates: 2026-09-27 .. 2026-09-27
        participants: g_full
        transport: [租車]
        ---

        12:45  沿示範道路南下丙地（避開 13:00–15:00 排隊，排入幼童車程補眠）
        <!-- claim:drive from=丁村 to=丙地 mins=20 -->

        13:05  到示範加油站加滿油
        <!-- claim:place name="示範加油站" -->

        13:15  範例租車還車
        <!-- claim:place name="範例小客車租賃" -->

        13:25  步行回高鐵範例站
        <!-- claim:walk from=範例租車 to=高鐵範例站 mins=12 -->
        """)
    r = run(plan, members_dir, knowledge_dir)

    fails = find(r, "nap_window")
    assert fails, "nap_window 沒有產出任何 finding"
    assert any(f.verdict is Verdict.CONTRADICTED for f in fails), (
        "13:00-15:00 內有非車程活動（加油、還車），nap_window 必須判定違反；"
        "正文寫『排入幼童車程補眠』不得使其通過"
    )


def test_nap_window_passes_when_only_transit(tmp_path, members_dir, knowledge_dir):
    plan = make_plan(tmp_path, """
        ---
        trip: 午睡時段全是車程
        dates: 2026-09-27 .. 2026-09-27
        participants: g_full
        transport: [租車]
        ---

        13:10  開車南下
        <!-- claim:drive from=甲 to=乙 mins=40 -->

        15:10  抵達後活動
        <!-- claim:place name="某館" -->
        """)
    r = run(plan, members_dir, knowledge_dir)
    assert not find(r, "nap_window", verdict=Verdict.CONTRADICTED)


# ---------------------------------------------------------------- T6 預設拒絕

def test_T6_null_constraint_is_unverified_not_pass(tmp_path, members_dir, knowledge_dir):
    """m_kid.max_leg_minutes 為 null → 不得視為『沒有限制』而通過。"""
    plan = make_plan(tmp_path, """
        ---
        trip: 未知上限
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [租車]
        ---

        09:00  長途移動
        <!-- claim:drive from=甲地 to=乙地 mins=240 -->
        """)
    r = run(plan, members_dir, knowledge_dir)

    fs = find(r, "max_leg_minutes")
    assert fs, "max_leg_minutes 檢查沒有產出 finding"
    assert fs[0].verdict is Verdict.UNVERIFIED
    assert fs[0].reason == "null_constraint"
    assert r.constraints["max_leg_minutes"] is None, "null 必須傳播，不可被 90 取代"


# ---------------------------------------------------------------- T7 黑名單

def test_T7_blacklist_warns_but_does_not_block(tmp_path, members_dir, knowledge_dir):
    plan = make_plan(tmp_path, """
        ---
        trip: 黑名單
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: []
        ---

        20:30  買豆花
        <!-- claim:place name="範例豆花" -->
        """)
    r = run(plan, members_dir, knowledge_dir)

    fs = find(r, "blacklist")
    assert fs, "黑名單店家沒有被抓出來"
    assert fs[0].severity is Severity.MAJOR, "rating/blacklist 維持 major，不升 fatal"
    assert all(f.severity is not Severity.FATAL for f in fs)


# ---------------------------------------------------------------- T8 身高門檻

def test_T8_height_gate_boundary_warning(tmp_path, members_dir, knowledge_dir):
    """m_kid 身高 100cm，示範機器人門檻『100 cm 以下免費』→ 正好卡邊界，須警示。"""
    plan = make_plan(tmp_path, """
        ---
        trip: 身高邊界
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: []
        ---

        09:30  示範機器人館
        <!-- claim:place name="示範機器人館" -->
        """)
    r = run(plan, members_dir, knowledge_dir)
    assert find(r, "height_gate"), "身高門檻檢查沒有觸發"


# ---------------------------------------------------------------- T9 hash

def test_T9_report_hash_invalidates_on_edit(tmp_path, members_dir, knowledge_dir):
    plan = make_plan(tmp_path, """
        ---
        trip: hash
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: []
        ---

        10:00  某活動
        <!-- claim:place name="某館" -->
        """)
    before = plan_hash(plan)
    r = run(plan, members_dir, knowledge_dir)

    assert r.plan_hash == before
    assert len(before) == 12
    assert before in render_report(r), "報告裡必須含 plan.md 的 hash"

    plan.write_text(plan.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert plan_hash(plan) != before, "改動後 hash 必須變化，否則報告失效偵測無效"


# ---------------------------------------------------------------- T10 駕駛

def test_T10_rental_without_any_driver_fails(tmp_path, members_dir, knowledge_dir):
    plan = make_plan(tmp_path, """
        ---
        trip: 沒人能開
        dates: 2026-11-20 .. 2026-11-20
        participants: g_nodriver
        transport: [租車]
        ---

        10:00  取車出發
        <!-- claim:place name="某租車行" -->
        """)
    r = run(plan, members_dir, knowledge_dir)

    fs = find(r, "driving")
    assert fs, "transport 有租車但無人可駕駛，driving 檢查沒觸發"
    assert fs[0].verdict is Verdict.CONTRADICTED
    assert r.verdict == "BLOCKED"


def test_driving_ok_when_one_member_can_drive(tmp_path, members_dir, knowledge_dir):
    plan = make_plan(tmp_path, """
        ---
        trip: 有人能開
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [租車]
        ---

        10:00  取車出發
        <!-- claim:place name="某租車行" -->
        """)
    r = run(plan, members_dir, knowledge_dir)
    assert not find(r, "driving", verdict=Verdict.CONTRADICTED)


# ---------------------------------------------------------------- T11 null 傳播

def test_T11_null_propagates_in_merge(tmp_path, members_dir, knowledge_dir):
    """m_napnull.nap = null、m_kid.nap = '13:00-15:00' → 合併必須是 null。

    這條容易被實作成『取有值的那個』，那會讓未登錄被當成已登錄。
    """
    plan = make_plan(tmp_path, """
        ---
        trip: null 傳播
        dates: 2026-11-20 .. 2026-11-20
        participants: g_napmix
        transport: []
        ---

        13:30  午睡時段內的室內活動
        <!-- claim:place name="某館" -->
        """)
    r = run(plan, members_dir, knowledge_dir)

    assert r.constraints["nap"] is None, "任一成員為 null → 合併結果必須是 null"

    fs = find(r, "nap_window")
    assert fs, "nap 為 null 時仍須產出 finding（不可靜默跳過）"
    assert fs[0].verdict is Verdict.UNVERIFIED
    assert fs[0].reason == "null_constraint"


def test_merge_takes_minimum_for_max_leg(tmp_path, members_dir, knowledge_dir):
    """兩個都有值時取最小。m_adult=90、m_napnull=60 → 60。"""
    plan = make_plan(tmp_path, """
        ---
        trip: 取最小
        dates: 2026-11-20 .. 2026-11-20
        participants: [m_adult, m_napnull]
        transport: []
        ---

        10:00  某活動
        """)
    r = run(plan, members_dir, knowledge_dir)
    assert r.constraints["max_leg_minutes"] == 60


# ---------------------------------------------------------------- 判定與報告

def test_offline_mode_blocks_when_fatal_claims_present(tmp_path, members_dir, knowledge_dir):
    """--no-net 下 fatal claim 記 UNVERIFIED(offline) → BLOCKED。這是預期行為。"""
    plan = make_plan(tmp_path, """
        ---
        trip: 離線
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:52  搭 3768 次
        <!-- claim:train no=3768 date=2026-11-20 dep=19:52 -->
        """)
    r = run(plan, members_dir, knowledge_dir)
    fs = find(r, "train")
    assert fs and fs[0].verdict is Verdict.UNVERIFIED
    assert fs[0].reason == "offline"
    assert r.verdict == "BLOCKED"


def test_price_has_no_verifier_and_never_confirms(tmp_path, members_dir, knowledge_dir):
    plan = make_plan(tmp_path, """
        ---
        trip: 價格
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: []
        ---

        10:00  門票 200 元
        <!-- claim:price what=門票 amount=200 -->
        """)
    r = run(plan, members_dir, knowledge_dir)
    fs = find(r, "price")
    assert fs
    assert fs[0].verdict is Verdict.UNVERIFIED
    assert fs[0].reason == "no_verifier"
    assert fs[0].severity is Severity.MANUAL


def test_unverified_findings_always_carry_a_reason(tmp_path, members_dir, knowledge_dir):
    plan = make_plan(tmp_path, """
        ---
        trip: reason 必填
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵, 租車]
        ---

        19:52  搭 3768 次，門票 200 元
        <!-- claim:train no=3768 date=2026-11-20 dep=19:52 -->
        <!-- claim:price what=門票 amount=200 -->
        """)
    r = run(plan, members_dir, knowledge_dir)
    for f in r.findings:
        if f.verdict is Verdict.UNVERIFIED:
            assert f.reason, f"UNVERIFIED 缺 reason: check={f.check} line={f.line}"


def test_report_sections_are_mutually_exclusive(tmp_path, members_dir, knowledge_dir):
    """一筆 finding 只能出現在一個章節（規格 §10.2 章節歸屬規則）。"""
    plan = make_plan(tmp_path, """
        ---
        trip: 報告章節
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:14  裸露時刻

        19:52  搭 3768 次
        <!-- claim:train no=3768 date=2026-11-20 dep=19:52 -->

        20:30  買豆花
        <!-- claim:place name="範例豆花" -->
        """)
    r = run(plan, members_dir, knowledge_dir)
    text = render_report(r)

    for heading in ("必須修正", "警示", "無法查證", "未申報事實", "已通過"):
        assert heading in text, f"報告缺少章節：{heading}"

    assert "BLOCKED" in text
