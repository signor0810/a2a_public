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
2. 建 run 資料夾、凍結角色、寫 `meta.json`、`task.md`。
3. 轉接層準備快照 `role/`、skill、deny 規則、隔離設定。
4. 開 pane、啟動 agent、寫 `BOOT.md`、送第一句話。
5. worker 做事；`a2a reply` 寫訊息並按呼叫者的門鈴。
6. 呼叫者讀 `result.md`，需要就 `a2a send`，最後 `a2a close`：跑 verify、收 transcript、記 token、寫 run 卡。

## 程式地圖

| 檔案 | 內容 |
|---|---|
| `bin/a2a.py`、`bin/a2a`、`bin/a2a.cmd` | CLI 入口與參數 |
| `bin/check_repo.py` | commit 前的 repo 檢查 |
| `bin/a2a_lib/store.py` | 設定、路徑、鎖、`meta.json`、registry、角色包狀態、資產、vars |
| `bin/a2a_lib/protocol.py` | 快照、啟動、`call／send／reply／close／retry／adopt／inbox／ack／notify／watch` |
| `bin/a2a_lib/admin.py` | `history／roles／install-role／team／setup／doctor／usage／prune／dev` |
| `bin/a2a_lib/evolve.py` | `new-role` |
| `bin/a2a_lib/frozen.py` | 開 run 時凍結角色：存放、檢查、清理 |
| `bin/a2a_lib/card.py` | run 卡、待決定區、`cards／decide／unclosed` |
| `bin/a2a_lib/project_files.py` | 記下寫進專案的檔案、還原、移除 |
| `bin/a2a_lib/budget.py` | 預算、派工前預檢、版本、`verify`、`save-eval` |
| `bin/a2a_lib/herdr.py` | 唯一呼叫 `herdr` 的地方；門鈴、信任對話框 |
| `bin/a2a_lib/usage.py` | transcript 的 token 解析 |
| `bin/a2a_lib/adapters/` | `__init__.py` 共同介面與 deny 規則；`claude.py`、`agy.py`、`cursor.py`、`opencode.py`、`hermes.py` |
| `bin/a2a_lib/hermes_guard.py`、`hermes_gateway.py` | Hermes 每次用工具前執行的檢查（禁寫清單）；從另一個 pane 啟動它的背景程式 |
| `skills/a2a/` | 引擎提供給可派工角色的手冊 |
| `tests/` | pytest 執行；`conftest.py`（在 repo 副本上跑 CLI）與 `fixtures.py`（unittest 寫法、假的 Herdr） |
| `a2a.config.yaml` | 每台電腦共用的設定 |
| `MACHINE_SETUP.md`、`config.local.example.yaml` | 本機設定檔（`~/.config/a2a/config.yaml`，不進 git）怎麼寫 |
| `machines/` | 各台電腦實際設定的紀錄，見 [MACHINES.md](machines/MACHINES.md) |
| `registry.yaml`（選填 `registry.local.yaml`） | 角色登記表；local 放不公開的角色，不進 git |

## 已有的功能

| 功能 | 說明 | 版本 | commit |
|---|---|---|---|
| 派工與回覆 | `call／send／reply／inbox／ack／close／retry／adopt` | 5.0.0 | `9ce15f3` |
| 呼叫樹預算與預檢 | `budget`、model／資產預檢、`degraded:` | 5.0.0 | `9ce15f3` |
| 驗收與回歸素材 | `verify:`、`save-eval`、`history` | 5.0.0 | `9ce15f3` |
| 角色包保護 | 快照、deny 規則、唯讀資產監看（守衛 stash 在 5.2.0 移除） | 5.0.0 | `9ce15f3` |
| 巡檢與通知 | `watch`、`notify`、`status／list`、`usage`、`prune` | 5.0.0 | `9ce15f3` |
| 角色與專案管理 | `new-role`、`install-role`、`roles`、`team`、`setup`、`doctor` | 5.0.0 | `9ce15f3` |
| 開發檔不進 run | 角色包的 `DEV*.md`、`_improve/`、`.claude/`、`.agents/` 不進快照、不影響 sha | 5.1.0 | `2d5a9dd` |
| 新角色格式 | `new-role` 產生 DEV 兩檔、`.gitignore`、`.gitkeep`，不產生 README | 5.1.0 | `2d5a9dd` |
| `a2a dev` | 在角色包開互動開發 session，隔離方式同 worker | 5.1.0 | `2d5a9dd` |
| repo 檢查 | `bin/check_repo.py`：版面、連結、指令、不該公開的資料 | 5.1.0 | 批次 B |
| 不公開的角色 | `registry.local.yaml` 疊在 `registry.yaml` 上 | 5.1.1 | E-8 批次 |
| 本機設定檔 | repo 外的 `config.yaml` 疊在共用設定上；各台紀錄在 `machines/` | 5.2.0 | `0b2ba91` |
| 隔離 | worker 不讀個人與上層資料夾的設定（claude、agy、opencode） | 5.2.0 | `a6262b4`、`2446518` |
| 改角色不影響執行中的 run | 拿掉守衛；同角色有未結案 run 也能 `save-eval` | 5.2.0 | `a6262b4` |
| run 卡 | 結案時產生 `card.json` | 5.2.0 | `b3195f9` |
| agy 第一句話不再消失 | 等 agy 自己的 log 說能輸入才送；以 log 的 `HandleUserInput` 確認、沒收到重送一次；session id 取自 log；`doctor --agent` 同一套（ENGINE_CONTRACT §9） | 5.2.1 | `fix/agy-first-prompt` |
| worker 的 Python 用 UTF-8 | 開 pane 時帶 `PYTHONIOENCODING=utf-8`（`herdr.PANE_ENV`），Windows 主控台印中文不再出錯 | 5.2.2 | `fix/research-latest` |
| `retry` 用開 run 時的角色 | `call` 時凍結角色，放在 worker 的 run 之外；`retry`、回饋上限、閒置提醒、`can_call` 都從這份讀（ENGINE_CONTRACT §5） | 5.3.0 | E-10 |
| 驗收用開 run 時的檢查 | `verify:` 從凍結的角色讀；雜湊不符就不驗收；改 `meta.json` 的角色名稱沒有作用 | 5.3.0 | E-11 |
| run 裡沒有回歸案例 | 角色的 `evals/` 不進快照和凍結版，也不影響角色 sha；`new-role` 照樣帶 | 5.3.0 | E-12 |
| worker 規範：結束碼、長時間等待 | 沒有輸出的指令要印結束碼；等很久的外部工作先交件，完成後 `a2a notify`（`BASE_AGENT.md` §2） | 5.3.0 | E-13 |
| 自動挑 Python | 最低 3.9；`bin/a2a`、`bin/a2a.cmd` 依序試 `A2A_PYTHON`、PATH，用第一個夠新而且有 PyYAML 的；直接跑 `a2a.py` 版本不夠會說清楚 | 5.3.0 | E-14 |

