# CHANGELOG

## v4 (2027-01-01)
- `tools/check_summary.py`、`ROLE.md`：result 多一節「最大值」，寫出最大值在哪個表，以及表和附錄看了幾個、共幾個；沒看完又沒寫「已查範圍內」就不過。任務沒問大小時要寫「不適用」和理由，不能整節省略。
- `tools/check_summary.py`、`ROLE.md`：退件後 result 多一節「修訂」，列出「舊」→「新」；舊的說法還留在附錄或別處就不過。
- 新測試 `tools/tests/test_check_summary.py`；新案例 `evals/cases/max-in-appendix/`。
- 根據：run `20261228-044151_claude-sonnet_6b56`。v3 的文字規則沒有東西檢查：成品把正文的 19,936 當成那篇的規模，引用到 Table 4，沒提 Table 5 的 33,613,387，也沒說哪些表沒看；同一個 run 退件後附錄和前文矛盾。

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
