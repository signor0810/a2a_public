# CHANGELOG

## v3 (2026-12-28)
- `role.yaml`：Claude 的預設模型寫死成 `claude-sonnet-5-6`。只寫 `sonnet` 時，不同版本的 Claude Code 會對到不同模型（同一天 Windows 是 5.6、DGX 是 5.5）。

## v2 (2026-12-26)
- `role.yaml`：拿掉寫死的 `workspace`，改用每台電腦本機設定的 `workspace_fallback`。

## v1 (2026-12-23)
- 由既有角色轉換：facts 流程拆成 `sdc-collect-facts`、`sdc-facts-archive` 兩個 skill。
- 資料庫工具移到 `tools/facts_db.py`，資料庫路徑改由 `--db` 給（角色資產 `facts_db`）。
- `tools/validate_facts.py` 可檢查整個 `work/`，多查原始回傳檔、日期格式、檔名與 `.md`；接到 `verify:`。
- MCP 啟動加 `--no-sync --frozen`、不寫 bytecode，不在 MCP server 資料夾寫任何東西。
