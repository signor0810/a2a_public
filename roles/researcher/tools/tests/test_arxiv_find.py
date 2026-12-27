"""Offline tests: arxiv_find.fetch is replaced, nothing goes to the network."""
import sys
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import arxiv_find as af  # noqa: E402


def entry(pid, date, title, abstract="x"):
    return (f"<entry><id>http://arxiv.org/abs/{pid}v1</id><published>{date}</published>"
            f"<title>{title}</title><summary>{abstract}</summary></entry>")


def feed(*entries):
    return f'<feed xmlns="http://www.w3.org/2005/Atom">{"".join(entries)}</feed>'


def run(monkeypatch, capsys, pages, *args):
    monkeypatch.setattr(af.time, "sleep", lambda s: None)

    def fetch(url, tries=3):
        if url.startswith(af.API):
            return pages["sweep" if "submittedDate%3A" in url else "term"]
        pid = url.rsplit("/", 1)[1][:-2]
        if pid not in pages:
            raise urllib.error.HTTPError(url, 404, "no html", None, None)
        return pages[pid]
    monkeypatch.setattr(af, "fetch", fetch)
    assert af.main(["--term", "weight-space programming", *args]) == 0
    return capsys.readouterr().out


def test_paper_that_uses_the_term_only_in_its_body_is_found_and_sorted_by_date(monkeypatch, capsys):
    out = run(monkeypatch, capsys, {
        "term": feed(entry("2601.00001", "2026-01-01T00:00:00Z", "Weight-Space Programming")),
        "sweep": feed(entry("2601.00002", "2026-01-02T00:00:00Z", "Repair"), entry("2601.00003", "2026-01-03T00:00:00Z", "Other"),
                      entry("2601.00004", "2026-01-04T00:00:00Z", "No page")),
        "2601.00002": "<p>an autonomous <b>weight space</b>\nprogramming task</p>",
        "2601.00003": "<p>nothing here</p>" + "<p>text</p>" * 50 + "<h2>References</h2><p>Weight-space programming, 2025</p>",
    }, "--sweep", "abs:weights")
    lines = out.splitlines()
    assert "2601.00002  [body x1]" in lines[0] and "2601.00001  [title]" in lines[1]
    assert "2601.00003" not in out                         # only cites a title with the term
    assert "NO HTML, check the PDF: 2026-01-04T00:00:00Z  2601.00004" in out


def test_a_full_page_of_results_is_reported_as_cut(monkeypatch, capsys):
    out = run(monkeypatch, capsys, {
        "term": feed(), "sweep": feed(entry("2601.00005", "2026-01-05T00:00:00Z", "A")), "2601.00005": "<p>a</p>",
    }, "--sweep", "abs:weights", "--max", "1")
    assert "CUT at --max 1" in out
