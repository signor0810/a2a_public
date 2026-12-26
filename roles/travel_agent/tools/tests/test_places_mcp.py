"""places MCP server 測試：協定層（JSON-RPC over stdio）與工具輸出。不連網。"""
import json

import pytest

from places_mcp import Server


def period(day, oh, om, ch, cm):
    return {"open": {"day": day, "hour": oh, "minute": om}, "close": {"day": day, "hour": ch, "minute": cm}}


class FakePlaces:
    def __init__(self, error=None):
        self.error = error
        self.detail_calls = []

    def search_text(self, q):
        if self.error:
            raise self.error
        return [{"id": "pid-sushi", "displayName": {"text": "スシロー示範壽司 範例甲園店"},
                 "formattedAddress": "334範例市示範區樣本路一段728號"}]

    def get_details(self, pid, with_reviews=False):
        self.detail_calls.append((pid, with_reviews))
        d = {"id": pid, "displayName": {"text": "スシロー示範壽司 範例甲園店"},
             "formattedAddress": "334範例市示範區樣本路一段728號", "businessStatus": "OPERATIONAL",
             "regularOpeningHours": {"periods": [period(0, 11, 0, 22, 0)],
                                     "weekdayDescriptions": ["星期日: 11:00 – 22:00"]},
             "rating": 4.3, "userRatingCount": 2100}
        if with_reviews:
            d["reviews"] = [{"publishTime": "2026-10-01T00:00:00Z", "rating": 5,
                             "text": {"text": "好吃"}}]
        return d


@pytest.fixture
def server(tmp_path):
    return Server(client=FakePlaces(), registry_path=tmp_path / "registry.yaml")


def call(server, method, params=None, id_=1):
    return server.handle({"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}})


def tool(server, name, args):
    res = call(server, "tools/call", {"name": name, "arguments": args})["result"]
    return res, json.loads(res["content"][0]["text"])


def test_initialize_echoes_protocol_and_declares_tools(server):
    r = call(server, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}})
    assert r["result"]["protocolVersion"] == "2025-06-18"
    assert "tools" in r["result"]["capabilities"]


def test_notification_gets_no_response(server):
    assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_tools_list_has_three_tools_with_schemas(server):
    tools = call(server, "tools/list")["result"]["tools"]
    assert {t["name"] for t in tools} == {"places_search", "places_details", "places_check_hours"}
    assert all(t["inputSchema"]["type"] == "object" for t in tools)


def test_unknown_method_is_jsonrpc_error(server):
    assert call(server, "nope")["error"]["code"] == -32601


def test_search_returns_place_ids(server):
    res, data = tool(server, "places_search", {"query": "示範壽司 甲園"})
    assert not res.get("isError") and data[0]["place_id"] == "pid-sushi"


def test_details_by_name_gives_hours_for_date_without_reviews(server):
    _, data = tool(server, "places_details", {"name": "示範壽司 甲園店", "date": "2026-10-04"})
    assert data["hours_on_date"] == ["11:00–22:00"]
    assert data["business_status"] == "OPERATIONAL"
    assert server.client.detail_calls[-1][1] is False


def test_details_with_reviews_flag(server):
    _, data = tool(server, "places_details", {"name": "示範壽司 甲園店", "with_reviews": True})
    assert data["reviews"][0]["date"] == "2026-10-01"


def test_check_hours_uses_same_logic_as_gate(server):
    _, ok = tool(server, "places_check_hours", {"name": "示範壽司 甲園店", "date": "2026-10-04",
                                                "visit_start": "17:00", "visit_end": "18:15"})
    assert ok["verdict"] == "confirmed"
    _, bad = tool(server, "places_check_hours", {"name": "示範壽司 甲園店", "date": "2026-10-04",
                                                 "visit_start": "21:30", "visit_end": "22:30"})
    assert bad["verdict"] == "contradicted"


def test_tool_failure_is_reported_not_raised(tmp_path):
    s = Server(client=FakePlaces(error=RuntimeError("Places HTTP 403")), registry_path=tmp_path / "r.yaml")
    res, data = tool(s, "places_search", {"query": "x"})
    assert res["isError"] is True and "403" in data["error"]


def test_bad_arguments_are_tool_errors(server):
    res, data = tool(server, "places_check_hours", {"name": "x"})  # 缺 date
    assert res["isError"] is True
