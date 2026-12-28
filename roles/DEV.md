# DEV — 角色群（roles/）

建立角色看 [_sop/create_role_guide.md](_sop/create_role_guide.md)，改版看 [_sop/ROLE_EVOLUTION_SOP.md](_sop/ROLE_EVOLUTION_SOP.md)，待辦在 [DEV_PENDING.md](DEV_PENDING.md)。

## 角色是什麼
一個會演進的工作方式：**一個角色包資料夾**（做什麼、怎麼做、工具、經驗），加上**自己的工作區**（每次 run 的紀錄），並遵守 A2A 的派工與交件規範。run 的紀錄是改版的依據。

## 「相容」三條
1. 任何人（最上層 pane 或被允許的角色）能用 `a2a call <角色>` 叫它，拿到 `result.md`。
2. trace 留在 `<workspace_fallback>/<角色>_temp/`（每台電腦自己設，見 [MACHINE_SETUP](../base/MACHINE_SETUP.md)）。
3. 不依賴呼叫者是誰：需要的資訊都從任務檔、`vars`、資產來。

## 角色包的檔案

| 檔案 | 用途 | 進 run 快照 |
|---|---|---|
| `role.yaml` | 身分、權限、agent／model、資產、vars、verify | 是 |
| `ROLE.md` | 做事方式（worker 讀） | 是 |
| `skills/<name>/SKILL.md` | 固定流程 | 是（同步到 agent 的 skill 目錄） |
| `tools/` | 可重用腳本與檢查 | 是 |
| `LESSONS.md`、`memory/` | 跨專案經驗（執行中唯讀） | 是 |
| `evals/` | 回歸案例 `cases/` | 否（worker 不該看到答案） |
| `mcp.json` | 角色專屬 MCP（沒有就不放） | 是 |
| `CHANGELOG.md` | 版本紀錄 | 是 |
| `DEV.md`、`DEV_PENDING.md` | 開發筆記與待辦 | 否 |
| `_improve/`、`assets/`、`.claude/`、`.agents/` | 中間檔、大型資料、開發 session 的設定（不進 git） | 否 |

不放 `README.md`。空資料夾用 `.gitkeep` 保留。

## 角色清單

| 角色 | 狀態 | 做什麼 |
|---|---|---|
| [intern](intern/DEV.md) | 已登記 | 通用工作；`new-role` 的起點 |
| [researcher](researcher/DEV.md) | 已登記 | 查清楚問題，交出附出處的摘要 |
| [reporter](reporter/DEV.md) | 已登記 | 把材料做成 .html／.pptx，公開發佈要人同意 |
| [travel_agent](travel_agent/DEV.md) | 已登記 | 行程規劃與驗證閘門 |
| [dgx_maintainer](dgx_maintainer/DEV.md) | 已登記 | 桌機與本地模型主機的相容性、健康、更新評估（唯讀） |
| [stock_data_collector](stock_data_collector/DEV.md) | 已登記 | 收集公開台股資料成 facts 檔（不解讀、不建議） |
| [coach](coach/DEV.md) | 已登記 | 讀某個角色的 trace，提改進提案；人勾選後修改那個角色包（唯一能改 `roles/` 的 worker） |
