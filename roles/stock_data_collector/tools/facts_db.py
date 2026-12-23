#!/usr/bin/env python3
"""Historical facts archive of the stock_data_collector role.

The database is a role asset (never copied into a run); pass its path with --db:
  python facts_db.py --db <facts.sqlite> init                # create an empty database
  python facts_db.py --db <facts.sqlite> stats
  python facts_db.py --db <facts.sqlite> query [--label 收盤] [--since 2030-01-01] [--until ...] [--json]
  python facts_db.py --db <facts.sqlite> ingest <facts.json> --run <run_id>    # one validated facts file
Exit codes: 0 ok, 1 bad input or no database, 2 nothing found.
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
DB = None
SCHEMA = """
CREATE TABLE IF NOT EXISTS facts (
  run TEXT NOT NULL, as_of TEXT, fid TEXT NOT NULL, label TEXT NOT NULL, value REAL, text TEXT,
  unit TEXT, date TEXT, source TEXT, ingested TEXT DEFAULT (datetime('now','localtime')),
  PRIMARY KEY (run, fid));
CREATE INDEX IF NOT EXISTS ix_label_date ON facts(label, date);
"""


def conn():
    c = sqlite3.connect(DB)
    c.executescript(SCHEMA)
    return c


def init(_):
    DB.parent.mkdir(parents=True, exist_ok=True)
    conn().close()
    print(f"ready: {DB.as_posix()}")
    return 0


def ingest(a):
    d = json.loads(Path(a.file).read_text(encoding="utf-8"))
    items = d.get("items")
    if not isinstance(items, list):
        print("not a facts file: no items[]")
        return 1
    srcs = {s.get("id"): s for s in d.get("sources") or [] if isinstance(s, dict)}
    rows = []
    for it in items:
        v = it.get("value")
        src = srcs.get(it.get("source"), {})
        rows.append((a.run, d.get("as_of"), it["id"], it["label"], v if isinstance(v, (int, float)) else None,
                     None if isinstance(v, (int, float)) else json.dumps(v, ensure_ascii=False),
                     it.get("unit"), it.get("date"),
                     json.dumps(src, ensure_ascii=False) if src else it.get("source")))
    with conn() as c:
        before = c.total_changes
        c.executemany("INSERT OR IGNORE INTO facts(run,as_of,fid,label,value,text,unit,date,source) "
                      "VALUES (?,?,?,?,?,?,?,?,?)", rows)
        added = c.total_changes - before
    print(json.dumps({"file": a.file, "run": a.run, "items": len(rows), "added": added}, ensure_ascii=False))
    return 0


def query(a):
    sql, args = "SELECT date,label,value,text,unit,run,fid FROM facts WHERE 1=1", []
    if a.label:
        sql += " AND label LIKE ?"
        args.append(f"%{a.label}%")
    if a.since:
        sql += " AND date >= ?"
        args.append(a.since)
    if a.until:
        sql += " AND date <= ?"
        args.append(a.until)
    sql += " ORDER BY date DESC, label LIMIT ?"
    args.append(a.limit)
    rows = conn().execute(sql, args).fetchall()
    if not rows:
        print("（沒有符合的資料）")
        return 2
    if a.json:
        keys = ["date", "label", "value", "text", "unit", "run", "fid"]
        print(json.dumps([dict(zip(keys, r)) for r in rows], ensure_ascii=False, indent=1))
    else:
        for d, lbl, v, t, u, run, fid in rows:
            print(f"{d}  {lbl}  {v if v is not None else t} {u or ''}  [{run}#{fid}]")
    return 0


def stats(_):
    c = conn()
    n, runs, d0, d1 = c.execute("SELECT count(*), count(DISTINCT run), min(date), max(date) FROM facts").fetchone()
    labels = c.execute("SELECT label, count(*) FROM facts GROUP BY label ORDER BY 2 DESC LIMIT 20").fetchall()
    print(json.dumps({"db": DB.as_posix(), "facts": n, "runs": runs, "dates": [d0, d1],
                      "top_labels": dict(labels)}, ensure_ascii=False, indent=1))
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", required=True, type=Path)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("init"); s.set_defaults(f=init)
    s = sub.add_parser("ingest"); s.add_argument("file"); s.add_argument("--run", required=True); s.set_defaults(f=ingest)
    s = sub.add_parser("query"); s.add_argument("--label"); s.add_argument("--since"); s.add_argument("--until")
    s.add_argument("--limit", type=int, default=50); s.add_argument("--json", action="store_true"); s.set_defaults(f=query)
    s = sub.add_parser("stats"); s.set_defaults(f=stats)
    a = p.parse_args()
    global DB
    DB = a.db.resolve()
    if a.cmd != "init" and not DB.is_file():
        print(f"no database at {DB.as_posix()} (create one with: init)")
        sys.exit(1)
    sys.exit(a.f(a))


if __name__ == "__main__":
    main()
