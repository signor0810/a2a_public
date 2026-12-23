"""未申報掃描：區分「行程自己的時刻」與「外部事實」（2026-10-04 修正誤報）。

背景：2026-10-04 甲地行程，約束 0 違規、兩個 hours claim 都經 Google 確認，
但掃描把行程表的時段（15:20、16:45…）全當成未申報事實，報了 31 筆，判定永遠 BLOCKED。

🔴 底線（不可退讓）：**含交通字眼的行**不享有任何豁免——
支線「19:52 發車」那種班次時刻，就算寫在行程表時段欄，也必須被抓。
"""
from conftest import make_plan
from validator import Severity, validate


def run(tmp_path, members_dir, knowledge_dir, body):
    plan = make_plan(tmp_path, f"""
        ---
        trip: 掃描
        dates: 2026-10-04 .. 2026-10-04
        participants: g_full
        transport: [自駕]
        ---

        {body}
        """)
    return validate(plan, members_dir=members_dir, knowledge_dir=knowledge_dir, no_net=True)


def undeclared(r):
    return [f for f in r.findings if f.check == "undeclared"]


def tokens(r):
    return {f.asserted for f in undeclared(r)}


# ── 豁免：行程自己的時刻 ──────────────────────────────────────────────

def test_schedule_table_slot_is_not_a_fact(tmp_path, members_dir, knowledge_dir):
    r = run(tmp_path, members_dir, knowledge_dir, "| 15:30–16:45 | 示範館，免費 |")
    assert not undeclared(r)


def test_line_leading_time_is_not_a_fact(tmp_path, members_dir, knowledge_dir):
    r = run(tmp_path, members_dir, knowledge_dir, "15:20  從家出發，車程約 5 分")
    assert not undeclared(r)


def test_reference_to_scheduled_slot_is_not_a_fact(tmp_path, members_dir, knowledge_dir):
    body = "| 17:00–18:15 | 晚餐 |\n\n小提醒：17:00 前入座最穩"
    r = run(tmp_path, members_dir, knowledge_dir, body)
    assert not undeclared(r)


def test_hours_range_declared_elsewhere_is_not_repeated_as_undeclared(tmp_path, members_dir, knowledge_dir):
    body = ('| 15:30–16:45 | 示範館 |\n'
            '<!-- claim:hours name="示範館" open=08:30 close=17:00 -->\n\n'
            '| 示範館今天營業 08:30–17:00 | ✅ |')
    r = run(tmp_path, members_dir, knowledge_dir, body)
    assert not undeclared(r)


def test_member_nap_window_mention_is_not_a_fact(tmp_path, members_dir, knowledge_dir):
    # g_full 含 m_kid，nap = 13:00-15:00
    r = run(tmp_path, members_dir, knowledge_dir, "> 約束：午睡 13:00–15:00 已在出發前結束")
    assert not undeclared(r)


# ── 仍然要抓：外部事實 ────────────────────────────────────────────────

def test_transit_slot_in_schedule_table_is_still_fatal(tmp_path, members_dir, knowledge_dir):
    r = run(tmp_path, members_dir, knowledge_dir, "| 19:52 | 台鐵沙崙站發車（區間車 3768 次） |")
    fs = undeclared(r)
    assert any(f.asserted == "19:52" and f.severity is Severity.FATAL for f in fs)
    assert any("3768" in (f.asserted or "") for f in fs)


def test_hsr_slot_is_still_fatal(tmp_path, members_dir, knowledge_dir):
    r = run(tmp_path, members_dir, knowledge_dir, "| **17:34** | **高鐵甲地站發車** |")
    assert any(f.asserted == "17:34" and f.severity is Severity.FATAL for f in undeclared(r))


def test_last_train_time_in_prose_is_still_fatal(tmp_path, members_dir, knowledge_dir):
    r = run(tmp_path, members_dir, knowledge_dir, "| 21:00–22:00 | 散步 |\n\n注意：末班車 22:45")
    assert "22:45" in tokens(r)


def test_undeclared_opening_hours_in_prose_still_flagged(tmp_path, members_dir, knowledge_dir):
    r = run(tmp_path, members_dir, knowledge_dir, "| 15:00–16:00 | 逛街 |\n\n附近的店營業 10:00–21:00")
    assert "10:00–21:00" in tokens(r)


def test_slot_exemption_does_not_cover_other_times_on_same_row(tmp_path, members_dir, knowledge_dir):
    # 只豁免行首時段；同一行後面冒出的時刻（例如營業到 21:30）仍是事實
    r = run(tmp_path, members_dir, knowledge_dir, "| 17:00–18:15 | 示範壽司，營業到 21:30 |")
    assert "21:30" in tokens(r)
    assert "17:00–18:15" not in tokens(r)


def test_digits_inside_urls_are_not_phone_or_time(tmp_path, members_dir, knowledge_dir):
    # 2026-10-04 實測：工商時報網址 .../news/20250327701982-431401 被當成電話
    body = ("| 15:00–16:00 | 逛街 |\n\n"
            "來源：[工商時報](https://www.ctee.com.tw/news/20250327701982-431401)、"
            "<https://example.com/a?t=10:30>")
    r = run(tmp_path, members_dir, knowledge_dir, body)
    assert not undeclared(r)


def test_phone_outside_url_still_flagged(tmp_path, members_dir, knowledge_dir):
    r = run(tmp_path, members_dir, knowledge_dir, "| 15:00–16:00 | 逛街 |\n\n電話 03-366-4066")
    assert any("4066" in (f.asserted or "") for f in undeclared(r))


def test_dates_and_prices_are_not_phones(tmp_path, members_dir, knowledge_dir):
    r = run(tmp_path, members_dir, knowledge_dir, "| 15:00–16:00 | 逛街 |\n\n開幕日 2026-10-04，編號 20250327")
    assert not any(f.message.startswith("未申報電話") for f in undeclared(r))
