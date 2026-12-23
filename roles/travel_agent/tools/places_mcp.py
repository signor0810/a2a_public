#!/usr/bin/env python3
"""Google Places MCP server（stdio）— 讓 Claude Code、agy 共用同一套 Places 查詢。

與閘門共用 `validator/places.py` 的 client、快取（tools/.cache/places/）與
`knowledge/venues/registry.yaml`，所以 agy 查到的結果與閘門判定一致。

刻意不依賴 `mcp` 套件（專案規定只用 pyyaml + requests）：MCP stdio 傳輸就是
一行一個 JSON-RPC 2.0 訊息。stdout 只能輸出協定訊息，log 一律寫 stderr。

兩種用法：
  MCP server（stdio）：python places_mcp.py [選項]
  單次查詢：          python places_mcp.py [選項] call places_check_hours name=店名 date=2031-01-05 visit_start=12:00
選項：--cache-dir（預設 work/.cache）、--secrets-file、--max-places-calls（預設 0＝只吃快取，不發付費查詢）、
--knowledge-dir（唯讀，取其 venues/registry.yaml 當起點）。
金鑰只由環境變數或 --secrets-file／TRAVEL_SECRETS 指的檔案讀，不印出。
"""
from __future__ import annotations

from datetime import date
import argparse
import json
import os
from pathlib import Path
import sys
from typing import Any

TOOLS = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(TOOLS))

from validator.models import Claim, Event, Severity  # noqa: E402
from validator.paths import cache_dir as default_cache_dir  # noqa: E402
from validator.places import (  # noqa: E402
    PlacesClient, _fmt, _intervals_for, _name_matches, evaluate_places_claim, load_registry, save_registry,
)

PROTOCOL_DEFAULT = "2025-06-18"

TOOL_DEFS = [
    {
        "name": "places_search",
        "description": "用 Google Places 搜尋地點，回傳 place_id、名稱、地址。台灣地區、繁中。"
                       "同名連鎖會回多家分店——請比對地址挑對的那家。",
        "inputSchema": {"type": "object", "properties": {
            "query": {"type": "string", "description": "店名＋地區，例如「示範壽司 甲園」"}},
            "required": ["query"]},
    },
    {
        "name": "places_details",
        "description": "查一個地點的營業狀態（含是否永久歇業）、指定日期的營業時間、評分。"
                       "給 place_id 最準；只給 name 時會搜尋並要求名稱片段全部吻合。"
                       "with_reviews=true 才回最近評論（較貴，只在需要評價時用）。",
        "inputSchema": {"type": "object", "properties": {
            "place_id": {"type": "string"},
            "name": {"type": "string", "description": "店名；空白分隔的每段都必須出現在 Google 名稱中"},
            "date": {"type": "string", "description": "YYYY-MM-DD；回傳該日營業區間（未來 7 天含特殊休館）"},
            "with_reviews": {"type": "boolean", "default": False}}},
    },
    {
        "name": "places_check_hours",
        "description": "驗證行程：某地點在某日、某停留時段是否營業。與旅遊助手閘門同一套判定，"
                       "回傳 verdict = confirmed / contradicted / unverified 與原因。排行程時請對每個店家呼叫一次。",
        "inputSchema": {"type": "object", "properties": {
            "name": {"type": "string"},
            "date": {"type": "string", "description": "YYYY-MM-DD"},
            "visit_start": {"type": "string", "description": "HH:MM"},
            "visit_end": {"type": "string", "description": "HH:MM"},
            "addr": {"type": "string", "description": "可選，幫助搜尋"}},
            "required": ["name", "date"]},
    },
]


class ToolError(Exception):
    pass


