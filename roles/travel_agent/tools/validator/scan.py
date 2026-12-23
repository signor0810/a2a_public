from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .models import Claim, Finding, Severity, Verdict

RE_TIME = re.compile(r'\b(?P<h>\d{1,2}):(?P<m>\d{2})\b')
RE_HOURS_RANGE = re.compile(r'(?P<h1>\d{1,2}):(?P<m1>\d{2})\s*[–\-~]\s*(?P<h2>\d{1,2}):(?P<m2>\d{2})')
RE_TRAIN = re.compile(r'(?:車次|班次)\s*(?P<no1>\d{3,4})|(?P<no2>\d{3,4})\s*次')
# 台灣電話：03-366-4066、02-2515-0583、0981-050-168、06-2006302、+886-6-2006302
# （2026-10-04 修正：原式 0\d{1,2}-?\d{6,8} 抓不到最常見的兩段連字號寫法）
RE_PHONE = re.compile(r'(?<![\d-])(?:0\d{1,3}-\d{3,4}-?\d{3,4}|0\d{9}|\+886[\d-]{8,})(?![\d-])')
RE_ADDR = re.compile(r'[縣市].{0,20}?[路街道].{0,10}?\d+號')
RE_PRICE = re.compile(r'NT\$\s*(?P<amt1>\d+)|(?P<amt2>\d+)\s*元')

# 網址內的數字不是事實（文章編號會被誤認成電話、時刻）
RE_URL = re.compile(r'https?://[^\s)>\]]+')

# 行首時段：行程自己的排程（容許表格前導 | 與粗體 **）
RE_LEADING_SLOT = re.compile(
    r'^\s*(?:\|\s*)?(?:\*\*)?\s*(?P<slot>\d{1,2}:\d{2}(?:\s*[–\-~]\s*\d{1,2}:\d{2})?)')
# 🔴 含這些字眼的行不享有任何豁免：班次時刻是外部事實，就算寫在時段欄也一樣（班次教訓）
RE_TRANSIT = re.compile(
    r'發車|班次|車次|\d{3,4}\s*次|高鐵|台鐵|臺鐵|捷運|公車|客運|航班|班機|區間車|自強|莒光|'
    r'普悠瑪|太魯閣|火車|列車|首班|末班|班車|搭乘')


def _norm_time(h: str | int, m: str | int) -> str:
    return f"{int(h):02d}:{int(m):02d}"


def _range_key(text: str) -> tuple[str, str] | None:
    m = RE_HOURS_RANGE.search(text)
    if not m:
        return None
    return (_norm_time(m.group('h1'), m.group('m1')), _norm_time(m.group('h2'), m.group('m2')))


