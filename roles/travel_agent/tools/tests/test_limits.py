"""What this copy adds: a query cap, keys only from env / a named file, nothing written beside the code."""
from pathlib import Path

import pytest

import places_mcp
from validator.places import PlacesClient


def client(tmp_path, cap, monkeypatch, sent):
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "dummy")
    c = PlacesClient(cache_dir=tmp_path / "c", max_calls=cap)
    monkeypatch.setattr(c, "_request", lambda *a, **k: sent.append(a) or {"places": []})
    return c


def test_cap_counts_across_clients_and_ignores_cache_hits(tmp_path, monkeypatch):
    sent = []
    client(tmp_path, 2, monkeypatch, sent).search_text("a")
    c = client(tmp_path, 2, monkeypatch, sent)
    c.search_text("a")                      # cached: free
    c.search_text("b")
    with pytest.raises(RuntimeError, match="上限"):
        c.search_text("c")
    assert len(sent) == 2


def test_cap_zero_sends_nothing(tmp_path, monkeypatch):
    sent = []
    with pytest.raises(RuntimeError, match="上限"):
        client(tmp_path, 0, monkeypatch, sent).search_text("a")
    assert sent == []


def test_no_built_in_secrets_file(tmp_path):
    with pytest.raises(RuntimeError, match="未設定"):
        PlacesClient(cache_dir=tmp_path)._key()


def test_secrets_file_named_by_the_caller(tmp_path, monkeypatch):
    f = tmp_path / "s.env"
    f.write_text("GOOGLE_MAPS_API_KEY=from-file\n", encoding="utf-8")
    monkeypatch.setenv("TRAVEL_SECRETS", str(f))
    assert PlacesClient(cache_dir=tmp_path)._key() == "from-file"


def test_cli_call_without_budget_reports_instead_of_querying(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "dummy")
    monkeypatch.setattr(PlacesClient, "_request", lambda *a, **k: pytest.fail("must not send"))
    for stream in ("stdin", "stdout"):
        monkeypatch.setattr(getattr(places_mcp.sys, stream), "reconfigure", lambda **k: None, raising=False)
    rc = places_mcp.main(["--cache-dir", str(tmp_path / "c"), "call", "places_search", "query=x"])
    assert rc == 1 and "上限" in capsys.readouterr().out
    assert not list(Path(places_mcp.__file__).parent.glob("**/.cache"))
