# ENGINE_CONTRACT — 引擎實際的行為（5.4.0、protocol 3）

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
| `card.json` | a2a（結案時） | run 卡（§11） |
| `validation_draft/`、`progress.md`、`todo.md` | 開 run 時由 a2a 建好，worker 寫 | 驗證草稿、進度、待辦；結案時掃描（§11） |
| `.a2a/` | a2a | 各 agent 的設定與 MCP 檔 |
| `.claude/`、`.agents/`、`.cursor/`、`.opencode/`、`opencode.json` | a2a | 依 agent 放的 skill 與設定 |
| `herdr.log`、`transcript*.txt`、`sessions/` | a2a | pane 紀錄、session transcript |
| `verify.json` | a2a | verify 結果，和用了哪一版角色的檢查 |

其他位置：`<workspace>/_index.jsonl`（開始、結案、`decide` 各一行）；`<workspace>/_cards/`（還沒決定的 run 卡，§11）；`<專案>/.a2a/events/`（`notify`）；`base/state/`（`runs.jsonl`、`active_runs.json`、`pane_runs.json`、`ring/`、`models_cache.json`、`frozen/`（凍結的角色，§5））；`base/logs/herdr-*.log`。

## 2. `meta.json` 欄位

| 欄位 | 意思 |
|---|---|
| `run_id`、`role`、`ws`、`path`、`created`、`updated` | 身分與位置（`run_id` = `<角色>/<資料夾名>`） |
| `role_version`、`role_sha`、`role_dirty`、`role_snapshot` | 這次用的角色版本 |
| `role_frozen` | `true`：開 run 時凍結了角色（§5）；5.3.0 以前的 run 沒有 |
| `engine`、`protocol`、`project`、`team` | 引擎版本、所屬專案 |
| `caller{role,run,pane}`、`parent_run`、`children`、`depth` | 呼叫樹 |
| `status`、`verdict`、`reviewed`、`orphan` | 狀態（§3） |
| `status_since` | 進入目前狀態的時間；5.6.0 以前的 run 沒有 |
| `candidate` | 候選版試跑：複本的資料夾（§5）；一般的 run 沒有 |
| `agent`、`pane` | 目前的 agent 名稱與 pane |
| `settings` | agent、model、workspace、預算（只在樹根）開 run 時的值和來源（§4）；5.8.0 以前的 run 沒有 |
| `attempts[]` | `n, agent, model, chosen_by, cwd, command, started, ended, pane, agent_name, outcome, session_id, session_file, env` |
| `msg_seq`、`cursor{caller,callee}`、`pending` | 訊息序號、已讀位置、送不到的門鈴 |
| `feedback_rounds`、`human_interventions`、`duration_s`、`closed` | 計數與結案 |
| `vars`、`assets{path,write,desc,fingerprint}`、`mcp_servers` | 這次解析出的參數與資源 |
| `budget` | 只在樹根 |
| `violations`、`alerted`、`budget_wall_alerted` | 唯讀資產被改與已發警報 |
| `verify`、`result_meta`、`child_failures`、`usage` | 驗收與用量 |

`meta.json` 只由 a2a 改，寫入時用檔案鎖。

## 3. 狀態與轉換

| 從 | 事件 | 到 |
|---|---|---|
| （無） | `call` | `starting`（`--no-launch`：`pending_launch`） |
| `starting` | 準備失敗、pane 開不起來、啟動逾時 | `launch_failed` |
| `starting` | 啟動時停在對話框 | `needs_human` |
| `starting` | 送出第一句話後 agent 沒開始工作（agy：重送一次後它自己的 log 仍沒收到） | `boot_failed` |
| `starting` | 正常啟動 | `working` |
| `working` | 派出子 run | `waiting_child` |
| `waiting_child` | 任一子 run 回覆（progress 除外） | `working` |
| 任何 | `reply` `result`／`question`／`progress`／`needs_human`／`failed` | `done`／`waiting_caller`／`working`／`needs_human`／`failed` |
| 未結案 | 呼叫者 `send` | `working`（`feedback` 會累加 `feedback_rounds`） |
| 進行中 | `watch`：agent 不見，或閒置超過 `idle_alert_min` 且沒有子 run 在跑 | `stalled` |
| 進行中 | `watch`：agent 停在對話框 | `needs_human` |
| `done, failed, stalled, needs_human, boot_failed, launch_failed` | `watch`：超過 `watch.unclosed_alert_h`（預設 24，0＝關）還沒結案 | 不變；提醒呼叫者 pane 和桌面一次。狀態變了才會重新計時。沒有 `status_since` 的舊 run 不提醒，用 `a2a unclosed` 看 |
| 未結案 | `retry` | `retrying`，接著重新啟動 |
| 未結案 | `close --verdict accepted／rejected／abandoned` | `closed` |

