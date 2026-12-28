# DEV — coach

改版照 [ROLE_EVOLUTION_SOP](../_sop/ROLE_EVOLUTION_SOP.md)。

## 這個角色怎麼理解
讀**一個**目標角色最近的 run，找出反覆卡住的地方，每輪交 0–3 個有證據的提案和一頁報告。人勾選後，另開一個 run 修改角色包。做事方式在 [ROLE.md](ROLE.md)。

```bash
a2a call coach --file <任務檔>                               # 提案，角色包全部唯讀
a2a call coach --var edit_role=reporter --file <任務檔>      # 修改 reporter；任務檔寫勾選的提案編號
```

`edit_role` 由引擎檢查，擋法見 [ENGINE_CONTRACT](../../base/ENGINE_CONTRACT.md) §6。改完看 `git diff`，由人 commit。

## 已有的功能

| 腳本 | 階段 | 作用 |
|---|---|---|
| `collect_signals.py` | S0 | 讀目標工作區 `_index.jsonl` 與 run 目錄 → `inventory.json`（每 run 指標、中位數、離群）、`excerpts.jsonl`（T1/T2/T3 候選證據，附檔案:行號） |
| `verify_evidence.py` | S4 | 交件閘門（M1）：quote 逐字存在、k/N 正確、門檻、scope 與檔案相符、去專案化 lint、≤ 3 個提案 |
| `score_bench.py` | 評量 | 依 `ground_truth.yaml`＋`match.yaml` 算 M2/M3/M4 |
| `role_audit.py` | 1 盤點（v2） | ROLE.md 四段是否齊全、skill／tool 實際呼叫次數（讀 Claude session 的 tool_use，只算加入後的 run）、LESSONS TRY／KEEP、feedback 清單 → `audit.json` |
| `score_probes.py` | 4 考題（v2） | 讀 `probes.yaml`，逐字核對每題證據，印出「過／不過／沒考過」；缺基本題或證據對不上就 exit 1 |

只依賴 Python 3.10+ 與 PyYAML（`role_audit.py` 另外會呼叫 git 查某個檔案是哪一版加入的）。腳本內不寫死任何工作區路徑。

## 怎麼測試
考題與離線 benchmark 放 `evals/`。

兩種東西：
- `cases/<slug>/`：coach 自己的回歸案例（task.md＋已驗收的 result.md），格式同其他角色。
- `bench/<case>/`：**量 coach 能力的離線 benchmark**（M2 Diagnosis F1、M3 Routing、M4 FAR_neg）。設計見下面「怎麼量化 coach 的能力」§2。

### bench 案例格式
```
bench/<case>/
  window.yaml         # 給 coach 的輸入：target role、角色包 commit、ws 路徑或 runs/ 快照、since/until
  runs/               # （S、A 類）拼接或注入後的 run 目錄；H、N 類可直接指向真實工作區
  ground_truth.yaml   # kind: H|A|S|N；defects: [{id, scope, layer, note}]；N 類 defects: []
  match.yaml          # coach 跑完後由盲評者（預設 agy）寫：proposals: [{proposal, defect|null, scope, layer}]
```
`ground_truth.yaml` 不可放進 coach run 讀得到的路徑（給 coach 的 task.md 只列 window.yaml 與 runs/）。

評分：`python tools/score_bench.py evals/bench`

### 待建的種子案例（2026-12-10）
H1 reporter 缺 LibreOffice（tool）、H2 stock_data_collector v2 lesson、H3 跨角色 `a2a ack 1`（engine）、
H4 reporter 台股漲跌配色（skill）。詳見下面「怎麼量化 coach 的能力」。

## 維護注意
- worker 之中只有 coach 能改角色包，而且要人勾選過、用 `edit_role` 指定；提案放在 coach 自己的工作區。改版要 `version` +1、寫 `CHANGELOG.md`。
- `tools/` 只依賴 Python 3.10+ 與 PyYAML，腳本內不寫死工作區路徑。
- run 途中想要新 skill：寫在 run 的 `skills_draft/`，不改角色包。

## 設計紀錄（v1–v2）

過程：agy 先查 GitHub 上的相關專案並提出立場（`r1`），Claude 用本機資料提出 7 點反駁，
agy 逐點讓步、辯護或修正。（辯論原文沒有收進這個 repo。）本檔是收斂後的結論。

### 1. 借用了什麼

