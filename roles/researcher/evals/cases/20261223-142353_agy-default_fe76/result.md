---
run_id: researcher/20261223-142353_agy-default_fe76
status: succeeded
revision: 0
artifacts:
  - work/result.md
checks:
  - {name: check_summary, ok: true}
---
## 結論與需要 caller 決定的事
- Q1：呼叫鏈深度上限預設值為 `3`，僅能在 `base/a2a.config.yaml`（或同目錄本機覆寫檔 `base/a2a.config.local.yaml`）修改 `max_depth`。
- Q2：對一般 worker run 執行 `a2a close --verdict accepted` 時，只要已登記角色包的 `role.yaml` 有非空 `verify:` 且未傳 `--no-verify`，就會在結案當下重新執行所有 verify 指令（不信任快取）；使用 `--no-verify` 可跳過。
- Q3：`can_call: []` 代表單向 worker（禁止呼叫任何角色、不注入引擎 `a2a` skill）；省略 `can_call`（與 `can_call: null` 同效）代表隊伍內皆可叫（不限制對象、啟動時自動注入引擎 `a2a` skill）。
- 需要 caller 決定的事：無（純查證任務，Q1–Q3 皆已從原始碼確認）。

## 產出
- `work/result.md`（本報告，所有相對路徑出處皆相對於 `D:/Project/a2a_public/base/`）

## 問題與答案
- Q1 呼叫鏈深度上限的預設值是多少、在哪個設定檔改？：預設值為 `3`（不含 depth-0；最上層開出的 worker 為 depth 1，最多可呼叫到 depth 3，depth 4 會被拒絕並 exit 2）。修改方式為編輯 `a2a.config.yaml` 的 `max_depth`，或在同目錄建立未進 git 的本機覆寫檔 `a2a.config.local.yaml` 設定 `max_depth`（`load_config` 會以 local 覆寫共用設定）；不可在 `a2a_team.yaml`、`role.yaml` 或 CLI 參數覆寫（a2a.config.yaml:3、bin/a2a_lib/protocol.py:610-612、bin/a2a_lib/store.py:20、bin/a2a_lib/store.py:33-44、ENGINE_CONTRACT.md:71、ENGINE_CONTRACT.md:81）。
- Q2 `a2a close --verdict accepted` 在什麼情況會先跑 role.yaml 的 verify，哪個參數可以跳過？：對非舊版 `depth == 0`／`mode == "as"` 的一般 worker run，在通過未結案子 run 檢查後，只要 `verdict == "accepted"`、**已登記角色包**（非 `<run>/role/` 快照）的 `role.yaml` 設有非空 `verify:`，且未指定 `--no-verify`，就會在結案前重新執行 `verify`（即使之前已跑過 `a2a verify`，仍會重跑以避免信任 worker 可改寫的 `meta.json` 快取），任一檢查失敗則中止結案（exit 2）。加上 `--no-verify` 參數即可跳過 verify（bin/a2a_lib/protocol.py:796-816、bin/a2a_lib/budget.py:258-272、bin/a2a.py:61、ENGINE_CONTRACT.md:67）。
- Q3 role.yaml 寫 `can_call: []` 和完全省略 can_call 有什麼差別？：兩者在四處有明確差別——(1) 派工權限：`can_call: []` 禁止呼叫任何角色（exit 2）；省略 `can_call`（與 `null` 同效）則不限制可呼叫對象，專案隊伍 `a2a_team.yaml` 內角色皆可叫（仍受對方 `callable_by`、`max_depth` 與預算限制）（bin/a2a_lib/protocol.py:595-600）。(2) 引擎 skill 注入：`can_call: []` 時 `can_dispatch()` 回傳 `False`，不注入引擎 `base/skills/a2a` 派工手冊；省略時回傳 `True`，會自動注入 `a2a` skill 並在 `BOOT.md` 提示（bin/a2a_lib/store.py:964-972、bin/a2a_lib/protocol.py:300、bin/a2a_lib/protocol.py:462-463）。(3) `BOOT.md` 顯示：`can_call: []` 顯示 `（無，單向 worker）`；省略則顯示 `隊伍內皆可叫（不限制）`（bin/a2a_lib/protocol.py:340-350）。(4) `a2a roles` 顯示：`can_call: []` 顯示 `can_call=[]`；省略則顯示 `can_call=*`（bin/a2a_lib/admin.py:67、bin/a2a_lib/admin.py:77）。