「進行中」（`ACTIVE`）＝`starting, working, waiting_caller, waiting_child, needs_human, stalled`。

強制條件：`reply --type result` 前要有 `retro.md`；`close` 時子 run 都已結案（或 `--recursive`／`--force`）；`accepted` 前 `verify:` 要過（或 `--no-verify`）；檢查從凍結的角色來（§5）。

## 4. 設定覆蓋順序（左邊優先）

下表的「設定檔」由下往上疊：引擎依家目錄推算的預設 → `base/a2a.config.yaml`（每台共用）→ 本機設定檔（`A2A_LOCAL_CONFIG` 或 `~/.config/a2a/config.yaml`，不進 git）。mapping 逐鍵合併，清單和單一值整個取代；空的區段不會清掉下層。讀不了或最外層不是 mapping 就停止並指出檔案。參數見 [MACHINE_SETUP.md](MACHINE_SETUP.md)。

| 項目 | 順序 |
|---|---|
| 執行 a2a 的 Python（只有 `bin/a2a`、`bin/a2a.cmd`） | `A2A_PYTHON`（不能用就警告）> PATH 上第一個 3.9 以上而且有 PyYAML 的 |
| agent、model | `--agent`／`--model` > `a2a_team.yaml` `overrides.<角色>` > `role.yaml` `runtime.default` > `agents.<agent>.default_model` |
| workspace | `--workspace` > team override > `role.yaml` `workspace` > `workspace_fallback/<角色>_temp` |
| vars（mapping） | `--var` > 設定檔 `role_vars.<角色>` > `role.yaml` 預設 |
| vars（清單） | `--var` > `role_vars.<角色>` > 設定檔 `vars` |
| 預算 | `--budget` > team `budget:` > 設定檔 `budget:` > 內建（6／15／1h）；0＝不限；時間上限只警告 |
| 呼叫深度 | 設定檔 `max_depth`（預設 3）；`--budget`、team `budget:` 可以用 `max_depth` 收緊整棵樹，1 到設定檔的值，超出就拒絕開樹 |

每項的值從哪裡來，記在 `meta.json` 的 `settings`：`{value, source}`。`source` 是參數名（`--agent`、`--candidate`…）、`a2a_team.yaml`、`role.yaml`（候選版是 `candidate role.yaml`）、`local config`、`a2a.config.yaml`、`built-in`；沒人指定 model 時是 `agent's own default`。`settings` 只記開 run 那次，之後 `retry` 換了什麼看 `attempts[].chosen_by`（`call`、`retry --fallback`、`retry --agent`）；`vars` 的來源記在 `vars` 自己。

`mcp.json` 的 `{名稱}` 只用設定檔頂層 `vars` 填。

角色登記：`registry.yaml` 的 `roles` 疊上選填的 `registry.local.yaml`（不進 git，放不公開的角色；同名時 local 優先；只讀 `roles`）。指令只會寫 `registry.yaml`。

## 5. 快照（`store.SNAPSHOT_SKIP_TOP`）

- 角色包**頂層**的 `.git`、`assets/`、`DEV.md`、`DEV_PENDING.md`、`_improve/`、`.claude/`、`.agents/`、`evals/` 不進快照。
- 任何深度的 `.git` 也不進；`skills/a2a` 由引擎版本取代。
- 版本 sha 與 DIRTY 只看會進快照的內容，所以改開發檔或 `evals/` 不會改版本。
- 同樣的清單不會被 `new-role` 帶到新角色，但 `evals/` 會帶（`evals/cases` 除外）；另外再略過 `README.md`、`REVIEW.md`。

