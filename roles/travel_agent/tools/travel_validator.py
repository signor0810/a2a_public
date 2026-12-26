#!/usr/bin/env python3
"""旅遊助手閘門 (travel_validator) CLI。

對應 docs/閘門規格_v1.md §2。
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True

# 顯式設定 UTF-8 輸出，避免 Windows 預設 cp950 拋錯
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

# 確保可引用同目錄下的 validator 套件
sys.path.insert(0, str(Path(__file__).resolve().parent))

from validator import render_report, validate


def main() -> int:
    parser = argparse.ArgumentParser(description="旅遊助手閘門 (travel_validator)")
    parser.add_argument("plan", help="plan.md 路徑")
    parser.add_argument("--no-net", action="store_true", help="離線檢查模式")
    parser.add_argument("--json", action="store_true", help="輸出 gate-report.json")
    parser.add_argument("--members-dir", default=None, help="members 目錄（預設 plan.md 旁的 members/）")
    parser.add_argument("--knowledge-dir", default=None, help="knowledge 目錄，唯讀（預設 plan.md 旁的 knowledge/）")
    parser.add_argument("--cache-dir", default=None, help="快取與 place_id 登記（預設 plan.md 旁的 .cache/）")
    parser.add_argument("--secrets-file", default=None, help="金鑰檔（KEY=VALUE）；也可用環境變數")
    parser.add_argument("--max-places-calls", type=int, default=0, help="最多幾次付費 Places 查詢（預設 0）")

    args = parser.parse_args()
    plan_path = Path(args.plan)

    if not plan_path.exists():
        sys.stderr.write(f"錯誤：找不到行程檔案 {plan_path}\n")
        return 2

    beside = plan_path.resolve().parent
    members_dir = Path(args.members_dir) if args.members_dir else beside / "members"
    knowledge_dir = Path(args.knowledge_dir) if args.knowledge_dir else beside / "knowledge"
    cache = Path(args.cache_dir) if args.cache_dir else beside / ".cache"
    if args.secrets_file:
        os.environ["TRAVEL_SECRETS"] = args.secrets_file

    try:
        result = validate(
            plan_path,
            members_dir=members_dir,
            knowledge_dir=knowledge_dir,
            no_net=args.no_net,
            cache_dir=cache,
            max_places_calls=args.max_places_calls,
        )
    except Exception as exc:
        sys.stderr.write(f"執行錯誤：{exc}\n")
        return 2

    # 輸出 gate-report.md 到 plan.md 同目錄
    report_text = render_report(result)
    report_md_path = plan_path.parent / "gate-report.md"
    report_md_path.write_text(report_text, encoding="utf-8")
    print(f"已產出報告：{report_md_path}")

    # 如果有 --json，輸出 gate-report.json
    if args.json:
        report_json_path = plan_path.parent / "gate-report.json"

        def _json_serialize(obj):
            if hasattr(obj, "value"):
                return obj.value
            if dataclasses.is_dataclass(obj):
                return dataclasses.asdict(obj)
            return str(obj)

        data = {
            "verdict": result.verdict,
            "plan_hash": result.plan_hash,
            "members": result.members,
            "constraints": result.constraints,
            "findings": [dataclasses.asdict(f) for f in result.findings],
            "events": [dataclasses.asdict(e) for e in result.events],
        }
        report_json_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2, default=_json_serialize),
            encoding="utf-8",
        )
        print(f"已產出 JSON：{report_json_path}")

    print(f"判定結果：{result.verdict}")
    if result.verdict == "BLOCKED":
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
