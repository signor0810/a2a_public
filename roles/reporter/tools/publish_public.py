#!/usr/bin/env python3
"""Publish a report to a public static-site repo (e.g. GitHub Pages), behind a human gate.

  python publish_public.py <file.html> --repo <share_repo> --run <run dir> [--name slug] [--blocklist <txt>] [--dry-run]

<share_repo> is a git checkout with its own publish.py: `publish.py <file> --name <slug>` must commit, push
and print the public URL as its last line.

1. Runs check_html.py --public; any hit stops here.
2. Without --dry-run: requires a message FROM THE CALLER in <run>/msgs (direction "down" in
   messages.jsonl) containing the exact line `APPROVE PUBLISH <slug>`. This is a guard against
   accidents, not against a hostile agent.
3. Calls <repo>/publish.py <file> --name <slug>, which commits, pushes and prints the public URL.
Exit codes: 0 published / dry-run ok, 1 check failed, 3 not approved, 4 publish failed.
"""
import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_html import check  # noqa: E402


def slug_of(name):
    return re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")


def approved(run, slug):
    idx = Path(run) / "messages.jsonl"
    if not idx.exists():
        return None
    for line in idx.read_text(encoding="utf-8").splitlines():
        rec = json.loads(line)
        if rec.get("dir") != "down":
            continue
        body = (Path(run) / rec["file"]).read_text(encoding="utf-8", errors="replace")
        if re.search(rf"^\s*APPROVE PUBLISH {re.escape(slug)}\s*$", body, re.M):
            return rec
    return None


def main():
    for s_ in (sys.stdout, sys.stderr):
        s_.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--repo", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--name")
    ap.add_argument("--blocklist", action="append")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    slug = slug_of(a.name or Path(a.file).stem)
    out = {"slug": slug, "file": Path(a.file).resolve().as_posix(), "repo": Path(a.repo).as_posix()}
    r = check(a.file, public=True, extra_blocklist=a.blocklist)
    out["check"] = {k: r[k] for k in ("ok", "errors", "warnings", "privacy_hits")}
    if not r["ok"]:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        sys.exit(1)
    pub = Path(a.repo) / "publish.py"
    if not pub.exists():
        out["error"] = f"{pub.as_posix()} not found (is share_repo cloned?)"
        print(json.dumps(out, ensure_ascii=False, indent=2))
        sys.exit(4)
    if a.dry_run:
        out["next"] = f"reply --type needs_human, ask the caller to answer with the line: APPROVE PUBLISH {slug}"
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return
    rec = approved(a.run, slug)
    if not rec:
        out["error"] = f"not approved: no caller message with the line 'APPROVE PUBLISH {slug}'"
        print(json.dumps(out, ensure_ascii=False, indent=2))
        sys.exit(3)
    p = subprocess.run([sys.executable, str(pub), a.file, "--name", slug], capture_output=True, text=True,
                       encoding="utf-8")
    if p.returncode:
        out["error"] = (p.stderr or p.stdout).strip()[-800:]
        print(json.dumps(out, ensure_ascii=False, indent=2))
        sys.exit(4)
    out["url"] = p.stdout.strip().splitlines()[-1]
    out["approved_by"] = rec.get("file")
    with (Path(a.run) / "work" / "published.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({**out, "ts": datetime.now().astimezone().isoformat(timespec="seconds")},
                           ensure_ascii=False) + "\n")
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
