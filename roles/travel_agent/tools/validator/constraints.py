from __future__ import annotations

from pathlib import Path
from typing import Any
import re

from .models import Claim, Event, Finding, Severity, Verdict
from .knowledge import is_asof_stale, load_venues, match_venues


def _parse_time_minutes(t_str: str) -> int:
    h, m = t_str.split(":")
    return int(h) * 60 + int(m)


def check_nap_window(
    events: list[Event], constraints: dict[str, Any]
) -> list[Finding]:
    """檢查約束 1: nap_window。"""
    findings: list[Finding] = []
    nap_val = constraints.get("nap")

    if nap_val is False or nap_val == []:
        return [Finding(
            line=0,
            check="nap_window",
            severity=Severity.FATAL,
            verdict=Verdict.CONFIRMED,
            message="已確認不需要午睡",
        )]

    if nap_val is None:
        findings.append(
            Finding(
                line=0,
                check="nap_window",
                severity=Severity.FATAL,
                verdict=Verdict.UNVERIFIED,
                reason="null_constraint",
                message="午睡需求未登錄 (null)；確認不需要請填 false",
            )
        )
        return findings

    try:
        start_str, end_str = nap_val.split("-")
        start_min = _parse_time_minutes(start_str.strip())
        end_min = _parse_time_minutes(end_str.strip())
    except Exception:
        findings.append(
            Finding(
                line=0,
                check="nap_window",
                severity=Severity.FATAL,
                verdict=Verdict.UNVERIFIED,
                reason="null_constraint",
                message=f"nap 格式無法解析: {nap_val}",
            )
        )
        return findings

    has_violation = False
    for ev in events:
        ev_start_min = _parse_time_minutes(ev.start)
        ev_end_min = _parse_time_minutes(ev.end) if ev.end else ev_start_min

        # 判斷是否落在午睡時段內
        in_nap = False
        if ev.end:
            # 時段有重疊
            if max(ev_start_min, start_min) < min(ev_end_min, end_min):
                in_nap = True
        else:
            if start_min <= ev_start_min < end_min:
                in_nap = True

        if in_nap and not ev.is_transit:
            has_violation = True
            findings.append(
                Finding(
                    line=ev.line,
                    check="nap_window",
                    severity=Severity.FATAL,
                    verdict=Verdict.CONTRADICTED,
                    asserted=ev.text,
                    message=f"午睡時段 {nap_val} 內排定非移動活動: {ev.text}",
                )
            )

    if not has_violation:
        findings.append(
            Finding(
                line=0,
                check="nap_window",
                severity=Severity.FATAL,
                verdict=Verdict.CONFIRMED,
                message=f"午睡時段 {nap_val} 內無停留活動",
            )
        )

    return findings


def check_max_leg_minutes(
    events: list[Event],
    line_to_claims: dict[int, list[Claim]],
    constraints: dict[str, Any],
) -> list[Finding]:
    """檢查約束 2: max_leg_minutes。"""
    findings: list[Finding] = []
    limit = constraints.get("max_leg_minutes")

    if limit is None:
        findings.append(
            Finding(
                line=0,
                check="max_leg_minutes",
                severity=Severity.FATAL,
                verdict=Verdict.UNVERIFIED,
                reason="null_constraint",
                message="單段移動上限未登錄 (null)",
            )
        )
        return findings

    limit_mins = int(limit)
    has_violation = False

    for ev in events:
        if ev.is_transit:
            claims = line_to_claims.get(ev.line, [])
            for c in claims:
                if c.type in ("drive", "walk") and "mins" in c.args:
                    try:
                        dur = int(c.args["mins"])
                        if dur > limit_mins:
                            has_violation = True
                            findings.append(
                                Finding(
                                    line=ev.line,
                                    check="max_leg_minutes",
                                    severity=Severity.FATAL,
                                    verdict=Verdict.CONTRADICTED,
                                    asserted=f"{dur} 分鐘",
                                    actual=f"上限 {limit_mins} 分鐘",
                                    message=f"單段移動時間 {dur} 分鐘超過上限 {limit_mins} 分鐘",
                                )
                            )
                    except ValueError:
                        pass

    if not has_violation:
        findings.append(
            Finding(
                line=0,
                check="max_leg_minutes",
                severity=Severity.FATAL,
                verdict=Verdict.CONFIRMED,
                message=f"單段移動時間未超過上限 {limit_mins} 分鐘",
            )
        )

    return findings


