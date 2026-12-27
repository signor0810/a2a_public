# CHANGELOG

## v3 (2026-12-28)
- `role.yaml`：Claude 的預設模型寫死成 `claude-sonnet-5-6`。只寫 `sonnet` 時，不同版本的 Claude Code 會對到不同模型（同一天 Windows 是 5.6、DGX 是 5.5）。
- 新 skill `rs-find-latest` 和工具 `tools/arxiv_find.py`：找最新論文時也搜本文、列出沒有 HTML 的、照日期取。
- `ROLE.md`：問「最大、規模」時先看完表格和附錄；「論文未提供」和「未查」分開寫。
- 根據：run `20261228-042552_claude-sonnet_e205`（漏掉只在本文用詞的較新論文，跳過較新的同日論文，最大規模沒查附錄表）、`20261228-042543_claude-sonnet_531e`（只用摘要檢索時第 3 篇也選錯，自己做本文比對後改正）。

## v2 (2026-12-26)
- `role.yaml`：拿掉寫死的 `workspace`，改用每台電腦本機設定的 `workspace_fallback`。

## v1 (2026-12-23)
- 由既有角色轉換成現在的角色格式（以 `a2a new-role` 建骨架）。
- 原本的派工對象已下架：`can_call: []`，需要量測改成在 `work/` 跑唯讀小實驗或列為未解。
- skill 改名 `rs-cite-sources`；新增 `tools/check_summary.py` 並接到 `verify:`。
