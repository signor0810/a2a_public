# 每台電腦的設定

同一份 repo 可以在任何電腦上用。**repo 裡只有參數名和共用的值；路徑這種每台不同的值，寫在那台電腦自己的本機設定檔，不進 git。**

## 1. 本機設定檔放哪裡

| 系統 | 位置 |
|---|---|
| Linux／macOS | `~/.config/a2a/config.yaml` |
| Windows | `C:\Users\<you>\.config\a2a\config.yaml` |

- 沒有這個檔也能跑，全部用預設值。
- 要放別的地方，設環境變數 `A2A_LOCAL_CONFIG` 指到檔案。指到不存在的檔案會直接報錯。
- 從 `config.local.example.yaml` 複製一份開始改。
- 各台電腦實際用的設定和同步方式，見 [machines/MACHINES.md](machines/MACHINES.md)。

## 2. 可以設哪些參數

| 參數 | 用途 | 沒設時的預設 |
|---|---|---|
| `workspace_fallback` | 所有 run 放這裡，每個角色一個 `<role>_temp` | `~/a2a/scratch` |
| `vars.python` | worker 執行 a2a 和角色工具用的 Python（要有 PyYAML） | 目前執行 a2a 的 Python |
| `vars.uv` | `mcp.json` 裡的 `{uv}` | PATH 上的 `uv` |
| `vars.mcp_root` | `mcp.json` 裡的 `{mcp_root}` | 無，用到才要設 |
| `agents.<agent>.command_bin` | CLI 的執行檔 | PATH 上的名字 |
| `agents.<agent>.session_root` | CLI 存對話紀錄的位置 | 該 CLI 在家目錄下的預設位置 |
| `agent_home` | 給需要乾淨家目錄的 agent（OpenCode、agy）用，見第 4 節 | `~/a2a/agent_home` |
| `agents.opencode.default_model` | OpenCode 的預設模型 | v2：adapter 的預設；1.x：你自己設定檔裡的 `model` |
| `agents.opencode.format` | `v1`＝OpenCode 1.x 或它的衍生版 | `v2` |
| `agents.opencode.isolate_env` | 衍生版改過名稱的隔離用環境變數，見第 4 節 | 無 |
| `agents.<agent>.isolate` | `false`＝關掉隔離，見第 4 節 | `true` |
| `role_vars.<role>.<name>` | 某個角色在這台電腦的路徑 | 角色 `role.yaml` 的 `vars` |

`base/a2a.config.yaml` 裡的任何參數也都能用同樣的寫法蓋過。

寫法：

- 路徑一律用 `/`，Windows 也是（`D:/a2a/scratch`）。`~/` 開頭會換成家目錄。
- 只寫要改的參數。同一組裡沒寫到的會保留；清單則是整個取代。

## 3. 檢查

```bash
a2a doctor
```

看 `local_config`：`file` 是讀到哪個檔，`sets` 是這台自己設了哪些參數。在 Linux 或 macOS 上出現 `D:/` 這類路徑會列在 `problems`。

## 4. 隔離：worker 不讀你個人的設定

worker 只載入角色快照和 a2a 寫進 run 資料夾的設定。你個人的規則、skill、hook、MCP、記憶，以及 run 上層資料夾的 `CLAUDE.md`、`AGENTS.md`、`.claude/`，都不會載入。CLI 自己內建的 skill 和工具還在。

| agent | 做法 | 要做的事 |
|---|---|---|
| Claude Code | 啟動參數＋每個 run 的設定檔；沿用你的登入 | 不用 |
| OpenCode（v2、1.x） | 乾淨的家目錄 `<agent_home>/opencode`，只從你的設定帶入 provider 和 model | 不用；用帳號登入的才要處理，見下面 |
| Hermes | a2a 自己的資料夾 `<agent_home>/hermes`，只帶入 provider、model 和 API key | 不用；第一次會裝約 900 MB 的環境，先跑一次 `a2a doctor --agent hermes` |
| agy | 乾淨的家目錄 `<agent_home>/agy`；run 資料夾放一個空的 `.hg`，讓它不再往上層找 | 登入一次，見下面 |
| Cursor | 還沒有驗證過的做法 | 無 |

