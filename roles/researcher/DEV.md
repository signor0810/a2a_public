# DEV — researcher

> 開發用：不進 run、不影響 role sha。用 `a2a dev researcher` 開發；改版照 [ROLE_EVOLUTION_SOP](../_sop/ROLE_EVOLUTION_SOP.md)。

## 這個角色怎麼理解
只查、只回答。價值在「每句話都追得回去」，所以格式固定、由腳本檢查出處，而不是靠 agent 自律。
不派工、不改任何東西；做不到的題目列「未解」比硬答有用。

## 已有的功能

| 功能 | 說明 | 版本 |
|---|---|---|
| 背景研究摘要 | 問題清單 → 有出處的答案／未解；事實與推測分開 | v1 |
| 出處檢查 | `tools/check_summary.py`，接在 `verify:` | v1 |
| 唯讀小實驗 | 在 `work/` 跑，輸出當出處 | v1 |
| 找最新論文 | skill `rs-find-latest`；`tools/arxiv_find.py` 查 arXiv API 再搜近幾天論文的本文 | v3 |

## 怎麼測試

```bash
python roles/researcher/tools/check_summary.py <result.md>   # 缺出處的摘要要 exit 1
python roles/researcher/tools/arxiv_find.py --term "<詞>" --days 3 --sweep "abs:<上位詞>"   # 要連網
a2a doctor --role researcher --fallbacks
a2a call researcher --file <任務檔>                           # 挑答案已知的題目，例如問某個資料夾裡的行為
```

回歸案例在 `evals/cases/`（claude、agy 各一，問引擎行為的三個小問題；`task.md` 裡的引擎路徑是這個 repo 的位置）。

## 維護注意
- `check_summary.py` 只看格式上有沒有出處，不驗證出處的內容對不對；caller 仍要抽查。
- 改了 result 格式要同時改 `ROLE.md` 和這支工具。
