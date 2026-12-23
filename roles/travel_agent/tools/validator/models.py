from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
import hashlib


class Verdict(Enum):
    CONFIRMED = "confirmed"
    CONTRADICTED = "contradicted"
    UNVERIFIED = "unverified"


class Severity(Enum):
    FATAL = "fatal"
    MAJOR = "major"
    MANUAL = "manual"


@dataclass
class Claim:
    line: int
    type: str
    args: dict[str, str]
    severity: Severity


@dataclass
class Finding:
    line: int
    check: str                # claim 型別、constraint id 或 "undeclared"
    severity: Severity
    verdict: Verdict
    asserted: str | None = None
    actual: str | None = None
    reason: str | None = None
    source: str = ""
    message: str = ""


@dataclass
class Event:
    line: int
    start: str                # "HH:MM"
    end: str | None = None
    place: str | None = None
    is_transit: bool = False
    text: str = ""


@dataclass
class Result:
    verdict: str              # "BLOCKED" | "PASS_WITH_WARNINGS" | "PASS"
    findings: list[Finding] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)
    constraints: dict = field(default_factory=dict)
    plan_hash: str = ""
    members: list[str] = field(default_factory=list)
    trip_title: str = ""
    quota: dict[str, dict[str, int]] = field(default_factory=dict)


def plan_hash(plan_path: str | Path) -> str:
    """計算 plan.md 的 sha256 前 12 碼。"""
    p = Path(plan_path)
    data = p.read_bytes()
    return hashlib.sha256(data).hexdigest()[:12]
