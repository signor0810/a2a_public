"""Google Places API (New) verifier — 閘門規格 §5.2 階段 3。

計費設計（2026-09-28 官方價目，每 SKU 每月免費額度）：
  名稱 → place_id      Text Search Pro（5,000 次免費）——要 displayName 才能確認不是同名分店
  營業時間／評分／歇業  Place Details Enterprise（1,000 次免費）
  最近評論             Place Details Enterprise + Atmosphere（1,000 次免費）——**只有 rating claim 才要**
place_id 寫進 knowledge/venues/registry.yaml，之後不再搜尋。

金鑰（與 TDX 相同，永遠不印出）：
  1. 環境變數 GOOGLE_MAPS_API_KEY
  2. TRAVEL_SECRETS（或 --secrets-file）指定的檔案
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import time
from typing import Any

import yaml

from .models import Claim, Event, Finding, Severity, Verdict
from .paths import cache_dir as default_cache_dir

class PlacesClient:
    SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
    DETAILS_URL = "https://places.googleapis.com/v1/places/{id}"
    SEARCH_MASK = "places.id,places.displayName,places.formattedAddress"
    DETAIL_MASK = ("id,displayName,formattedAddress,businessStatus,"
                   "regularOpeningHours,currentOpeningHours,rating,userRatingCount")
    REVIEW_MASK = DETAIL_MASK + ",reviews"
    # 快取 TTL（§9）：搜尋 30 天、營業時間 7 天、含評論 1 天
    TTL = {"search": 30 * 86400, "details": 7 * 86400, "reviews": 86400}

    def __init__(self, api_key: str | None = None, cache_dir: Path | None = None, max_calls: int | None = None):
        self.api_key = api_key
        self.root = default_cache_dir(cache_dir)
        self.cache_dir = self.root / "places"
        self.max_calls = max_calls          # billed requests allowed for this cache folder; None = no cap
        self.calls = 0
        self.cache_hits = 0

    # ── 金鑰 ──
    def _key(self) -> str:
        if self.api_key:
            return self.api_key
        k = os.environ.get("GOOGLE_MAPS_API_KEY")
        if k:
            return k
        for p in (os.environ.get("TRAVEL_SECRETS"),):
            if p and Path(p).exists():
                for line in Path(p).read_text(encoding="utf-8").splitlines():
                    if line.strip().startswith("GOOGLE_MAPS_API_KEY="):
                        v = line.split("=", 1)[1].strip().strip('"').strip("'")
                        if v:
                            return v
        raise RuntimeError("GOOGLE_MAPS_API_KEY 未設定（環境變數，或 --secrets-file／TRAVEL_SECRETS 指的檔案）")

    # ── 快取 ──
    def _cached(self, kind: str, subject: str, fetch):
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        f = self.cache_dir / f"{kind}_{hashlib.sha1(subject.encode('utf-8')).hexdigest()}.json"
        if f.exists():
            try:
                c = json.loads(f.read_text(encoding="utf-8"))
                if time.time() - c["fetched_at"] < self.TTL[kind]:
                    self.cache_hits += 1
                    return c["payload"]
            except Exception:
                pass
        if self.max_calls is not None:
            self._spend()
        payload = fetch()
        self.calls += 1
        f.write_text(json.dumps({"fetched_at": time.time(), "payload": payload}, ensure_ascii=False), encoding="utf-8")
        return payload

    def _spend(self) -> None:
        """Count a billed request before sending it; the counter is shared by every call using this cache folder."""
        counter = self.root / "places_calls.txt"
        used = int(counter.read_text(encoding="utf-8")) if counter.exists() else 0
        if used >= self.max_calls:
            raise RuntimeError(f"Places 查詢上限 {self.max_calls} 次已用完（已用 {used}）")
        self._key()                           # no key = nothing is sent, so nothing is counted
        counter.write_text(str(used + 1), encoding="utf-8")

    def _request(self, method: str, url: str, mask: str, body: dict | None = None) -> dict:
        import requests
        headers = {"X-Goog-Api-Key": self._key(), "X-Goog-FieldMask": mask}
        params = None if body else {"languageCode": "zh-TW", "regionCode": "TW"}
        r = requests.request(method, url, headers=headers, json=body, params=params, timeout=20)
        if r.status_code != 200:
            raise RuntimeError(f"Places HTTP {r.status_code}: {r.text[:200]}")
        return r.json()

    def search_text(self, query: str) -> list[dict]:
        body = {"textQuery": query, "languageCode": "zh-TW", "regionCode": "TW", "pageSize": 5}
        return self._cached("search", query,
                            lambda: self._request("POST", self.SEARCH_URL, self.SEARCH_MASK, body).get("places", []))

    RICH_MASK = ("places.id,places.displayName,places.formattedAddress,places.location,places.businessStatus,"
                 "places.rating,places.userRatingCount,places.regularOpeningHours.weekdayDescriptions")

    def search_text_rich(self, query: str) -> list[dict]:
        """Text Search Enterprise：一次拿到評分、歇業、營業時間（每月 1,000 次免費），省掉逐家 details。"""
        body = {"textQuery": query, "languageCode": "zh-TW", "regionCode": "TW", "pageSize": 5}
        return self._cached("details", "rich:" + query,
                            lambda: self._request("POST", self.SEARCH_URL, self.RICH_MASK, body).get("places", []))

    def get_details(self, place_id: str, with_reviews: bool = False) -> dict:
        kind = "reviews" if with_reviews else "details"
        mask = self.REVIEW_MASK if with_reviews else self.DETAIL_MASK
        return self._cached(kind, place_id,
                            lambda: self._request("GET", self.DETAILS_URL.format(id=place_id), mask))


# ── 正規化 ────────────────────────────────────────────────────────────

# Google 偶爾回傳簡體地址（2026-10-04：「台北市内湖区康宁路」），地址常用字對齊成繁體
_S2T = str.maketrans("区内宁湾门东兴乡镇凤龙丰云厂广汤阳", "區內寧灣門東興鄉鎮鳳龍豐雲廠廣湯陽")


def _norm(s: str) -> str:
    s = re.sub(r"\s+", "", s or "").translate(_S2T).replace("臺", "台").lower()
    s = re.sub(r"^\d{3,6}", "", s)       # 郵遞區號
    return s.removeprefix("台灣")


_ROAD_NO = re.compile(
    r"([^\d市區鄉鎮村里]+?(?:路|街|大道)(?:[一二三四五六七八九十]+段)?(?:\d+巷)?(?:\d+弄)?)"
    r"(\d+(?:[-之]\d+)?)號")


def _road_no(addr: str) -> tuple[str, str] | None:
    m = _ROAD_NO.search(_norm(addr))
    return (m.group(1), m.group(2)) if m else None


def _name_matches(claimed: str, candidate: str) -> bool:
    """行程店名的每個空白分隔片段都要出現在 Google 名稱裡。

    「示範壽司 甲園店」對「スシロー示範壽司 範例甲園店」✅；對「スシロー示範壽司 範例國際路店」❌（同名分店）。
    單一片段時也接受 Google 名稱被行程名稱包含（行程寫全名、Google 寫簡稱）。
    """
    cand = _norm(candidate)
    parts = [_norm(p) for p in claimed.split() if _norm(p)]
    if not cand or not parts:
        return False
    if all(p in cand for p in parts):
        return True
    return len(parts) == 1 and len(cand) >= 2 and cand in parts[0]


def _hm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def _fmt(mins: int) -> str:
    mins = max(0, min(mins, 1440))
    return f"{mins // 60:02d}:{mins % 60:02d}"


def _google_weekday(d: date) -> int:
    return (d.weekday() + 1) % 7      # Python 週一=0；Google 週日=0


def _intervals_for(details: dict, d: date) -> list[tuple[int, int]] | None:
    """當日營業區間（分鐘）。優先用 currentOpeningHours（含特殊休館日），涵蓋不到才用 regular。"""
    cur = (details.get("currentOpeningHours") or {}).get("periods") or []
    dated = [p for p in cur if p.get("open", {}).get("date")]
    if dated:
        # 涵蓋未來 7 天；「當天休館」時那天沒有 period，所以從最晚日期往回推 6 天，而不是從最早日期
        last = max(date(**p["open"]["date"]) for p in dated)
        if last - timedelta(days=6) <= d <= last:
            return [_interval(p) for p in dated if date(**p["open"]["date"]) == d]
    reg = (details.get("regularOpeningHours") or {}).get("periods")
    if reg is None:
        return None
    wd = _google_weekday(d)
    return [_interval(p) for p in reg if p.get("open", {}).get("day") == wd]


def _interval(p: dict) -> tuple[int, int]:
    o = p["open"]
    start = o.get("hour", 0) * 60 + o.get("minute", 0)
    c = p.get("close")
    if not c:                         # 只有 open 沒有 close = 24 小時營業
        return (0, 1440)
    end = c.get("hour", 0) * 60 + c.get("minute", 0)
    if c.get("day") != o.get("day") or end <= start:
        end += 1440                   # 跨夜
    return (start, end)


# ── 主流程 ────────────────────────────────────────────────────────────

def load_registry(path: Path) -> dict[str, Any]:
    if path.exists():
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {}


def save_registry(path: Path, reg: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    head = "# 店名 → Google place_id（閘門自動寫入，省搜尋配額）。可手動刪除某筆讓它重查。\n"
    path.write_text(head + yaml.safe_dump(reg, allow_unicode=True, sort_keys=True), encoding="utf-8")


def evaluate_places_claim(claim: Claim, client: Any, registry: dict[str, Any],
                          event: Event | None, plan_date: date | None, stats: dict[str, int]) -> list[Finding]:
    name = claim.args["name"]
    addr = claim.args.get("addr")

    def f(verdict, msg, reason=None, asserted=None, actual=None, source="places"):
        return Finding(line=claim.line, check=claim.type, severity=claim.severity, verdict=verdict,
                       asserted=asserted, actual=actual, reason=reason, source=source, message=msg)

    try:
        # 1. 名稱 → place_id
        entry = registry.get(name)
        if entry:
            pid = entry["place_id"]
            stats["cache"] += 1
        else:
            results = client.search_text(f"{name} {addr}" if addr else name)
            stats["calls"] += 1
            hit = next((r for r in results if _name_matches(name, r.get("displayName", {}).get("text", ""))), None)
            if not hit:
                cands = "、".join(r.get("displayName", {}).get("text", "?") for r in results[:3]) or "（無結果）"
                return [f(Verdict.UNVERIFIED, f"Places 找不到名稱相符的「{name}」；候選：{cands}", reason="no_match")]
            pid = hit["id"]
            registry[name] = {"place_id": pid, "display_name": hit["displayName"]["text"],
                              "address": hit.get("formattedAddress"), "resolved": date.today().isoformat()}

        # 2. 詳細資料
        d = client.get_details(pid, with_reviews=(claim.type == "rating"))
        stats["calls"] += 1
    except Exception as exc:  # §5.4：任何工具失敗 → UNVERIFIED，絕不降級為 CONFIRMED
        return [f(Verdict.UNVERIFIED, f"Places 查詢失敗（{type(exc).__name__}: {exc}）", reason="tool_error")]

    src = f"places:{pid}"
    status = d.get("businessStatus")
    if status == "CLOSED_PERMANENTLY":
        return [f(Verdict.CONTRADICTED, f"「{name}」Google 標示**已永久歇業**", actual="CLOSED_PERMANENTLY", source=src)]
    if status == "CLOSED_TEMPORARILY":
        return [f(Verdict.CONTRADICTED, f"「{name}」Google 標示**暫停營業**", actual="CLOSED_TEMPORARILY", source=src)]

    if claim.type == "hours":
        return _check_hours(claim, d, event, plan_date, f, src)
    if claim.type == "place":
        return _check_place(addr, d, f, src)
    return _check_rating(claim, d, plan_date, f, src)


def _check_hours(claim, d, event, plan_date, f, src) -> list[Finding]:
    name = claim.args["name"]
    if plan_date is None:
        return [f(Verdict.UNVERIFIED, "無法決定日期（claim 無 date、frontmatter 無 dates）", reason="missing_args", source=src)]
    iv = _intervals_for(d, plan_date)
    if iv is None:
        return [f(Verdict.UNVERIFIED, f"Places 沒有「{name}」的營業時間資料", reason="no_data", source=src)]
    actual = "、".join(f"{_fmt(a)}–{_fmt(b)}" for a, b in iv) or "公休"
    if not iv:
        return [f(Verdict.CONTRADICTED, f"「{name}」{plan_date} 當天公休", actual="公休", source=src)]

    out = []
    # 行程寫的營業時間：開門不能早於實際最早、關門不能晚於實際最晚
    o, c = claim.args.get("open"), claim.args.get("close")
    if o and _hm(o) < min(a for a, _ in iv):
        out.append(f(Verdict.CONTRADICTED, f"行程寫 {o} 開門，實際 {actual}", asserted=o, actual=actual, source=src))
    if c and _hm(c) > max(b for _, b in iv):
        out.append(f(Verdict.CONTRADICTED, f"行程寫營業到 {c}，實際 {actual}", asserted=c, actual=actual, source=src))
    # 這一行的停留時段必須完整落在某一個營業區間內（不能卡到午休或打烊）
    if event and event.start:
        s = _hm(event.start)
        e = _hm(event.end) if event.end else s
        if not any(a <= s and e <= b for a, b in iv):
            span = f"{event.start}–{event.end}" if event.end else event.start
            out.append(f(Verdict.CONTRADICTED, f"停留 {span} 不在營業時間內（實際 {actual}）",
                         asserted=span, actual=actual, source=src))
    return out or [f(Verdict.CONFIRMED, f"「{name}」{plan_date} 營業 {actual}", actual=actual, source=src)]


def _check_place(addr, d, f, src) -> list[Finding]:
    actual = d.get("formattedAddress", "")
    if not addr:
        return [f(Verdict.CONFIRMED, f"存在且營業中：{actual}", actual=actual, source=src)]
    a, b = _norm(addr), _norm(actual)
    if a in b or b in a:
        return [f(Verdict.CONFIRMED, f"地址相符：{actual}", asserted=addr, actual=actual, source=src)]
    ra, rb = _road_no(addr), _road_no(actual)
    if ra and rb:
        if ra == rb:
            return [f(Verdict.CONFIRMED, f"地址相符：{actual}", asserted=addr, actual=actual, source=src)]
        return [f(Verdict.CONTRADICTED, f"地址不符：行程「{addr}」，Google「{actual}」", asserted=addr, actual=actual, source=src)]
    return [f(Verdict.UNVERIFIED, f"地址格式無法比對：行程「{addr}」，Google「{actual}」",
              reason="addr_unparsed", asserted=addr, actual=actual, source=src)]


def _check_rating(claim, d, plan_date, f, src) -> list[Finding]:
    rating, count = d.get("rating"), d.get("userRatingCount")
    if rating is None:
        return [f(Verdict.UNVERIFIED, "Places 無評分資料", reason="no_data", source=src)]
    times = sorted(r["publishTime"][:10] for r in d.get("reviews") or [] if r.get("publishTime"))
    note = f"；最近評論 {times[0]} ～ {times[-1]}" if times else "；無評論資料"
    ref = plan_date or date.today()
    if times and (ref - date.fromisoformat(times[-1])).days > 365:
        note += "（**近期訊號不足**：最新評論超過 1 年）"
    actual = f"{rating}★（{count} 則）"
    mn = claim.args.get("min")
    if mn and float(rating) < float(mn):
        return [f(Verdict.CONTRADICTED, f"評分 {actual} 低於要求 {mn}{note}", asserted=f">={mn}", actual=actual, source=src)]
    return [f(Verdict.CONFIRMED, f"評分 {actual}{note}", actual=actual, source=src)]
