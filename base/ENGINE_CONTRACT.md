# ENGINE_CONTRACT — 引擎實際的行為（5.1.1、protocol 3）

本檔照程式寫；和程式不一致時以程式為準，並修本檔。程式在 `bin/a2a_lib/`。

## 1. run 資料夾
`<workspace>/<YYYYMMDD-HHMMSS>_<agent>-<model>_<4 hex>/`（`protocol.py`、`store.py`、`budget.py`）

| 檔案 | 誰寫 | 內容 |
|---|---|---|
| `meta.json` | a2a | 狀態與紀錄（§2） |
| `task.md` | a2a（呼叫者給的內容） | 任務 |
| `BOOT.md` | a2a | worker 第一個讀的啟動說明 |
| `journal.md` | a2a 建立；worker 與 a2a 追加 | 過程 |
| `msgs/NNN-<type>.md`、`messages.jsonl` | a2a | 雙向訊息 |
| `work/` | worker | 中間產物與交付物 |
| `retro.md` | worker | 交件前必寫 |
| `result.md` | a2a（`reply --type result`） | 交件 |
| `skills_draft/` | worker | 提案中的 skill |
| `role/` | a2a | 角色快照（§5） |
| `.a2a/` | a2a | `guard.json`、各 agent 的設定與 MCP 檔 |
| `.claude/`、`.agents/`、`.cursor/`、`.opencode/`、`opencode.json` | a2a | 依 agent 放的 skill 與設定 |
| `herdr.log`、`transcript*.txt`、`sessions/` | a2a | pane 紀錄、session transcript |
| `verify.json` | a2a | verify 結果 |

其他位置：`<workspace>/_index.jsonl`（開始與結案各一行）；`<專案>/.a2a/events/`（`notify`）；`base/state/`（`runs.jsonl`、`active_runs.json`、`pane_runs.json`、`ring/`、`models_cache.json`）；`base/logs/herdr-*.log`。

## 2. `meta.json` 欄位

| 欄位 | 意思 |
|---|---|
| `run_id`、`role`、`ws`、`path`、`created`、`updated` | 身分與位置（`run_id` = `<角色>/<資料夾名>`） |
| `role_version`、`role_sha`、`role_dirty`、`role_snapshot` | 這次用的角色版本 |
| `engine`、`protocol`、`project`、`team` | 引擎版本、所屬專案 |
| `caller{role,run,pane}`、`parent_run`、`children`、`depth` | 呼叫樹 |
| `status`、`verdict`、`reviewed`、`orphan` | 狀態（§3） |
| `agent`、`pane` | 目前的 agent 名稱與 pane |
| `attempts[]` | `n, agent, model, cwd, command, started, ended, pane, agent_name, outcome, session_id, session_file, profile, env` |
| `msg_seq`、`cursor{caller,callee}`、`pending` | 訊息序號、已讀位置、送不到的門鈴 |
| `feedback_rounds`、`human_interventions`、`duration_s`、`closed` | 計數與結案 |
| `vars`、`assets{path,write,desc,fingerprint}`、`mcp_servers` | 這次解析出的參數與資源 |
| `budget` | 只在樹根 |
| `violations`、`alerted`、`budget_wall_alerted` | 守衛命中與已發警報 |
| `verify`、`result_meta`、`child_failures`、`usage` | 驗收與用量 |

`meta.json` 只由 a2a 改，寫入時用檔案鎖。

## 3. 狀態與轉換

| 從 | 事件 | 到 |
|---|---|---|
| （無） | `call` | `starting`（`--no-launch`：`pending_launch`） |
| `starting` | 準備失敗、pane 開不起來、啟動逾時 | `launch_failed` |
| `starting` | 啟動時停在對話框 | `needs_human` |
| `starting` | 送出第一句話後 agent 沒開始工作 | `boot_failed` |
| `starting` | 正常啟動 | `working` |
| `working` | 派出子 run | `waiting_child` |
| `waiting_child` | 任一子 run 回覆（progress 除外） | `working` |
| 任何 | `reply` `result`／`question`／`progress`／`needs_human`／`failed` | `done`／`waiting_caller`／`working`／`needs_human`／`failed` |
| 未結案 | 呼叫者 `send` | `working`（`feedback` 會累加 `feedback_rounds`） |
| 進行中 | `watch`：agent 不見，或閒置超過 `idle_alert_min` 且沒有子 run 在跑 | `stalled` |
| 進行中 | `watch`：agent 停在對話框 | `needs_human` |
| 未結案 | `retry` | `retrying`，接著重新啟動 |
| 未結案 | `close --verdict accepted／rejected／abandoned` | `closed` |

「進行中」（`ACTIVE`）＝`starting, working, waiting_caller, waiting_child, needs_human, stalled`。

強制條件：`reply --type result` 前要有 `retro.md`；`close` 時子 run 都已結案（或 `--recursive`／`--force`）；`accepted` 前 `verify:` 要過（或 `--no-verify`）。

## 4. 設定覆蓋順序（左邊優先）

下表的「設定檔」＝`base/a2a.config.yaml` 疊上選填的 `base/a2a.config.local.yaml`（這台機器的私人設定，不進 git；`store.load_config`）：mapping 逐鍵深層合併，其他型別整個取代，local 優先；local 裡空的區段不會清掉共用設定；沒有 local 檔照舊；讀不了或最外層不是 mapping 就停止並指出檔案。