### 凍結的角色（`frozen.py`）

`call` 開 run 時把角色複製一份（略過的東西和快照相同），未 commit 或沒有 git 的角色也一樣。之後改角色不影響這個 run。

- 內容放 `base/state/frozen/pkg/<內容雜湊前 32 字>/`（紀錄裡存完整雜湊），相同內容的 run 共用一份；哪個 run 用哪一份記在 `base/state/frozen/runs/`，由 run 的路徑推算，不看 worker 改得到的 `meta.json`。
- 從凍結版讀：`<run>/role/` 快照（每次啟動都重新複製）、`allowed_agents`、`fallbacks`、`can_call`、MCP、`max_feedback_rounds`、`idle_alert_min`。
- `verify:` 的清單和腳本也從凍結版讀，而且角色是誰看凍結紀錄，不看 `meta.json`：worker 改 `<run>/role/` 或 `meta.json` 的角色名稱都沒有作用。驗收前先重算雜湊，再複製到 `base/state/frozen/tmp/` 執行，用完刪除（不用系統的暫存資料夾）；用了哪一版記在 `verify.json` 的 `role` 和 `meta.json` 的 `verify`。
- 不凍結：`assets/`（路徑仍指向正式角色包，`retry` 用到的是現在的內容）、本機設定檔。`vars` 在開 run 時就解析好，記在 `meta.json`。
- 凍結版不見或內容和紀錄的雜湊不符：`retry` 和驗收都拒絕並說明原因（自己檢查過可以 `close --no-verify`）。5.3.0 以前的 run 沒有凍結版：`retry` 和驗收用角色現在的內容並警告。
- `prune --yes` 刪 run 時一起清；手動刪掉的 run 在下次 `prune --yes` 清。還有 run 在用的那份會留著。中斷後留在 `tmp/` 的複本，超過一天才清。
- worker 的 deny 規則包含 `base/state/frozen/`。**擋一般修改，不擋刻意繞過**：worker 和引擎是同一個系統帳號，而且 opencode、cursor 的規則不管 shell。

### 候選版（`call --candidate <角色複本>`）

試跑改過的角色，不用先改正式角色或進版。

- 凍結的是複本，所以快照、設定、`verify:`、`retry` 都用複本；複本的 `role.yaml` `name` 要和角色相同。紀錄在 `base/state/frozen/runs/` 的 `candidate`。
- 工作區預設是角色平常工作區旁邊的 `enhance_<角色>_temp`，不看 team 的 `workspace`；指定成角色平常的工作區會被拒。team 的 agent、model 照用。
- 只有最上層能用；worker 不行，因為複本的 `role.yaml` 決定權限。
- `assets/`：用複本自己的。複本沒有的唯讀資產用正式角色的那份；可寫的資產一定要在複本裡，否則派工被拒。可寫資產指到兩者以外的位置時照跑並警告。
- 不產生待決定的卡，不能存成回歸案例，`history` 和 `usage --role` 不計入（`history <角色> --candidate` 看試跑）。它派出的子 run 用正式角色，照常計入。
- 試跑沒結案時，worker 的 deny 規則也包含那份複本。

## 6. 角色包保護（`adapters/__init__.py`、`protocol.py`）

- deny 規則：整個角色資料夾（`roles_root`）和其他位置的角色包禁寫，包含 worker 新增的檔案和新角色；`assets/` 只有宣告 `write: true` 的可寫。
- 例外只有一個：角色 `coach` 用 `a2a call coach --var edit_role=<角色>` 開的 run，可以改那一個角色包（`assets/` 除外）。其他角色宣告同名的 var 沒有作用。
  - 只有最上層 pane 能給；worker、候選版試跑、沒登記的角色、寫在設定檔或 `role.yaml` 的值都會被拒。
  - 角色名稱記在 `base/state/frozen/runs/` 的 `edits`，`retry` 也讀那裡；改 `meta.json` 不能換成別的角色。
