#!/usr/bin/env python3
"""Check a researcher result.md: every claim has a source, guesses have a confidence, every question is answered or 未解.

    python check_summary.py <result.md | run dir>      exit 0 = ok, 1 = problems (printed)
"""
import re
import sys
from pathlib import Path

SECTIONS = ("結論", "問題與答案", "事實", "推測", "未解")
SOURCE = re.compile(r"https?://[^\s)）]+|[^\s:()（）`]+\.[A-Za-z0-9_]+:\d+")
ITEM = re.compile(r"^(?:[-*]|\d+[.)])\s+")
CONFIDENCE = re.compile(r"信心\s*[:：]?\s*(low|med|high)", re.I)


def sections(text):
    """{section key: [list items]}, plus lines of a section that are not list items."""
    found, loose, key, fenced = {}, {}, None, False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue
        if line.startswith("## "):
            key = next((s for s in SECTIONS if line[3:].strip().startswith(s)), None)
            if key:
                found.setdefault(key, [])
            continue
        if key is None or not line.strip() or line.startswith("###"):
            continue
        if ITEM.match(line):
            found[key].append(ITEM.sub("", line).strip())
        elif line[:1].isspace() and found[key]:
            found[key][-1] += " " + line.strip()          # continuation or nested item
        elif line.strip() not in ("無", "無。"):
            loose.setdefault(key, []).append(line.strip())
    return found, loose


def check(text):
    found, loose = sections(text)
    out = [f"缺章節：## {s}" for s in SECTIONS if s not in found]
    for key in ("結論", "問題與答案", "事實"):
        out += [f"{key}：這一行不是清單項目，無法檢查出處：{x[:60]}" for x in loose.get(key, [])]
    questions = {}
    for item in found.get("問題與答案", []):
        m = re.match(r"\*{0,2}(Q\d+)", item)
        if not m:
            out.append(f"問題與答案：項目要以 Q<n> 開頭：{item[:60]}")
            continue
        questions[m.group(1)] = item
        if "未解" not in item and not SOURCE.search(item):
            out.append(f"{m.group(1)}：沒有出處，也沒標「未解」")
    if "問題與答案" in found and not questions:
        out.append("問題與答案：至少要有一個 Q<n>")
    for item in found.get("事實", []):
        if not SOURCE.search(item):
            out.append(f"事實沒有出處：{item[:60]}")
    for item in found.get("推測", []):
        if item.rstrip("。") != "無" and not CONFIDENCE.search(item):
            out.append(f"推測沒有信心等級（low/med/high）：{item[:60]}")
    for item in found.get("結論", []):
        refs = re.findall(r"Q\d+", item)
        unknown = [r for r in refs if r not in questions]
        if unknown:
            out.append(f"結論引用了不存在的問題 {', '.join(unknown)}")
        if not refs and not SOURCE.search(item) and not re.search(r"\bF\d+", item):
            out.append(f"結論沒有出處，也沒指到 Q<n>/F<n>：{item[:60]}")
    open_text = " ".join(found.get("未解", []))
    for q, item in questions.items():
        if "未解" in item and q not in open_text:
            out.append(f"{q} 標了未解，但「未解問題」沒有列出")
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
        path = path / "result.md"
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
