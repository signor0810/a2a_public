"""閘門 階段 2 補測 — 現場測試（真金鑰、真網路）挖出的缺陷。

契約，實作者不得修改。

2026-09-26 用真實金鑰跑一份重現原始錯誤的行程，發現兩件事：

  1. train claim 只報第一個不符項就停止。行程同時寫錯 dep(19:52→19:54) 與
     arr(20:15→20:31)，報告只提了 dep，**完全沒提 20:15 是錯的**——
     而那正是真正會讓人在錯誤時間等車的那一項。
  2. 報告的配額統計永遠是「0 次」，即使實際打了真實 HTTP 請求。
"""
import json
from pathlib import Path

import pytest

from conftest import make_plan
from test_stage2 import FakeTDX, find, load, run
from validator import Verdict, render_report, validate


# ------------------------------------------------- 缺陷 1：只報第一個不符項

def test_all_mismatches_reported_not_just_the_first(tmp_path, members_dir, knowledge_dir):
    """🔴 dep 與 arr 同時錯，兩者都必須出現在報告裡。

    3768 實際：沙崙 19:54 發車、範村 20:31 到。
    行程寫：19:52 發車、20:15 抵範村（20:15 其實是臺南的時間）。
    """
    plan = make_plan(tmp_path, """
        ---
        trip: 兩處都錯
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:52  沙崙搭 3768 次北上，20:15 抵範村
        <!-- claim:train no=3768 date=2026-11-20 dep=19:52 at=範村 arr=20:15 -->
        """)
    client = FakeTDX({("3768", "2026-11-20"): load("tra_3768_2026-11-20.json")})
    r = run(plan, members_dir, knowledge_dir, client)

    bad = find(r, "train", verdict=Verdict.CONTRADICTED)
    assert len(bad) >= 2, (
        f"dep 與 arr 都錯，應至少產出 2 筆 CONTRADICTED，實際 {len(bad)} 筆："
        + " | ".join(f"{f.asserted}->{f.actual}" for f in bad)
    )

    blob = " ".join(f"{f.asserted} {f.actual} {f.message}" for f in bad)
    assert "19:54" in blob, "缺少發車時刻的實際值 19:54"
    assert "20:31" in blob, (
        "缺少到站時刻的實際值 20:31——這是真正會害人的那一項，不可因為 dep 已經錯了就跳過"
    )

    report = render_report(r)
    assert "20:31" in report, "報告正文必須出現 20:31"


def test_report_lists_every_fatal_finding(tmp_path, members_dir, knowledge_dir):
    """報告的『必須修正』筆數要與 fatal 非 CONFIRMED 的 finding 數一致。"""
    plan = make_plan(tmp_path, """
        ---
        trip: 筆數一致
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:52  3768 次，20:15 抵範村
        <!-- claim:train no=3768 date=2026-11-20 dep=19:52 at=範村 arr=20:15 -->
        """)
    client = FakeTDX({("3768", "2026-11-20"): load("tra_3768_2026-11-20.json")})
    r = run(plan, members_dir, knowledge_dir, client)

    n = len(find(r, "train", verdict=Verdict.CONTRADICTED))
    assert f"必須修正 ({n})" in render_report(r), (
        f"報告標題的筆數與實際 finding 數不符（應為 {n}）"
    )


# ------------------------------------------------- 缺陷 2：配額統計永遠是 0

def test_quota_section_counts_real_calls(tmp_path, members_dir, knowledge_dir):
    """打了一次 API，報告的配額就必須是 1 次，不能是 0。"""
    plan = make_plan(tmp_path, """
        ---
        trip: 配額統計
        dates: 2026-11-20 .. 2026-11-20
        participants: g_full
        transport: [台鐵]
        ---

        19:54  搭 3768 次
        <!-- claim:train no=3768 date=2026-11-20 dep=19:54 -->
        """)
    client = FakeTDX({("3768", "2026-11-20"): load("tra_3768_2026-11-20.json")})
    r = run(plan, members_dir, knowledge_dir, client)

    assert len(client.calls) == 1, "前提：這份行程應恰好觸發一次 API 呼叫"
    assert "TDX 0 次" not in render_report(r), (
        "實際打了 1 次 API，報告卻寫 0 次——配額統計沒有接上"
    )
    assert "TDX 1 次" in render_report(r), "報告應寫 TDX 1 次"


def test_quota_reports_cache_hits(tmp_path, members_dir, knowledge_dir):
    """三個 claim 共用同一 (車次, 日期)：1 次 API + 2 次快取命中。"""
    plan = make_plan(tmp_path, """
        ---
        trip: 快取統計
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
    client = FakeTDX({("3768", "2026-11-20"): load("tra_3768_2026-11-20.json")})
    r = run(plan, members_dir, knowledge_dir, client)

    assert len(client.calls) == 1
    report = render_report(r)
    assert "TDX 1 次" in report
    assert "快取 2" in report, (
        "三個 claim 共用一次查詢 → 應顯示 2 次快取命中，實際報告：\n"
        + [ln for ln in report.splitlines() if "TDX" in ln][-1:].__str__()
    )


def test_quota_zero_when_offline(tmp_path, members_dir, knowledge_dir):
    """--no-net 下確實是 0 次，這時候的 0 是對的。"""
    plan = make_plan(tmp_path, """
        ---
        trip: 離線配額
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
    assert client.calls == []
    assert "TDX 0 次" in render_report(r)
