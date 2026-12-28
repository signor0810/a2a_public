# DEV_PENDING — 引擎

流程見 [根層 DEV.md](../DEV.md) §2。「未決定」＝只記下來，不承諾做、不承諾時程。

## Inbox

| id | 日期 | 項目 | 狀態 |
|---|---|---|---|
| E-9 | 2026-12-23 | 角色的 `mcp.json` 沒辦法指到角色快照裡的 MCP server（佔位只有設定檔 `vars`） | 未決定 |
| E-36 | 2026-12-28 | agy 當呼叫者時，每種 a2a 指令都要人核准。可以在 `team init` 提示該加哪一條放行規則，不自動改使用者的全域設定。agy 1.6.4 在 Linux 實測：`command(<python 完整路徑>)` 有效，結尾加 ` *` 無效（逐字比對開頭）。較窄的 `command(<python> <a2a.py>)` 和 Windows（文件說要整行相同）還沒測 | 未決定 |
| E-37 | 2026-12-28 | opencode v2 列模型（`list_models`）沒加 `--standalone`，會問到共用的背景服務，拿到別份設定的模型；啟動前檢查可能誤判。1.x 沒有這個選項，要分開處理 | 未決定 |
| E-38 | 2026-12-28 | 所有 opencode worker 共用 `agent_home` 的 `opencode.json`，每次 `call` 都改寫；兩個 `call` 的來源設定不同時，正在跑的 worker 會變成「Model unavailable」。可考慮每個 run 一份 | 未決定 |
| E-39 | 2026-12-28 | 同一個分頁開太多 worker，窗格只剩 1～2 個字寬：Herdr 會把沒做完的報成 `idle`，看畫面的判斷也可能失效。可考慮太窄時改開新分頁 | 未決定 |
| E-40 | 2026-12-28 | worker 整份覆寫 `journal.md` 時，引擎寫的 `[a2a]` 紀錄會不見。可考慮引擎另存一份 | 未決定 |
| E-41 | 2026-12-28 | Windows 上用反斜線寫 run（`intern\<run>`）時，`status` 回 `run not found`；其他收 run 的指令走同一個 `store.resolve_run`，應該也一樣（只實測 `status`）。直接報錯，不會做錯事。可考慮在 `resolve_run` 一處換成 `/`；`decide` 已自己處理 | 未決定 |

## 已排定

2026-12-28 決定：補齊以下功能，由 DGX 依批次做。每項附測試；一批做完、兩台都驗過才開始進 `main`。
做的時候不能弄壞 [DEV.md](DEV.md)「已有的功能」。

三種重跑要分清楚：

| 情況 | 用什麼 | 放哪裡 |
|---|---|---|
| 只換模型 | `call --agent --model` | 平常的工作區，卡照常算 |
| 做到一半掛了、額度用完 | `retry` | 原本的 run |
| 改了角色內容，要試跑 | `call --candidate` | 另一個工作區，不產生待處理的卡 |

第 1 批（E-10～E-14）、第 2 批（E-15、E-16、E-32 的兩項）、第 3 批（E-17～E-21、E-28）、第 4 批（E-22～E-26）已完成，見 [DEV.md](DEV.md)「已有的功能」。

### Grok 轉接（另一個分支，等實測）

| id | 項目 | 做法 | 完成條件 |
|---|---|---|---|
| E-35 | Grok 轉接層（呼叫者和 worker） | Cursor CLI 會自動換成 Grok，`cursor-agent` 也改指到它。以 cursor 轉接為底，先實測再改這幾處：對話編號（用 `--session-id` 指定）、唯讀保護（用 Grok 的 deny 規則，文件沒提到會讀 `.cursor/cli.json`）、自動核准、信任資料夾、MCP、用量。舊的 cursor 轉接保留；`cursor-agent` 其實是 Grok 時要報錯，不能照跑 | Grok 呼叫 opencode、Claude 呼叫 Grok 各跑完 call → feedback → retry → close；Grok worker 改角色檔被拒；用量有數字 |

### 第 5 批：小功能

| id | 項目 | 狀態 |
|---|---|---|
| E-27 | 記下每項設定的來源 | 可以做 |
| E-29 | 交件通知附上結案指令 | 可以做 |

### 第 5 批之後

| id | 項目 | 狀態 |
|---|---|---|
| E-34 | Hermes 轉接層（呼叫者和 worker） | 列入支援目標，先不動工。已知 Herdr 常把工作中的 Hermes 顯示成 idle，確認送達和完成不能只看狀態 |

### 支援目標（2026-12-28 使用者決定）

每個 agent 都要能當呼叫者和 worker。

| 環境 | agent | 優先組合 |
|---|---|---|
| 外部 Windows | Claude、agy、opencode、Hermes | Claude 呼叫 agy |
| DGX（Linux） | Grok（Cursor CLI 的後繼）、Claude、agy、opencode、Hermes | 第一：Claude 呼叫 agy；第二：Grok 呼叫 opencode（模擬另一個環境） |
| 另一個環境 | Grok（Cursor CLI 的後繼）、Claude、opencode 1.x 衍生版 | Grok 呼叫衍生版 |

## 延後

| id | 日期 | 項目 | 理由 |
|---|---|---|---|
| E-7 | 2026-12-23 | 已知限制：agy 還沒做隔離登入的電腦，worker 仍會讀全域 `GEMINI.md` 和 MCP | 登入一次就解決，見 [MACHINE_SETUP.md](MACHINE_SETUP.md) §4 |
| E-33 | 2026-12-28 | 已知限制：worker 仍讀得到正式角色包的 `evals/`（deny 規則只禁寫，E-12 只保證 run 裡沒有） | 要加禁讀規則，先確認各 agent 是否支援 |

## 不做

| id | 日期 | 項目 | 理由 |
|---|---|---|---|
| E-32 | 2026-12-28 | 新角色骨架、算角色版本時忽略哪些檔、`doctor` 檢查 agent、取得對話編號（opencode 除外，見 E-15）改成別的行為 | 維持現況；同一項的另外兩點已完成 |
| E-30 | 2026-12-28 | 網址不當成路徑檢查 | 只有特定環境用得到 |
| E-31 | 2026-12-28 | 角色資料夾被改時，可以設成只提醒 | 現有的唯讀資產監看加上 E-10 已涵蓋 |
