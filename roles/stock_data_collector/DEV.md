# DEV — stock_data_collector

> 開發用：不進 run、不影響 role sha。用 `a2a dev stock_data_collector` 開發；改版照 [ROLE_EVOLUTION_SOP](../_sop/ROLE_EVOLUTION_SOP.md)。

## 這個角色怎麼理解
只做「收集公開市場資料」這一段：每個數字可追到工具、參數、原始回傳與資料日期。
分析與建議在呼叫者那邊；這個角色不接觸任何個人持倉或帳戶。

## 已有的功能

| 功能 | 說明 | 版本 |
|---|---|---|
| 收集成 facts 檔 | `twse-local` MCP → `work/facts_YYYYMMDD.json` 與 `.md` | v1 |
| 歷史資料庫 | 收集前查、交件前匯入、不一致兩邊都回報 | v1 |
| 驗收 | `validate_facts.py` 接 `verify:` | v1 |

## 怎麼測試

```bash
python roles/stock_data_collector/tools/validate_facts.py <work 資料夾>
a2a doctor --role stock_data_collector --fallbacks
```

## 維護注意
- **資料庫**在 `assets/facts.sqlite`（不進 git）。clone 下來沒有它時 `a2a call` 會拒絕，先建空的：
  `python roles/stock_data_collector/tools/facts_db.py --db roles/stock_data_collector/assets/facts.sqlite init`
- 原本就有一份資料庫的機器：複製進 `assets/` 之後，兩份**各自成長**，不互相同步。
- **MCP server** 由 `a2a.config.yaml` 的 `vars.uv`、`vars.mcp_root` 找到。用 `--no-sync` 啟動，
  所以它的環境要先自己裝好（在 server 資料夾 `uv sync`）；角色不會替它安裝或更新。
- 驗收任務會把數字匯進真的資料庫，只用公開資料。
- `work/raw/` 是 worker 從工具回傳抄存的，不是 server 直接落檔；驗收時要另外呼叫同一支工具核對數字。