- 角色有可寫資產、是 `coach` 的修改 run、或工作區放在角色資料夾裡時，規則改成逐項列出開 run 時已有的檔案，旁邊**新增**的檔案擋不到（Hermes 例外，它的檢查腳本認得例外清單）。
- 角色包在 run 執行中可以改、可以 commit：run 用開 run 時凍結的那份（§5），不受影響，引擎也不還原任何修改。
- 引擎資料夾（`base/`）禁止用編輯工具寫；shell 不擋，因為 worker 要從那裡執行 a2a。工作區放在 `base/` 裡時，那個 run、它的工作區和 `workspace_fallback` 除外，其餘逐項禁寫；這時 `base/` 最上層新增的檔案擋不到。
- 唯讀資產用指紋監看，改了只能警報。用到同一份資產的每個 run 都會通知自己的呼叫者。

## 7. 隔離：worker 看得到什麼

worker 只載入角色快照和 a2a 寫進 run 的設定。沒隔離成功時照樣派工，但會警告並寫進 `journal.md`；目前狀態看 `a2a doctor` 的 `agents.<agent>.isolated`。

- 本機設定 `agents.<agent>.isolate: false` 可以關掉隔離，之後都當成沒有隔離。
- **例外，不啟動**（`launch_failed`）：沒有隔離、agent 會讀上層資料夾（轉接層的 `reads_above`；agy 不會）、`cwd_mode: run`，而且角色工作區根目錄有它會讀的設定。用 `a2a doctor --clean-ws <角色>` 搬走後再 `retry`。更上層的資料夾只警告。`cwd_mode: ws` 只警告，因為 a2a 自己也把設定寫在那裡。
- 用 `call --workspace` 指定別處時，要加 `--workspace <資料夾>` 才會清到那裡；被擋時的提示會印出完整指令。
- `clean-ws` 遇到還沒結案、直接在工作區根目錄工作的 run，會略過那個角色並回錯誤碼。

**claude**（`adapters/claude.py`）
- 啟動帶 `--setting-sources project,local --strict-mcp-config`：個人的 skill、plugin、hook、MCP 都不載入；登入沿用。
- 每個 run 的設定檔關掉上層資料夾的 `CLAUDE.md`、skill、subagent 和自動記憶，並預先接受 bypass 模式。
- `model`、`env`、`apiKeyHelper` 等個人設定也不讀：角色要在 `role.yaml` 寫明 model；proxy、連線設定用**環境變數**。

**agy**（`adapters/agy.py`）
- 用乾淨的家目錄 `<agent_home>/agy`（要登入一次），run 放空的 `.hg` 讓它不往上層找。
- 還沒登入時退回一般家目錄：run 的 `.agents/skills.json` 先藏起個人 skill，但全域 `GEMINI.md` 和 MCP 仍會載入。個人 skill 的位置可用 `agents.agy.home_config` 指定。

**opencode**（`adapters/opencode.py`）：乾淨的家目錄，只帶入 provider 和 model。**cursor**：沒有驗證過的隔離方法。

**hermes**（`adapters/hermes.py`，0.23.5 在 Linux、Windows 實測）
- Hermes 每個資料夾有一個共用的背景程式（gateway），真正的工作在那裡做：關 pane 不會停，環境變數也是第一個啟動它的人的。所以 a2a 用自己的資料夾 `<agent_home>/hermes/.hermes`，每個 attempt 開一個 profile（`a2a-<編號>`），設定、對話、skill 各自獨立。
- 只帶入個人設定的 provider、model、`reasoning_effort`，以及 `.env` 裡名稱以 `_API_KEY`、`_BASE_URL` 結尾的行；這兩個檔只有本人能讀。`auth.json` 用連結共用。個人的 hook、MCP、記憶、skill、聊天平台的 token 都不帶。
- run 的變數靠 `terminal.client_env_passthrough` 交給工具；少了它，worker 會拿到別的 run 的 `A2A_RUN_DIR`。
- `close`、`retry` 先停掉工作，把對話寫成 `sessions/a<N>_hermes.json`，再刪掉 profile；最後一個 profile 刪掉時也停掉背景程式。背景程式還開著檔案而刪不掉時（Windows），等沒有其他 worker 在用，就先停掉它再刪一次。
- Windows 上從 Claude Code 的 shell 派工時，那個 shell 不准啟動獨立的背景程式（`windows_breakaway_unavailable`）。這時 a2a 開一個暫時的 pane 執行 `hermes_gateway.py` 來啟動，啟動完就關掉 pane。pane 本身也有同樣的限制，所以這個腳本先把自己放進一個允許背景程式的 job object。
- 只關 pane 不結案，工作會繼續。
- 隔離不能關（忽略 `isolate: false`），因為保護角色包的規則寫在 profile 裡。
- 第一次啟動會替這個資料夾裝 Python 環境（約 900 MB，要連網；有快取時約半分鐘）。