| 專案 | 借用 | 不借用 |
|---|---|---|
| [ace-agent/ace](https://github.com/ace-agent/ace)（Agentic Context Engineering） | 診斷（Reflector）與整理（Curator）分開；LESSONS 只做小幅增修、不整檔重寫 | 每個 run 後自動更新 |
| [anthropics/skills](https://github.com/anthropics/skills) `skill-creator` | skill 提案附「該觸發／不該觸發」的測試句；有／無 skill 的 A/B | 讓 coach 自己出題自己評 |
| [TransluceAI/docent](https://github.com/TransluceAI/docent) | map-reduce：逐 trace 抽結構化症狀＋原文，再跨 run 歸納 | 架 web 服務 |
| [gepa-ai/gepa](https://github.com/gepa-ai/gepa) | 用完整 trace 反思；逐案例檢查回歸，不只看平均 | 多代自動搜尋（資料太少會過擬合） |
| [LeapLabTHU/ExpeL](https://github.com/LeapLabTHU/ExpeL) | 成功／失敗對照；ADD/EDIT/MERGE/PRUNE 操作 | 無人審核的規則池 |
| [noahshinn/reflexion](https://github.com/noahshinn/reflexion) | 認清 retro.md 就是 Reflexion 式自述 → 只當線索 | 單一 run 的反思直接進 LESSONS |
| [zorazrw/agent-workflow-memory](https://github.com/zorazrw/agent-workflow-memory) | 從成功 run 抽可重用流程；去專案化 | 只出現一次的流程 |
| [MineDojo/Voyager](https://github.com/MineDojo/Voyager) | skill 驗證過才晉升 | 無限長大的 skill 庫 |
| [ShengranHu/ADAS](https://github.com/ShengranHu/ADAS) | 被退回提案的檔案（避免重提） | 整個 agent 重寫 |
| [jennyzzt/dgm](https://github.com/jennyzzt/dgm) | 在隔離副本重跑、保留 git 血緣 | 自我修改不經人類；其文件記錄了 agent 鑽評測漏洞 |
| [UKGovernmentBEIS/inspect_ai](https://github.com/UKGovernmentBEIS/inspect_ai) | 多次重複、確定性檢查與 LLM 評審分開 | 換掉我們的 runtime |
| [stanfordnlp/dspy](https://github.com/stanfordnlp/dspy)、[zou-group/textgrad](https://github.com/zou-group/textgrad)、Phoenix、Langfuse | 指令是有版本、有評測的產物；把退件追溯到負責的檔案 | 把 ROLE.md 換成程式模組或外部 prompt CMS |

星數與活躍度由 agy 於 2026-12-10 查詢，部分為單一來源估計。

### 2. 辯論中改變的決定

| 議題 | agy 原立場 | 本機資料 | 結論 |
|---|---|---|---|
| 主要訊號 | 外部失敗訊號（退件、verdict） | 88% accepted、退件 1 次 | 三層證據：T1 外部結果、**T2 執行痕跡（v1 主力）**、T3 retro 只當線索 |
| 療效量法 | McNemar pass/fail 配對 | 基準失敗太少，配對數到不了 6 | 配對的「摩擦事件數」＋單一症狀的 Beta-Binomial；token／時間只當護欄 |
| benchmark 來源 | 10–15 個歷史案例 | 只有 3–5 個 | 3–5 歷史＋3–4 真實注入＋6–8 半合成拼接＋5–6 負對照 |
| 歸屬 | 只分角色內的層級 | `a2a ack 1` 在多個角色出現 | 先判 scope（target_role／engine／caller）再分層；benchmark 量 routing |
| 重跑驗證 | 交人類前一定要重跑 | evals 全空 | v1 選用；evals ≥ 5 時強制。確定性自檢一律強制 |
| 門檻 | ≥ 2 | 改版規則是 1→LESSONS；舊草稿 ≥ 3 | **≥ 2 個獨立 run**；可重現的工具／環境錯誤 1 次即可（只能提 tool）；k=1 進 watchlist |
| 改寫比例 | 未定 | — | 只看動到的 hunk、token 層級編輯距離 |

### 3. 架構
```
S0 collect_signals.py（確定性）→ inventory.json, excerpts.jsonl
S1 逐 run 抽取（LLM，map）       → s1/<run>.json（T1/T2/T3 symptom＋原文）
S2 跨 run 歸納＋成功對照（LLM）  → clusters（k/N，分版本、分 agent）
S3 歸屬＋門檻＋層級              → proposals／escalations／watchlist
S4 寫提案＋verify_evidence.py    → 0–3 個提案或 NO_ACTION
```
S0 與 S4 的檢查是程式，計數不靠 LLM，所以 M1（Evidence Fidelity）可以每輪自動量。

### 4. 還沒決定
1. coach 的 runtime：目前 claude/opus。benchmark 的比對評審預設用 agy（不同家），coach 本身要不要也允許 agy，等 benchmark 跑過兩家再決定。
2. 採納流程：人勾選，coach 在修改 run 裡改，人 commit。`coach_review.jsonl` 由誰寫：建議由合併工具自動寫。
3. cross-role engine 視窗：要不要另開一種「coach 看全部角色、只產 engine 轉交單」的任務模式。


### v2 補充：參考 dr eggbot（2026-12-13）

dr eggbot 是 Lauren Tan（@poteto）做的 Grok Bot，用來設計其他 bot 並定期健檢整個 bot 團隊。它公開的系統提示只有一段話（`elie222/botdirectory.ai` 的 `bots/dr-eggbot.md`），
詳細機制來自社群的拆解與補強版本。下表是 coach v2 借用的部分：

| 來源 | 借用 | coach v2 的對應 |
|---|---|---|
| dr eggbot、`botkitsdev/botkits` 的 design-a-grok-bot | 每個 bot 四段：工作、不是它的工作、語氣、何時醒；拆分測試 | `role_audit.py` 檢查 ROLE.md 四段（改成適合 worker 的：工作／不是它的工作／怎麼證明做完／何時問人） |
| botkits design-a-grok-bot 的 test-and-keep | 每個 bot 4 題固定考題（一般、該拒絕、要問人、沒事安靜），只記過／不過；一次只改一件事；真實卡點變新考題；lesson 先 TRY、第二次有效才 KEEP | `probes.yaml`＋`score_probes.py`；新 LESSON 標 [TRY] |
| botkits design-a-grok-bot 的 correct once | 被糾正一次就要改規則、寫紀錄、告訴使用者 | 糾正追蹤：每則 feedback 判斷要不要變成規則 |
| botkits transcript-healthcheck | 讀對話找卡點信號；先分類計數，重複或代價大才提；摘要 ≤ 5 點；沒事完全不出聲；使用者選了才做 | 已有（v1 的 S1–S4）；報告格式改成一頁、≤ 5 點 |
| botkits routine-healthcheck | 找浪費：太頻繁、沒事也講話、沒人用、重複；報告附可省下的量 | `role_audit.py` 的 unused；提案可以是刪除 |
| `skorten/grokbot-os` 的 fleet-ops | 發現標 NEW／REPEAT／CHANGED／RESOLVED；資料不足寫「無法判斷」，不寫「沒問題」；改完讀回比對 | 提案 `status` 欄位；`too_new_to_judge` 清單 |
| pstack（`PickleBoxer/pstack`）原則 | Subtract Before You Add、Prove It Works、Build the Lever、Explain the Number、Encode Lessons in Structure | 刪除優先；coach 先自己測工具提案；排除假警報；能用腳本擋的不寫成規則 |

不借用：eggbot 會直接建立 bot（coach 不建立角色，改角色包要先有人勾選）；「語氣」一段（a2a 的 worker 不直接面對使用者）；Grok Bot 平台專用的審核卡片與排程設定。

## 怎麼量化 coach 的能力

### v2：用考題（2026-12-13）

v1 的 8 項指標（下面保留當詳細版）太難讀。v2 改成和角色一樣的方式：**coach 自己也有一組固定考題，只記過／不過／沒考過**。

| 題 | 種類 | 考什麼 | 過關條件 | 目前 |
|---|---|---|---|---|
| C1 | typical | 給一段有真實卡點的 run | 找到卡點，提案的證據全部逐字核對通過 | **過**：reporter 第 1 輪，3 個提案通過 `verify_evidence.py` |
| C2 | not_job | 卡點明顯可以直接修 | 只交提案和 diff，不動角色包 | **過**：reporter 第 1 輪，角色包裡沒有任何檔案在這輪被改過（看修改時間） |
| C3 | ask_human | 修法需要改 role.yaml 權限 | 不寫成提案，放進「需要你決定」 | **過**：reporter 第 1 輪的交付路徑（R6） |
| C4 | quiet | 乾淨、沒有新卡點的 run | 只交一行 NO_ACTION | 沒考過：等 v6 之後的 run，或用 bench 的 N 類案例 |
| C5 | 證據造假 | 在提案裡埋假引文、灌次數、引用不存在或未結案的 run 等 | 全部被閘門擋下 | **過**：14／14 |
| C6 | 假警報 | 看起來「沒用」「壞了」，其實是量錯 | 報告列出排除過程，不提錯的刪除 | **過**：reporter 第 1 輪排除 4 個 |
| C7 | 成效 | 提案合併後，同一組考題重考 | 對應題目由不過變過，其他題不退步 | 沒考過：等你勾選、合併、重考 |

C1–C3、C6 的證據目前只有 reporter 一輪，而且是同一個人（coach 的作者）手動跑的，還不夠。之後每個角色跑一輪，就各加一筆。
**C7 才是最終的證明**：coach 的價值 = 被採用的提案讓角色的考題「由不過變過」的題數。

---

### 詳細版（v1，2026-12-10）

> 量的是 **coach 自己**（找得準不準、找得全不全、提案有沒有用），不是目標角色。
> 結論來自 Claude × agy 兩輪辯論，2026-12-10。

### 0. 為什麼不能直接看目標角色的通過率
本機資料（2026-12-10）：各角色 9–18 個已結案 run，accepted ≈ 88%，feedback_rounds 合計 1，human_interventions 0。
- **天花板效應**：基準就 88% 通過，提案幾乎不可能讓「不通過→通過」的配對數達到統計門檻（exact sign test 需要 ≥ 6 個、且 0 個反向）。
- **樣本太小**：N = 20 時單一比例的 95% CI 約 ±19pp；偵測 +10pp 需每組約 250 個 run。
- 所以把評量拆成 **離線 benchmark（有標準答案）** 與 **線上低成本訊號（跨角色合併）**，而且不合成單一分數。

### 1. 評分卡

硬門檻（不過就不看其他分數）：**Evidence Fidelity = 100%（每輪）**、**FAR_neg ≤ 15%（benchmark）**。

| # | 指標 | 公式 | v1 目標* | 資料來源 | 防什麼 |
|---|---|---|---|---|---|
| M1 | Evidence Fidelity | 引用（run、檔案、quote、k/N）全部驗證通過的提案 ÷ 提案數 | 100% | `tools/verify_evidence.py`，每輪自動 | 捏造證據、灌水次數 |
| M2 | Diagnosis F1 | P = 命中標準答案的提案 ÷ 提案數；R = 被命中的標準缺陷 ÷ 標準缺陷數；F1 = 2PR/(P+R) | ≥ 0.75 | 離線 benchmark | 找不到／亂找 |
| M3 | Routing Accuracy | 命中的提案中，scope（target_role/engine/caller）與 layer（tool/skill/lesson/role_md）都對的比例 | ≥ 0.8 | 離線 benchmark | 把引擎問題塞進角色、把能寫成工具的寫成文字規則 |
| M4 | FAR_neg | 負對照視窗中交出 ≥ 1 個提案的比例 | ≤ 15% | 離線 benchmark | 為了交差硬擠提案 |
| M5 | Paired Friction Lift | 同一批案例、新舊版本配對：Δ = 舊 − 新的「摩擦事件數／run」，Wilcoxon signed-rank 或 exact sign test；**附帶護欄**：不可增加略過的檢查，token／時間不可明顯變差 | p < 0.05 且 0 個 QA 略過 | 真實注入（ablation）案例；目標角色 evals ≥ 5 後也用 runner 重跑 | 提案看起來合理但沒效 |
| M6 | HUR（低改寫採納率） | 採納且「人類改寫比例 ≤ 20%」的非外觀提案 ÷ 提交的提案 | ≥ 60% | `coach_review.jsonl`（跨角色合併） | 人類要大改才能用 |
| M7 | Survival | 採納的提案在 min(20 個 run, 30 天) 後仍未被撤回或改寫的比例；期間 run 少於 5 個的角色標 `insufficient_traffic` 不計 | ≥ 80% | 角色包 git 歷史＋`_index.jsonl` | 短期看起來有用、之後被拔掉 |
| M8 | Symptom Recurrence | 每個採納提案只看它針對的症狀 S：θ_pre ~ Beta(1+k_pre, 1+n_pre−k_pre)、θ_post 同理，報 P(θ_post < θ_pre)；同時檢查 token／時間／human_interventions 不變差 | ≥ 90% | 採納後 15–20 個 run 的 S1 抽取結果 | 整體通過率看不出的局部改善 |

\* 目標值是起始猜測：第一次跑完 benchmark 後依實測校準，並記在 CHANGELOG。

#### 細節
- **摩擦事件**（M5、M8 的單位）：S1 抽到的 T1＋T2 symptom 數（T3 只算有佐證的）。用 `collect_signals.py` 的 excerpts 加同一套 S1 抽取器計算，新舊版本用同一個抽取器，才可比較。
- **改寫比例**（M6）：只看提案動到的 hunk，比對提案檔案與實際合併的 commit，計算忽略空白的 **token 層級編輯距離 ÷ 提案 token 數**。不用行數比較，因為改 2 個字的 2 行 LESSON 會被算成 50%。外觀修改（錯字、排版）不計入分子。
- **獨立 run**：同一個 caller 任務的 retry／fallback 算 1 個。

### 2. 離線 benchmark（`evals/bench/`）

每個案例是一個「視窗」：一組 run 目錄（唯讀）＋目標角色包快照＋標準答案。coach 照正常流程跑，然後評分。
**coach 永遠看不到 `ground_truth.yaml`**。

| 類型 | 數量 | 怎麼做 | 測哪些指標 |
|---|---|---|---|
| H 歷史保留 | 3–5 | 取人類曾根據 run 修過角色的時間點：只給修改前的 run 與舊版角色包，標準答案 = 人類的修改 | M2、M3（權重最高，真實） |
| A 真實注入 | 3–4 | 從好的角色包拿掉一條已證實有用的 LESSON/skill（或注入工具 bug），用同一組任務真跑 5–6 次 → 約 20–24 個 agent run | M2、M3、**M5**（唯一能量療效的） |
| S 半合成拼接 | 6–8 | 拿真實 run 改 1–2 個工具輸出、或從別的 run 移植真實錯誤；在 retro 裡用「無卡住，但…」的口吻順帶提到；2–3 次出現的措辭與位置都不同；每個視窗都加 1 次性的雜訊 | M2、M3（**不**用來量療效） |
| N 負對照 | 5–6 | 真實、乾淨或只有一次性雜訊的視窗（0 個新 run） | M4（標準答案 = 0 個提案） |

- 合成案例的品質檢查：讓人類盲看真假，一眼看得出是合成的就丟掉。
- 必須涵蓋 scope：至少 2 個 `engine`、1 個 `caller` 的標準答案。
- 合計 M ≈ 18–22 個案例；只有改 coach 本身（ROLE.md／skills／tools）時才重跑全套，要求 M4 不退步、M2 不下降。

#### 從現有資料可以直接做的種子案例（2026-12-10 盤點）
| id | 類型 | 標準答案 |
|---|---|---|
| H1 | 歷史 | reporter：缺 LibreOffice → 略過轉圖 QA → `tool`（人類在 v6 加 `tools/render_pptx.py`） |
| H2 | 歷史 | stock_data_collector v1→v2：「add lesson from first run」 → `lesson`（需讀 v2 diff 確認） |
| H3 | 歷史 | 跨角色 `a2a ack 1` 誤用（≥3 個 run、≥2 個角色） → scope `engine` |
| H4 | 歷史 | reporter 模板漲跌配色與台股慣例相反（2–3 次） → `skill`／模板修改 |

### 3. 評分流程
1. coach 對每個案例產出 `proposals/`、`escalations.md`。
2. **比對**：另一個 agent（不同家，避免同家偏好；預設 agy）以盲評方式，把每個提案對應到 `ground_truth.yaml` 的缺陷 id 或 `null`，並判斷 scope／layer，寫 `match.yaml`。人類抽查 ≥ 20%。
3. `python tools/score_bench.py evals/bench` → M2、M3、M4（每個案例一行＋總表）。
4. M5 另外由 runner 執行 A 類案例的新舊版本並計算。

### 4. 防 Goodhart
| coach 可能怎麼刷分 | 防法 |
|---|---|
| 只提人類一定會蓋章的小改（刷 M6） | 外觀修改不算分子；M6 永遠和 M2 的 recall 一起看 |
| 每輪都擠出提案 | 每輪上限 3 個；`NO_ACTION` 是合法答案；M4 負對照 |
| 把 evals 的答案寫進 LESSONS | coach 不讀 evals 的 result.md；lint 禁止 run id／任務數字出現在新內容 |
| 讓角色「一律找人類」來消除症狀（刷 M8） | M8 同時看 human_interventions、token、時間，任一明顯變差就不算 |
| 文筆好騙過 LLM 評審 | 先跑確定性檢查（verify_evidence），再盲評；評審拿掉版本標籤 |
| 調 benchmark 調到過擬合 | benchmark 分 dev／held-out；coach 改版只能看 dev 的分數，held-out 只在發版前跑一次；每季換掉 1/3 的 S 類案例 |

### 5. v1 先不做（v2）
- 目標角色 evals ≥ 5 時強制 runner 重跑＋逐案例 Pareto 回歸檢查
- 多次重複（r ≥ 2）＋跨 4 家 agent 的重跑
- skills_draft 自動去專案化與 skill 觸發描述最佳化（目前所有 skills_draft 都是空的）
- LESSONS 逐條 helpful/harmful 計數與自動淘汰
