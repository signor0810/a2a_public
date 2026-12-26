# DEV — dgx_maintainer

> 開發用：不進 run、不影響 role sha。用 `a2a dev dgx_maintainer` 開發；改版照 [ROLE_EVOLUTION_SOP](../_sop/ROLE_EVOLUTION_SOP.md)。

## 這個角色怎麼理解
主機是別人也在用的機器，所以預設唯讀：能看、能比、能寫步驟，不能動。
「唯讀」靠兩件事：健康檢查的指令寫死在程式裡（沒有傳指令的參數），以及改狀態的建議一定要標 `需人同意`。
它不是沙箱：agent 仍有 shell，限制寫在 `ROLE.md`。

## 已有的功能

| 功能 | 說明 | 版本 |
|---|---|---|
| 唯讀健康檢查 | 主機（ssh）與桌機版本，輸出 JSON；連不上回報不重試 | v1 |
| 更新評估 | 「目前／可用／相容？／建議／證據指令」表 | v1 |
| 當機處理步驟 | 分辨狀況、唯讀收集、寫現場步驟 | v1 |

## 怎麼測試

```bash
python roles/dgx_maintainer/tools/dgx_health.py --sample roles/dgx_maintainer/tools/sample_health.json
python roles/dgx_maintainer/tools/dgx_health.py --host x --checks rm      # 要拒絕（exit 2）
python roles/dgx_maintainer/tools/check_report.py <report.md>
a2a doctor --role dgx_maintainer --fallbacks
```

回歸案例在 `evals/cases/`：只用離線樣本的更新評估。

## 維護注意
- 序號、UUID 這類硬體識別碼在寫出前遮掉（`SERIAL`）。
- 加檢查項目只能加**只讀**的指令；指令裡不放路徑、帳號、金鑰。
- `check_report.py` 用關鍵字判斷「會改狀態」，可能漏掉換句話說的建議，review 時仍要讀一遍建議欄。
- 這個角色的真實 run 含主機資訊：不要 `--save-eval`，eval 只用離線樣本的 run。
