# LESSONS — stock_data_collector

> ≤30 條「遇到 X 時做 Y」的通用規則。agent 只能在 `retro.md` 提案，由人類合併。

1. 遇到週末或休市日 → 用最近一個已收盤的交易日，寫進 `staleness_warnings`，不當成錯誤。
2. 工具回傳的日期和任務窗口對不上 → 照實記回傳的日期，不改成任務要求的日期。
3. 要市場整體三大法人買賣超「金額」→ 用 `get_market_institutional_amounts_history`；`get_twse_institutional_investors_summary` 是個股股數排行。
