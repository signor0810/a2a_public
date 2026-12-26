# DEV — 開發流程（root 層）

規則摘要在 `AGENTS.md`。下文 `a2a` = `python base/bin/a2a.py`。

## 1. 四層怎麼分

| 層 | 讀 | 範圍 |
|---|---|---|
| root | 本檔、[DEV_PENDING.md](DEV_PENDING.md) | 同時動到兩層以上、流程本身 |
| 引擎 | [base/DEV.md](base/DEV.md)、[base/ENGINE_CONTRACT.md](base/ENGINE_CONTRACT.md) | `base/` |
| 角色群 | [roles/DEV.md](roles/DEV.md) | 角色之間的約定、新角色 |
| 單一角色 | `roles/<角色>/DEV.md` | 只有這個角色 |

這個改動屬於哪一層：

| 問題 | 是 → |
|---|---|
| 換一個角色也會遇到，而且要改 `base/` 的程式或 `BASE_AGENT.md`？ | 引擎 |
| 要改兩個以上角色，或改「角色該長什麼樣」？ | 角色群 |
| 只改 `roles/<角色>/` 裡的檔案就能解決？ | 單一角色 |
| 要引擎和角色一起改才成立？ | root |

## 2. 想法流程

一批想法一起收、分流、由人決定，再一項一項做。

| 步驟 | 誰做 | 輸入 | 產出 | 何時停 |
|---|---|---|---|---|
| ① 收件 | 架構師 | 人說的想法、run 的 retro、使用中遇到的問題 | 根 `DEV_PENDING.md` Inbox：id `I-<n>`、一句話、來源、日期 | 全部記完 |
| ② 分流與 review | 架構師 | Inbox、各層 `DEV.md`（已經有了？）與 `DEV_PENDING.md`（已經排了？） | `_improve/scratch/<日期>/review.md`：每項寫問題、證據、影響檔案、做法、不做的代價、大小、怎麼驗證、建議 | **停下來等人** |
| ③ 決定 | 人 | review.md | 每項：做／延後／不做 | 每項都有答案 |
| ④ 排入 | 架構師 | 決定 | 該層 `DEV_PENDING.md`：引擎 `E-<n>`、角色群 `R-<n>`、單一角色 `<角色>-<n>`、跨層 `X-<n>`；不做的記理由與日期 | Inbox 清空 |
| ⑤ 實作 | 實作者寫，架構師驗 | 一項的規格 | 程式、文件、`DEV.md`／`DEV_PENDING.md` 同一個 commit | 一次一項；驗證不過就退回 |
| ⑥ 完成 | 架構師 | 驗過的 commit | 從 `DEV_PENDING.md` 刪掉，寫進該層 `DEV.md`「已有的功能」（功能、說明、commit、版本） | — |

## 3. 架構師與實作者

架構師是主 session：寫規格、驗證、決定。實作者在旁邊的 Herdr pane，照規格做。

### 開實作者的 pane
在架構師的 pane 裡執行（`<pane>` 用第一行印出的 `pane_id`）：

```bash
herdr pane split --current --direction right --cwd <repo 根> --no-focus
# claude
herdr pane run <pane> "claude --model claude-sonnet-5-6 --setting-sources project,local --strict-mcp-config"
# agy：先在 <repo 根>/.agents/skills.json 寫 {"entries": [], "exclude": [<home 的 skill 名稱>]}，再開
herdr pane run <pane> "agy"
```

- home 的 skill 名稱：`a2a dev intern --agent agy --print` 會列出來。
- `.agents/`、`.claude/` 已在 `.gitignore`。
- 送指令：`herdr pane run <pane> "讀 _improve/scratch/<日期>/spec.md 照著做"`；看畫面：`herdr pane read <pane>`；收掉：`herdr pane close <pane>`。
- Git Bash 會把開頭是 `/` 的字串改成路徑（`/exit` 變 `//exit`）：先 `export MSYS_NO_PATHCONV=1`。

### 規格檔要有
目標、只改哪些路徑、逐條要求、要有的測試、完成條件、回報寫到哪裡、什麼情況停下來問。

### 實作者要停下來問
- 規格和程式現況衝突，或照做會弄壞別的東西。
- 要改規格沒列的範圍、要新增規格沒列的檔案。
- §4 的任何一項。

### 架構師驗證清單
- [ ] 自己跑一次全部測試和 `python base/bin/check_repo.py`
- [ ] `git diff --stat` 的範圍和規格一致
- [ ] 改過的舊測試斷言每一條都有理由
- [ ] mock 測不到的行為用真的 CLI 跑一次（claude 與 agy）
- [ ] 回報裡「沒做到／不確定」逐條有下落（修掉或排進 DEV_PENDING）

## 4. 一律停下來問人
- push、發佈、開對外的 PR 或 issue
- 刪除使用者資料（工作區、run、session）
- 改 protocol 或 result 格式
- 動 repo 外的原始工作區（預設唯讀）
- 改變引擎核心（`call`、`close`、快照、預算）的行為

## 5. 文件登記表

| 文件 | 負責什麼 | 什麼改了要更新它 |
|---|---|---|
| `AGENTS.md` | 規則摘要 | 規則、測試指令、支援範圍 |
| `CLAUDE.md` | 只引用 `AGENTS.md` | 不改 |
| `DEV.md` | 開發流程 | 流程、分工、本表 |
| `DEV_PENDING.md` | 跨層待辦與 Inbox | 每次收件與排程 |
| `README.md` | 入口 | 安裝方式、主要指令、資料夾 |
| `base/DEV.md` | 引擎理解、程式地圖、功能 | 引擎加功能、搬檔案、測試方式 |
| `base/DEV_PENDING.md` | 引擎待辦與已知限制 | 排入或完成引擎項目 |
| `base/ENGINE_CONTRACT.md` | 引擎的行為約定 | `meta.json`、狀態、設定順序、快照、隔離、轉接層 |
| `base/MACHINE_SETUP.md`、`base/machines/` | 本機設定、各台電腦的紀錄 | 加設定參數、換電腦設定 |
| `base/BASE_AGENT.md` | worker 第一層規範 | 訊息、交件格式、worker 該守的事 |
| `base/skills/a2a/SKILL.md` | 派工手冊 | 呼叫端指令或行為 |
| `docs/*.html` | 給人讀的架構與 Linux 安裝 | 大改版時 |
| `roles/DEV.md`、`roles/DEV_PENDING.md` | 角色群約定與候選角色 | 加減角色、相容定義 |
| `roles/_sop/create_role_guide.md` | 建立角色 | `new-role` 的產出、`role.yaml` 欄位、驗收 |
| `roles/_sop/ROLE_EVOLUTION_SOP.md` | 改版角色 | `history`、evals、版本規則 |
| `roles/<角色>/DEV.md`、`DEV_PENDING.md`、`CHANGELOG.md` | 單一角色 | 這個角色有任何改動 |

## 6. 啟動 prompt（一批想法）

貼給架構師 session：

```
你是這個 repo 的架構師。先讀 AGENTS.md 和 DEV.md。
下面是一批想法，照 DEV.md §2 做 ① 收件和 ② 分流與 review，寫好 review.md 後停下來等我決定。
不要改 review.md 和 DEV_PENDING.md 以外的檔案，不要 commit、不要 push。

想法：
1.
2.
```
