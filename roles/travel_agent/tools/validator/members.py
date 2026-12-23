from __future__ import annotations

from pathlib import Path
from typing import Any
import yaml


def _extract_frontmatter(file_path: Path) -> dict[str, Any]:
    text = file_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    in_fm = False
    fm_lines = []
    for i, line in enumerate(lines):
        stripped = line.strip()
        if i == 0 and stripped == "---":
            in_fm = True
            continue
        elif in_fm:
            if stripped == "---":
                break
            fm_lines.append(line)
        else:
            break
    if fm_lines:
        return yaml.safe_load("\n".join(fm_lines)) or {}
    return {}


def load_and_merge_members(
    participants: str | list[str], members_dir: str | Path
) -> tuple[list[str], dict[str, Any], list[dict[str, Any]]]:
    """載入成員資料並進行約束合併與 null 傳播。"""
    mdir = Path(members_dir)

    member_ids: list[str] = []
    if isinstance(participants, str):
        # 群組檔
        group_file = mdir / f"{participants}.md"
        if not group_file.exists():
            raise FileNotFoundError(f"找不到群組檔: {group_file}")
        group_data = _extract_frontmatter(group_file)
        member_ids = group_data.get("members", [])
    elif isinstance(participants, list):
        member_ids = [str(m) for m in participants]
    else:
        raise ValueError(f"不合法的 participants 型別: {type(participants)}")

    member_dicts: list[dict[str, Any]] = []
    for mid in member_ids:
        mfile = mdir / f"{mid}.md"
        if not mfile.exists():
            raise FileNotFoundError(f"找不到成員檔: {mfile}")
        mdata = _extract_frontmatter(mfile)
        if "id" not in mdata:
            mdata["id"] = mid
        member_dicts.append(mdata)

    # 合併約束
    # 1. nap: 幼童角色任一為 null → null 傳播；否則聯集：有人有時段就用時段。
    #    false／[] = 已確認不需要（和 null = 未知不同）；全員都確認不需要，結果才是 false。
    def nap_of(m):
        return m.get("constraints", {}).get("nap")

    def no_nap(v):
        return v is False or v == []

    naps = [nap_of(m) for m in member_dicts]
    if any(nap_of(m) is None for m in member_dicts if m.get("role") == "child"):
        merged_nap = None
    else:
        times = [v for v in naps if v is not None and not no_nap(v)]
        if times:
            merged_nap = times[0]
        elif naps and all(no_nap(v) for v in naps):
            merged_nap = False
        else:
            merged_nap = None

    # 2. max_leg_minutes: 任一成員為 null → null 傳播；否則取最小值
    max_legs = [m.get("constraints", {}).get("max_leg_minutes") for m in member_dicts]
    if any(x is None for x in max_legs):
        merged_max_leg_minutes = None
    else:
        merged_max_leg_minutes = min(max_legs)

    # 3. max_walk_minutes
    walks = [m.get("constraints", {}).get("max_walk_minutes") for m in member_dicts]
    if any(x is None for x in walks):
        merged_max_walk_minutes = None
    else:
        merged_max_walk_minutes = min(walks)

    # 4. can_drive: 至少一人為 true 即可
    can_drive = any(
        m.get("driving", {}).get("can_drive") is True for m in member_dicts
    )

    # 5. stroller / wheelchair: 任一 true → true
    stroller = any(m.get("constraints", {}).get("stroller") is True for m in member_dicts)
    wheelchair = any(m.get("constraints", {}).get("wheelchair") is True for m in member_dicts)

    # 6. stairs_ok: 任一 false → false
    stairs_ok = not any(m.get("constraints", {}).get("stairs_ok") is False for m in member_dicts)

    # 7. spicy_ok: 任一 false → false
    spicy_ok = not any(m.get("diet", {}).get("spicy_ok") is False for m in member_dicts)

    merged_constraints = {
        "nap": merged_nap,
        "max_leg_minutes": merged_max_leg_minutes,
        "max_walk_minutes": merged_max_walk_minutes,
        "can_drive": can_drive,
        "stroller": stroller,
        "wheelchair": wheelchair,
        "stairs_ok": stairs_ok,
        "spicy_ok": spicy_ok,
    }

    return member_ids, merged_constraints, member_dicts
