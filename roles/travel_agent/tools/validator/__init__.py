from __future__ import annotations

from pathlib import Path
from typing import Any

from .models import (
    Claim,
    Event,
    Finding,
    Result,
    Severity,
    Verdict,
    plan_hash,
)
from .parser import evaluate_claims_offline, parse_plan
from .members import load_and_merge_members
from .scan import scan_undeclared_facts
from .constraints import (
    check_blacklist,
    check_driving,
    check_height_gate,
    check_max_leg_minutes,
    check_nap_window,
)
from .knowledge import load_routes, load_venues, match_venues
from .report import render_report
from .tdx import TDXClient, evaluate_tdx_claim, norm_station
from .places import PlacesClient, evaluate_places_claim, load_registry, save_registry
from .paths import cache_dir as default_cache_dir


def _first_date(v: Any):
    """'2026-10-04 .. 2026-10-05' 或 '2026-10-04' → date；無法解析回傳 None。"""
    import re
    from datetime import date
    m = re.search(r"\d{4}-\d{2}-\d{2}", str(v or ""))
    return date.fromisoformat(m.group(0)) if m else None


def validate(
    plan_path: str | Path,
    *,
    members_dir: str | Path,
    knowledge_dir: str | Path,
    no_net: bool = False,
    tdx_client: Any = None,
    places_client: Any = None,
    cache_dir: str | Path | None = None,
    max_places_calls: int | None = None,
) -> Result:
    """閘門主檢查函式。"""
    plan_p = Path(plan_path)
    members_p = Path(members_dir)
    knowledge_p = Path(knowledge_dir)

    # 1. 計算 plan_hash
    p_hash = plan_hash(plan_p)

    # 2. 解析 plan
    parsed = parse_plan(plan_p)

    # 3. 載入成員與約束合併
    participants = parsed.frontmatter.get("participants")
    member_ids, constraints, member_dicts = load_and_merge_members(participants, members_p)

    # 4. 評估 claims
    findings: list[Finding] = []
    tdx_calls = 0
    tdx_cache_hits = 0
    places_stats = {"calls": 0, "cache": 0}

    if no_net:
        # --no-net 模式下絕不使用 client，所有 claim 走離線檢查
        claim_findings = evaluate_claims_offline(parsed.claims)
        findings.extend(claim_findings)
    else:
        active_tdx_client = tdx_client
        active_places = places_client
        # knowledge/ is read only: its registry seeds the lookup, new place ids are saved in the cache folder
        registry_path = default_cache_dir(cache_dir) / "registry.yaml"
        registry = {**load_registry(knowledge_p / "venues" / "registry.yaml"), **load_registry(registry_path)}
        registry_before = dict(registry)
        events_by_line = {e.line: e for e in parsed.events}
        plan_date = _first_date(parsed.frontmatter.get("dates"))
        timetable_cache: dict[tuple[str, str], tuple[Any, Exception | None]] = {}
        for c in parsed.claims:
            if c.type in ("train", "stops"):
                if active_tdx_client is None:
                    active_tdx_client = TDXClient(cache_dir=default_cache_dir(cache_dir))
                # 統計 TDX 呼叫與快取命中
                train_no = str(c.args.get("no", "")).strip()
                date_str = str(c.args.get("date", "")).strip()
                if train_no and date_str:
                    cache_key = (train_no, date_str)
                    if cache_key in timetable_cache:
                        tdx_cache_hits += 1
                    else:
                        tdx_calls += 1
                c_findings = evaluate_tdx_claim(c, active_tdx_client, timetable_cache)
                findings.extend(c_findings)
            elif c.type in ("hours", "place", "rating") and "name" in c.args:
                if active_places is None:
                    active_places = PlacesClient(cache_dir=default_cache_dir(cache_dir), max_calls=max_places_calls)
                c_date = _first_date(c.args.get("date")) or plan_date
                findings.extend(evaluate_places_claim(
                    c, active_places, registry, events_by_line.get(c.line), c_date, places_stats))
            else:
                findings.extend(evaluate_claims_offline([c]))
        if registry != registry_before:
            save_registry(registry_path, registry)
        # 真實 client 有自己的檔案快取：把命中的部分從 calls 移到 cache
        hits = getattr(active_places, "cache_hits", 0) if active_places is not None else 0
        places_stats["calls"] -= hits
        places_stats["cache"] += hits

    # 5. 未申報具體事實掃描
    nap = constraints.get("nap") if isinstance(constraints, dict) else None
    nap_range = None
    if isinstance(nap, str):
        import re as _re
        _m = _re.match(r"\s*(\d{1,2}):(\d{2})\s*[-–~]\s*(\d{1,2}):(\d{2})", nap)
        if _m:
            nap_range = (f"{int(_m.group(1)):02d}:{_m.group(2)}", f"{int(_m.group(3)):02d}:{_m.group(4)}")
    undeclared_findings = scan_undeclared_facts(
        parsed.body_lines, parsed.line_to_claims,
        constraint_ranges=(nap_range,) if nap_range else ())
    findings.extend(undeclared_findings)

    # 載入 knowledge
    venues = load_venues(knowledge_p)
    routes = load_routes(knowledge_p)

    # 6. constraint 檢查 (1, 2, 5, 6, 7)
    findings.extend(check_nap_window(parsed.events, constraints))
    findings.extend(check_max_leg_minutes(parsed.events, parsed.line_to_claims, constraints))
    findings.extend(check_blacklist(parsed.events, parsed.claims, venues))
    transport = parsed.frontmatter.get("transport", [])
    if isinstance(transport, str):
        transport = [transport]
    findings.extend(check_driving(transport, constraints))
    plan_dates = str(parsed.frontmatter.get("dates") or "")
    findings.extend(
        check_height_gate(
            parsed.events,
            parsed.claims,
            member_dicts,
            venues=venues,
            plan_dates=plan_dates,
        )
    )

    # 7. 判定 Result.verdict
    # 🔴 BLOCKED: 有任一 fatal 非 CONFIRMED
    # 🟠 PASS_WITH_WARNINGS: fatal 全部 CONFIRMED，存在 major 或 manual (且非 CONFIRMED)
    # ✅ PASS: 全部 CONFIRMED
    has_unconfirmed_fatal = any(
        f.severity == Severity.FATAL and f.verdict != Verdict.CONFIRMED
        for f in findings
    )
    has_unconfirmed_other = any(
        f.severity in (Severity.MAJOR, Severity.MANUAL) and f.verdict != Verdict.CONFIRMED
        for f in findings
    )

    if has_unconfirmed_fatal:
        res_verdict = "BLOCKED"
    elif has_unconfirmed_other:
        res_verdict = "PASS_WITH_WARNINGS"
    else:
        res_verdict = "PASS"

    quota = {
        "tdx": {"calls": tdx_calls, "cache": tdx_cache_hits},
        "places": places_stats,
    }

    return Result(
        verdict=res_verdict,
        findings=findings,
        events=parsed.events,
        constraints=constraints,
        plan_hash=p_hash,
        members=member_ids,
        trip_title=str(parsed.frontmatter.get("trip", "")),
        quota=quota,
    )



__all__ = [
    "Severity",
    "Verdict",
    "Finding",
    "Event",
    "Claim",
    "Result",
    "plan_hash",
    "validate",
    "render_report",
    "TDXClient",
    "PlacesClient",
    "norm_station",
    "load_venues",
    "load_routes",
    "match_venues",
]
