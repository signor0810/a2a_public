# CHANGELOG

## v1 (2026-12-23)
- 由既有的旅遊工作資料夾轉換成角色：守則改寫進 `ROLE.md` 與 skill `tv-plan-with-claims`。
- 驗證閘門、Places 查詢工具與相關測試複製到 `tools/`（測試資料換成虛構的）。
- 改動：快取與 place_id 登記只寫 run 的 `work/.cache`，knowledge 唯讀；拿掉內建的金鑰檔與資料夾預設路徑；
  付費 Places 查詢有上限（`--max-places-calls`，預設 0）；`places_mcp.py` 新增單次查詢模式 `call`。
- 新增 `tools/verify_plan.py` 並接到 `verify:`。
