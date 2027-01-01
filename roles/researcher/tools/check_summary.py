#!/usr/bin/env python3
"""Check a researcher result.md: every claim has a source, guesses have a confidence, every question is answered or 未解,
the largest value says where it is and how much was read, and text replaced after feedback is gone everywhere.

    python check_summary.py <result.md | run dir>      exit 0 = ok, 1 = problems (printed)
"""
import re
import sys
from pathlib import Path

SECTIONS = ("結論", "問題與答案", "最大值", "事實", "推測", "未解")     # always required
REVISION = "修訂"                                                    # required once there was feedback
SOURCE = re.compile(r"https?://[^\s)）]+|[^\s:()（）`]+\.[A-Za-z0-9_]+:\d+")
ITEM = re.compile(r"^(?:[-*]|\d+[.)])\s+")
CONFIDENCE = re.compile(r"信心\s*[:：]?\s*(low|med|high)", re.I)
NOT_APPLICABLE = re.compile(r"不適用\s*(?:—+|-+|[:：])\s*\S")
PLACE = re.compile(r"(?:表|圖|附錄|Table|Fig(?:ure|\.)?|Appendix)\s*[A-Z0-9一二三四五六七八九十]|§\s*\S|\.[A-Za-z0-9_]+:\d+", re.I)
COVERAGE = re.compile(r"已查\s*[:：]\s*表\s*(\d+)\s*/\s*(\d+)\s*[，,、]\s*附錄\s*(\d+)\s*/\s*(\d+)")
CHANGE = re.compile(r"「(.+?)」\s*(?:→|->)\s*「(.+?)」")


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
            key = next((s for s in (*SECTIONS, REVISION) if line[3:].strip().startswith(s)), None)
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


def squeeze(text):
    return re.sub(r"\s+", "", text)


def check_largest(found, loose):
    """The caller sees where the largest value is and how many tables and appendices were read, not just a number."""
    if "最大值" not in found:
        return []                                         # reported as a missing section
    items, rest = found["最大值"], " ".join(loose.get("最大值", []))
    if not items:
        if not NOT_APPLICABLE.search(rest):
            return ["最大值：寫 M<n> 項目；任務沒問大小、上限、規模就寫「不適用——<理由>」"]
        claims = [x for k in ("結論", "問題與答案") for x in found.get(k, []) if re.search("最大|規模", x)]
        return [f"最大值寫「不適用」，但這一項在講最大或規模：{x[:60]}" for x in claims]
    out = []
    for item in items:
        m = re.match(r"\*{0,2}(M\d+)", item)
        if not m:
            out.append(f"最大值：項目要以 M<n> 開頭：{item[:60]}")
            continue
        name, claim = m.group(1), item.split("已查：")[0].split("已查:")[0]
        if not SOURCE.search(claim):
            out.append(f"{name}：沒有出處")
        if "未提供" not in claim and not PLACE.search(re.sub(r"https?://[^\s)）]+", "", claim)):
            out.append(f"{name}：沒寫最大值在哪個表、圖、附錄或章節")
        c = COVERAGE.search(item)
        if not c:
            out.append(f"{name}：沒寫「已查：表 <看過>/<全部>，附錄 <看過>/<全部>」")
            continue
        tables, all_tables, apps, all_apps = map(int, c.groups())
        if tables > all_tables or apps > all_apps:
            out.append(f"{name}：已查的數量比全部還多")
        elif (tables < all_tables or apps < all_apps) and "已查範圍內" not in claim:
            out.append(f"{name}：表或附錄沒看完，要看完，或寫「已查範圍內最大」")
    return out


def check_revision(text, found, feedback):
    """After feedback, each replaced text is listed as 「舊」→「新」 and must be gone from the rest of the file."""
    m = re.match(r"\s*---\s*\n(.*?)\n---", text, re.S)
    n = re.search(r"^revision:\s*(\d+)", m.group(1), re.M) if m else None
    revision = int(n.group(1)) if n else 0
    out = []
    if feedback and not revision:
        out.append("這個 run 收過 feedback，但 front matter 的 revision 還是 0")
    if not feedback and not revision and REVISION not in found:
        return out
    items = found.get(REVISION, [])
    if not items:
        return out + [f"退件後要有「## {REVISION}」：每個改掉的說法一項「舊」→「新」；只有新增就寫「新增：<內容>」"]
    changes = []
    for item in items:
        pairs = CHANGE.findall(item)
        changes += pairs
        if not pairs and not re.match(r"新增\s*[:：]\s*\S", item):
            out.append(f"{REVISION}：要寫「舊」→「新」或「新增：<內容>」：{item[:60]}")
    keep, skip = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            skip = line[3:].strip().startswith(REVISION)
        if not skip:
            keep.append(line)
    body = squeeze("\n".join(keep))
    for new in sorted({squeeze(new) for _, new in changes}, key=len, reverse=True):
        body = body.replace(new, "\0")                    # the new text may contain the old one
    for old, _ in changes:
        o = squeeze(old)
        # "1,000" is not a leftover inside "11,000" or "1,000,000"
        rx = (r"(?<![\d.,])" if o[0].isdigit() else "") + re.escape(o) + (r"(?![.,]?\d)" if o[-1].isdigit() else "")
        if re.search(rx, body):
            out.append(f"{REVISION}：舊的說法還留在別處（附錄、表格也要改）：「{old[:60]}」")
    return out


def check(text, feedback=False):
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
    return out + check_largest(found, loose) + check_revision(text, found, feedback)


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
    run = path.resolve().parent
    run = run.parent if run.name == "work" else run
    problems = check(path.read_text(encoding="utf-8-sig"), feedback=any(run.glob("msgs/*-feedback.md")))
    for p in problems:
        print(p)
    print("ok" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
