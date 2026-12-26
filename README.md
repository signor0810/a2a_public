# a2a_public — Herdr 上的 Agent-to-Agent 引擎、角色與角色草稿

一個 repo 放全部：

| 資料夾 | 內容 |
|---|---|
| `base/` | A2A 引擎（`bin/a2a.py`）、`BASE_AGENT.md`、`create_role_guide.md`、`ROLE_REVIEW.md`、架構與 Linux 安裝說明（`base/docs_v3/claude/`） |
| `roles/intern/` | 基礎角色，也是所有新角色的範本（已登記） |
| `roles/coach/` | 草稿（未登記） |
| `role_draft/` | PM 實驗框架的角色草稿與設計文件；從這裡依 `base/create_role_guide.md` 建角色 |

## 開始

- Linux（公司）：`base/docs_v3/claude/INSTALL_company_linux.html`
- 架構：`base/docs_v3/claude/ARCHITECTURE_v3.html`
- 引擎指令：`base/README.md`；intern 的 5 分鐘上手：`roles/intern/README.md`

```bash
git clone <這個 repo> ~/a2a && cd ~/a2a
pip install pyyaml
python base/bin/a2a.py roles        # intern 一行，沒有 MISSING / DIRTY
```

`base/registry.yaml` 用相對路徑（`../roles/intern`），換機器不用改；每台電腦不同的路徑寫在 `~/.config/a2a/config.yaml`，不進 git，見 `base/MACHINE_SETUP.md`。

## 新角色

```bash
a2a new-role <名稱>                 # 從 intern 建在 roles/<名稱>/，commit 進這個 repo，自動登記
```

然後照 `base/create_role_guide.md` 把 `role_draft/` 裡的草稿變成角色包。
引擎只看「角色自己資料夾」的 commit 與改動（版本 sha、執行中保護都按資料夾分開），所以多個角色放在同一個 repo 不會互相干擾。

## 公司內部（GitLab）

GitHub 和公司內的 GitLab 是兩個獨立的 repo，各自維護；公司內的修改不回傳。

```bash
git clone https://github.com/signor0810/a2a_public.git a2a && cd a2a
git remote rename origin github
git remote add origin <GitLab 專案 URL>
git push -u origin main
# 之後更新：git pull github main && git push origin main
```

兩邊都可以改 `base/`，程式碼不必相同；從 GitHub 拉更新時，有衝突就依公司內的版本需要取捨。公司自己的角色用不重複的名字放在 `roles/`，可以減少衝突。
