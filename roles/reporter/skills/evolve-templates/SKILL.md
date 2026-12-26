---
name: evolve-templates
description: reporter 的模板怎麼長出來、怎麼改版：run 中做草稿並使用，交 result 時附提案，由人 review 後晉升進角色包。
---

# 模板演進

角色包在 run 中是唯讀的，所以模板的改變一律走「草稿 → 提案 → 人晉升」。

## 什麼時候做
- 沒有符合的模板（pick-template 第 4 步）。
- 用現有模板時發現固定會遇到的問題（例如每次都要手動加同一種區塊）。

## 怎麼做
1. 草稿放在 `work/templates_draft/<name>/`：
   - html：`<name>.html`（從最接近的模板複製再改，保留 CSS 變數和明暗主題）
   - pptx：`<name>.json`（主題）；需要新 layout 時寫 `layout_proposal.md` 描述，不要改工具
   - `catalog_entry.yaml`：照 catalog.yaml 的欄位寫一筆（version 1 或原版 +1，history 寫一行）
2. 這次 run 直接用草稿做成品，證明它可用。
3. 在 `work/template_proposals.md` 寫：
   - 改了什麼、為什麼（引用這次任務的需求）
   - 適用情境（use_when）、和現有模板的差別
   - 若是改版：舊版哪裡不夠
4. result 裡列出草稿路徑。

## 人怎麼晉升（給 Master / 人看的）
把草稿複製進角色包 `skills/pick-template/templates/`，catalog.yaml 加或改那一筆，`role.yaml` version +1，CHANGELOG 記一行，`git commit`。
被否決的提案也記在 LESSONS.md，避免下次又提一樣的。
