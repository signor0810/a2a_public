# CHANGELOG

## v2 (2026-12-26)
- `role.yaml`：拿掉寫死的 `workspace`，改用每台電腦本機設定的 `workspace_fallback`。

## v1 (2026-12-23)
- 由既有角色（含它尚未提交的最新改動：PowerPoint 轉圖 QA、多頁互連、`deliver_to`）轉換成現在的角色格式。
- `templates/` 移進 `skills/pick-template/templates/`。
- 機器路徑改成 vars（預設 `null`）；公開版禁詞清單改由 `vars.public_blocklist` 指到本機檔，清單讀不到會擋下。
- `publish_public.py` 新增 `--blocklist`。
- 新增 `tools/verify_outputs.py` 並接到 `verify:`。
- 預設 agent 維持 agy，備援 claude。
