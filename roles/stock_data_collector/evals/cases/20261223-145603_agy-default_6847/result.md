---
run_id: stock_data_collector/20261223-145603_agy-default_6847
status: succeeded
revision: 0
artifacts:
  - work/facts_20261222.json
  - work/facts_20261222.md
  - work/raw/get_taiex_index_history_20261222.txt
  - work/raw/get_stock_history_2330_20261222.txt
  - work/raw/get_stock_valuation_ratios_2330_20261222.txt
  - work/raw/get_market_institutional_amounts_history_20261222_day.txt
checks:
  - {name: validate_facts, ok: true}
  - {name: facts_db_ingest, ok: true}
---
## 結論與需要 caller 決定的事
- facts 檔路徑：`work/facts_20261222.json`、`work/facts_20261222.md`
- `as_of`：`2026-12-22`
- 取到項目：5/5 項
- 拿不到的項目：無
- 驗證結果：`validate_facts.py work` exit 0（`1 facts file(s), 0 problem(s)`）
- 匯入歷史資料庫：`facts_db.py ingest` 成功匯入 5 筆（`run`: `20261223-145603_agy-default_6847`，`items: 5, added: 5`）
- 與歷史資料交叉核對：與 `facts.sqlite` 中既有 `20261223-145549_claude-sonnet_3256`（日期 `2026-12-22`）紀錄比對，5/5 項數值完全一致，無差異項目。
- `staleness_warnings`：無；`errors`：無。

## 產出
- [facts_20261222.json](file:///D:/a2a_workspace_temp/stock_data_collector_temp/20261223-145603_agy-default_6847/work/facts_20261222.json)
- [facts_20261222.md](file:///D:/a2a_workspace_temp/stock_data_collector_temp/20261223-145603_agy-default_6847/work/facts_20261222.md)
- [get_taiex_index_history_20261222.txt](file:///D:/a2a_workspace_temp/stock_data_collector_temp/20261223-145603_agy-default_6847/work/raw/get_taiex_index_history_20261222.txt)
- [get_stock_history_2330_20261222.txt](file:///D:/a2a_workspace_temp/stock_data_collector_temp/20261223-145603_agy-default_6847/work/raw/get_stock_history_2330_20261222.txt)
- [get_stock_valuation_ratios_2330_20261222.txt](file:///D:/a2a_workspace_temp/stock_data_collector_temp/20261223-145603_agy-default_6847/work/raw/get_stock_valuation_ratios_2330_20261222.txt)
- [get_market_institutional_amounts_history_20261222_day.txt](file:///D:/a2a_workspace_temp/stock_data_collector_temp/20261223-145603_agy-default_6847/work/raw/get_market_institutional_amounts_history_20261222_day.txt)

## 事實（附出處）
| id | 項目 | 數值 | 單位 | 日期 | 來源工具（`role_twse-local`） | 原始檔 |
|---|---|---|---|---|---|---|
| f1 | 發行量加權股價指數 收盤 | 38667.49 | 點 | 2026-12-22 | `get_taiex_index_history` | `work/raw/get_taiex_index_history_20261222.txt` |
| f2 | 2330 收盤價 | 2145.0 | 元 | 2026-12-22 | `get_stock_history` | `work/raw/get_stock_history_2330_20261222.txt` |
| f3 | 2330 成交股數 | 23705444 | 股 | 2026-12-22 | `get_stock_history` | `work/raw/get_stock_history_2330_20261222.txt` |
| f4 | 2330 本益比 | 21.83 | 倍 | 2026-12-22 | `get_stock_valuation_ratios` | `work/raw/get_stock_valuation_ratios_2330_20261222.txt` |
| f5 | 市場整體 三大法人買賣超合計金額 | -17859357412 | 元 | 2026-12-22 | `get_market_institutional_amounts_history` | `work/raw/get_market_institutional_amounts_history_20261222_day.txt` |

註：`s3` 回傳之 2330 收盤價為 `2,145.00`，與 `s2` 一致。`s4` 回傳之合計買賣差額為 `-178.59 億（-17,859,357,412 元）`，此處採用原始元數字。

## 推測（附信心 low/med/high，與事實分開）
無（本角色只收集公開事實，不做解讀或推測）

## 未解問題
無

## 人類介入紀錄
無

## 看得到的 skill
- `agy-customizations`
- `antigravity-guide`
- `conversations`
- `run-workflow`
- `sdc-collect-facts`
- `sdc-facts-archive`
- `swarm_monitor`
- `swarm_pane`
