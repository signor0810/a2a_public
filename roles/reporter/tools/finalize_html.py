#!/usr/bin/env python3
"""Make a rendered visual-explainer page self-contained, in place.

  python finalize_html.py <file.html>

visual-explainer's render.mjs inlines its kit CSS/JS but links Google Fonts. reporter output must be one
self-contained file (check_html.py), and a public page must not leak views to a third party, so this
removes the Google Fonts <link> tags. The kit's font stacks fall back to Segoe UI / system fonts.
Anything else external (CDN scripts, images) is left alone: check_html.py reports it and you fix the source.
Prints what was removed; exit 0.
"""
import re
import sys
from pathlib import Path

FONT_LINK = re.compile(r"[ \t]*<link\b[^>]*\bhref\s*=\s*[\"']?https://fonts\.(?:googleapis|gstatic)\.com[^>]*>[ \t]*\r?\n?", re.I)


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    p = Path(sys.argv[1])
    html = p.read_text(encoding="utf-8")
    removed = FONT_LINK.findall(html)
    if removed:
        p.write_text(FONT_LINK.sub("", html), encoding="utf-8", newline="")
    print(f"{p}: removed {len(removed)} web-font link(s)")


if __name__ == "__main__":
    main()
