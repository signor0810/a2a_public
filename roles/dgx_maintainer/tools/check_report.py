#!/usr/bin/env python3
"""Check a maintenance report: every row is complete, and every state-changing advice asks for approval.

    python check_report.py <report.md | work dir>      exit 0 = ok, 1 = problems (printed)

The report needs a table with the columns 項目｜目前｜可用｜相容？｜建議｜證據指令. A 建議 that changes the host or
the desktop (update, restart, install, delete, config change...) must say 需人同意, and then the report needs a
section `## 需要同意的變更` giving 指令, 影響 and 回退.
"""
import re
import sys
from pathlib import Path

COLUMNS = ["項目", "目前", "可用", "相容", "建議", "證據指令"]
CHANGE = re.compile(r"更新|升級|降級|重啟|重開|重新啟動|關機|停止|停掉|安裝|移除|刪除|清除|清理|修改|改設定|切換|換版|回退|套用|"
                    r"\b(update|upgrade|downgrade|restart|reboot|shutdown|stop|kill|install|remove|delete|prune|rm|pull|checkout)\b", re.I)
NEGATED = re.compile(r"(不需要|不需|不用|不必|不建議|不要|暫不|先不|勿)\s*(再)?\s*(" + CHANGE.pattern + r")", re.I)
APPROVAL = "需人同意"


def cells(line):
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line.strip())[1:-1]]


def check(text):
    out, rows, header, changing = [], 0, None, False
    for n, line in enumerate(text.splitlines(), 1):
        if not line.lstrip().startswith("|"):
            header = None
            continue
        row = cells(line)
        if header is None:
            names = [next((c for c in COLUMNS if x.startswith(c)), None) for x in row]
            header = names if set(COLUMNS) <= set(names) else False
            continue
        if header is False or all(re.fullmatch(r":?-+:?", c) for c in row):
            continue
        rows += 1
        if len(row) != len(header):
            out.append(f"第 {n} 行：欄數和表頭不一樣（儲存格裡的 | 要寫成 \\|）")
            continue
        value = dict(zip(header, row))
        empty = [c for c in COLUMNS if not value.get(c) or value[c] in ("-", "—")]
        if empty:
            out.append(f"第 {n} 行缺欄位：{'、'.join(empty)}（查不到就寫「未知」和原因）")
        advice = value.get("建議", "")
        if APPROVAL in advice:
            changing = True
        elif CHANGE.search(NEGATED.sub(" ", advice)):
            out.append(f"第 {n} 行的建議會改變狀態，沒有標「{APPROVAL}」：{advice[:60]}")
    if not rows:
        out.append("找不到欄位為 " + "｜".join(COLUMNS) + " 的表格")
    if changing:
        m = re.search(r"^## 需要同意的變更[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
        missing = [w for w in ("指令", "影響", "回退") if not m or w not in m.group(1)]
        if missing:
            out.append(f"有需人同意的建議，但「## 需要同意的變更」一節缺：{'、'.join(missing)}")
    return out


def main(argv):
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    if len(argv) != 1:
        print(__doc__)
        return 2
    path = Path(argv[0])
    if path.is_dir():
        path = path / "report.md"
    if not path.is_file():
        print(f"找不到 {path}")
        return 1
    problems = check(path.read_text(encoding="utf-8-sig"))
    for p in problems:
        print(p)
    print("ok" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
