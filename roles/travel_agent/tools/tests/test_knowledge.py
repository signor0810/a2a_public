"""knowledge/ 機器可讀層驗收測試 — 契約，實作者不得修改。

背景：原本 knowledge/venues/{indoor,verified,blacklist}.md 是 Markdown 表格，
閘門靠欄位位置解析（parts[0]=店家、parts[2]=原因）。2026-09-26 實測：

  · 在表格中間插一欄 → 仍抓到店名，但原因欄讀成隔壁欄的值（靜默輸出垃圾）
  · 把日期挪到第一欄   → 完全沒抓到，黑名單店家靜默通過閘門

而身高門檻藏在單元格散文裡（「全票 200<br>**100 cm 以下免費**」），無法穩定解析，
所以 constraints.py 直接寫死示範機器人 100cm、溫泉區 95cm 兩筆加 TODO。

改成一地點一檔、frontmatter 為資料之後，上述失效模式必須從根本消失。
"""
import textwrap
from pathlib import Path

import pytest

from conftest import make_plan
from validator import Severity, Verdict, validate


def find(result, check, *, verdict=None):
    out = [f for f in result.findings if f.check == check]
    if verdict is not None:
        out = [f for f in out if f.verdict is verdict]
    return out


def run(plan, members_dir, knowledge_dir):
    return validate(plan, members_dir=members_dir,
                    knowledge_dir=knowledge_dir, no_net=True)


def add_venue(knowledge_dir: Path, vid: str, body: str) -> Path:
    p = knowledge_dir / "venues" / f"{vid}.md"
    p.write_text(textwrap.dedent(body).lstrip(), encoding="utf-8")
    return p


def plan_visiting(tmp_path, name, *, participants="g_full", transport="[]"):
    return make_plan(tmp_path, f"""
        ---
        trip: 造訪 {name}
        dates: 2026-09-26 .. 2026-09-26
        participants: {participants}
        transport: {transport}
        ---

        10:00  前往 {name}
        <!-- claim:place name="{name}" -->
        """)


# ────────────────────────────────────────── 讀取

def test_venues_loaded_from_individual_files(tmp_path, members_dir, knowledge_dir):
    """一地點一檔要能全部讀到，且不因某個檔有 body 筆記而出錯。"""
    r = run(plan_visiting(tmp_path, "某館"), members_dir, knowledge_dir)
    assert r.verdict in ("BLOCKED", "PASS_WITH_WARNINGS", "PASS")
    assert not find(r, "blacklist"), "status: ok 的地點不該觸發觀察名單"


def test_underscore_files_are_ignored(tmp_path, members_dir, knowledge_dir):
    """_candidates.md 沒有 frontmatter，必須被忽略而非讓程式爆掉。

    「未查證的是線索，不是知識」——它刻意不帶 schema。
    """
    r = run(plan_visiting(tmp_path, "姑姑雞鹽酥雞"), members_dir, knowledge_dir)
    assert not find(r, "blacklist"), "_candidates.md 的內容不該被當成地點資料"


def test_field_order_does_not_matter(tmp_path, members_dir, knowledge_dir):
    """v-watch.md 的 frontmatter 刻意把 status_since / status 寫在 id 之前。

    這是整個遷移的重點：**按欄位名讀，不是按位置讀。**
    """
    r = run(plan_visiting(tmp_path, "範例豆花"), members_dir, knowledge_dir)
    fs = find(r, "blacklist")
    assert fs, "欄位順序被打亂後就讀不到了——實作仍依賴位置"
    assert "近期評價非常差" in fs[0].message, (
        f"原因欄讀錯了：{fs[0].message!r}（不可讀成隔壁欄的值）"
    )


def test_unknown_extra_fields_do_not_break_loading(tmp_path, members_dir, knowledge_dir):
    """schema 之後會長大。多出來的欄位必須被忽略，不可讓載入失敗。"""
    add_venue(knowledge_dir, "v-future", """
        ---
        id: v-future
        name: 未來館
        aliases: []
        area: 測試
        indoor: true
        category: museum
        hours: { mon: null, tue: null, wed: null, thu: null, fri: null, sat: null, sun: null }
        height_gates: []
        kid: { suitable: true, typical_minutes: null, facilities: [] }
        status: ok
        status_reason: null
        verified: { logistics: null, quality: null }
        sources: []
        michelin_stars: 3
        wheelchair_ramp: true
        nested_thing: { a: 1, b: [x, y] }
        ---
        """)
    r = run(plan_visiting(tmp_path, "未來館"), members_dir, knowledge_dir)
    assert r.verdict in ("BLOCKED", "PASS_WITH_WARNINGS", "PASS")


