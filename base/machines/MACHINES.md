# 各台電腦的設定紀錄

每台電腦的設定可以不同。這裡記錄每台的設定，方便對照和同步；參數說明見 [../MACHINE_SETUP.md](../MACHINE_SETUP.md)。

## 大方向：三層設定，下面蓋過上面

| 層 | 在哪裡 | 放什麼 |
|---|---|---|
| 1. 引擎預設 | 程式裡，執行時依家目錄推算 | 什麼都不設也能跑的值 |
| 2. 共用設定 | `base/a2a.config.yaml` | 每台都一樣的值 |
| 3. 本機設定 | 那台電腦上、repo 外的 `config.yaml` | 只有那台不同的值，主要是路徑 |

引擎**不會**自動讀這個資料夾。這裡的檔案要複製到那台電腦的本機設定位置才有作用。

## 三個環境

| 環境 | 紀錄 | 本機設定的位置 | 使用的 agent |
|---|---|---|---|
| 外部 Windows | [windows.yaml](windows.yaml) | `D:/AppData_Moved/.config/a2a/config.yaml`，由環境變數 `A2A_LOCAL_CONFIG` 指定 | Claude、agy |
| DGX（Linux） | [dgx.yaml](dgx.yaml) | `~/.config/a2a/config.yaml`（預設位置，不用設環境變數） | Claude、agy、OpenCode |
| 公司內部 | 不記在這裡，只留在內部的 repo | 內部自己決定，預設是 `~/.config/a2a/config.yaml` | 內部自己決定 |

**外部 Windows 的規則：產生的資料一律放 D 槽，不放 C 槽。** 引擎預設會寫到家目錄（C 槽），所以 `A2A_LOCAL_CONFIG`、`workspace_fallback`、`agent_home` 三個都要設。

## 同步方向

```text
外部 Windows ⇄ GitHub ⇄ DGX
                  │
                  ▼  只進不出（差異報告除外）
              公司內部
```

- Windows 和 DGX 透過 GitHub 同步。誰改什麼、什麼時候能進 `main`，見 [AGENTS.md](../../AGENTS.md) §8。
- 公司內部只從 GitHub 拉更新，程式、設定、路徑和錯誤訊息都不傳出來。唯一的例外是 `base/` 的差異報告：只用文字說明，由人看過、確認公司允許後帶出來，原文不放進這個 repo。
- 內部的本機設定在 repo 外，所以拉更新不會蓋掉它。內部要留紀錄，就在內部的 repo 新增 `base/machines/internal.yaml`；外部不會建立同名的檔案，不會衝突。

## 改設定的步驟

1. 改這裡的紀錄檔，commit、push。
2. 在那台電腦 `git pull`，把檔案複製到本機設定的位置。
3. 跑 `a2a doctor`：`local_config.file` 要是那個位置，`problems` 要是空的。

在 repo 根目錄執行：

```bash
# DGX
mkdir -p ~/.config/a2a && cp base/machines/dgx.yaml ~/.config/a2a/config.yaml
```

```powershell
# Windows；第二行只要做一次，做完重開 Herdr
Copy-Item base/machines/windows.yaml D:/AppData_Moved/.config/a2a/config.yaml
[Environment]::SetEnvironmentVariable('A2A_LOCAL_CONFIG', 'D:\AppData_Moved\.config\a2a\config.yaml', 'User')
```

複製會蓋掉本機檔案。如果直接改過本機檔案，先把改動搬回這裡。

## 什麼不能寫進來

這個 repo 是公開的。路徑和模型名稱可以寫；下面這些不行：

- 密碼、API key、token，以及 `agent_home` 裡的任何檔案
- IP、內部網址、帳號名稱（家目錄用 `~/`）
- 公司內部的任何設定