def scan_undeclared_facts(
    body_lines: list[tuple[int, str]],
    line_to_claims: dict[int, list[Claim]],
    *,
    constraint_ranges: tuple[tuple[str, str], ...] = (),
) -> list[Finding]:
    """掃描正文中的未申報具體事實（排除 frontmatter、claim 行、程式碼區塊）。

    2026-10-04 起區分「行程自己的時刻」與「外部事實」，以下不算未申報：
      1. 非交通行的行首時段（行程表的時間欄）
      2. 非交通行中，引用到行程時段的時刻（「17:00 前入座」）
      3. 與全文任一 hours claim 的 open–close 相同的時段（重複提及已申報的營業時間）
      4. 與成員約束相同的時段（例：午睡 13:00–15:00，來自 members/）
    含交通字眼的行（RE_TRANSIT）一律不豁免。
    """
    findings: list[Finding] = []
    seen: set[tuple[int, str]] = set()

    # 第一輪：收集全文的行程時段與已申報營業區間
    slot_times: set[str] = set()
    slot_ranges: set[tuple[str, str]] = set()
    for _, line_str in body_lines:
        lm = RE_LEADING_SLOT.match(line_str)
        if lm and not RE_TRANSIT.search(line_str):
            for tm in RE_TIME.finditer(lm.group('slot')):
                slot_times.add(_norm_time(tm.group('h'), tm.group('m')))
            rk = _range_key(lm.group('slot'))
            if rk:
                slot_ranges.add(rk)
    declared_ranges: set[tuple[str, str]] = set(constraint_ranges)
    for claims_on_line in line_to_claims.values():
        for c in claims_on_line:
            if c.type == "hours" and "open" in c.args and "close" in c.args:
                op, cl = RE_TIME.search(c.args["open"]), RE_TIME.search(c.args["close"])
                if op and cl:
                    declared_ranges.add((_norm_time(op.group('h'), op.group('m')),
                                         _norm_time(cl.group('h'), cl.group('m'))))

    for line_num, line_str in body_lines:
        stripped = line_str.strip()
        # 跳過 claim 行本身與空白行
        if not stripped or stripped.startswith("<!--"):
            continue

        # 網址換成等長空白：保留字元位置（豁免區間用的是位置），但數字不再被掃到
        line_str = RE_URL.sub(lambda m: " " * len(m.group(0)), line_str)
        is_transit = bool(RE_TRANSIT.search(line_str))
        exempt_spans: list[tuple[int, int]] = []
        if not is_transit:
            lm = RE_LEADING_SLOT.match(line_str)
            if lm:
                exempt_spans.append(lm.span('slot'))
            for hr in RE_HOURS_RANGE.finditer(line_str):
                rk = (_norm_time(hr.group('h1'), hr.group('m1')), _norm_time(hr.group('h2'), hr.group('m2')))
                if rk in declared_ranges or rk in slot_ranges:
                    exempt_spans.append(hr.span())

        def _exempt(span: tuple[int, int]) -> bool:
            return any(a <= span[0] and span[1] <= b for a, b in exempt_spans)

        claims = line_to_claims.get(line_num, [])

        # 收集該行所有 claim 的 values
        claim_values = set()
        time_values = set()
        open_close_ranges: list[tuple[str, str]] = []

        for c in claims:
            for k, v in c.args.items():
                claim_values.add(v)
                # 收集時間值
                tm = RE_TIME.search(v)
                if tm:
                    norm_t = _norm_time(tm.group('h'), tm.group('m'))
                    time_values.add(norm_t)
            if c.type == "hours" and "open" in c.args and "close" in c.args:
                op = RE_TIME.search(c.args["open"])
                cl = RE_TIME.search(c.args["close"])
                if op and cl:
                    open_close_ranges.append((_norm_time(op.group('h'), op.group('m')),
                                             _norm_time(cl.group('h'), cl.group('m'))))

        # 1. 掃描車次
        for tm in RE_TRAIN.finditer(line_str):
            train_no = tm.group('no1') or tm.group('no2')
            declared = False
            for c in claims:
                if c.args.get("no") == train_no or train_no in c.args.values():
                    declared = True
                    break
            if not declared:
                token = tm.group(0).strip()
                if (line_num, token) not in seen:
                    seen.add((line_num, token))
                    findings.append(
                        Finding(
                            line=line_num,
                            check="undeclared",
                            severity=Severity.FATAL,
                            verdict=Verdict.UNVERIFIED,
                            asserted=token,
                            reason="undeclared",
                            message=f"未申報車次: {token}，建議加上 claim:train / stops",
                        )
                    )

        # 2. 掃描營業時段
        for hr_m in RE_HOURS_RANGE.finditer(line_str):
            if _exempt(hr_m.span()):
                continue
            t1 = _norm_time(hr_m.group('h1'), hr_m.group('m1'))
            t2 = _norm_time(hr_m.group('h2'), hr_m.group('m2'))
            declared = (t1, t2) in open_close_ranges or any(
                t1 in v and t2 in v for v in claim_values
            )
            if not declared:
                token = hr_m.group(0).strip()
                if (line_num, token) not in seen:
                    seen.add((line_num, token))
                    findings.append(
                        Finding(
                            line=line_num,
                            check="undeclared",
                            severity=Severity.MAJOR,
                            verdict=Verdict.UNVERIFIED,
                            asserted=token,
                            reason="undeclared",
                            message=f"未申報營業時段: {token}，建議加上 claim:hours",
                        )
                    )

        # 3. 掃描單一時刻
        for tm in RE_TIME.finditer(line_str):
            norm_t = _norm_time(tm.group('h'), tm.group('m'))
            if _exempt(tm.span()) or (not is_transit and norm_t in slot_times):
                continue
            # 檢查是否已在 claim 的時間值中
            declared = norm_t in time_values or any(norm_t in v for v in claim_values)
            if not declared:
                # 檢查是否在某個 hours 範圍內
                for op, cl in open_close_ranges:
                    if op <= norm_t <= cl:
                        declared = True
                        break
            if not declared:
                token = tm.group(0).strip()
                if (line_num, norm_t) not in seen:
                    seen.add((line_num, norm_t))
                    findings.append(
                        Finding(
                            line=line_num,
                            check="undeclared",
                            severity=Severity.FATAL,
                            verdict=Verdict.UNVERIFIED,
                            asserted=token,
                            reason="undeclared",
                            message=f"未申報時刻: {token}，建議加上 claim:train / hours",
                        )
                    )

        # 4. 掃描金額
        for pm in RE_PRICE.finditer(line_str):
            amt = pm.group('amt1') or pm.group('amt2')
            declared = any(c.args.get("amount") == amt or amt in c.args.values() for c in claims)
            if not declared:
                token = pm.group(0).strip()
                if (line_num, token) not in seen:
                    seen.add((line_num, token))
                    findings.append(
                        Finding(
                            line=line_num,
                            check="undeclared",
                            severity=Severity.MAJOR,
                            verdict=Verdict.UNVERIFIED,
                            asserted=token,
                            reason="undeclared",
                            message=f"未申報金額: {token}，建議加上 claim:price",
                        )
                    )

        # 5. 掃描電話
        for ph in RE_PHONE.finditer(line_str):
            raw_phone = ph.group(0).strip()
            digits = re.sub(r'\D', '', raw_phone)
            declared = any(digits in re.sub(r'\D', '', v) for v in claim_values if v)
            if not declared:
                if (line_num, raw_phone) not in seen:
                    seen.add((line_num, raw_phone))
                    findings.append(
                        Finding(
                            line=line_num,
                            check="undeclared",
                            severity=Severity.MAJOR,
                            verdict=Verdict.UNVERIFIED,
                            asserted=raw_phone,
                            reason="undeclared",
                            message=f"未申報電話: {raw_phone}，建議加上 claim:place",
                        )
                    )

        # 6. 掃描地址
        for am in RE_ADDR.finditer(line_str):
            raw_addr = am.group(0).strip()
            declared = any(raw_addr in v or v in raw_addr for v in claim_values if v)
            if not declared:
                if (line_num, raw_addr) not in seen:
                    seen.add((line_num, raw_addr))
                    findings.append(
                        Finding(
                            line=line_num,
                            check="undeclared",
                            severity=Severity.MAJOR,
                            verdict=Verdict.UNVERIFIED,
                            asserted=raw_addr,
                            reason="undeclared",
                            message=f"未申報地址: {raw_addr}，建議加上 claim:place",
                        )
                    )

    return findings
