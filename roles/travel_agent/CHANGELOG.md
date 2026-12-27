# CHANGELOG

## v4 (2026-12-28)
- `role.yaml`：Claude 的預設模型寫死成 `claude-sonnet-5-6`。只寫 `sonnet` 時，不同版本的 Claude Code 會對到不同模型（同一天 Windows 是 5.6、DGX 是 5.5）。

## v3 (2026-12-26)
- `role.yaml`：拿掉寫死的 `workspace`，改用每台電腦本機設定的 `workspace_fallback`。

## v2 (2026-12-23)
- `nap: false`／`[]`（已確認不需要）閘門現在算通過；之前會當成格式錯誤擋下。`null`（未知）照舊擋下。
- 成員合併：有人有午睡時段就用時段，全員確認不需要才是 `false`。
- 範本、skill、`ROLE.md` 寫明什麼時候填 `false`。

## v1 (2026-12-23)
- 由既有的旅遊工作資料夾轉換成角色：守則改寫進 `ROLE.md` 與 skill `tv-plan-with-claims`。
- 驗證閘門、Places 查詢工具與相關測試複製到 `tools/`（測試資料換成虛構的）。
- 改動：快取與 place_id 登記只寫 run 的 `work/.cache`，knowledge 唯讀；拿掉內建的金鑰檔與資料夾預設路徑；
  付費 Places 查詢有上限（`--max-places-calls`，預設 0）；`places_mcp.py` 新增單次查詢模式 `call`。
- 新增 `tools/verify_plan.py` 並接到 `verify:`。
