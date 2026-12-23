# DEV — intern

用 `a2a dev intern` 開發；改版照 [ROLE_EVOLUTION_SOP](../_sop/ROLE_EVOLUTION_SOP.md)。

## 這個角色怎麼理解
兩個用途：直接派工做一般任務（能在專案隊伍內再派工）；`new-role` 建新角色的起點。
所以這裡只放**每個角色都該有**的東西（溝通、交接、記錄、retro）。專業內容放在專業角色，不要加回來。

## 已有的功能

| 功能 | 說明 | 版本 |
|---|---|---|
| 通用任務 | `a2a call intern`，交 `result.md` | v1 |
| 再派工與驗收 | 沒有 `can_call` 限制，隊伍內都能叫（含另一個 intern） | v4 |
| 骨架來源 | `new-role` 複製 `role.yaml` 與註解，`ROLE.md`、`LESSONS.md` 重新產生 | v7 |

## 怎麼測試

```bash
a2a doctor --role intern --fallbacks
a2a call intern --text "把指定資料夾的檔案整理成清單，寫進 result.md"
```

## 維護注意
- 改檔後 `role.yaml` `version` +1、寫 `CHANGELOG.md`。已複製出去的角色不會自動跟著改。
- `role.yaml` 的註解是新角色的欄位說明，改欄位時一起改。
- 目前沒有自己的 skill、工具、MCP（`mcp.json` 是空的）。寫法看 [create_role_guide](../_sop/create_role_guide.md) §5。
- `evals/cases/<run>/` 放回歸案例（`task.md`＋已驗收的 `result.md`，可加 `verify.py`），用 `a2a save-eval` 產生。