def test_malformed_venue_file_is_reported_not_silently_skipped(tmp_path, members_dir, knowledge_dir):
    """壞掉的 YAML 不可靜默跳過——那會讓黑名單無聲失效。

    可以是拋例外，也可以是產出一筆 finding，但**不可以什麼都不做**。
    """
    add_venue(knowledge_dir, "v-broken", """
        ---
        id: v-broken
        name: [這是壞的
        hours: {{{
        ---
        """)
    plan = plan_visiting(tmp_path, "某館")
    try:
        r = run(plan, members_dir, knowledge_dir)
    except Exception:
        return  # 拋例外也是可接受的處理方式
    blob = " ".join(f"{f.check} {f.message}" for f in r.findings)
    assert "v-broken" in blob or "broken" in blob.lower(), (
        "壞掉的地點檔既沒拋例外也沒出現在報告裡——這正是靜默失效"
    )


# ────────────────────────────────────────── status 取代 blacklist

def test_status_watch_warns_but_does_not_block(tmp_path, members_dir, knowledge_dir):
    r = run(plan_visiting(tmp_path, "範例豆花"), members_dir, knowledge_dir)
    fs = find(r, "blacklist")
    assert fs and fs[0].severity is Severity.MAJOR
    assert all(f.severity is not Severity.FATAL for f in fs)


def test_status_avoid_is_stronger_than_watch(tmp_path, members_dir, knowledge_dir):
    """avoid 必須比 watch 嚴重（否則兩個等級沒有意義）。"""
    add_venue(knowledge_dir, "v-avoid", """
        ---
        id: v-avoid
        name: 絕對別去館
        aliases: []
        area: 測試
        indoor: true
        category: restaurant
        hours: { mon: null, tue: null, wed: null, thu: null, fri: null, sat: null, sun: null }
        height_gates: []
        kid: { suitable: null, typical_minutes: null, facilities: [] }
        status: avoid
        status_reason: 食物中毒事件
        status_since: 2026-09-26
        verified: { logistics: 2026-09-26, quality: 2026-09-26 }
        sources: []
        ---
        """)
    r = run(plan_visiting(tmp_path, "絕對別去館"), members_dir, knowledge_dir)
    fs = find(r, "blacklist")
    assert fs, "status: avoid 沒有被抓出來"
    assert "食物中毒事件" in fs[0].message
    assert fs[0].severity is Severity.FATAL, (
        "avoid 應為 fatal（擋下），才與 watch 的 major 有區別"
    )


def test_aliases_are_matched(tmp_path, members_dir, knowledge_dir):
    """行程可能只寫別名。v-height.md 的 aliases 含「示範機器人」。"""
    r = run(plan_visiting(tmp_path, "示範機器人"), members_dir, knowledge_dir)
    assert find(r, "height_gate"), "用別名「示範機器人」時沒有比對到該地點"


# ────────────────────────────────────────── 身高門檻不再寫死

def test_height_gate_is_data_driven_not_hardcoded(tmp_path, members_dir, knowledge_dir):
    """🔴 決定性測試。

    用一個程式裡絕不可能出現的地點名與門檻。若實作仍寫死示範機器人/溫泉區兩筆，
    這條必定失敗。m_kid 身高 100cm，門檻 101cm → 差 1cm，屬邊界。
    """
    add_venue(knowledge_dir, "v-novel", """
        ---
        id: v-novel
        name: 紫色長頸鹿科學教育中心
        aliases: []
        area: 測試
        indoor: true
        category: museum
        hours: { mon: null, tue: null, wed: null, thu: null, fri: null, sat: null, sun: null }
        height_gates:
          - under_cm: 101
            effect: free
            note: 未滿101公分免費
            confidence: 官網
        kid: { suitable: true, typical_minutes: null, facilities: [] }
        status: ok
        status_reason: null
        verified: { logistics: 2026-09-26, quality: null }
        sources: []
        ---
        """)
    r = run(plan_visiting(tmp_path, "紫色長頸鹿科學教育中心"), members_dir, knowledge_dir)
    fs = find(r, "height_gate")
    assert fs, (
        "沒有觸發身高門檻檢查——身高門檻仍寫死在程式裡，沒有從地點檔讀取"
    )


