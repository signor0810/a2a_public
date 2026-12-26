#!/usr/bin/env python3
"""Acceptance check for a travel_agent run: the final plan went through the gate and nothing is left contradicted.

    python verify_plan.py <run dir>      exit 0 = ok, 1 = problems (printed)

1. work/plan.md and work/gate-report.md exist, and the report was made from this exact plan (sha256).
2. The report lists nothing under 必須修正.
3. The gate is run again offline: no undeclared fact and no contradicted finding. Unverified items are
   allowed (offline cannot confirm anything); the role has to hand them to the caller.
members/ and knowledge/: work/<name> if present, else <travel_home>/<name> (role var). Read only, nothing written.
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True          # verify runs from the role package: leave nothing behind
sys.path.insert(0, str(HERE))


def source_dir(run, name):
    local = run / "work" / name
    if local.is_dir():
        return local
    meta = run / "meta.json"
    home = None
    if meta.is_file():
        home = (json.loads(meta.read_text(encoding="utf-8")).get("vars") or {}).get("travel_home")
        if isinstance(home, dict):
            home = home.get("value")
    return Path(home) / name if home else local


def check(run):
    from validator import Verdict, plan_hash, validate

    plan, report = run / "work" / "plan.md", run / "work" / "gate-report.md"
    missing = [f"缺 work/{p.name}" for p in (plan, report) if not p.is_file()]
    if missing:
        return missing
    out = []
    text = report.read_text(encoding="utf-8")
    if f"`{plan_hash(plan)}`" not in text:
        out.append("gate-report.md 不是用現在的 plan.md 產生的（sha256 不符）：改完行程要重跑閘門")
    must = re.search(r"^## 🔴 必須修正 \((\d+)\)", text, re.M)
    if not must:
        out.append("gate-report.md 沒有「必須修正」一節")
    elif int(must.group(1)):
        out.append(f"gate-report.md 還有 {must.group(1)} 項必須修正")
    try:
        result = validate(plan, members_dir=source_dir(run, "members"),
                          knowledge_dir=source_dir(run, "knowledge"), no_net=True)
    except Exception as e:  # unreadable plan, unknown participants...: the plan did not pass the gate
        return out + [f"閘門無法執行：{type(e).__name__}: {e}"]
    for f in result.findings:
        if f.reason == "undeclared":
            out.append(f"第 {f.line} 行有未申報的事實：{f.asserted or f.message}")
        elif f.verdict == Verdict.CONTRADICTED:
            out.append(f"第 {f.line} 行違反約束或與事實不符：{f.message or f.check}")
    return out


def main(argv):
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    if len(argv) != 1:
        print(__doc__)
        return 2
    problems = check(Path(argv[0]))
    for p in problems:
        print(p)
    print("ok" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