| 支援 opencode 1.x 和衍生版 | 本機設定 `agents.opencode.format: v1`；對話編號由 run 資料夾找回來；`doctor --agent opencode` 走同一套（ENGINE_CONTRACT §10） | 5.4.0 | E-15 |
| 用量讀不到會警告 | 結案時警告並寫進 run 卡；`usage --recollect` 替已結案的 run 補算 | 5.4.0 | E-15 |
| 隔離可以關 | 本機設定 `agents.<agent>.isolate: false`，當成沒有隔離 | 5.4.0 | E-15 |
| opencode 第一句話不再消失 | 輸入框出現才送；以對話裡有沒有這句話確認，沒收到重送一次（ENGINE_CONTRACT §9） | 5.4.0 | E-15 |
| 通知不重貼、不誤答核准畫面 | 文字還在輸入框就只按 Enter；畫面在等人選擇時不送（ENGINE_CONTRACT §9） | 5.4.0 | E-16 |
| 送不進話時在 pane 打字 | 只有 Herdr 回 `agent_not_ready` 而且狀態明確才用（ENGINE_CONTRACT §9） | 5.4.0 | E-16 |
| 共用資產被改，每個 run 都通知 | 各自通知自己的呼叫者 | 5.4.0 | E-32 a |
| 工作區有殘留設定就不啟動 | 只擋沒有隔離、而且會讀上層資料夾的 agent；`clean-ws` 不動使用中的工作區 | 5.4.0 | E-32 b |
| run 卡等人決定 | 結案時卡也放進 `<工作區>/_cards/`；`cards` 列出、`--backfill` 補舊的；`prune` 不刪等決定的 run（ENGINE_CONTRACT §11） | 5.6.0 | E-17 |
| 數 worker 自主決定的次數 | journal 的 `[自主決定]` | 5.6.0 | E-28 |
| 記下每張卡的決定 | `decide`，寫進 `_index.jsonl` | 5.6.0 | E-18 |
| 候選版試跑 | `call --candidate <角色複本>`（ENGINE_CONTRACT §5） | 5.6.0 | E-19 |
| 列出沒結案的 run | `unclosed [角色] [--hours N]` | 5.6.0 | E-20 |
| 太久沒結案提醒一次 | `watch`，本機設定 `watch.unclosed_alert_h`（ENGINE_CONTRACT §3） | 5.6.0 | E-21 |
| 開樹時收緊深度 | `--budget max_depth=N`（ENGINE_CONTRACT §4） | 5.7.0 | E-22 |
| worker 不能編輯引擎資料夾 | 只擋編輯工具（ENGINE_CONTRACT §6） | 5.7.0 | E-23 |
| 驗證草稿、進度、待辦 | 開 run 時建好，結案時掃描，只警告（`BASE_AGENT.md` §6、ENGINE_CONTRACT §11） | 5.7.0 | E-24 |
| 專案檔案可以重裝、移除 | `team remove`（ENGINE_CONTRACT §12） | 5.7.0 | E-25 |
| 實測過的組合 | ENGINE_CONTRACT §13；測了新的組合就更新 | 5.7.0 | E-26 |
| 記下每項設定的來源 | `meta.json` 的 `settings`、`attempts[].chosen_by`（ENGINE_CONTRACT §4） | 5.8.0 | E-27 |
| 交件通知附上結案指令 | ENGINE_CONTRACT §9 | 5.8.0 | E-29 |
| 支援 Hermes | 呼叫者和 worker；每個 attempt 一個 profile（ENGINE_CONTRACT §7～§9、§13） | 5.9.0 | E-34 |
| 只有 coach 能改角色包 | `call coach --var edit_role=<角色>`，一次一個（ENGINE_CONTRACT §6） | 5.10.0 | coach-3 |
| opencode 衍生版的隔離和 skill | `agents.opencode.isolate_env`；skill 路徑指到上一層；`doctor --agent opencode` 真的檢查（ENGINE_CONTRACT §10） | 5.11.0 | 使用者回報 |
| 重裝專案檔案保留設定 | `team init --force`（ENGINE_CONTRACT §12） | 5.11.0 | 使用者回報 |

## 怎麼測試

pytest 只有開發時要裝。在 repo 根執行：

```bash
python -m pytest base/tests -q
```

- 單一檔案：`python -m pytest base/tests/test_card.py -q`
- 用假 `herdr` 執行檔的測試在 Windows 會略過。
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