沒有隔離成功時照樣派工，但會印出警告、寫進 run 的 `journal.md`。例外：Cursor、關掉隔離的 OpenCode 遇到角色工作區根目錄有它會讀的設定時不啟動，先執行 `a2a doctor --clean-ws <角色>`。`a2a doctor` 的 `agents.<agent>.isolated` 看得到目前狀態。

agy 登入一次（Linux／macOS）：

```bash
mkdir -p ~/a2a/agent_home/agy
HOME=~/a2a/agent_home/agy agy      # 登入後離開
```

用 Hermes 派工（當呼叫者）：用 `hermes --tui` 啟動，並在你自己的 Hermes `config.yaml` 加上下面的設定，否則通知會送到別的 pane。`a2a team check --write-guide` 會提醒還缺哪幾個。

```yaml
terminal:
  client_env_passthrough: [HERDR_ENV, HERDR_PANE_ID, HERDR_TAB_ID, HERDR_WORKSPACE_ID, HERDR_SOCKET_PATH, HERDR_BIN_PATH]
```

OpenCode 1.x 或衍生版：

```yaml
agents:
  opencode:
    format: v1
    command_bin: <執行檔名稱或路徑>
    # isolate_env:       # 只有衍生版改了環境變數名稱時才加；名稱要查那個衍生版的文件
    #   <停用專案設定的變數>: "1"          # 對應 OPENCODE_DISABLE_PROJECT_CONFIG
    #   <停用外部 skill 的變數>: "1"       # 對應 OPENCODE_DISABLE_EXTERNAL_SKILLS
    #   <停用 Claude Code 相容的變數>: "1" # 對應 OPENCODE_DISABLE_CLAUDE_CODE
    #   <停用自動更新的變數>: "1"          # 對應 OPENCODE_DISABLE_AUTOUPDATE
    #   <指定設定檔的變數>: "{run_config}" # 對應 OPENCODE_CONFIG；{run_config} 照抄
    # isolate: false     # 換了家目錄之後登入不見時才加；worker 會讀到你個人的設定
```

設好先跑 `a2a doctor --agent opencode`：它會真的啟動、送一句話、匯出對話、讀用量。要看到 `ok: true`，而且 `warnings` 是空的；模型沒回答時會是 `ok: false`，原因在 `model_error` 和 `screen`。它也會檢查隔離（`isolated`）和角色 skill 有沒有載入（`skills_problem`）。

`warnings` 說沒辦法檢查隔離時，用暗號法：在角色工作區放一個 `AGENTS.md`，寫「暗號是 ABC」，派工問「你的規則裡有沒有暗號？」。要回答沒有。試完刪掉 `AGENTS.md`。

注意：

- `agent_home` 裡有登入資料和 API key，不要分享，也不要放進 git。
- Claude 的連線設定如果寫在 `~/.claude/settings.json` 的 `env` 或 `apiKeyHelper`，worker 讀不到。改成在 shell 的啟動檔（例如 `~/.bashrc`）設環境變數。
- a2a 會自動接受 Claude 的信任對話框。工作區在 git repo 裡時，Claude 信任的是整個 repo，不只是 run 資料夾；不想這樣就把 `workspace_fallback` 放在 repo 外。
- OpenCode 接 vLLM 時，一次多個工具呼叫可能讓它中斷（`tool call delta is missing id or name`）。在 `opencode.json` 該模型底下加 `"body": {"parallel_tool_calls": false}`。

## 5. 角色需要路徑時

角色包裡只宣告**參數名**，值寫 `null`：

```yaml
# roles/<role>/role.yaml
vars:
  tool_path: null      # 說明這是什麼
```

每台電腦在自己的本機設定檔填值：

```yaml
role_vars:
  <role>:
    tool_path: D:/tools/my_tool
```

只這一次要換值：`a2a call <role> --var tool_path=...`。`role.yaml` 不要寫 `workspace`，會自動用 `workspace_fallback`。

## 6. 只能在某種系統跑的角色

```yaml
# roles/<role>/role.yaml
platforms: [windows]      # 可用的值：windows、linux、macos；不寫就是都可以
```

在其他系統派工會直接拒絕並說明原因，`a2a doctor` 則列成提醒，不算錯誤。

## 7. 新增一台電腦

1. clone repo，安裝 Python、PyYAML、Herdr 和要用的 agent CLI。
2. 複製 `base/config.local.example.yaml` 到本機設定檔的位置，填這台的值。
3. 跑 `a2a doctor`，把 `problems` 修完。