def check_blacklist(
    events: list[Event],
    claims: list[Claim],
    knowledge_dir_or_venues: str | Path | list[dict[str, Any]],
) -> list[Finding]:
    """檢查約束 5: blacklist (依據 venues 的 status: watch / avoid)。"""
    findings: list[Finding] = []
    if isinstance(knowledge_dir_or_venues, list):
        venues = knowledge_dir_or_venues
    else:
        venues = load_venues(Path(knowledge_dir_or_venues))

    bad_venues = [
        v for v in venues if v.get("status") in ("watch", "avoid")
    ]
    if not bad_venues:
        return findings

    seen: set[tuple[int, str]] = set()

    # 1. 檢查 claims
    for c in claims:
        target = c.args.get("name") or c.args.get("place")
        if not target:
            continue
        matched = match_venues(str(target), bad_venues)
        for v in matched:
            v_id = str(v.get("id") or "")
            if (c.line, v_id) in seen:
                continue
            seen.add((c.line, v_id))
            status = v.get("status")
            status_reason = v.get("status_reason") or status
            severity = Severity.FATAL if status == "avoid" else Severity.MAJOR
            v_name = v.get("name") or v_id
            findings.append(
                Finding(
                    line=c.line,
                    check="blacklist",
                    severity=severity,
                    verdict=Verdict.CONTRADICTED,
                    asserted=str(target),
                    actual=status_reason,
                    source=f"{v_id}.md",
                    message=f"地點「{v_name}」在{'排除' if status == 'avoid' else '觀察'}名單中：{status_reason}",
                )
            )

    # 2. 檢查 events
    for ev in events:
        matched: list[dict[str, Any]] = []
        target_name = ""
        if ev.place:
            matched = match_venues(ev.place, bad_venues)
            target_name = ev.place
        if not matched and ev.text:
            matched = match_venues(ev.text, bad_venues)
            target_name = ev.text

        for v in matched:
            v_id = str(v.get("id") or "")
            if (ev.line, v_id) in seen:
                continue
            seen.add((ev.line, v_id))
            status = v.get("status")
            status_reason = v.get("status_reason") or status
            severity = Severity.FATAL if status == "avoid" else Severity.MAJOR
            v_name = v.get("name") or v_id
            findings.append(
                Finding(
                    line=ev.line,
                    check="blacklist",
                    severity=severity,
                    verdict=Verdict.CONTRADICTED,
                    asserted=target_name,
                    actual=status_reason,
                    source=f"{v_id}.md",
                    message=f"地點「{v_name}」在{'排除' if status == 'avoid' else '觀察'}名單中：{status_reason}",
                )
            )

    return findings


def check_driving(
    transport: list[str], constraints: dict[str, Any]
) -> list[Finding]:
    """檢查約束 6: driving。"""
    findings: list[Finding] = []
    needs_driver = any("租車" in t or "自駕" in t for t in transport)

    if needs_driver:
        can_drive = constraints.get("can_drive", False)
        if not can_drive:
            findings.append(
                Finding(
                    line=1,
                    check="driving",
                    severity=Severity.FATAL,
                    verdict=Verdict.CONTRADICTED,
                    asserted="租車/自駕",
                    actual="無成員可駕駛",
                    message="行程採用租車/自駕，但無任何同行成員可駕駛",
                )
            )
        else:
            findings.append(
                Finding(
                    line=1,
                    check="driving",
                    severity=Severity.FATAL,
                    verdict=Verdict.CONFIRMED,
                    message="同行成員具備駕駛能力",
                )
            )
    return findings