## 8. 各 agent 能力

| 能力 | claude | agy | cursor | opencode | hermes |
|---|---|---|---|---|---|
| skill 目錄 | `.claude/skills` | `.agents/skills` | `.cursor/skills` | `.opencode/skills` | `.hermes/skills` |
| 角色 MCP | 有 | 有 | 有 | 有 | 有 |
| deny 規則 | 檔案＋shell 指令 | 檔案＋指令 | 檔案寫入 | 檔案編輯（1.x 加 shell 指令） | 檔案＋所有會執行指令的工具（`hermes_guard.py`） |
| 列得出 model（派工前檢查） | 否 | 是 | 是 | 是 | 否 |
| 確認收到第一句話 | Herdr 狀態 | 自己的 log（§9） | Herdr 狀態 | 對話裡有沒有這句話（§9） | 對話裡有沒有這句話 |
| session id | 引擎指定 | 自己的 log、Herdr 回報，或從 transcript 找 | 預先建立 | 引擎產生（1.x 事後找，§10） | 對話資料庫 |
| token 用量 | 有 | 有 | 無 | 有 | 有（沒有 `peak_context`） |
| 隔離（§7） | 有 | 登入後有 | 無 | 有 | 有 |
| `a2a dev` | 有 | 有 | 無 | 無 | 無 |

Hermes 沒有路徑規則，所以用它的 `pre_tool_call` hook 執行 `hermes_guard.py`：寫檔工具的目標在禁寫清單裡就拒絕；其他工具（唯讀的除外）只要參數提到角色包的路徑就拒絕。相對路徑會改寫成以 run 資料夾為準的完整路徑。腳本出錯時 Hermes 會拒絕那次呼叫。

轉接層的指令模板與路徑可在設定檔的 `agents.<agent>.*` 覆寫。

## 9. 啟動與第一句話（`adapters/`、`herdr.py`）

轉接層的兩個方法決定什麼時候送、怎麼確認送到；`call`、`retry` 和 `doctor --agent` 都用同一套：

- `handle_startup(pane, herdr, timeout, run, att)`：回 `ready` 才送第一句話。預設看 Herdr 的 `idle`／`done`。
- `send_first_prompt(herdr, target, pane, text, att)`：回 `(ok, 訊息, session id)`。預設送出後看 Herdr 變成 `working`／`blocked`。

agy（1.6.4）在 Herdr 報 `idle` 之後幾秒才能接收輸入，這段時間送出的話會消失，Herdr 卻短暫顯示 `working`。所以 agy 改看自己的 log（家目錄下 `.gemini/antigravity-cli/log/cli-*.log`，以 `workspaceDirs=[<run 資料夾>]` 認出是這次的）：

1. 等 log 出現 `CLI ready for user input` 才送。
2. 送出後等 `HandleUserInput`；20 秒內沒有：輸入框裡還有那句話就只按 Enter，不見了就重送；log 已經收到就不會再送。最多送兩次、每次最多補按兩次 Enter，每步等 20 秒；還是沒有就是 `boot_failed`。
3. session id 取 log 的 `Created conversation <id>`。
4. 找不到這次的 log（其他版本、其他路徑）：退回 Herdr 狀態，並在 `journal.md` 註明。

opencode（v2、1.x）也會在 Herdr 報 `idle` 之後才畫好輸入框，電腦忙時第一句話會消失（v2.4.4 實測）。做法和 agy 相同，證據改成「這次 attempt 的對話裡有這句話」；只有對話存在不算，因為 v2 可能先建立對話。

- 畫面上出現輸入框才送（`agents.opencode.input_box`，預設 `┃`，v2 和 1.x 都有）。更早打進去的字只會印在 shell 畫面上，之後就消失。等 `launch_timeout_s` 仍沒看到就照送，並在 `journal.md` 註明；衍生版的輸入框長得不同時改這個設定。
- 對話指令不能用的版本：連續幾次看到 Herdr 顯示 `working` 也算收到，避免重送。

