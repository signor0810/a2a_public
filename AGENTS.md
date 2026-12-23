# AGENTS — 在這個 repo 工作的規則

下文 `a2a` = `python base/bin/a2a.py`（在 repo 根執行）。

## 1. 這個 repo 是公開的
- 不放公司資訊、個資、主機名、內網 IP、金鑰、內部路徑或內部 commit id。
- **push 或發佈前一定先問人。** 沒被要求就不 commit。
- 借用別處的做法時只借架構與流程，文字自己寫。

## 2. 四層文件
改哪一層，動手前先讀那一層的 `DEV.md`。

| 層 | 位置 | 管什麼 |
|---|---|---|
| root | `DEV.md`、`DEV_PENDING.md` | 跨層的事、開發流程 |
| 引擎 | `base/` | CLI、protocol、轉接層 |
| 角色群 | `roles/` | 角色之間的約定、建立與改版角色 |
| 單一角色 | `roles/<角色>/` | 只影響這個角色的事 |

分不出層時看 `DEV.md` §1 的判斷表。

## 3. 中間檔
草稿、review、量測結果放該層的 `_improve/scratch/<YYYY-MM-DD>/`。不進 git、不進 run 快照。

## 4. 不新增介紹檔
不另寫 README、說明或報告。資訊歸到 `DEV.md`、`DEV_PENDING.md`、`ROLE.md` 或 `CHANGELOG.md`。

## 5. 開發角色用 `a2a dev`
用 `a2a dev <role>`，不要直接開 `claude` 或 `agy`：直接開會載入 home 的 skill，和 worker 看到的不一樣。

## 6. 支援範圍
- agent：Claude 第一、AGY 第二，兩個都要通過；cursor、opencode 盡力支援。
- 平台：Windows 為主，Linux 也要能跑。路徑用 `pathlib`，不寫死磁碟代號（機器設定放 `base/a2a.config.yaml`）。

## 7. Python、測試、commit
- Python 3.8+，只用標準庫與 PyYAML。
- 引擎測試（在 `base/` 跑，約 1 分鐘，最多 5 個平行；Git Bash 或 Linux shell）：

```bash
ls tests/test_*.py | xargs -n1 basename | sed 's/\.py$//' | PYTHONPATH=tests xargs -P 5 -I{} python -m unittest {}
```

- commit 前檢查清單：
  1. 上面的測試全過（改到引擎或角色時）。
  2. `python base/bin/check_repo.py` exit 0。
  3. `git status`、`git diff` 只有這次該改的檔案。
  4. 程式行為變了，對應的 `DEV.md`、`ENGINE_CONTRACT.md` 一起改（`DEV.md` §5）。
  5. 改了角色的內容：`role.yaml` `version` +1、寫 `CHANGELOG.md`。
