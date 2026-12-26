from __future__ import annotations

import re
from pathlib import Path
from typing import Any
import yaml

from .models import Claim, Event, Finding, Severity, Verdict

CLAIM_RE = re.compile(r'^\s*<!--\s*claim:(?P<type>[a-z_]+)\s+(?P<args>.*?)\s*-->\s*$')
ARG_RE = re.compile(r'(?P<k>\w+)=(?:"(?P<qv>[^"]*)"|(?P<uv>\S+))')
EVENT_RE = re.compile(r'^\s*(?:\|\s*)?(?P<h>\d{1,2}):(?P<m>\d{2})')
RANGE_RE = re.compile(r'(?P<h1>\d{1,2}):(?P<m1>\d{2})\s*[–\-~]\s*(?P<h2>\d{1,2}):(?P<m2>\d{2})')

DEFAULT_SEVERITY: dict[str, Severity] = {
    "train": Severity.FATAL,
    "stops": Severity.FATAL,
    "hours": Severity.FATAL,
    "place": Severity.FATAL,
    "rating": Severity.MAJOR,
    "drive": Severity.MAJOR,
    "walk": Severity.MAJOR,
    "price": Severity.MANUAL,
}

REQUIRED_ARGS: dict[str, set[str]] = {
    "train": {"no", "date"},
    "stops": {"no", "date", "must_stop"},
    "hours": {"name"},
    "place": {"name"},
    "rating": {"name"},
    "drive": {"from", "to", "mins"},
    "walk": {"from", "to", "mins"},
    "price": {"what", "amount"},
}


class ParsedPlan:
    def __init__(
        self,
        frontmatter: dict[str, Any],
        raw_lines: list[str],
        body_lines: list[tuple[int, str]],  # (1-based line_num, line_str)
        code_block_lines: set[int],
        claims: list[Claim],
        line_to_claims: dict[int, list[Claim]],
        events: list[Event],
    ):
        self.frontmatter = frontmatter
        self.raw_lines = raw_lines
        self.body_lines = body_lines
        self.code_block_lines = code_block_lines
        self.claims = claims
        self.line_to_claims = line_to_claims
        self.events = events


