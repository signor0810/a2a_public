# 外部來源的 skill（vendored）

| skill | 上游 | 版本 | 授權 | 拿了什麼 |
|---|---|---|---|---|
| `visual-explainer/` | https://github.com/nicobailon/visual-explainer `plugins/visual-explainer` | 0.16.0 @ 916b212 | MIT（`LICENSE`） | `SKILL.md`、`kit/`、`plan/`、`references/`、`templates/` |
| `reporter-pptx/` | https://github.com/anthropics/skills `skills/pptx` | c82f95b（2026-12-04） | 見 `reporter-pptx/LICENSE.txt` | 整個資料夾 |
| `write-html-report/reference/status-report-example.html` | https://github.com/anthropics/html-effectiveness `11-status-report.html` | 58c305b | MIT（`LICENSE-html-effectiveness`） | 單一檔案，當版面範例 |

## 本地修改（更新上游時要重做）
- `visual-explainer/SKILL.md`：front matter 的 `description` 改成 opt-in、加 `metadata.vendored_from`；正文前加「Reporter overrides」段。
  其餘原文不動。沒拿：`extension.ts`（Pi）、`mcp/`（要 npm 依賴）、`video/` 與 `references/video.md`、`pptx/` 匯出器、`commands/`。
- `reporter-pptx/SKILL.md`：資料夾和 `name` 從 `pptx` 改成 `reporter-pptx`，避免和 claude.ai 帳號同步的 `anthropic-skills:pptx` 撞名；`description` 前面加 reporter 路由說明、加 `metadata.vendored_from`；正文前加「Reporter overrides」段（第 5 點：轉圖、縮圖格、.ppt 轉換改用 `tools/render_pptx.py`，取代原文的 LibreOffice/Poppler 指令）。scripts 不動。

## 更新方式
1. clone 上游到暫存資料夾，比對 diff。
2. 覆蓋檔案後，把上面的本地修改重新套回（overrides 段落整段保留）。
3. 測試：visual-explainer 跑一次 `kit/render.mjs` → `tools/finalize_html.py` → `tools/check_html.py`；
   pptx 跑一次 `make_pptx.py` 產生的檔案過 `scripts/office/validate.py`。
4. 這份表格改版本號，`role.yaml` version +1，CHANGELOG 記一行。
