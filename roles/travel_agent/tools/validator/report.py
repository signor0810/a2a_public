from __future__ import annotations

from datetime import datetime
from .models import Finding, Result, Severity, Verdict


def _get_verdict_display(verdict: str) -> str:
    if verdict == "BLOCKED":
        return "🔴 BLOCKED"
    elif verdict == "PASS_WITH_WARNINGS":
        return "🟠 PASS WITH WARNINGS"
    else:
        return "✅ PASS"


def render_report(result: Result) -> str:
    """產出 gate-report.md 內容。"""
    # 依 §10.2 章節歸屬規則互斥分流
    must_fix: list[Finding] = []
    warning: list[Finding] = []
    undeclared: list[Finding] = []
    unverified: list[Finding] = []
    confirmed: list[Finding] = []

    for f in result.findings:
        if f.verdict == Verdict.CONFIRMED:
            confirmed.append(f)
        elif f.verdict == Verdict.UNVERIFIED:
            if f.reason == "undeclared":
                undeclared.append(f)
            else:
                unverified.append(f)
        elif f.verdict == Verdict.CONTRADICTED:
            if f.severity == Severity.FATAL:
                must_fix.append(f)
            else:
                warning.append(f)
        else:
            if f.severity == Severity.MAJOR or f.severity == Severity.MANUAL:
                warning.append(f)
            else:
                unverified.append(f)

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    members_str = ", ".join(result.members) if result.members else "無"
    trip_title = result.trip_title or "行程檢查"

    lines: list[str] = [
        f"# 閘門報告 — {trip_title}",
        "",
        f"**判定：{_get_verdict_display(result.verdict)}**",
        "",
        "| | |",
        "|---|---|",
        f"| plan.md sha256 | `{result.plan_hash}` |",
        f"| 產生時間 | {now_str} |",
        f"| 參加者 | {members_str} |",
        "",
        f"## 🔴 必須修正 ({len(must_fix)})",
    ]

    if must_fix:
        lines.append("| 行 | 你寫的 | 實際 | 來源 |")
        lines.append("|---|---|---|---|")
        for f in must_fix:
            line_disp = str(f.line) if f.line > 0 else "-"
            asserted = f.asserted or f.message
            actual = f.actual or "-"
            source = f.source or f.check
            lines.append(f"| {line_disp} | {asserted} | {actual} | {source} |")
    else:
        lines.append("無")

    lines.append("")
    lines.append(f"## 🟠 警示 ({len(warning)})")
    if warning:
        lines.append("| 行 | 項目 | 說明 | 來源 |")
        lines.append("|---|---|---|---|")
        for f in warning:
            line_disp = str(f.line) if f.line > 0 else "-"
            item = f.asserted or f.check
            desc = f.message or "-"
            source = f.source or f.check
            lines.append(f"| {line_disp} | {item} | {desc} | {source} |")
    else:
        lines.append("無")

    lines.append("")
    lines.append(f"## ⬜ 無法查證 ({len(unverified)})")
    if unverified:
        lines.append("| 行 | 項目 | 原因 |")
        lines.append("|---|---|---|")
        for f in unverified:
            line_disp = str(f.line) if f.line > 0 else "-"
            item = f.asserted or f.check
            reason = f.reason or "-"
            lines.append(f"| {line_disp} | {item} | {reason} |")
    else:
        lines.append("無")

    lines.append("")
    lines.append(f"## 未申報事實 ({len(undeclared)})")
    if undeclared:
        lines.append("| 行 | 抓到 | 建議 claim |")
        lines.append("|---|---|---|")
        for f in undeclared:
            line_disp = str(f.line) if f.line > 0 else "-"
            fact = f.asserted or "-"
            suggested = f.message.split("建議加上")[-1].strip() if "建議加上" in f.message else f.check
            lines.append(f"| {line_disp} | {fact} | {suggested} |")
    else:
        lines.append("無")

    lines.append("")
    lines.append(f"## ✅ 已通過 ({len(confirmed)})")
    if confirmed:
        lines.append("<details>")
        lines.append("<summary>展開查看已通過項目</summary>")
        lines.append("")
        lines.append("| 行 | 項目 | 結果 |")
        lines.append("|---|---|---|")
        for f in confirmed:
            line_disp = str(f.line) if f.line > 0 else "-"
            item = f.check
            res = f.message or "通過"
            lines.append(f"| {line_disp} | {item} | {res} |")
        lines.append("</details>")
    else:
        lines.append("無")

    tdx_q = result.quota.get("tdx", {})
    places_q = result.quota.get("places", {})
    tdx_calls = tdx_q.get("calls", 0)
    tdx_cache = tdx_q.get("cache", 0)
    places_calls = places_q.get("calls", 0)
    places_cache = places_q.get("cache", 0)

    lines.append("## 配額")
    lines.append(f"TDX {tdx_calls} 次（快取 {tdx_cache}）｜Places {places_calls} 次（快取 {places_cache}）")
    lines.append("")

    return "\n".join(lines)
