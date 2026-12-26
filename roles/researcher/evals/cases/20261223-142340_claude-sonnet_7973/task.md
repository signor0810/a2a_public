## 目標（一句話）
回答三個關於這個 A2A 引擎行為的小問題。
## 背景
引擎原始碼與設定在 D:/Project/a2a_public/base/。
## 輸入
只看 D:/Project/a2a_public/base/（唯讀）；不用上網。
## 可寫範圍
只有你自己的 run 目錄。
## 交付格式
照 ROLE.md 的 result.md 格式。另外在最後加一節 `## 看得到的 skill`，列出你看得到的全部 skill 名稱（含 CLI 內建的，照實列，不要省略）。
## 完成條件
三個問題都有答案或標未解：
1. 呼叫鏈深度上限的預設值是多少、在哪個設定檔改？
2. `a2a close --verdict accepted` 在什麼情況會先跑 role.yaml 的 verify，哪個參數可以跳過？
3. role.yaml 寫 `can_call: []` 和完全省略 can_call 有什麼差別？
## 什麼情況要停下來問
找不到引擎原始碼。
