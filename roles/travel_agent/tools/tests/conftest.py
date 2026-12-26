"""共用 fixture。

刻意不使用專案真實的 members/ 與 knowledge/：測試必須是決定性的，
不能因為使用者更新了 member3.md 就變紅或變綠。
"""
import sys
import textwrap
from pathlib import Path

import pytest

# 讓 tests 能 import 到 tools/ 底下的實作
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _w(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    """No test may use real keys or write outside its temp folder."""
    for name in ("GOOGLE_MAPS_API_KEY", "TDX_CLIENT_ID", "TDX_CLIENT_SECRET", "TRAVEL_SECRETS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TRAVEL_CACHE_DIR", str(tmp_path / "default_cache"))


@pytest.fixture
def members_dir(tmp_path: Path) -> Path:
    """一組決定性的成員資料。

    m_adult      成人，可駕駛
    m_nodrive    成人，不可駕駛
    m_kid        幼童，午睡 13:00-15:00，身高 100cm，max_leg_minutes = null
    m_napnull    幼童，nap 為 null（測 null 傳播）
    """
    d = tmp_path / "members"

    _w(d / "m_adult.md", """
        ---
        id: m_adult
        role: adult
        birth: null
        height_cm: null
        height_cm_asof: null
        constraints:
          nap: null
          max_leg_minutes: 90
          max_walk_minutes: null
          walk_pace: normal
          stroller: false
          wheelchair: false
          stairs_ok: true
          crowd_tolerance: low
        diet:
          avoid: []
          allergies: []
          spicy_ok: true
        needs: []
        driving:
          can_drive: true
        ---
        """)

    _w(d / "m_nodrive.md", """
        ---
        id: m_nodrive
        role: adult
        birth: null
        height_cm: null
        height_cm_asof: null
        constraints:
          nap: null
          max_leg_minutes: 90
          max_walk_minutes: null
          walk_pace: normal
          stroller: false
          wheelchair: false
          stairs_ok: true
          crowd_tolerance: medium
        diet:
          avoid: []
          allergies: []
          spicy_ok: true
        needs: []
        driving:
          can_drive: false
        ---
        """)

    _w(d / "m_kid.md", """
        ---
        id: m_kid
        role: child
        birth: null
        height_cm: 100
        height_cm_asof: 2026-09
        constraints:
          nap: "13:00-15:00"
          max_leg_minutes: null
          max_walk_minutes: null
          walk_pace: slow
          stroller: null
          wheelchair: false
          stairs_ok: true
          crowd_tolerance: low
        diet:
          avoid: []
          allergies: []
          spicy_ok: false
        needs: [兒童椅]
        driving:
          can_drive: false
        ---
        """)

    _w(d / "m_napnull.md", """
        ---
        id: m_napnull
        role: child
        birth: null
        height_cm: 110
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
        """)

    # 群組
    _w(d / "g_full.md", """
        ---
        id: g_full
        members: [m_adult, m_nodrive, m_kid]
        origin: "範例市示範區範例路 1 號"
        defaults:
          transport_pref: [高鐵, 租車]
          indoor_first: true
          avoid_crowds: true
          rain_threshold: 0.6
          meal_first: true
        budget:
          per_day: null
          currency: TWD
        ---
        """)

    _w(d / "g_nodriver.md", """
        ---
        id: g_nodriver
        members: [m_nodrive, m_kid]
        origin: "範例市示範區範例路 1 號"
        defaults:
          transport_pref: [台鐵]
          indoor_first: true
          avoid_crowds: true
          rain_threshold: 0.6
          meal_first: true
        budget:
          per_day: null
          currency: TWD
        ---
        """)

    # 一個 nap 為 null、一個有值 → 合併必須是 null（null 傳播）
    _w(d / "g_napmix.md", """
        ---
        id: g_napmix
        members: [m_napnull, m_kid]
        origin: "範例市示範區範例路 1 號"
        defaults:
          transport_pref: []
          indoor_first: true
          avoid_crowds: true
          rain_threshold: 0.6
          meal_first: true
        budget:
          per_day: null
          currency: TWD
        ---
        """)

    _w(d / "_index.md", "# 測試用成員索引\n")
    return d


@pytest.fixture
def knowledge_dir(tmp_path: Path) -> Path:
    """一地點一檔的知識庫（frontmatter = 資料，body = 筆記）。

    刻意把欄位順序寫得跟 knowledge/venues/_index.md 的 schema 不同順序，
    以確保實作是按「欄位名」讀，不是按位置讀。
    """
    d = tmp_path / "knowledge"

    _w(d / "traps.md", "# 測試用陷阱庫（純散文，閘門不讀）\n")

    # 觀察名單中的店（原 blacklist.md 的角色，現在是 status 欄位）
    _w(d / "venues" / "v-watch.md", """
        ---
        status_since: 2026-11-20
        status: watch
        id: v-watch
        name: 範例豆花
        aliases: []
        area: 乙市乙村
        address: null
        indoor: true
        category: restaurant
        hours:
          mon: null
          tue: null
          wed: null
          thu: null
          fri: null
          sat: null
          sun: null
        last_admission: null
        closed_note: null
        tickets: { full: null, concession: null, currency: TWD }
        height_gates: []
        kid: { suitable: null, typical_minutes: null, facilities: [] }
        crowd: null
        parking: null
        status_reason: 近期評價非常差
        verified: { logistics: 2026-11-20, quality: null }
        sources: []
        ---

        ## 筆記
        推薦失誤案例。
        """)

    # 有身高門檻的場館（原本被寫死在 constraints.py 裡的那一筆）
    _w(d / "venues" / "v-height.md", """
        ---
        id: v-height
        name: 示範機器人館
        aliases: [示範機器人]
        area: 範例市區
        address: 範例市中區樣本路461巷5號
        indoor: true
        category: museum
        hours:
          mon: null
          tue: "09:30-17:00"
          wed: "09:30-17:00"
          thu: "09:30-17:00"
          fri: "09:30-17:00"
          sat: "09:30-17:00"
          sun: "09:30-17:00"
        last_admission: "16:00"
        closed_note: null
        tickets: { full: 200, concession: null, currency: TWD }
        height_gates:
          - under_cm: 100
            effect: free
            note: 100公分以下免費
            confidence: 官網
        kid: { suitable: true, typical_minutes: 90, facilities: [] }
        crowd: medium
        parking: 館內免費停車場
        status: ok
        status_reason: null
        status_since: null
        verified: { logistics: 2026-08-22, quality: null }
        sources: []
        ---
        """)

    # 另一個有身高門檻的場館：禁止入場（effect: denied），且門檻不同
    _w(d / "venues" / "v-denied.md", """
        ---
        id: v-denied
        name: 示範風呂
        aliases: []
        area: 範例溫泉區
        address: null
        indoor: true
        category: hotel
        hours:
          mon: null
          tue: null
          wed: null
          thu: null
          fri: null
          sat: null
          sun: null
        last_admission: null
        closed_note: null
        tickets: { full: null, concession: null, currency: TWD }
        height_gates:
          - under_cm: 95
            effect: denied
            note: 未滿95cm不可入場
            confidence: 飯店資訊
        kid: { suitable: true, typical_minutes: null, facilities: [] }
        crowd: null
        parking: null
        status: ok
        status_reason: null
        status_since: null
        verified: { logistics: 2026-07-18, quality: null }
        sources: []
        ---
        """)

    # 普通地點，什麼都不該觸發
    _w(d / "venues" / "v-plain.md", """
        ---
        id: v-plain
        name: 某館
        aliases: []
        area: 乙市乙村
        address: null
        indoor: true
        category: museum
        hours:
          mon: closed
          tue: "09:00-17:00"
          wed: "09:00-17:00"
          thu: "09:00-17:00"
          fri: "09:00-17:00"
          sat: "09:00-17:00"
          sun: "09:00-17:00"
        last_admission: "16:30"
        closed_note: null
        tickets: { full: 80, concession: 60, currency: TWD }
        height_gates: []
        kid: { suitable: true, typical_minutes: 90, facilities: [] }
        crowd: low
        parking: null
        status: ok
        status_reason: null
        status_since: null
        verified: { logistics: 2026-09-26, quality: null }
        sources: []
        ---
        """)

    # 未查證的線索：純散文，沒有 frontmatter，實作必須忽略
    _w(d / "venues" / "_candidates.md", """
        # 候選線索（未查證）

        | 店家 | 狀態 |
        |---|---|
        | 姑姑雞鹽酥雞 | agy 單方提供，未證實 |
        """)

    _w(d / "routes.md", """
        ---
        routes:
          - from: 甲地
            to: 某館
            to_id: v-plain
            mode: drive
            est_minutes: 20
            est_source: 測試
            actual_minutes: null
            actual_date: null
            distance_km: null
            note: null
        ---

        ## 筆記
        """)
    return d


def make_plan(tmp_path: Path, body: str, name: str = "plan.md") -> Path:
    """寫一份行程並回傳路徑。body 會被 dedent。"""
    return _w(tmp_path / "trip" / name, body)
