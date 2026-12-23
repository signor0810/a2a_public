# DEV — travel_agent

> 開發用：不進 run、不影響 role sha。用 `a2a dev travel_agent` 開發；改版照 [ROLE_EVOLUTION_SOP](../_sop/ROLE_EVOLUTION_SOP.md)。

## 這個角色怎麼理解
核心是「驗證層」不是行程產生器。agent 會自然地寫出沒根據的數字、或口頭宣稱遵守了約束，
所以由閘門掃正文、只讀時間軸、由成員欄位算約束。規則散文是宣導，`verify:` 才是執法。
離線時任何事實都不能「確認」，所以 `verify:` 只擋未申報、違反與沒重跑閘門，無法查證的交給人。

## 已有的功能

| 功能 | 說明 | 版本 |
|---|---|---|
| 行程閘門 | claim 查核、未申報掃描、午睡／移動／身高／駕駛約束 | v1 |
| 午睡「確認不需要」 | `nap: false`／`[]` 通過，`null` 仍擋下 | v2 |
| 線上查核 | 台鐵車次（TDX）、店家營業時間／地址／評分（Places，有上限） | v1 |
| 單次 Places 查詢 | `places_mcp.py call ...`；同一支也能當 MCP server | v1 |

## 怎麼測試

```bash
cd roles/travel_agent/tools && python -m pytest -q -p no:cacheprovider tests   # 不需要網路與金鑰
a2a doctor --role travel_agent --fallbacks
```

回歸案例在 `evals/cases/`：檢查一份有錯的行程（營業時間寫錯）、只靠任務檔約束排半天行程、沒有午睡需求要判 `PASS`（跑的時候帶 `--var travel_home=null`）。全部是虛構參加者。

## 維護注意
- 依賴：PyYAML、requests；測試要 pytest。
- 金鑰檔格式：`GOOGLE_MAPS_API_KEY=`、`TDX_CLIENT_ID=`、`TDX_CLIENT_SECRET=`。
- 測試資料一律虛構（店名、地址、站名「範村」）；不要把真實行程或住址貼進來。
- `drive`／`walk` claim 沒有 verifier（需要路線 API），永遠是「無法查證」。
- MCP 沒有接進 `mcp.json`：角色快照的路徑無法在 `mcp.json` 裡表示，所以用 `call` 模式。