hermes 啟動要十幾秒，但 Herdr 很早就報 `idle`：等 TUI 的狀態列出現 `ready` 才送，證據是 profile 的對話資料庫裡有這句話。一定要用 `--tui`：一般介面（`--cli`）工作時 Herdr 一直報 `idle`。工作中收到的門鈴會排隊，不打斷。

### 送出後沒有開始工作

- 門鈴不以路徑結尾（後面加「 。」）：Hermes 會替結尾的路徑跳出補完選單，第一個 Enter 只會選項目，不會送出。
- 輸入框顯示 `[Pasted …]`（opencode、Claude 貼上文字時的樣子）等於那句話還在，只按 Enter，不再貼一次。
- 交件（`result`）的門鈴後面附結案指令，仍是一行：呼叫者是 worker 時用完整路徑，是最上層時用設定檔的 `master_tool`。其他種類不附。
- 門鈴：每 8 秒看一次，先補按兩次 Enter；那句話還在輸入框就再補兩次。仍沒開始就記為 `pending`，之後補送同一句時，還在輸入框就只按 Enter。
- 畫面底部是編號選項而且已選了一項（例如 agy 的核准畫面，Herdr 會報 `idle`）：不送門鈴，也不按 Enter，留到 `pending`。

### Herdr 不肯送話時

第一句話和之後的通知都先用 `herdr agent prompt`。只有它回 `agent_not_ready` 時（`herdr.send_prompt`）：

1. 等 2 秒再看狀態。只有 `idle`、`done`、`working` 才繼續；有對話框或狀態不明就照原本的錯誤處理。也看畫面有沒有問題要選，因為 Herdr 會把 Claude 的信任對話框報成 `idle`。
2. 畫面上還沒有那句話才打字。打完仍看不到，再打一次；第二次還看不到就不按 Enter，回報失敗。
3. 按 Enter 前再看一次狀態和畫面，不會對著對話框按。

## 10. opencode 1.x 與衍生版（`adapters/opencode.py`）

本機設定寫 `agents.opencode.format: v1`；沒寫就是 v2，行為不變。**不看版本號**，因為衍生版印的是自己的版本。以下用公開的 1.19.6 在 Linux 實測。

| | v2 | 1.x |
|---|---|---|
| 對話編號 | `-s <編號>`，不存在就用這個編號建立 | `-s` 給不存在的編號會回 `Session not found`，所以不帶，事後再找 |
| 禁止規則 | `permissions` 清單 | `permission` 對照表，最後符合的算數，所以禁止放最後 |
| `edit` 比對的路徑 | 完整路徑 | **相對路徑**：從 git 根目錄算，不在 git 裡就從 `/` 算。三種寫法都列；只寫完整路徑擋不住 |
| `--standalone` | 每個指令都要 | 沒有這個參數 |
| skill | `skills` 清單 | `skills.paths` 指到 `.opencode`（`skills/` 的上一層）：1.19.6 指到哪一層都會載入，有的衍生版只認上一層。不用 `OPENCODE_CONFIG_DIR`，因為 1.x 會在那裡替每個 run 執行 `npm install`，第一句話可能要等它（實測過一次 37 秒）。關掉隔離時避不掉 |

**衍生版改了環境變數名稱**：隔離靠 `OPENCODE_*` 變數，衍生版可能不認。本機設定 `agents.opencode.isolate_env` 寫它認得的名稱，會**另外加上**，原本那組照樣給；值裡的 `{run_config}` 換成這個 run 的 `opencode.json`。

**`doctor --agent opencode`（1.x）**會執行 `debug skill`，由程式自己列出載入的 skill：上層資料夾放的測試 skill 不能出現（出現就是 `isolated: false`），角色的 skill 都要在（少了寫在 `skills_problem`）。兩種都算 `ok: false`；沒有這個指令時只在 `warnings` 說明沒驗到。一般的 `a2a doctor` 不啟動 agent，它的 `isolated` 只代表設定已經準備好。

**找對話編號**：用 `session list` 找資料夾相同、在這次 attempt 期間建立、而且不是子對話的。

