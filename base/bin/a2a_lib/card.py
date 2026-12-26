"""Run card: one fixed-format card.json per closed run, so runs can be sorted without reading them.

The engine writes `facts`; `worker` comes from the front matter of retro.md. Problems only become warnings:
a card never stops a close.
"""
import json
from pathlib import Path

from a2a_lib.store import atomic_write_json, parse_front_matter

CARD_VERSION = 1
WORKER_FIELDS = ("new", "new_skills", "new_checks", "summary", "evidence")


def _str_list(v):
    if v is None:
        return []
    return [str(x) for x in (v if isinstance(v, list) else [v])]


def read_worker(run):
    """(the worker's half of the card or None, warnings)."""
    run = Path(run)
    drafts = {p.parent.name for p in (run / "skills_draft").glob("*/SKILL.md")}
    worker, warnings = None, []
    try:
        retro = run / "retro.md"
        head = parse_front_matter(retro.read_text(encoding="utf-8", errors="replace"))[0] if retro.exists() else None
        if not head or not set(WORKER_FIELDS) & set(head):
            warnings.append("retro.md 開頭沒有五欄")
        else:
            missing = [k for k in WORKER_FIELDS if k not in head]
            if missing:
                warnings.append(f"retro.md 缺欄位：{missing}")
            new = head.get("new")
            if "new" in head and not isinstance(new, bool):
                warnings.append(f"retro.md 的 new 要寫 true 或 false，不是 {new!r}")
                new = None
            worker = {
                "new": new,
                "new_skills": _str_list(head.get("new_skills")),
                "new_checks": _str_list(head.get("new_checks")),
                "summary": str(head.get("summary") or ""),
                "evidence": _str_list(head.get("evidence")),
            }
    except ValueError as e:
        warnings.append(f"retro.md 的 front matter 格式壞掉：{e}")

    listed = set(worker["new_skills"]) if worker else set()
    for name in sorted(listed - drafts):
        warnings.append(f"五欄寫了 skill {name}，但 skills_draft/{name}/SKILL.md 不存在")
    for name in sorted(drafts - listed):
        warnings.append(f"skills_draft/ 有 skill {name}，但五欄沒寫")
    for e in worker["evidence"] if worker else []:
        p = (run / e).resolve()
        if not p.is_relative_to(run.resolve()) or not p.exists():
            warnings.append(f"evidence 的檔案不在 run 裡或不存在：{e}")
    return worker, warnings


def build_card(run, meta, state="closed", verify_ok=None, keep_absorbed=False):
    """verify_ok: None when nothing was verified, so "not checked" is never read as "passed".
    keep_absorbed: carry over absorbed_into from the card already there (only for a run closed before)."""
    run = Path(run)
    attempts = meta.get("attempts") or []
    last = attempts[-1] if attempts else {}
    who = (last.get("agent"), last.get("model"))
    worker, warnings = read_worker(run)
    absorbed = (read_card(run) or {}).get("absorbed_into") if keep_absorbed else None
    return {
        "card_version": CARD_VERSION,
        "run_id": meta["run_id"],
        "facts": {
            "state": state,
            "verdict": meta.get("verdict"),
            "role_version": meta.get("role_version"),
            "role_sha": meta.get("role_sha"),
            "agent": who[0],
            "model": who[1],
            # a retry carries on from the earlier agent's work, so the result is not the last model's alone
            "switched_from": [{"agent": x.get("agent"), "model": x.get("model"), "outcome": x.get("outcome")}
                              for x in attempts[:-1] if (x.get("agent"), x.get("model")) != who],
            "feedback_rounds": meta.get("feedback_rounds", 0),
            "human_interventions": meta.get("human_interventions", 0),
            "verify_ok": verify_ok,
            "created": meta.get("created"),
            "closed": meta.get("closed"),
        },
        "worker": worker,
        "warnings": warnings,
        "absorbed_into": absorbed,
    }


def write_card(run, card):
    atomic_write_json(Path(run) / "card.json", card)


def read_card(run):
    """The card, or None when the run has none (older runs) or it cannot be read."""
    try:
        card = json.loads((Path(run) / "card.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return card if isinstance(card, dict) else None
