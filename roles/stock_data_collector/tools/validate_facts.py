"""Check facts files: every item has id, source and date; sources exist and keep their raw reply.

usage: python validate_facts.py <work folder | facts_YYYYMMDD.json>
exit 0 = ok, 1 = problems (printed one per line)
"""
import json
import re
import sys
from pathlib import Path

REQUIRED_TOP = ["generated_at", "as_of", "sources", "items", "staleness_warnings", "errors"]
DATE = re.compile(r"\d{4}-\d{2}-\d{2}$")


def check(path):
    try:
        d = json.loads(path.read_text(encoding="utf-8-sig"))
        assert isinstance(d, dict)
    except (ValueError, AssertionError):
        return [f"{path.name}: not a JSON object"]
    bad = [f"missing top-level key: {k}" for k in REQUIRED_TOP if k not in d]
    name = re.match(r"facts_(\d{8})\.json$", path.name)
    if name and name.group(1) != str(d.get("as_of", "")).replace("-", ""):
        bad.append(f"file name does not match as_of {d.get('as_of')}")
    if not path.with_suffix(".md").is_file():
        bad.append(f"missing {path.with_suffix('.md').name}")
    src = set()
    for s in d.get("sources", []):
        src.add(s.get("id"))
        status = s.get("status")
        if status not in ("OK", "STALE", "UNAVAILABLE"):
            bad.append(f"source {s.get('id')}: status must be OK/STALE/UNAVAILABLE")
        elif status != "UNAVAILABLE":
            raw = s.get("raw") or ""                      # written as work/raw/..., next to this file
            if not raw or not (path.parent.parent / raw).is_file():
                bad.append(f"source {s.get('id')}: raw reply file not found: {raw or '(none)'}")
    seen = set()
    for it in d.get("items", []):
        i = it.get("id")
        if not i:
            bad.append(f"item without id: {it.get('label')}")
        elif i in seen:
            bad.append(f"duplicate id: {i}")
        seen.add(i)
        for k in ("label", "date", "source"):
            if not it.get(k):
                bad.append(f"{i}: missing {k}")
        if it.get("date") and not DATE.match(str(it["date"])):
            bad.append(f"{i}: date must be YYYY-MM-DD")
        if it.get("source") and it["source"] not in src:
            bad.append(f"{i}: source {it['source']} not in sources")
        if "value" not in it:
            bad.append(f"{i}: missing value (use null and add an errors entry when unavailable)")
        elif it["value"] is None and not d.get("errors"):
            bad.append(f"{i}: value is null but errors is empty")
    if not d.get("items") and not d.get("errors"):
        bad.append("no items and no errors")
    return bad


def main(target):
    p = Path(target)
    files = sorted(p.glob("facts_*.json")) if p.is_dir() else [p] if p.is_file() else []
    bad = [f"{f.name}: {line}" for f in files for line in check(f)] if files else [f"no facts_*.json in {target}"]
    for line in bad:
        print(line)
    print(f"{len(files)} facts file(s), {len(bad)} problem(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
