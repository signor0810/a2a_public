from __future__ import annotations

from pathlib import Path
import re
from typing import Any
import yaml


def extract_frontmatter(path: Path) -> dict[str, Any]:
    """從 Markdown 檔案中抽取 YAML frontmatter。
    
    若缺少標準 frontmatter 或 YAML 格式錯誤，拋出 ValueError（不可靜默跳過）。
    """
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    in_fm = False
    fm_lines = []
    has_opening = False
    has_closing = False

    for i, line in enumerate(lines):
        stripped = line.strip()
        if i == 0 and stripped == "---":
            in_fm = True
            has_opening = True
            continue
        elif in_fm:
            if stripped == "---":
                has_closing = True
                break
            fm_lines.append(line)
        else:
            break

    if not has_opening or not has_closing:
        raise ValueError(f"檔案 {path.name} 缺少標準 YAML frontmatter (--- ... ---)")

    try:
        data = yaml.safe_load("\n".join(fm_lines))
    except Exception as e:
        raise ValueError(f"檔案 {path.name} frontmatter YAML 解析失敗: {e}")

    if not isinstance(data, dict):
        raise ValueError(f"檔案 {path.name} frontmatter 內容必須為 mapping (dict)")
    return data


def load_venues(knowledge_dir: Path) -> list[dict[str, Any]]:
    """載入 knowledge/venues/*.md 中的所有地點資料。

    規則：
    1. 忽略底線開頭的檔案（如 _index.md, _candidates.md）
    2. 壞掉的 YAML 拋出例外（不可靜默忽略）
    3. 忽略未知欄位，依欄位名稱取值
    """
    venues_dir = knowledge_dir / "venues"
    if not venues_dir.exists():
        return []

    venues = []
    legacy_files = {"blacklist.md", "indoor.md", "verified.md"}
    for f in venues_dir.glob("*.md"):
        if f.name.startswith("_") or f.name in legacy_files:
            continue
        if not f.is_file():
            continue

        data = extract_frontmatter(f)
        if "id" not in data:
            data["id"] = f.stem
        venues.append(data)

    return venues


def load_routes(knowledge_dir: Path) -> list[dict[str, Any]]:
    """載入 knowledge/routes.md 的 frontmatter。"""
    routes_file = knowledge_dir / "routes.md"
    if not routes_file.exists():
        return []
    try:
        data = extract_frontmatter(routes_file)
        return data.get("routes", [])
    except Exception:
        return []


def match_venues(query: str, venues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """比對查詢字串（地點名/別名/ID）。"""
    q = query.strip()
    if not q:
        return []

    matched = []
    for v in venues:
        v_name = str(v.get("name") or "").strip()
        v_id = str(v.get("id") or "").strip()
        aliases = [str(a).strip() for a in (v.get("aliases") or []) if a]

        # 1. 精確比對
        if q == v_name or q == v_id or q in aliases:
            matched.append(v)
            continue

        # 2. 包含比對
        if v_name and (v_name in q or (len(q) >= 2 and q in v_name)):
            matched.append(v)
            continue

        matched_alias = False
        for a in aliases:
            if a and (a in q or (len(q) >= 2 and q in a)):
                matched.append(v)
                matched_alias = True
                break
        if matched_alias:
            continue

    return matched


def is_asof_stale(plan_dates: str | None, asof_str: Any) -> bool:
    """判斷 height_cm_asof 是否距行程日期超過 3 個月。"""
    if not asof_str:
        return False
    m_asof = re.search(r'(\d{4})-(\d{2})', str(asof_str))
    if not m_asof:
        return False
    asof_y, asof_m = int(m_asof.group(1)), int(m_asof.group(2))

    plan_y, plan_m = 2026, 9
    if plan_dates:
        m_plan = re.search(r'(\d{4})-(\d{2})', str(plan_dates))
        if m_plan:
            plan_y, plan_m = int(m_plan.group(1)), int(m_plan.group(2))

    months_diff = (plan_y - asof_y) * 12 + (plan_m - asof_m)
    return months_diff > 3
