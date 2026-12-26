# CHANGELOG

## v2 (2026-12-26)
- `role.yaml`：拿掉寫死的 `workspace`，改用每台電腦本機設定的 `workspace_fallback`。

## v1 (2026-12-23)
- 由既有角色轉換成現在的角色格式（以 `a2a new-role` 建骨架）。
- 原本的派工對象已下架：`can_call: []`，需要量測改成在 `work/` 跑唯讀小實驗或列為未解。
- skill 改名 `rs-cite-sources`；新增 `tools/check_summary.py` 並接到 `verify:`。
