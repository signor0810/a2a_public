#!/usr/bin/env python3
"""Share a report internally: copy it to the internal share folder and rebuild that folder's index.html.

  python share_internal.py <file.html> --dir <internal_share_dir> [--name slug] [--keep-name] [--allow-sibling-html]

--keep-name keeps the file name as is (pages that link to each other by name need this).
--allow-sibling-html passes the same option to check_html.

The folder can be a local folder or a company network share. Re-sharing the same slug overwrites it.
Runs check_html.py first and refuses files that fail it.
"""
import argparse
import html
import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_html import check  # noqa: E402


def title_of(p):
    m = re.search(r"<title>([^<]*)", Path(p).read_text(encoding="utf-8", errors="replace"), re.I)
    return html.unescape(m.group(1)).strip() if m else Path(p).stem


def slugify(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "report"


def build_index(d):
    rows = sorted(((f.stat().st_mtime, title_of(f), f.name) for f in d.glob("*.html") if f.name != "index.html"),
                  reverse=True)
    items = "\n".join(f'<li><a href="{html.escape(n)}">{html.escape(t)}</a>'
                      f'<span>{datetime.fromtimestamp(m):%Y-%m-%d %H:%M}</span></li>' for m, t, n in rows)
    (d / "index.html").write_text(f"""<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>內部分享</title>
<style>
:root{{--bg:#f6f8fa;--fg:#16202b;--mu:#56646f;--ac:#12697a;--bd:#dce3e9}}
@media(prefers-color-scheme:dark){{:root{{--bg:#0d1318;--fg:#e3eaef;--mu:#95a3b0;--ac:#57b8c8;--bd:#263039}}}}
body{{margin:0;background:var(--bg);color:var(--fg);font:16px/1.7 -apple-system,"Segoe UI","Noto Sans TC","Microsoft JhengHei",sans-serif}}
main{{max-width:760px;margin:0 auto;padding:32px 16px 64px}}h1{{margin:0 0 4px}}p{{color:var(--mu);margin:0 0 24px}}
ul{{list-style:none;padding:0}}li{{display:flex;justify-content:space-between;gap:12px;border-bottom:1px solid var(--bd)}}
a{{padding:12px 4px;color:var(--ac);text-decoration:none}}span{{color:var(--mu);font-size:13px;padding:12px 4px}}
</style></head><body><main><h1>內部分享</h1><p>{len(rows)} 份文件 · 由 reporter 維護，請勿手動編輯本頁</p>
<ul>
{items}
</ul></main></body></html>
""", encoding="utf-8")


def main():
    for s_ in (sys.stdout, sys.stderr):
        s_.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--dir", required=True)
    ap.add_argument("--name")
    ap.add_argument("--keep-name", action="store_true")
    ap.add_argument("--allow-sibling-html", action="store_true")
    a = ap.parse_args()
    r = check(a.file, allow_sibling=a.allow_sibling_html)
    if not r["ok"]:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        sys.exit("check_html failed; nothing shared")
    d = Path(a.dir)
    d.mkdir(parents=True, exist_ok=True)
    slug = Path(a.file).stem if a.keep_name else slugify(a.name or Path(a.file).stem)
    dest = d / f"{slug}.html"
    shutil.copyfile(a.file, dest)
    build_index(d)
    print(json.dumps({"shared": dest.resolve().as_posix(), "index": (d / "index.html").resolve().as_posix()},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