- 有好幾筆時，看哪一筆收到這個 run 的 `BOOT.md`；分不出來就不選，並警告。
- a2a 記的編號匯出失敗時也會這樣找，找到就更正 `meta.json`（有些衍生版收了 `-s` 卻自己另開一個）。
- `retry` 的每次 attempt 各用自己的時間範圍。

**匯出**寫到檔案，不經過 pipe：1.x 經過 pipe 只輸出前 128 KiB，JSON 會斷掉。JSON 前面多印幾行沒關係。

**用量讀不到**：結案照常完成，但會警告並寫進 run 卡的 `warnings`。已結案的 run 用 `a2a usage <run> --recollect` 補算；不給 run 就處理全部，可加 `--role`、`--since`。

**同一台裝了 v2 和 1.x** 時不要關隔離：兩者預設用同一個資料庫檔，1.x 會拒絕開 v2 的（`Database is not empty and has no session table`）。

**還沒測過**：Cursor 當呼叫者、1.x 衍生版當 worker 的組合。DGX 測「Claude 呼叫公開的 1.x」，Windows 測「Cursor 呼叫 Claude 或 agy」；合起來只能在使用者的那個環境驗證。換到那裡先跑 `a2a doctor --agent opencode`。

## 11. run 卡（`card.py`）

結案時寫 `<run>/card.json`，同一份放進 `<workspace>/_cards/<run>.json` 等人決定。寫不進去只記在 `journal.md`，不擋結案。

| 欄位 | 內容 |
|---|---|
| `card_version`、`role`、`path` | 2、角色、run 資料夾 |
| 結案紀錄 | `run`、`closed`、`verdict`、`duration_s`、`feedback_rounds`、`human_interventions`、`autonomous_decisions`、`violations`（次數）、`role_version`、`role_sha`、`usage`（加總）、`drafts`（`skills_draft/` 裡有的）、`warnings` |
| `attempts[]` | `agent`、`model`（指定的；`null`＝agent 自己的預設）、`models_used`（session 裡實際的模型）、`session_id`、`outcome` |
| `verify` | `ok`（`null`＝沒有驗證）、`verify_sha`（檢查來自哪一份角色內容：凍結版雜湊前 12 字）、`ts` |
| `files` | 要看這個 run 時讀哪些檔案，相對於 run |
| `card` | worker 的小卡，取自 `retro.md` 開頭（`BASE_AGENT.md` §6）；沒寫是 `null` |
| `backfilled` | `true`＝事後補的；其他卡沒有這欄 |
| `candidate` | 只有候選版試跑有；這種卡不進 `_cards/` |

- `_index.jsonl` 的結案那行＝結案紀錄、`attempts`、`verify`、`card`。5.6.0 以前是 `worker`，沒有 `card`、`drafts`、`verify`、`autonomous_decisions`。
- 結案時的掃描只產生 `warnings`：小卡和 `skills_draft/`、`validation_draft/` 對不上；`validation_draft/<name>/TEST.md` 不存在或是空的；`todo.md` 還有沒勾的。5.7.0 以前的 run 沒有這些檔，不會警告。
- `autonomous_decisions` 數 `journal.md` 裡有 `[自主決定]` 的行。
- 舊格式讀得懂：`retro.md` 的五欄（`new`、`new_skills`、`new_checks`…）和 `card_version: 1` 的卡都會換成上面的欄位，沒有的是 `null`。
- `a2a cards [角色]`：列出等決定的卡，會看每個角色的工作區和 `runs.jsonl` 記過的工作區。`--backfill`：替已結案、沒有決定、也沒有待決定卡的 run 補卡。
- `a2a decide <角色> <run>… --version N --decision adopted|rejected|regression|seen [--reason …]`：先在 `_index.jsonl` 加一行 `decision`（整張卡、決定、理由、版本、角色 commit），再移除 `_cards/` 的那份；run 不動。沒結案、候選版、別的角色、找不到的 run 會跳過並警告；一個都沒成功回錯誤碼 1。同一個 run 再記一次會警告，以後面的為準。
- `prune` 不刪卡還在等決定的 run。

## 12. 專案裡的檔案（`project_files.py`）