## 事實（附出處）
- F1 `a2a.config.yaml` 設定 `max_depth: 3`（註解標明呼叫鏈最多幾層，depth-0 不算）（a2a.config.yaml:3）。
- F2 `cmd_call` 以 `new_depth = 1`（無 parent）或 `parent.depth + 1` 計算深度，讀取 `CFG.get("max_depth", 3)`，若 `new_depth > max_depth` 則 `die`（預設 exit 2）（bin/a2a_lib/protocol.py:576、bin/a2a_lib/protocol.py:610-612）。
- F3 `store.load_config()` 先載入 `a2a.config.yaml`，若同目錄存在 `a2a.config.local.yaml` 則以 `merge_config` 深層合併且 local 優先；`ENGINE_CONTRACT.md` 註明呼叫深度只有設定檔 `max_depth`（預設 3）（bin/a2a_lib/store.py:20、bin/a2a_lib/store.py:33-44、ENGINE_CONTRACT.md:71、ENGINE_CONTRACT.md:81）。
- F4 `cmd_close` 遇舊版 `depth == 0` 或 `mode == "as"` 的 run 會直接進 `_close_as_run` 並 return，不會執行 `verify`（bin/a2a_lib/protocol.py:796-800）。
- F5 `cmd_close` 在確認無未結案子 run（或已傳 `--recursive`／`--force`）後，若 `a.verdict == "accepted"` 且 `bg.verify_specs(run)` 非空且未傳 `no_verify`，必定呼叫 `bg.run_verify(run)` 重跑驗證，結果寫入 `verify.json` 與 `meta.json`，若失敗則 `die(..., 2)`（bin/a2a_lib/protocol.py:805-816）。
- F6 `verify_specs(run)` 固定從 `registry.yaml` 登記的角色包讀取 `role.yaml` 的 `verify:`（支援字串或清單），不讀 `<run>/role/` 快照，以防 worker 竄改檢查（bin/a2a_lib/budget.py:258-269）。
- F7 `a2a close` CLI 定義 `--no-verify` 旗標，說明為 `accept without running role.yaml verify:`（bin/a2a.py:55、bin/a2a.py:61）。
- F8 `cmd_call` 僅在 `"can_call" in caller_rc and cc is not None and a.role not in cc` 時拒絕派工，因此 `can_call: []` 會拒絕所有角色，而省略 `can_call`（或 `None`）不觸發此限制（bin/a2a_lib/protocol.py:595-600）。
- F9 `store.can_dispatch(rc)` 在 `"can_call" in rc and rc.get("can_call") == []` 時回傳 `False`，其餘（含省略 `can_call`）皆回傳 `True`；`engine_skills(rc)` 依此決定是否在啟動時注入 `base/skills/a2a`，`write_boot` 亦依 `"a2a" in skills` 決定是否印出派工手冊提示（bin/a2a_lib/store.py:964-972、bin/a2a_lib/protocol.py:300、bin/a2a_lib/protocol.py:462-463）。
- F10 `write_boot` 在省略 `can_call` 或為 `None` 時寫「隊伍內皆可叫（不限制）」，在 `can_call == []` 時寫「（無，單向 worker）」（bin/a2a_lib/protocol.py:340-350）。
- F11 `cmd_roles` 在省略 `can_call` 或為 `None` 時印出 `can_call=*`，在 `can_call == []` 時印出 `can_call=[]`（bin/a2a_lib/admin.py:67、bin/a2a_lib/admin.py:77）。

## 推測
無

## 未解問題
無

## 人類介入紀錄
無

## 看得到的 skill
- `rs-cite-sources`（角色載入，`.agents/skills/rs-cite-sources/SKILL.md`）
- `agy-customizations`（CLI 內建，`antigravity-cli/builtin/skills/agy-customizations/SKILL.md`）
- `antigravity-guide`（CLI 內建，`antigravity-cli/builtin/skills/antigravity_guide/SKILL.md`）
- `conversations`（CLI 內建，`antigravity-cli/builtin/skills/conversations/SKILL.md`）
- `run-workflow`（CLI 內建，`antigravity-cli/builtin/skills/run-workflow/SKILL.md`）
- `swarm_monitor`（CLI 內建，`antigravity-cli/builtin/skills/swarm_monitor/SKILL.md`）
- `swarm_pane`（CLI 內建，`antigravity-cli/builtin/skills/swarm_pane/SKILL.md`）
