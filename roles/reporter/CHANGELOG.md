# CHANGELOG

## v3 (2026-12-28)
- `role.yaml`：Claude 的預設模型寫死成 `claude-sonnet-5-6`。只寫 `sonnet` 時，不同版本的 Claude Code 會對到不同模型（同一天 Windows 是 5.6、DGX 是 5.5）。
- `LESSONS.md` 加兩條：「研究材料未提供」和「論文未提供」分開寫；要去識別時頁尾不放 run id 和本機路徑。根據 run `20261228-042951_agy-default_876e` 的退件和 retro。

## v2 (2026-12-26)
- `role.yaml`：拿掉寫死的 `workspace`，改用每台電腦本機設定的 `workspace_fallback`。

## v1 (2026-12-23)
- 由既有角色（含它尚未提交的最新改動：PowerPoint 轉圖 QA、多頁互連、`deliver_to`）轉換成現在的角色格式。
- `templates/` 移進 `skills/pick-template/templates/`。
- 機器路徑改成 vars（預設 `null`）；公開版禁詞清單改由 `vars.public_blocklist` 指到本機檔，清單讀不到會擋下。
- `publish_public.py` 新增 `--blocklist`。
- 新增 `tools/verify_outputs.py` 並接到 `verify:`。
- 預設 agent 維持 agy，備援 claude。
