# a2a_public — Herdr 上的 Agent-to-Agent 引擎與角色

讓一個 agent 在 [Herdr](https://herdr.dev) pane 裡派工給另一個 agent：每次派工是一個有紀錄、可驗收的 run；角色是可以版本控管、持續改進的資料夾。

| 資料夾 | 內容 |
|---|---|
| `base/` | 引擎（`bin/a2a.py`）與 worker 共同規範 |
| `roles/` | 角色包（清單見 [roles/DEV.md](roles/DEV.md)）；`intern` 是基礎角色也是新角色的起點 |
| `docs/` | [架構](docs/ARCHITECTURE_v3.html)、[角色](docs/ARCHITECTURE_v3_roles.html)、[Linux 安裝](docs/INSTALL_company_linux.html) |
| `role_draft/` | 歷史草稿，不更新 |

## 安裝

需要：Herdr、Python 3.9+、PyYAML、git，以及至少一個已登入的 agent CLI（claude 或 agy）。

```bash
git clone <這個 repo> ~/a2a && cd ~/a2a
pip install pyyaml
python base/bin/a2a.py doctor     # 檢查環境；依提示改本機設定檔
python base/bin/a2a.py roles      # 列出角色，不應出現 MISSING
```

`base/registry.yaml` 用相對路徑，換機器不用改。每台電腦不同的路徑寫在 `~/.config/a2a/config.yaml`，不進 git，見 [base/MACHINE_SETUP.md](base/MACHINE_SETUP.md)。

## 三條最常用的指令

在 Herdr pane 裡執行（`a2a` = `python base/bin/a2a.py`）：

```bash
a2a call intern --text "把這個資料夾的檔案整理成清單"    # 派工
a2a inbox                                               # 看回覆
a2a close <run_id> --verdict accepted                   # 驗收並收掉
```

## 公司內部副本

GitHub 上的 `main` 是上游，公司內的 Git 主機（例如 GitLab）放副本；公司內的修改不回傳。

```bash
git clone https://github.com/signor0810/a2a_public.git a2a && cd a2a
git remote rename origin github
git remote add origin <公司內專案 URL>
git push -u origin main
# 之後更新：git pull github main && git push origin main
```

避免合併衝突：引擎要改就在上游改；公司自己的角色用不重複的名字放在 `roles/`，只在公司用的登記寫在 `base/registry.local.yaml`。

## 開發

- 開發流程：[DEV.md](DEV.md)
- 建立角色：[roles/_sop/create_role_guide.md](roles/_sop/create_role_guide.md)
- 改進角色：[roles/_sop/ROLE_EVOLUTION_SOP.md](roles/_sop/ROLE_EVOLUTION_SOP.md)
