#!/usr/bin/env python3
"""Check a report .html before sharing it.

  python check_html.py <file.html> [--public] [--blocklist <txt>] [--allow-sibling-html]

Always: single self-contained file (no relative links, no external CSS/JS), has <title> and charset,
no leftover template placeholders.
--allow-sibling-html lets plain links to another .html in the same folder through (for a set of pages
shared together); not allowed with --public, where every page must stand alone.
--public adds a privacy scan: emails, local paths, private IPs, tokens, a2a run ids, internal-only
markers, and every term in the --blocklist file(s) (role var public_blocklist; one term per line).
It catches common formats only; a human-style read-through is still required.
Exit 0 = pass, 1 = problems found. Output is JSON.
"""
import argparse
import json
import re
import sys
from pathlib import Path

PUBLIC_PATTERNS = [
    ("email", r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    ("windows path", r"(?<![A-Za-z])[A-Za-z]:[\\/][^\s\"'<]{2,}"),
    ("unix home path", r"/(?:home|Users)/[^\s\"'<]+"),
    ("private IP", r"\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b"),
    ("token", r"\b(?:sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|xox[bpas]-[A-Za-z0-9-]{10,})"),
    ("a2a run id", r"\b\d{8}-\d{6}_[a-z]+-[\w.-]+_[0-9a-f]{4}\b"),
    ("internal marker", r"內部使用|請勿外流|CONFIDENTIAL|INTERNAL ONLY|a2a run"),
    ("template comment", r"reporter 模板"),
]


def visible_text(html):
    """Text a reader could see or copy (scripts/styles dropped, comments kept: they ship too)."""
    return re.sub(r"<style[\s\S]*?</style>", " ", html, flags=re.I)


def check(path, public=False, extra_blocklist=None, allow_sibling=False):
    html = Path(path).read_text(encoding="utf-8", errors="replace")
    errors, warnings = [], []
    if not re.search(r"<title>\s*[^<\s][^<]*</title>", html, re.I):
        errors.append("missing or empty <title>")
    if not re.search(r"<meta[^>]+charset", html, re.I):
        errors.append("missing <meta charset>")
    if not re.search(r"<meta[^>]+viewport", html, re.I):
        warnings.append("missing viewport meta (bad on phones)")
    if "{{" in html:
        errors.append("leftover template placeholders {{...}}: " + ", ".join(sorted(set(re.findall(r"\{\{[^}]{0,40}\}\}", html)))[:5]))
    for tag, attr in (("script", "src"), ("link", "href"), ("img", "src"), ("iframe", "src"), ("source", "src")):
        for m in re.finditer(rf"<{tag}\b[^>]*\b{attr}\s*=\s*[\"']?([^\"'\s>]+)", html, re.I):
            v = m.group(1)
            if v.startswith("data:"):
                continue
            if tag in ("script", "link") or not v.startswith(("http://", "https://")):
                errors.append(f"not self-contained: <{tag} {attr}={v[:80]}> (inline it)")
            else:
                warnings.append(f"external resource (may break or leak views): {v[:80]}")
    for m in re.finditer(r"<a\b[^>]*\bhref\s*=\s*[\"']?([^\"'\s>]+)", html, re.I):
        v = m.group(1)
        if not v.startswith(("http://", "https://", "#", "mailto:", "data:")):
            if allow_sibling and not public and re.fullmatch(r"[\w.-]+\.html(#[\w.-]*)?", v):
                warnings.append(f"sibling link: share {v.split('#')[0]} together with this page")
                continue
            errors.append(f"relative link will break after sharing: {v[:80]}")
    size = Path(path).stat().st_size
    if size > 15 * 1024 * 1024:
        errors.append(f"file is {size // 1024 // 1024} MB (limit 15 MB)")
    hits = []
    if public:
        text = visible_text(html)
        lines = text.splitlines()
        terms = []
        for bl in map(Path, extra_blocklist or []):
            if not bl.is_file():          # a list that was asked for but cannot be read must not pass silently
                errors.append(f"blocklist not found: {bl}")
                continue
            terms += [t.strip() for t in bl.read_text(encoding="utf-8-sig").splitlines()
                      if t.strip() and not t.startswith("#")]
        pats = PUBLIC_PATTERNS + [("blocklist", re.escape(t)) for t in terms]
        for kind, pat in pats:
            for i, line in enumerate(lines, 1):
                for m in re.finditer(pat, line, re.I if kind != "token" else 0):
                    hits.append({"kind": kind, "line": i, "match": m.group(0)[:80]})
        if hits:
            errors.append(f"privacy scan: {len(hits)} hit(s); fix them or confirm with the human that each is meant to be public")
    return {"file": Path(path).resolve().as_posix(), "public": public, "ok": not errors,
            "errors": errors, "warnings": warnings, "privacy_hits": hits[:50]}


def main():
    for s_ in (sys.stdout, sys.stderr):
        s_.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--public", action="store_true")
    ap.add_argument("--blocklist", action="append")
    ap.add_argument("--allow-sibling-html", action="store_true")
    a = ap.parse_args()
    r = check(a.file, a.public, a.blocklist, a.allow_sibling_html)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    sys.exit(0 if r["ok"] else 1)


if __name__ == "__main__":
    main()
