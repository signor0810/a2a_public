---
run_id: 20261223-142340_claude-sonnet_7973
status: succeeded
revision: 0
---
## 結論與需要 caller 決定的事
- 深度上限預設 3，改 `base/a2a.config.yaml` 的 `max_depth`（本機私有覆寫可寫在 `a2a.config.local.yaml`）（Q1）
- `close --verdict accepted` 且角色有 `verify:` 時會先跑檢查，`--no-verify` 可跳過（Q2）
- `can_call: []` 是不能派工；省略是不限制（仍受隊伍與對方 `callable_by` 限制），而且會拿到 `a2a` skill（Q3）
- 沒有需要 caller 決定的事（Q1、Q2、Q3 都已回答）

## 問題與答案
- Q1 呼叫鏈深度上限的預設值與設定檔：預設 3，設定鍵是 `max_depth`，在 `base/a2a.config.yaml`；同目錄的 `a2a.config.local.yaml` 若存在會覆寫它，本次查看時沒有這個檔。depth-0 的最上層不算，超過上限的 `call` 會被拒絕（a2a.config.yaml:3、bin/a2a_lib/protocol.py:610、bin/a2a_lib/store.py:44）
- Q2 何時先跑 verify、怎麼跳過：verdict 是 `accepted`、該角色登記的角色包 `role.yaml` 有非空的 `verify:`、且沒帶 `--no-verify` 時。沒過就中止（exit 2），不結案。`rejected`、`abandoned` 不跑。跳過用 `--no-verify`（bin/a2a_lib/protocol.py:809、bin/a2a_lib/protocol.py:816、bin/a2a.py:61）
- Q3 `can_call: []` 與省略的差別：`[]` 時從該角色的 run 發出的任何 `call` 都被拒，BOOT.md 寫「（無，單向 worker）」，啟動時不注入 `a2a` skill。省略時不做 can_call 檢查，BOOT.md 寫「隊伍內皆可叫（不限制）」，會注入 `a2a` skill（bin/a2a_lib/protocol.py:599、bin/a2a_lib/protocol.py:340、bin/a2a_lib/store.py:966）

## 事實（附出處）
- F0 本檔的相對路徑以引擎根目錄為準，設定檔在該根目錄下（D:/Project/a2a_public/base/a2a.config.yaml:1）
- F1 設定檔寫 `max_depth: 3`，註解是「呼叫鏈最多幾層（depth-0 不算）」（a2a.config.yaml:3）
- F2 程式在設定沒有這個鍵時也用 3；新 depth 大於上限就拒絕（bin/a2a_lib/protocol.py:610、bin/a2a_lib/protocol.py:611）
- F3 沒有 parent run 的呼叫 depth 是 1，之後每層加 1（bin/a2a_lib/protocol.py:576）
- F4 `a2a.config.local.yaml` 合併蓋過共用設定；設定根目錄可由環境變數 `A2A_ROOT` 改掉（bin/a2a_lib/store.py:19、bin/a2a_lib/store.py:44）
- F5 `accepted` 時，有 verify 且沒帶 `--no-verify` 就重新執行，不採用 `meta.json` 裡的舊結果（bin/a2a_lib/protocol.py:810、bin/a2a_lib/protocol.py:811）
- F6 `verify:` 讀的是 registry 登記的角色包，不是 run 裡的快照（bin/a2a_lib/budget.py:258）
- F7 verify 結果寫到 `<run>/verify.json`（bin/a2a_lib/budget.py:293）
- F8 子 run 未結案的檢查在 verify 之前；`--force` 只略過子 run 檢查，verify 的條件裡沒有它（bin/a2a_lib/protocol.py:806、bin/a2a_lib/protocol.py:810）
- F9 舊式 `depth == 0`／`mode == "as"` 的 run 在 verify 之前就返回，不跑 verify（bin/a2a_lib/protocol.py:796）
- F10 `--recursive` 關子孫時用 `abandoned` 加 `no_verify=True`（bin/a2a_lib/protocol.py:786）
- F11 `can_call:` 寫了但值為空（null）時，行為同省略（bin/a2a_lib/protocol.py:340、bin/a2a_lib/protocol.py:599）
- F12 can_call 檢查只在有 parent run 時做；最上層呼叫不受它限制（bin/a2a_lib/protocol.py:594）
- F13 不論 can_call，有隊伍設定時只能叫隊伍內的角色；對方的 `callable_by` 也照樣檢查（bin/a2a_lib/protocol.py:579、bin/a2a_lib/protocol.py:601）
- F14 只有可派工的角色會拿到引擎的 `a2a` skill（bin/a2a_lib/store.py:972）
- F15 `a2a roles` 類的列表把省略或 null 的 can_call 顯示成 `*`（bin/a2a_lib/admin.py:67）

## 推測
- 專案的 `a2a_team.yaml` 不能覆寫 `max_depth`：深度檢查只讀全域 `CFG`，`ENGINE_CONTRACT.md:81` 也寫只有設定檔（信心 high）

## 未解問題
無

## 人類介入紀錄
無。執行中收到一次「回報目前在做什麼」的系統訊息，已簡短回覆後繼續。

## 看得到的 skill
- rs-cite-sources
- dataviz
- update-config
- keybindings-help
- code-review
- simplify
- ship-local（別名 ship）
- steward
- fewer-permission-prompts
- claude-approvals
- loop
- schedule
- eval-builder
- claude-api
- workflow-authoring
- claude-in-chrome
- run
- plugin-authoring
- init
- security-review
