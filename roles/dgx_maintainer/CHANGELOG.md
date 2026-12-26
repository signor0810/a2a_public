# CHANGELOG

## v2 (2026-12-26)
- `role.yaml`：拿掉寫死的 `workspace`，改用每台電腦本機設定的 `workspace_fallback`。

## v1 (2026-12-23)
- 由既有的維護工作資料夾轉換成角色：只讀、不重開機、更新釘 release tag 等守則寫進 `ROLE.md`，
  更新檢查與當機處理整理成兩個 skill。主機名、路徑改成 vars。
- 新增 `tools/dgx_health.py`（固定清單的唯讀健康檢查、一次連線、離線樣本）。
- 新增 `tools/check_report.py` 並接到 `verify:`。
