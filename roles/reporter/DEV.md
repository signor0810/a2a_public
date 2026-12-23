# DEV — reporter

> 開發用：不進 run、不影響 role sha。用 `a2a dev reporter` 開發；改版照 [ROLE_EVOLUTION_SOP](../_sop/ROLE_EVOLUTION_SOP.md)。

## 這個角色怎麼理解
只負責呈現。兩個原則：內容照材料、公開要人同意。
html 有「簡單（預設）」與「視覺（明確要求才開）」兩種；pptx 有 `make_pptx.py`（簡單）與 `reporter-pptx`（原生）兩條路。
公開發佈的閘門在 `publish_public.py`：沒有 caller 訊息裡的 `APPROVE PUBLISH <slug>` 就不呼叫 `publish.py`。

## 已有的功能

| 功能 | 說明 | 版本 |
|---|---|---|
| 內部 .html | 模板 → 單一自含檔 → 可複製到內部分享資料夾 | v1 |
| 公開 .html | 隱私掃描＋禁詞清單＋人類同意閘門 | v1 |
| .pptx | deck JSON 或原生 pptx 引擎，PowerPoint 轉圖 QA | v1 |
| 模板演進 | run 中做草稿，人 review 後晉升 | v1 |

## 怎麼測試

```bash
python roles/reporter/tools/verify_outputs.py <work 目錄>     # 沒有成品或壞檔要 exit 1
a2a doctor --role reporter --fallbacks
a2a call reporter --file <任務檔>                             # 公開發佈只驗到 --dry-run
```

公開流程的驗收：`--var share_repo=<假的 repo（publish.py 一執行就報錯）>`，確認停在 `needs_human`。

回歸案例在 `evals/cases/`：公開版 html（停在發佈閘門）與 pptx 各一，材料是虛構的、寫在任務檔裡。

## 維護注意
- 依賴：Python（python-pptx、defusedxml、lxml、Pillow）、Node 18+ 與全域 `pptxgenjs`、Microsoft PowerPoint（沒有就跳過視覺 QA）。
- `verify:` 不跑公開版的隱私掃描（它分不出哪個檔要公開）；那一道在 `publish_public.py` 裡，發佈前一定會跑。
- 外來 skill 的更新方式與本地修改在 `skills/VENDORED.md`，LICENSE 檔不能刪。
- 改模板位置要同時改：`catalog.yaml` 的引用者（skills、`ROLE.md`、`make_pptx.py`、`role.yaml` 的 `memory.read`）。
