---
name: pick-template
description: 依讀者、交付物、用途，從本 skill 的 templates/catalog.yaml 挑模板；沒有合適的就轉去 evolve-templates 做草稿。
---

# 挑模板

0. html 先看模式（`write-html-report` 第 0 步）：任務明確要求圖解／互動 → 不挑 catalog 模板，改用 `visual-explainer` skill。
   其他情況都是簡單模式，往下挑。
1. 讀本 skill 資料夾的 `templates/catalog.yaml`（角色快照裡是 `<快照>/skills/pick-template/templates/`；下面的 `file:` 路徑相對於這個資料夾）。
2. 依序過濾：
   - `kind`：html 或 pptx（兩者都要就各挑一個）。
   - `audience`：任務說公開 → 只能用 `public`；內部 → `internal` 或 `any`。**公開成品絕不能用 internal 模板改一改就發。**
   - `use_when`：和任務的用途比對。
3. 有多個符合，挑 `sections` 最接近材料結構的；在 journal 記一行「選 X，因為 …」。
   內部 html 沒有更專門的就用 `general-report`（任何材料都能用，區塊可省略）；週報／決策整理用 `internal-report`。
   pptx 主題兩條路（make_pptx.py 和 reporter-pptx skill）共用。caller 給了自己的 .pptx/.potx 模板就用 caller 的，不用 catalog。
4. 沒有符合的，或要大改才能用（拿掉一半以上的 sections、加新的區塊型態）：照 `evolve-templates` 開草稿模板。
   小調整（改標題文字、少放一個 KPI）不算新模板，直接做。
5. result 裡寫明用了哪個模板和版本。