## 8. 從另一份 `base/` 換過來

適用：這台電腦原本用自己改過的引擎，要換成 `main` 的 `base/`。舊的資料夾先不要刪，出問題就用舊的。兩份不要同時派工。

1. **先收尾。** 用舊引擎把所有 run 結案，並備份舊的 `base/` 和本機設定檔。舊 run 沒有凍結的角色，換過來之後 `retry` 只能用角色現在的內容。
   - 列出自己改過引擎的哪些地方：拿舊的 `base/` 和**它當初複製的那一版**比。只和現在的 `main` 比，分不出是自己改的還是版本不同。每一項在 [DEV.md](DEV.md)「已有的功能」找得到才換；找不到的先提出來。
   - 看有沒有角色會用編輯工具改 `base/`，換過來之後會被拒。
   - 看要用的 agent 能不能當 worker，見 [ENGINE_CONTRACT.md](ENGINE_CONTRACT.md) §13。Grok（包括已經自動換成 Grok 的 Cursor CLI）目前只能當呼叫者。
2. **clone 到新資料夾**，不要蓋掉舊的。
3. **寫本機設定檔**（§1、§2）。舊引擎裡改過的路徑和預設值都搬到這裡，不要改 `base/`。
   - `workspace_fallback` 用原本的工作區，舊紀錄才接得上；它要在 `base/` 外面。
   - OpenCode 1.x 或衍生版照 §4 設 `format: v1`。輸入框長得不同時，再設 `agents.opencode.input_box`。
   - 連線設定用環境變數，見 §4 的注意事項。
4. **登記自己的角色。** 寫在 `base/registry.local.yaml`（不進 git），路徑用絕對路徑：

   ```yaml
   roles:
     my_role: /path/to/roles/my_role
   ```

   角色文件如果教 worker 寫 `retro.md`，開頭改成 `BASE_AGENT.md` §6 的六欄。
5. **搬 run 清單。** `base/state/` 只搬 `runs.jsonl`，其他的不要搬：

   ```bash
   mkdir -p <新>/base/state
   cp <舊>/base/state/runs.jsonl <新>/base/state/
   a2a doctor --reindex
   a2a unclosed          # 還有列出來的，回到第 1 步
   ```

6. **檢查。** `a2a doctor` 的 `problems` 要是空的。再對每個要用的 agent 跑 `a2a doctor --agent <agent>`，要看到 `ok: true`。
7. **更新每個專案。** 專案裡的說明檔寫著舊引擎的路徑：

   ```bash
   a2a team check --write-guide --dir <專案>
   ```

   以前加進 `opencode.json`、`.cursor/cli.json` 的舊路徑放行規則會留著，要自己刪。以後要移除 a2a 才用 `a2a team remove`；一定要先跑過上面這行。
8. **真的派一次工**：派工 → 退回一次 → 再交件 → 結案 → `a2a cards` 看得到 → `a2a decide`。這次用平常的呼叫者和 worker。
9. **舊 run 的卡**（選做）。先看舊的決定讀不讀得到：`_index.jsonl` 裡要有 `"event": "decision"`，而且 `run` 是 run 的資料夾名。格式不同時不要補，否則決定過的會再出現一次。

   ```bash
   a2a cards <角色> --backfill --since <YYYY-MM-DD>     # 不加 --since 會把全部舊 run 都補上
   ```

換過來之後會不一樣的地方：

- 每次結案都會多一張等決定的卡。沒有 `a2a decide` 就會一直累積，而且 `prune` 不會刪那些 run。只是看過就用 `--decision seen`。改版角色的流程最後一步要包含 `decide`。
- 讀 `card.json` 或 `_index.jsonl` 的腳本要改：`card_version` 是 2，worker 的小卡從 `worker` 改名為 `card`。
- `verify_sha` 是角色內容雜湊的前 12 字，不是 git commit。
- 做完超過 24 小時還沒結案會提醒一次，要關就把 `watch.unclosed_alert_h` 設成 0；`a2a watch` 要開著才有。
- worker 不能用編輯工具改 `base/`。

退回舊版：用舊資料夾對每個專案重跑它自己的專案說明指令。工作區裡的 run 不用動。
