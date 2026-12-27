#!/usr/bin/env python3
"""List arXiv papers that use a term, newest first by v1 date (UTC), and say where the term appears.

    python arxiv_find.py --term "weight-space programming" --days 7 --sweep "abs:weights AND abs:LLM"

The arXiv API only searches metadata, so a paper that uses the term only in its body is missed. Each --sweep query
(repeatable) lists the papers of the last --days days that match it, and their HTML full text is searched for the term.
Papers without HTML are listed at the end: check their PDF by hand. Python 3.8+, stdlib only.
"""
import argparse
import html
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

API = "https://export.arxiv.org/api/query?"
ATOM = {"a": "http://www.w3.org/2005/Atom"}
AGENT = {"User-Agent": "arxiv-find/1.0"}


def fetch(url, tries=3):
    for n in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=40) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 404 or n == tries - 1:
                raise
        except OSError:
            if n == tries - 1:
                raise
        time.sleep(3 * (n + 1))


def parse_feed(xml):
    out = []
    for e in ET.fromstring(xml).findall("a:entry", ATOM):
        def text(tag):
            return " ".join((e.findtext(f"a:{tag}", "", ATOM)).split())
        m = re.search(r"abs/(.+?)(?:v\d+)?$", text("id"))
        if m:
            out.append({"id": m.group(1), "date": text("published"), "title": text("title"), "abstract": text("summary")})
    return out


def term_regex(term):
    """Hyphen, space and line break count as the same: 'weight-space' also finds 'weight space'."""
    return re.compile(r"[\s\-\u2010-\u2015]+".join(re.escape(w) for w in re.split(r"[\s\-]+", term.strip())), re.I)


def plain(page):
    page = re.sub(r"(?s)<(script|style)\b.*?</\1>", " ", page)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page)).split())


def body_only(text):
    """Cut the reference list: a paper that only cites a title with the term does not use it."""
    i = text.rfind(" References ")
    return text[:i] if i > len(text) * 0.3 else text


def where(rx, paper, body=None):
    if rx.search(paper["title"]):
        return "title"
    if rx.search(paper["abstract"]):
        return "abstract"
    if body is not None and rx.search(body):
        return f"body x{len(rx.findall(body))}"
    return None


def query(q, limit):
    url = API + urllib.parse.urlencode({"search_query": q, "sortBy": "submittedDate", "sortOrder": "descending",
                                        "max_results": limit})
    return parse_feed(fetch(url))


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--term", required=True)
    ap.add_argument("--days", type=int, default=7, help="how far back the full-text sweep goes")
    ap.add_argument("--sweep", action="append", default=[], help="arXiv API query for the sweep, e.g. 'abs:weights AND abs:LLM'")
    ap.add_argument("--max", type=int, default=150, help="most papers per query")
    a = ap.parse_args(argv)
    rx = term_regex(a.term)

    found = {p["id"]: dict(p, where=where(rx, p) or "metadata") for p in query(f'all:"{a.term}"', a.max)}
    pool, cut = {}, []
    now = datetime.now(timezone.utc)
    span = f"submittedDate:[{now - timedelta(days=a.days):%Y%m%d%H%M} TO {now:%Y%m%d%H%M}]"
    for q in a.sweep:
        time.sleep(3)       # arXiv asks for one API request every three seconds
        hits = query(f"({q}) AND {span}", a.max)
        if len(hits) >= a.max:
            cut.append(q)
        pool.update({p["id"]: p for p in hits if p["id"] not in found})

    def scan(p):
        try:
            return p, body_only(plain(fetch(f"https://arxiv.org/html/{p['id']}v1", tries=2)))
        except OSError:
            return p, None
    no_html = []
    with ThreadPoolExecutor(3) as ex:
        for p, body in ex.map(scan, pool.values()):
            hit = where(rx, p, body)
            if hit:
                found[p["id"]] = dict(p, where=hit)
            elif body is None:
                no_html.append(p)

    for p in sorted(found.values(), key=lambda p: p["date"], reverse=True):
        print(f"{p['date']}  {p['id']}  [{p['where']}]  {p['title']}")
    print(f"\n{len(found)} paper(s) with the term; full text of {len(pool) - len(no_html)} other recent paper(s) searched.")
    for p in sorted(no_html, key=lambda p: p["date"], reverse=True):
        print(f"NO HTML, check the PDF: {p['date']}  {p['id']}  {p['title']}")
    for q in cut:
        print(f"CUT at --max {a.max}, older matches not searched: {q}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