| 項目 | 順序 |
|---|---|
| agent、model | `--agent`／`--model` > `a2a_team.yaml` `overrides.<角色>` > `role.yaml` `runtime.default` > `agents.<agent>.default_model` |
| workspace | `--workspace` > team override > `role.yaml` `workspace` > `workspace_fallback/<角色>_temp` |
| vars（mapping） | `--var` > 設定檔 `role_vars.<角色>` > `role.yaml` 預設 |
| vars（清單） | `--var` > `role_vars.<角色>` > 設定檔 `vars` |
| 預算 | `--budget` > team `budget:` > 設定檔 `budget:` > 內建（6／15／1h）；0＝不限；時間上限只警告 |
| profile | `role.yaml` `runtime.profile` > `agents.<agent>.profile` > `default` |
| 呼叫深度 | 只有設定檔 `max_depth`（預設 3） |

`mcp.json` 的 `{名稱}` 只用設定檔頂層 `vars` 填。

角色登記：`registry.yaml` 的 `roles` 疊上選填的 `registry.local.yaml`（不進 git，放不公開的角色；同名時 local 優先；只讀 `roles`）。指令只會寫 `registry.yaml`。

## 5. 快照（`store.SNAPSHOT_SKIP_TOP`）

- 角色包**頂層**的 `.git`、`assets/`、`DEV.md`、`DEV_PENDING.md`、`_improve/`、`.claude/`、`.agents/` 不進快照。
- 任何深度的 `.git` 也不進；`skills/a2a` 由引擎版本取代。
- 版本 sha 與 DIRTY 只看會進快照的內容，所以改開發檔不會改版本、不會觸發守衛；守衛 stash 也不動它們。
- 同樣的清單不會被 `new-role` 帶到新角色（另外再略過 `README.md`、`REVIEW.md`、`evals/cases`）。

## 6. 角色包保護（`adapters/__init__.py`、`protocol.py`）

- deny 規則：所有角色包禁寫；`assets/` 只有宣告 `write: true` 的可寫。
- 守衛：`reply`、`close`、`watch` 時比對角色包。`guard_mode`：`stash_self`（還原自己角色的改動，其他只警報）、`stash_all`、`alert_only`。啟動前就 DIRTY 的不還原。
- 例外：`save-eval` 存的案例不算竄改。引擎存之前先把內容指紋記在 `state/saved_evals.json`，守衛只放行指紋相符的 `evals/cases/<案例>/`；案例被改過、或不是引擎存的，照樣攔下（`store.guard_skip`）。`a2a roles` 仍會顯示 DIRTY，提醒 commit。
- 唯讀資產用指紋監看，改了只能警報。

## 7. 隔離：worker 看得到什麼

**claude**（`adapters/claude.py`）
- 啟動一律帶 `--setting-sources project,local --strict-mcp-config`：home 的 skill、plugin、MCP 都不載入。
- 使用者 `settings.json`（profile 目錄、`CLAUDE_CONFIG_DIR` 或 `~/.claude`）只抄兩項進 run 的設定檔：`skipDangerousModePermissionPrompt`（使用者自己設 `true` 才抄）和 Herdr 的 `SessionStart` hook。
- `model`、`effortLevel`、`env`、`permissions` 與其他 hook **不抄**。因此角色要在 `role.yaml` 寫明 model；需要 proxy 的機器用**環境變數**（`HTTPS_PROXY` 等），不要靠使用者設定。
- 使用者沒接受過 bypass 模式時，`permission_mode: auto` 的 worker 會停在警告畫面；`a2a doctor` 會 warning，要人在那台機器接受一次。

**agy**（`adapters/agy.py`）
- run 裡寫 `.agents/skills.json`，排除 `~/.gemini/config/skills/` 與 `skills.json` entries 裡的 home skill（角色自己的同名 skill 保留）。位置可用 `agents.agy.home_config` 指定。
- 已知限制：agy 仍會讀全域 `GEMINI.md`。

**cursor、opencode**：沒有 skill 隔離。

`profile: minimal` 指到的設定目錄不存在時拒絕啟動。工作區根目錄有該 agent 會繼承的設定時也拒絕啟動。

## 8. 各 agent 能力

| 能力 | claude | agy | cursor | opencode |
|---|---|---|---|---|
| skill 目錄 | `.claude/skills` | `.agents/skills` | `.cursor/skills` | `.opencode/skills` |
| 角色 MCP | 有 | 有 | 有 | 有 |
| deny 規則 | 檔案＋shell 指令 | 檔案＋指令 | 檔案寫入 | 檔案編輯 |
| 列得出 model（派工前檢查） | 否 | 是 | 是 | 是 |
| session id | Herdr 回報 | Herdr 回報，或從 transcript 找 | 預先建立 | 引擎產生 |
| token 用量 | 有 | 有 | 無 | 有 |
| `profile: minimal` | `CLAUDE_CONFIG_DIR` | 無作用 | `CURSOR_CONFIG_DIR` | `OPENCODE_CONFIG_DIR` |
| skill 隔離 | 有 | 有 | 無 | 無 |
| `a2a dev` | 有 | 有 | 無 | 無 |

轉接層的指令模板與路徑可在 `a2a.config.yaml` 的 `agents.<agent>.*` 覆寫。