def check_height_gate(
    events: list[Event],
    claims: list[Claim],
    members: list[dict[str, Any]],
    venues: list[dict[str, Any]] | None = None,
    plan_dates: str | None = None,
    knowledge_dir: str | Path | None = None,
) -> list[Finding]:
    """檢查約束 7: height_gate。"""
    findings: list[Finding] = []

    if venues is None:
        if knowledge_dir is not None:
            venues = load_venues(Path(knowledge_dir))
        else:
            venues = []

    children = [m for m in members if m.get("role") == "child"]
    if not children:
        return findings

    visited_venues: dict[tuple[int, str], tuple[str, dict[str, Any]]] = {}

    for c in claims:
        target = c.args.get("name") or c.args.get("place")
        if target:
            for v in match_venues(str(target), venues):
                v_id = str(v.get("id") or "")
                if (c.line, v_id) not in visited_venues:
                    visited_venues[(c.line, v_id)] = (str(target), v)

    for ev in events:
        if ev.place:
            for v in match_venues(ev.place, venues):
                v_id = str(v.get("id") or "")
                if (ev.line, v_id) not in visited_venues:
                    visited_venues[(ev.line, v_id)] = (ev.place, v)
        elif ev.text:
            for v in match_venues(ev.text, venues):
                v_id = str(v.get("id") or "")
                if (ev.line, v_id) not in visited_venues:
                    visited_venues[(ev.line, v_id)] = (ev.text, v)

    for (line_num, v_id), (target_name, v) in visited_venues.items():
        gates = v.get("height_gates") or []
        if not gates:
            continue

        v_name = v.get("name") or v_id

        for gate in gates:
            under_cm = gate.get("under_cm")
            if under_cm is None:
                continue
            effect = str(gate.get("effect") or "").lower()
            note = gate.get("note") or ""

            for child in children:
                cid = child.get("id", "幼童")
                h = child.get("height_cm")
                asof = child.get("height_cm_asof")

                # 1. height_cm 為 null
                if h is None:
                    findings.append(
                        Finding(
                            line=line_num,
                            check="height_gate",
                            severity=Severity.MAJOR,
                            verdict=Verdict.UNVERIFIED,
                            reason="null_constraint",
                            asserted=f"{cid} 身高未知",
                            actual=f"門檻 {under_cm}cm",
                            source=f"{v_id}.md",
                            message=f"{cid} 身高未登錄 (null)，無法檢查 {v_name} 身高門檻",
                        )
                    )
                    continue

                # 2. height_cm_asof 超過 3 個月
                if is_asof_stale(plan_dates, asof):
                    findings.append(
                        Finding(
                            line=line_num,
                            check="height_gate",
                            severity=Severity.MAJOR,
                            verdict=Verdict.UNVERIFIED,
                            reason="stale_measurement",
                            asserted=f"{cid} 量測於 {asof}",
                            actual="超過 3 個月",
                            source=f"{v_id}.md",
                            message=f"{cid} 身高量測日期 {asof} 距行程日超過 3 個月，無法準確查證 {v_name} 身高門檻",
                        )
                    )
                    continue

                # 3. effect == "denied" 且小孩身高不足
                if effect == "denied" and h < under_cm:
                    findings.append(
                        Finding(
                            line=line_num,
                            check="height_gate",
                            severity=Severity.FATAL,
                            verdict=Verdict.CONTRADICTED,
                            asserted=f"{cid} 身高 {h}cm",
                            actual=f"未滿 {under_cm}cm 禁止入場",
                            source=f"{v_id}.md",
                            message=f"{cid} 身高 {h}cm 未達 {v_name} 最低要求 {under_cm}cm (effect: denied)",
                        )
                    )
                # 4. 邊界警示 (差 ≤ 2 cm)
                elif abs(h - under_cm) <= 2:
                    findings.append(
                        Finding(
                            line=line_num,
                            check="height_gate",
                            severity=Severity.MAJOR,
                            verdict=Verdict.CONTRADICTED,
                            asserted=f"{cid} 身高 {h}cm",
                            actual=f"門檻 {under_cm}cm",
                            source=f"{v_id}.md",
                            message=f"{cid} 身高 {h}cm 卡在 {v_name} 門檻 {under_cm}cm 邊界 (相差 {abs(h - under_cm)}cm ≤ 2cm)",
                        )
                    )

    return findings
