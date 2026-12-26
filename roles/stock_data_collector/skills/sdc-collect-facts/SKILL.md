---
name: sdc-collect-facts
description: 用 twse-local MCP 收集台股公開資料並寫成 facts 檔（每個數字有 id、來源工具、資料日期）時使用。
---

# 收集資料、寫 facts 檔

## 1. 工具對照

| 資料 | twse-local 工具 |
|---|---|
| 指數：最新／歷史 | `get_market_index_info`／`get_taiex_index_history`（報酬指數 `get_taiwan_total_return_index`） |
| 漲跌家數、市場成交 | `get_market_gain_loss_statistics`、`get_market_turnover_history` |
| 成交量前 20 | `get_top_20_volume_stocks` |
| 三大法人：市場**金額** | `get_market_institutional_amounts_history` |
| 三大法人：個股 | `get_twse_institutional_investors_by_stock`（`get_twse_institutional_investors_summary` 是個股**股數**排行） |
| 個股日成交／歷史 | `get_stock_daily_trading`、`get_stock_history`、`get_adjusted_price_history` |
| 個股估值 | `get_stock_valuation_ratios` |
| 月營收、股利 | `get_company_monthly_revenue`、`get_company_dividend` |
| 上櫃 | `get_otc_index`、`get_otc_institutional`、`get_otc_daily`、`get_otc_valuation` |
| ETF | `get_etf_daily_nav`、`get_etf_holdings` |
| 休市日 | `get_market_holiday_schedule` |
| 新聞與公告 | `get_twse_news`、`get_twse_events`、`get_company_major_news` |

實際清單與參數以接上的工具為準。指定某一天時帶日期參數；「最新」型工具可能回今天的資料，
**看回傳裡的日期**（常是民國年，加 1911）再決定能不能用。

## 2. 格式（`work/facts_YYYYMMDD.json`）

```json
{
  "generated_at": "2030-01-08T10:00:00+08:00",
  "as_of": "2030-01-07",
  "window": {"from": "2030-01-07", "to": "2030-01-07"},
  "sources": [
    {"id": "s1", "tool": "get_stock_history", "params": {"stock_no": "0000", "date": "20300107"},
     "last_date": "2030-01-07", "status": "OK", "raw": "work/raw/get_stock_history_0000.txt"}
  ],
  "items": [
    {"id": "f1", "label": "0000 收盤價", "value": 12.34, "unit": "元", "date": "2030-01-07", "source": "s1"}
  ],
  "staleness_warnings": [],
  "errors": []
}
```

- `id` 依序 `f1`、`f2`…；`source` 指向 `sources[].id`。
- `status`：`OK`、`STALE`（資料日期早於窗口終點）、`UNAVAILABLE`（呼叫失敗或沒資料）。`OK`／`STALE` 一定有 `raw` 檔。
- `label` 歷史比對靠它：查歷史時看到同一項，**沿用同一個寫法**；沒有就寫 `<代號或市場> <欄位>`。
- 同名 `.md`：一張表（id／項目／數值／單位／日期／來源），後面列 `staleness_warnings` 與 `errors`。
