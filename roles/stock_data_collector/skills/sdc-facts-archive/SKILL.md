---
name: sdc-facts-archive
description: 每個收集任務開始和結束時使用：收集前查歷史 facts 資料庫做交叉核對，交件前把驗證過的 facts 匯入。
---

# 歷史資料庫

工具在角色快照的 `tools/facts_db.py`，資料庫是角色資產 `facts_db`（兩個路徑都在 BOOT.md）。

1. 開工前查：
   `python <tools>/facts_db.py --db <facts_db> stats`
   `python <tools>/facts_db.py --db <facts_db> query --label <關鍵字> --since <窗口起日> --json`
   沒有符合的資料時 exit code 是 2，正常。
2. `validate_facts.py` 通過之後匯入：
   `python <tools>/facts_db.py --db <facts_db> ingest work/facts_YYYYMMDD.json --run <run_id>`
   同一個 run 重複匯入不會重寫（added 是 0）。
3. 新舊數字不一致時**兩邊都不改**：兩個都列進 result，由呼叫者判斷。