class Server:
    def __init__(self, client: Any = None, registry_path: Path | None = None, seed_path: Path | None = None):
        self.client = client or PlacesClient(max_calls=0)
        self.registry_path = registry_path or default_cache_dir() / "registry.yaml"
        self.seed_path = seed_path          # read only

    def _registry(self) -> dict:
        seed = load_registry(self.seed_path) if self.seed_path else {}
        return {**seed, **load_registry(self.registry_path)}

    # ── 協定 ──
    def handle(self, msg: dict) -> dict | None:
        mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
        if mid is None:          # notification：不回應
            return None
        try:
            if method == "initialize":
                result = {"protocolVersion": params.get("protocolVersion", PROTOCOL_DEFAULT),
                          "capabilities": {"tools": {}},
                          "serverInfo": {"name": "travel-places", "version": "0.1.0"}}
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOL_DEFS}
            elif method == "tools/call":
                result = self._call(params.get("name"), params.get("arguments") or {})
            else:
                return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": f"{type(exc).__name__}: {exc}"}}
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def _call(self, name: str, args: dict) -> dict:
        fn = {"places_search": self.search, "places_details": self.details,
              "places_check_hours": self.check_hours}.get(name)
        if not fn:
            return _text({"error": f"未知工具：{name}"}, error=True)
        try:
            return _text(fn(**args))
        except ToolError as exc:
            return _text({"error": str(exc)}, error=True)
        except TypeError as exc:
            return _text({"error": f"參數錯誤：{exc}"}, error=True)
        except Exception as exc:  # 工具失敗照實回報，絕不偽造結果
            return _text({"error": f"{type(exc).__name__}: {exc}"}, error=True)

    # ── 工具 ──
    def search(self, query: str) -> list[dict]:
        return [{"place_id": r["id"], "name": r.get("displayName", {}).get("text"),
                 "address": r.get("formattedAddress")} for r in self.client.search_text(query)]

    def _resolve(self, name: str) -> str:
        reg = self._registry()
        if name in reg:
            return reg[name]["place_id"]
        results = self.client.search_text(name)
        hit = next((r for r in results if _name_matches(name, r.get("displayName", {}).get("text", ""))), None)
        if not hit:
            cands = [r.get("displayName", {}).get("text") for r in results[:3]]
            raise ToolError(f"找不到名稱相符的「{name}」；候選：{cands}。請改用 places_search 挑 place_id")
        reg[name] = {"place_id": hit["id"], "display_name": hit["displayName"]["text"],
                     "address": hit.get("formattedAddress"), "resolved": date.today().isoformat()}
        save_registry(self.registry_path, reg)
        return hit["id"]

    def details(self, place_id: str | None = None, name: str | None = None,
                date: str | None = None, with_reviews: bool = False) -> dict:
        if not place_id and not name:
            raise ToolError("需要 place_id 或 name")
        pid = place_id or self._resolve(name)
        d = self.client.get_details(pid, with_reviews=bool(with_reviews))
        out = {"place_id": pid, "name": d.get("displayName", {}).get("text"),
               "address": d.get("formattedAddress"), "business_status": d.get("businessStatus"),
               "rating": d.get("rating"), "rating_count": d.get("userRatingCount"),
               "weekly_hours": (d.get("regularOpeningHours") or {}).get("weekdayDescriptions")}
        if date:
            iv = _intervals_for(d, _date(date))
            out["hours_on_date"] = None if iv is None else [f"{_fmt(a)}–{_fmt(b)}" for a, b in iv]
        if with_reviews:
            out["reviews"] = [{"date": r.get("publishTime", "")[:10], "rating": r.get("rating"),
                               "text": (r.get("text") or {}).get("text", "")[:200]} for r in d.get("reviews") or []]
        return out

    def check_hours(self, name: str, date: str, visit_start: str | None = None,
                    visit_end: str | None = None, addr: str | None = None) -> dict:
        args = {"name": name}
        if addr:
            args["addr"] = addr
        claim = Claim(line=0, type="hours", args=args, severity=Severity.FATAL)
        event = Event(line=0, start=visit_start, end=visit_end) if visit_start else None
        reg = self._registry()
        before = dict(reg)
        stats = {"calls": 0, "cache": 0}
        findings = evaluate_places_claim(claim, self.client, reg, event, _date(date), stats)
        if reg != before:
            save_registry(self.registry_path, reg)
        worst = ("contradicted" if any(f.verdict.value == "contradicted" for f in findings)
                 else "unverified" if any(f.verdict.value == "unverified" for f in findings) else "confirmed")
        return {"verdict": worst, "findings": [{"verdict": f.verdict.value, "reason": f.reason,
                                                "message": f.message, "source": f.source} for f in findings]}


def _date(s: str):
    try:
        return date.fromisoformat(s)
    except (TypeError, ValueError):
        raise ToolError(f"日期格式需為 YYYY-MM-DD：{s!r}")


def _text(obj: Any, error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": json.dumps(obj, ensure_ascii=False, indent=1)}], "isError": error}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Places 查詢：MCP server 或單次查詢")
    ap.add_argument("--cache-dir")
    ap.add_argument("--knowledge-dir")
    ap.add_argument("--secrets-file")
    ap.add_argument("--max-places-calls", type=int, default=0)
    ap.add_argument("mode", nargs="?", choices=["call"])
    ap.add_argument("tool", nargs="?", choices=[t["name"] for t in TOOL_DEFS])
    ap.add_argument("args", nargs="*", metavar="key=value")
    a = ap.parse_args(argv)
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    if a.secrets_file:
        os.environ["TRAVEL_SECRETS"] = a.secrets_file
    cache = default_cache_dir(a.cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    server = Server(client=PlacesClient(cache_dir=cache, max_calls=a.max_places_calls),
                    registry_path=cache / "registry.yaml",
                    seed_path=Path(a.knowledge_dir) / "venues" / "registry.yaml" if a.knowledge_dir else None)
    if a.mode == "call":
        if not a.tool or any("=" not in x for x in a.args):
            ap.error("call <tool> key=value ...")
        kwargs = dict(x.split("=", 1) for x in a.args)
        if "with_reviews" in kwargs:
            kwargs["with_reviews"] = kwargs["with_reviews"].lower() == "true"
        res = server._call(a.tool, kwargs)
        print(res["content"][0]["text"])
        return 1 if res["isError"] else 0
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}
        else:
            resp = server.handle(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
