# DEV — 引擎（base/）

行為約定在 [ENGINE_CONTRACT.md](ENGINE_CONTRACT.md)；待辦在 [DEV_PENDING.md](DEV_PENDING.md)。

## 怎麼理解

三個地方分清楚：

| 地方 | 是什麼 | 誰寫 |
|---|---|---|
| source：`base/`、`roles/<角色>/` | 引擎與角色包，有版本控管 | 人（開發 session） |
| project：使用者的專案資料夾 | `a2a_team.yaml`（隊伍、覆寫、預算）、`.a2a/events/`（外部通知） | 人、`a2a` |
| temp：`<workspace>/<run>/` | 每次派工的工作區、角色快照、訊息、產出 | `a2a`、worker |

一次派工的時序：

1. 呼叫者 `a2a call <角色>`：檢查隊伍、權限、深度、預算、model、資產、vars。
2. 建 run 資料夾、`meta.json`、`task.md`。
3. 轉接層準備快照 `role/`、skill、deny 規則、隔離設定。
4. 開 pane、啟動 agent、寫 `BOOT.md`、送第一句話。
5. worker 做事；`a2a reply` 寫訊息並按呼叫者的門鈴。
6. 呼叫者讀 `result.md`，需要就 `a2a send`，最後 `a2a close`：跑 verify、守衛檢查、收 transcript、記 token。

## 程式地圖

| 檔案 | 內容 |
|---|---|
| `bin/a2a.py`、`bin/a2a`、`bin/a2a.cmd` | CLI 入口與參數 |
| `bin/check_repo.py` | commit 前的 repo 檢查 |
| `bin/a2a_lib/store.py` | 設定、路徑、鎖、`meta.json`、registry、角色包狀態與 stash、資產、vars |
| `bin/a2a_lib/protocol.py` | 快照、守衛、啟動、`call／send／reply／close／retry／adopt／inbox／ack／notify／watch` |
| `bin/a2a_lib/admin.py` | `history／roles／install-role／team／setup／doctor／usage／prune／dev` |
| `bin/a2a_lib/evolve.py` | `new-role` |
| `bin/a2a_lib/budget.py` | 預算、派工前預檢、版本、`verify`、`save-eval` |
| `bin/a2a_lib/herdr.py` | 唯一呼叫 `herdr` 的地方；門鈴、信任對話框 |
| `bin/a2a_lib/usage.py` | transcript 的 token 解析 |
| `bin/a2a_lib/adapters/` | `__init__.py` 共同介面與 deny 規則；`claude.py`、`agy.py`、`cursor.py`、`opencode.py` |
| `skills/a2a/` | 引擎提供給可派工角色的手冊 |
| `tests/` | unittest；`fixtures.py` 用暫存資料夾與假的 Herdr |
| `a2a.config.yaml`、`registry.yaml`（各有選填的 `*.local.yaml`） | 共用設定、角色登記表 |
| `a2a.config.local.yaml` | 這台機器的 `role_vars`、路徑（不進 git，蓋過上面那份） |

## 已有的功能

| 功能 | 說明 | 版本 | commit |
|---|---|---|---|
| 派工與回覆 | `call／send／reply／inbox／ack／close／retry／adopt` | 5.0.0 | `9ce15f3` |
| 呼叫樹預算與預檢 | `budget`、model／資產預檢、`degraded:` | 5.0.0 | `9ce15f3` |
| 驗收與回歸素材 | `verify:`、`save-eval`、`history` | 5.0.0 | `9ce15f3` |
| 角色包保護 | 快照、deny 規則、守衛 stash、唯讀資產監看 | 5.0.0 | `9ce15f3` |
| 巡檢與通知 | `watch`、`notify`、`status／list`、`usage`、`prune` | 5.0.0 | `9ce15f3` |
| 角色與專案管理 | `new-role`、`install-role`、`roles`、`team`、`setup`、`doctor` | 5.0.0 | `9ce15f3` |
| 開發檔不進 run | 角色包的 `DEV*.md`、`_improve/`、`.claude/`、`.agents/` 不進快照、不影響 sha | 5.1.0 | `2d5a9dd` |
| 新角色格式 | `new-role` 產生 DEV 兩檔、`.gitignore`、`.gitkeep`，不產生 README | 5.1.0 | `2d5a9dd` |
| skill 隔離 | worker 看不到 home 的 skill（claude、agy） | 5.1.0 | `2d5a9dd`、`08c9938` |
| `a2a dev` | 在角色包開互動開發 session，隔離方式同 worker | 5.1.0 | `2d5a9dd` |
| repo 檢查 | `bin/check_repo.py`：版面、連結、指令、不該公開的資料 | 5.1.0 | 批次 B |
| 邊關邊存 eval | 守衛認得 `save-eval` 自己存的案例；同角色有未結案 run 也能存 | 5.1.1 | E-8 批次 |
| 不公開的角色 | `registry.local.yaml` 疊在 `registry.yaml` 上 | 5.1.1 | E-8 批次 |
| 本機覆寫檔 | `a2a.config.local.yaml` 深層合併到 `a2a.config.yaml`；`check_repo.py` 擋它進 git | 5.1.0 | 批次 C |

## 怎麼測試

在 `base/` 跑（約 1 分鐘）：

```bash
ls tests/test_*.py | xargs -n1 basename | sed 's/\.py$//' | PYTHONPATH=tests xargs -P 5 -I{} python -m unittest {}
```

- 單一檔案：`PYTHONPATH=tests python -m unittest test_guard`
- 測試不碰真實的 `state/`、工作區、使用者設定。
- 刻意改變輸出時，用 `A2A_RECORD_GOLDEN=1` 重錄 `tests/golden/`，再看 diff 只有預期的行。
- mock 測不到 CLI 行為（旗標、對話框、hook）：改到轉接層就開真的 worker 驗一次。用引擎的副本加自己的 `registry.yaml` 與工作區，不要污染真實 `state/`。

## 改了什麼要更新哪份文件

| 改了 | 更新 |
|---|---|
| `meta.json` 欄位、狀態、設定順序、快照、隔離、轉接層 | `ENGINE_CONTRACT.md` |
| 指令或參數 | 本檔、`skills/a2a/SKILL.md`、`docs/` |
| worker 該做的事、交件格式 | `BASE_AGENT.md`（protocol 改動要先問人） |
| `new-role` 產出、`role.yaml` 欄位 | `roles/_sop/create_role_guide.md` |
| 版本 | `budget.py` 的 `ENGINE_VERSION`、本檔「已有的功能」 |