def parse_plan(plan_path: str | Path) -> ParsedPlan:
    """解析 plan.md 的 frontmatter、claims 與 events。"""
    p = Path(plan_path)
    text = p.read_text(encoding="utf-8")
    lines = text.splitlines()

    # 1. 抽取 frontmatter
    in_frontmatter = False
    frontmatter_lines: list[str] = []
    body_start_idx = 0

    for i, line in enumerate(lines):
        stripped = line.strip()
        if i == 0 and stripped == "---":
            in_frontmatter = True
            continue
        elif in_frontmatter:
            if stripped == "---":
                in_frontmatter = False
                body_start_idx = i + 1
                break
            frontmatter_lines.append(line)
        else:
            # 沒 frontmatter
            body_start_idx = 0
            break

    frontmatter: dict[str, Any] = {}
    if frontmatter_lines:
        frontmatter = yaml.safe_load("\n".join(frontmatter_lines)) or {}

    if not isinstance(frontmatter, dict) or "participants" not in frontmatter or not frontmatter.get("participants"):
        raise ValueError("無法決定約束來源：缺少 participants 欄位")

    # 2. 標記程式碼區塊與正文
    code_block_lines: set[int] = set()
    in_code_block = False
    body_lines: list[tuple[int, str]] = []

    for idx in range(body_start_idx, len(lines)):
        line_num = idx + 1
        line_str = lines[idx]
        stripped = line_str.strip()

        if stripped.startswith("```"):
            in_code_block = not in_code_block
            code_block_lines.add(line_num)
            continue

        if in_code_block:
            code_block_lines.add(line_num)
        else:
            body_lines.append((line_num, line_str))

    # 3. 抽取 claim 行並歸屬到最近的上方非 claim、非空白行
    claims: list[Claim] = []
    line_to_claims: dict[int, list[Claim]] = {}
    last_content_line_num: int | None = None

    for line_num, line_str in body_lines:
        m = CLAIM_RE.match(line_str)
        if m:
            claim_type = m.group("type")
            args_str = m.group("args")
            args: dict[str, str] = {}
            for arg_match in ARG_RE.finditer(args_str):
                k = arg_match.group("k")
                v = arg_match.group("qv") if arg_match.group("qv") is not None else arg_match.group("uv")
                args[k] = v

            # 嚴重度：預設或由 sev 參數覆寫
            sev_override = args.get("sev", "").lower()
            if sev_override == "fatal":
                severity = Severity.FATAL
            elif sev_override == "major":
                severity = Severity.MAJOR
            elif sev_override == "manual":
                severity = Severity.MANUAL
            else:
                severity = DEFAULT_SEVERITY.get(claim_type, Severity.MAJOR)

            # 歸屬行
            target_line = last_content_line_num if last_content_line_num is not None else line_num
            claim_obj = Claim(line=target_line, type=claim_type, args=args, severity=severity)
            claims.append(claim_obj)
            line_to_claims.setdefault(target_line, []).append(claim_obj)
        else:
            if line_str.strip():
                last_content_line_num = line_num

    # 4. 抽取事件序列
    events: list[Event] = []
    for line_num, line_str in body_lines:
        if CLAIM_RE.match(line_str):
            continue
        ev_m = EVENT_RE.match(line_str)
        if ev_m:
            start_time = f"{int(ev_m.group('h')):02d}:{int(ev_m.group('m')):02d}"
            rng_m = RANGE_RE.search(line_str)
            end_time = f"{int(rng_m.group('h2')):02d}:{int(rng_m.group('m2')):02d}" if rng_m else None

            attached = line_to_claims.get(line_num, [])

            # 地點：取自 place / hours / rating claim 的 name
            place: str | None = None
            for c in attached:
                if c.type in ("place", "hours", "rating") and "name" in c.args:
                    place = c.args["name"]
                    break

            # 移動性質：有 train/drive/walk claim 視為移動
            is_transit = any(c.type in ("train", "drive", "walk") for c in attached)

            events.append(
                Event(
                    line=line_num,
                    start=start_time,
                    end=end_time,
                    place=place,
                    is_transit=is_transit,
                    text=line_str.strip(),
                )
            )

    return ParsedPlan(
        frontmatter=frontmatter,
        raw_lines=lines,
        body_lines=body_lines,
        code_block_lines=code_block_lines,
        claims=claims,
        line_to_claims=line_to_claims,
        events=events,
    )


def evaluate_claims_offline(claims: list[Claim]) -> list[Finding]:
    """離線或第一階段對 claims 產出初步 Finding。"""
    findings: list[Finding] = []

    for c in claims:
        # 未知型別
        if c.type not in DEFAULT_SEVERITY:
            findings.append(
                Finding(
                    line=c.line,
                    check=c.type,
                    severity=c.severity,
                    verdict=Verdict.UNVERIFIED,
                    reason="unknown_claim_type",
                    message=f"未知 claim 型別: {c.type}",
                )
            )
            continue

        # 缺少必要參數
        req = REQUIRED_ARGS.get(c.type, set())
        if not req.issubset(c.args.keys()):
            findings.append(
                Finding(
                    line=c.line,
                    check=c.type,
                    severity=c.severity,
                    verdict=Verdict.UNVERIFIED,
                    reason="missing_args",
                    message=f"claim:{c.type} 缺少必要參數 {req - set(c.args.keys())}",
                )
            )
            continue

        # 價格無 verifier
        if c.type == "price":
            findings.append(
                Finding(
                    line=c.line,
                    check="price",
                    severity=Severity.MANUAL,
                    verdict=Verdict.UNVERIFIED,
                    reason="no_verifier",
                    asserted=f"{c.args.get('what', '')} {c.args.get('amount', '')} 元",
                    message="price 無自動 verifier，需人工查核",
                )
            )
            continue

        # 離線模式
        findings.append(
            Finding(
                line=c.line,
                check=c.type,
                severity=c.severity,
                verdict=Verdict.UNVERIFIED,
                reason="offline",
                message=f"離線模式（--no-net），未執行 {c.type} verifier",
            )
        )

    return findings
