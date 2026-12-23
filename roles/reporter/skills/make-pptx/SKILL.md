---
name: make-pptx
description: reporter 做 .pptx 簡報的入口：決定走 make_pptx.py（預設、簡單）或 pptx skill（原生 pptxgenjs／編輯既有檔／套 caller 模板），一律套用 pick-template 的 pptx 主題並跑 QA。
---

# 做簡報

## 0. 選路（先決定，在 journal 記一行「走 A/B，因為 …」）

| 情況 | 走哪條 |
|---|---|
| 一般簡報：材料 → 標題、條列、KPI、表格、圖片、來源 | **A. `make_pptx.py`**（預設） |
| caller 給了既有 .pptx 要修改，或給了 .pptx/.potx 模板要套 | **B. `reporter-pptx` skill**（編輯流程） |
| 需要原生圖表（可在 PowerPoint 裡改數字）、兩欄比較、時間軸等 A 沒有的版型，或 caller 要求「設計感」 | **B. `reporter-pptx` skill**（pptxgenjs 結構化簡報） |
| 材料本身是 .pptx（要讀內容） | `reporter-pptx` skill 的 `slide_text.py` |

兩條路都用同一個主題：caller 沒指定就用 catalog 的 pptx 主題（預設 `default` → `skills/pick-template/templates/pptx/default.json`）。
B 路用 `reporter_theme.js`（本 skill 資料夾）把主題 json 轉成 pptxgenjs THEME；說明在 `reporter-pptx` skill 開頭的 Reporter overrides。

## 1. 大綱（兩條路都要）
一張投影片一個訊息。標題寫結論（「法人連三日賣超」），不要只寫主題（「法人動向」）。

## 2A. make_pptx.py
1. 寫 `work/out/<slug>.deck.json`，格式見 `tools/make_pptx.py` 開頭說明。可用的 layout：
   `title`、`section`、`bullets`、`kpis`、`table`、`image`、`sources`。每張可加 `notes`（講稿）。
   - bullets 每張最多 6 點，每點一行；子點用巢狀 list。
   - table 最多 8 列；更多就拆兩張或改放附錄。數字欄放進 `num_cols`（靠右）。
   - 圖表先畫成 PNG（matplotlib 等）放 `work/out/`，用 `image` layout。要可編輯的原生圖表就改走 B。
   - 最後一張固定是 `sources`。
2. 產生：`python <快照>/tools/make_pptx.py work/out/<slug>.deck.json work/out/<slug>.pptx --theme default`
   （主題名稱來自 catalog；草稿主題就給 json 路徑）。
3. 工具會重新開檔驗證並印出張數；張數不對就檢查 JSON。

## 2B. reporter-pptx skill
照 `reporter-pptx` skill 做（先讀它開頭的 Reporter overrides）：建置腳本寫在 `work/out/<slug>.build.js`，成品 `work/out/<slug>.pptx`。
最後一張一樣是來源頁。

## 3. QA（兩條路都要）
```
PYTHONUTF8=1 python <快照>/skills/reporter-pptx/scripts/slide_text.py work/out/<slug>.pptx   # 內容、順序、殘留佔位字
python <快照>/skills/reporter-pptx/scripts/office/validate.py work/out/<slug>.pptx [--original <caller 模板>]
python <快照>/tools/render_pptx.py png work/out/<slug>.pptx --grid                         # PowerPoint 轉圖
```
逐張打開印出的 `slide-NN.png`，照 `reporter-pptx` skill 第 5 點檢查字溢出、重疊、換行。結束碼 2（沒有 PowerPoint）才可以跳過，並在 result 註明「未做視覺 QA」。

## 4. 想要新版型
不要改 `make_pptx.py`：這次先用 B 路做出來，照 `evolve-templates` 寫提案（主題 json 或 layout 提案）。