def test_height_gate_denied_blocks_when_child_too_short(tmp_path, members_dir, knowledge_dir):
    """effect: denied 且小孩不夠高 → 必須擋下，不是警示。

    用一個 90cm 的小孩對上 v-denied 的 95cm 門檻。
    """
    (members_dir / "m_short.md").write_text(textwrap.dedent("""
        ---
        id: m_short
        role: child
        birth: null
        height_cm: 90
        height_cm_asof: 2026-09
        constraints:
          nap: null
          max_leg_minutes: 60
          max_walk_minutes: null
          walk_pace: slow
          stroller: false
          wheelchair: false
          stairs_ok: true
          crowd_tolerance: low
        diet:
          avoid: []
          allergies: []
          spicy_ok: false
        needs: []
        driving:
          can_drive: false
        ---
        """).lstrip(), encoding="utf-8")

    plan = plan_visiting(tmp_path, "示範風呂", participants="[m_adult, m_short]")
    r = run(plan, members_dir, knowledge_dir)
    fs = find(r, "height_gate")
    assert fs, "90cm 對上 95cm 禁入門檻，沒有任何 finding"
    assert any(f.severity is Severity.FATAL for f in fs), (
        "effect: denied 且身高不足 → 該成員根本進不去，必須是 fatal"
    )


def test_height_gate_denied_ok_when_tall_enough(tmp_path, members_dir, knowledge_dir):
    """m_kid 100cm > 95cm 門檻 → denied 不該觸發 fatal。"""
    plan = plan_visiting(tmp_path, "示範風呂", participants="[m_adult, m_kid]")
    r = run(plan, members_dir, knowledge_dir)
    assert not [f for f in find(r, "height_gate") if f.severity is Severity.FATAL], (
        "100cm 已超過 95cm 門檻，不該擋"
    )


def test_height_unknown_is_unverified_not_pass(tmp_path, members_dir, knowledge_dir):
    """成員 height_cm 為 null → 無法檢查，判 UNVERIFIED，不可當成通過。"""
    (members_dir / "m_noheight.md").write_text(textwrap.dedent("""
        ---
        id: m_noheight
        role: child
        birth: null
        height_cm: null
        height_cm_asof: null
        constraints:
          nap: null
          max_leg_minutes: 60
          max_walk_minutes: null
          walk_pace: slow
          stroller: false
          wheelchair: false
          stairs_ok: true
          crowd_tolerance: low
        diet:
          avoid: []
          allergies: []
          spicy_ok: false
        needs: []
        driving:
          can_drive: false
        ---
        """).lstrip(), encoding="utf-8")

    plan = plan_visiting(tmp_path, "示範風呂", participants="[m_adult, m_noheight]")
    r = run(plan, members_dir, knowledge_dir)
    fs = find(r, "height_gate")
    assert fs, "height_cm 未知時仍必須產出 finding（不可靜默跳過）"
    assert any(f.verdict is Verdict.UNVERIFIED for f in fs)


def test_stale_height_measurement_is_unverified(tmp_path, members_dir, knowledge_dir):
    """height_cm_asof 超過 3 個月 → 幼童可能已長高，邊界判斷不可用舊值。

    規格 §8 第 7 條。m_stale 量測於 2026-01，行程在 2026-09。
    """
    (members_dir / "m_stale.md").write_text(textwrap.dedent("""
        ---
        id: m_stale
        role: child
        birth: null
        height_cm: 94
        height_cm_asof: 2026-01
        constraints:
          nap: null
          max_leg_minutes: 60
          max_walk_minutes: null
          walk_pace: slow
          stroller: false
          wheelchair: false
          stairs_ok: true
          crowd_tolerance: low
        diet:
          avoid: []
          allergies: []
          spicy_ok: false
        needs: []
        driving:
          can_drive: false
        ---
        """).lstrip(), encoding="utf-8")

    plan = plan_visiting(tmp_path, "示範風呂", participants="[m_adult, m_stale]")
    r = run(plan, members_dir, knowledge_dir)
    fs = find(r, "height_gate")
    assert fs, "沒有針對過期身高量測產出 finding"
    assert any(f.verdict is Verdict.UNVERIFIED for f in fs), (
        "2026-01 的量測用在 2026-09 的行程上，必須標為無法查證"
    )


# ────────────────────────────────────────── routes.md

def test_routes_frontmatter_is_loaded(tmp_path, members_dir, knowledge_dir):
    """routes.md 改成 frontmatter 之後仍要讀得到，且不因 body 筆記出錯。"""
    from validator import validate as _v
    r = run(plan_visiting(tmp_path, "某館"), members_dir, knowledge_dir)
    # 不斷言具體檢查結果（空間連續性屬階段 4），只確保載入不炸
    assert r.plan_hash and len(r.plan_hash) == 12