`team init` 和 `team check --write-guide` 寫了什麼，記在 `<專案>/.a2a/project_files.json`：整個檔案記雜湊和原本的內容；加進 JSON 檔的設定逐項記，只記原本沒有的。

- 重寫：先還原上次寫的，再寫新的，所以重複執行不會越加越多。
- `team init --force`：角色（沒給 `--roles` 時）、專案名稱、`overrides`、`budget` 和其他欄位都帶過來，註解不會。內容有變時，原本的隊伍檔另存成 `a2a_team.yaml.bak-<時間>`，`team remove` 不會刪它。
- `team remove`：只拿掉還和 a2a 寫的時候一樣的部分。原本就有的檔案還原成原本內容；之後被改過的檔案保留並列出來；`a2a_tasks/` 和 `notify` 的紀錄保留。JSON 檔會重新排版。
- 這個專案還有沒結案的 run：`team remove`、`team init --force` 拒絕。`--write-guide` 不擋，它不動隊伍檔。
- 5.7.0 以前裝的專案沒有紀錄：先跑一次 `team check --write-guide`。那之前就加進 `opencode.json`、`.cursor/cli.json` 的放行規則分不出是誰加的，會留著，要自己刪。

## 13. 實測過的組合

只記真的跑過的；自動測試不算。「整段」＝派工 → 交件通知 → 退回 → 再交件 → 結案。沒寫到的就是沒測過。版本是當時的版本，更新後要重測。

| agent | 當呼叫者 | 當 worker |
|---|---|---|
| Claude | Windows、DGX：整段（worker 是 Claude、agy；DGX 另有 opencode） | Windows、DGX：整段；Windows（2.1.358）、DGX（2.1.353）：改引擎檔被拒 |
| agy | Windows（1.6.4）：整段（worker 是 Claude、agy）；DGX（1.6.4）：worker 是 opencode，整段走完，但有一次要人按 Enter（之後已修，沒有重測），a2a 指令每種要核准一次（E-36；加了放行規則後 `a2a list` 不再問，整段沒有重測） | Windows、DGX（1.6.4）：整段、改引擎檔被拒；DGX：用 `retry` 接手 Claude 做到一半的工作 |
| opencode v2 | DGX（2.6.7）：整段（worker 是 Claude） | DGX（2.6.7）：整段，呼叫者是 Claude、agy、Grok、舊版 Cursor；改引擎檔被拒 |
| opencode 1.x | 沒測過 | DGX（公開的 1.19.6，獨立 HOME）：呼叫者是 Claude，整段；改角色檔被拒。衍生版沒測過 |
| Cursor（舊版 CLI） | DGX（2026.12.23）：整段（worker 是 opencode，第一次開機失敗，自己 `retry` 成功）；Windows：整段（worker 是 Claude、agy） | 只測過工作區有殘留設定時會被擋 |
| Grok | DGX（2.0.25）：整段（worker 是 opencode） | 轉接層還沒進 `main`（E-35） |
| Hermes（`--tui`） | DGX（0.23.5，本機 Qwen4）：整段（worker 是 Claude） | DGX（0.23.5，本機 Qwen4）：整段，呼叫者是 Claude；改引擎檔、用指令讀角色檔被拒；工作到一半 `close`，工作有停；`retry` 換新 profile。Windows（0.23.5，本機 Qwen4）：整段，呼叫者是 Claude；改引擎檔、讀角色檔、在角色資料夾新增檔案被拒；多個 worker 同時跑、先後結案，工作有停、背景程式有收掉 |

- 改引擎檔只試過編輯工具，沒試 shell（本來就不擋）。
- 電腦很忙時：DGX 測過開 20 次 opencode 和送 4 次退回，都送到。Windows 沒測。
- `retry`：真的 worker 上只有上面三次（Cursor 呼叫 opencode、Claude 換成 agy、Hermes 重開）；其餘只有自動測試。
- 角色的 MCP server：這張表沒有涵蓋。
- Hermes 沒測過：在 Windows 當呼叫者、Windows 上 profile 刪不掉時的補刪（只有自動測試）、OAuth 登入的模型、`permission_mode: ask`、從 `--cli` 介面派工（門鈴會重複送）。
