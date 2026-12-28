"""Run card: one fixed-format card.json per closed run, so runs can be sorted without reading them.

The engine writes the closing record; `card` is the worker's half, from the front matter of retro.md. Problems only
become warnings: a card never stops a close.

A copy waits in <workspace>/_cards/<run>.json until someone records what came of it (`a2a decide`). The run keeps
its own card.json, and the decision with the whole card goes to <workspace>/_index.jsonl.
"""
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from a2a_lib import frozen
from a2a_lib.store import (
    STATE, all_runs, append_ws_index, atomic_write_json, die, load_meta, now, parse_front_matter, pkg_state,
    read_jsonl, registry, resolve_run, role_cfg, role_pkg, role_ws,
)

CARD_VERSION = 2
PENDING_DIR = "_cards"
DECISIONS = ("adopted", "rejected", "regression", "seen")
WORKER_FIELDS = ("card", "made_new", "skills_draft", "validation_draft", "summary", "evidence")
OLD_WORKER_FIELDS = ("new", "new_skills", "new_checks", "summary", "evidence")      # before 5.6.0
AUTONOMOUS = "[自主決定]"
TEST_RECORD = "TEST.md"         # in validation_draft/<name>/: what happened when the check was tried
PROGRESS = "# 進度\n\n## 做完的\n\n## 正在做\n\n## 下一步\n"
TODO = "# 待辦\n\n<!-- 一行一件：- [ ] 還沒做，- [x] 做完。交件前都要勾完；不做的刪掉並在 journal 寫原因 -->\n"


def _str_list(v):
    if v is None:
        return []
    return [str(x) for x in (v if isinstance(v, list) else [v])]


def _worker(made_new, skills, checks, summary, evidence):
    return {"card": 1, "made_new": made_new, "skills_draft": _str_list(skills), "validation_draft": _str_list(checks),
            "summary": str(summary or ""), "evidence": "、".join(_str_list(evidence))}


def drafts(run):
    return sorted(p.parent.name for p in (Path(run) / "skills_draft").glob("*/SKILL.md"))


def prepare_notes(run):
    """What a new run starts with, so another attempt can carry on and a check comes with proof that it works."""
    (Path(run) / "validation_draft").mkdir(exist_ok=True)
    for name, text in (("progress.md", PROGRESS), ("todo.md", TODO)):
        (Path(run) / name).write_text(text, encoding="utf-8")


def scan_notes(run, worker):
    """Warnings about validation_draft/ and todo.md."""
    run, out = Path(run), []
    root = run / "validation_draft"
    have = {p.name: p for p in root.iterdir() if not p.name.startswith(".")} if root.is_dir() else {}
    listed = set(worker["validation_draft"]) if worker else set()
    for name in sorted(listed - set(have)):
        out.append(f"小卡寫了驗證方法 {name}，但 validation_draft/{name}/ 不存在")
    for name in sorted(set(have) - listed):
        out.append(f"validation_draft/ 有 {name}，但小卡沒寫")
    for name, p in sorted(have.items()):
        rec = p / TEST_RECORD
        if not rec.is_file() or not rec.read_text(encoding="utf-8", errors="replace").strip():
            out.append(f"驗證方法 {name} 沒有測試紀錄（validation_draft/{name}/{TEST_RECORD}）")
    todo = run / "todo.md"
    text = re.sub(r"<!--.*?-->", "", todo.read_text(encoding="utf-8", errors="replace"), flags=re.S) if todo.is_file() else ""
    left = re.findall(r"^\s*[-*]\s*\[ \]\s*\S", text, flags=re.M)
    if left:
        out.append(f"todo.md 還有 {len(left)} 件沒勾")
    return out


def read_worker(run):
    """(the worker's half of the card or None, warnings). Understands the header used before 5.6.0."""
    run = Path(run)
    have, worker, warnings = set(drafts(run)), None, []
    try:
        retro = run / "retro.md"
        head = parse_front_matter(retro.read_text(encoding="utf-8", errors="replace"))[0] if retro.exists() else None
        if not head or not (set(WORKER_FIELDS) | set(OLD_WORKER_FIELDS)) & set(head):
            warnings.append("retro.md 開頭沒有小卡")
        else:
            own_old = {"new", "new_skills", "new_checks"}
            old = bool(own_old & set(head)) and not {"made_new", "skills_draft", "validation_draft"} & set(head)
            missing = [k for k in (OLD_WORKER_FIELDS if old else WORKER_FIELDS) if k not in head]
            if missing:
                warnings.append(f"retro.md 缺欄位：{missing}")
            if not old and head.get("card", 1) != 1:
                warnings.append(f"retro.md 的 card 要寫 1，不是 {head['card']!r}")
            flag = "new" if old else "made_new"
            made_new = head.get(flag)
            if flag in head and not isinstance(made_new, bool):
                warnings.append(f"retro.md 的 {flag} 要寫 true 或 false，不是 {made_new!r}")
                made_new = None
            worker = _worker(made_new, head.get("new_skills" if old else "skills_draft"),
                             head.get("new_checks" if old else "validation_draft"), head.get("summary"), head.get("evidence"))
            for e in _str_list(head.get("evidence")) if old else []:       # it was a list of files
                p = (run / e).resolve()
                if not p.is_relative_to(run.resolve()) or not p.exists():
                    warnings.append(f"evidence 的檔案不在 run 裡或不存在：{e}")
    except ValueError as e:
        warnings.append(f"retro.md 的 front matter 格式壞掉：{e}")

    listed = set(worker["skills_draft"]) if worker else set()
    for name in sorted(listed - have):
        warnings.append(f"小卡寫了 skill {name}，但 skills_draft/{name}/SKILL.md 不存在")
    for name in sorted(have - listed):
        warnings.append(f"skills_draft/ 有 skill {name}，但小卡沒寫")
    return worker, warnings + scan_notes(run, worker)


def count_autonomous(run):
    """Journal lines where the worker says it decided something on its own."""
    try:
        text = (Path(run) / "journal.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 0
    return sum(1 for line in text.splitlines() if re.search(r"(?<!`)" + re.escape(AUTONOMOUS), line))


def _files(run):
    """What to read about this run, relative to its folder."""
    run = Path(run)
    names = [n for n in ("task.md", "result.md", "retro.md", "journal.md", "progress.md", "todo.md", "verify.json") if (run / n).is_file()]
    more = [*run.glob("msgs/*feedback*.md"), *run.glob("skills_draft/*/SKILL.md"),
            *(p for p in run.glob("validation_draft/**/*") if p.is_file())]
    return names + sorted(p.relative_to(run).as_posix() for p in more)


def closing_record(run, meta, verify=None):
    """The engine's half. verify: {ok, verify_sha, ts}; all None when nothing was verified, so "not checked" is
    never read as "passed"."""
    usage = meta.get("usage") or {}
    used = {r.get("n"): r.get("models") for r in usage.get("attempts") or []}
    rec = {
        "run": Path(run).name,
        "closed": meta.get("closed"),
        "verdict": meta.get("verdict"),
        "duration_s": meta.get("duration_s"),
        "feedback_rounds": meta.get("feedback_rounds", 0),
        "human_interventions": meta.get("human_interventions", 0),
        "autonomous_decisions": count_autonomous(run),
        "violations": len(meta.get("violations") or []),
        "role_version": meta.get("role_version"),
        "role_sha": meta.get("role_sha"),
        "usage": usage.get("total"),
        "drafts": drafts(run),
        "warnings": [],
        # model: what was asked for (None = the agent's own default); models_used: what its session says
        "attempts": [{**{k: x.get(k) for k in ("agent", "model", "session_id", "outcome")},
                      "models_used": used.get(x.get("n")) or []} for x in meta.get("attempts") or []],
        "verify": {k: (verify or {}).get(k) for k in ("ok", "verify_sha", "ts")},
    }
    cand = frozen.candidate_of(run, meta)
    if cand:
        rec["candidate"] = cand
    return rec


def build_card(run, meta, verify=None, extra_warnings=(), backfilled=False):
    worker, warnings = read_worker(run)
    card = {"card_version": CARD_VERSION, "role": meta["role"], "path": Path(run).as_posix(),
            **closing_record(run, meta, verify), "files": _files(run), "card": worker}
    card["warnings"] = warnings + list(extra_warnings)
    if backfilled:
        card["backfilled"] = True
    return card


def upgrade(card):
    """A card in today's format. Cards from before 5.6.0 lack some fields; those become None."""
    if not isinstance(card.get("facts"), dict):
        return card
    f, w = card["facts"], card.get("worker")
    last = {"agent": f.get("agent"), "model": f.get("model"), "session_id": None, "outcome": None, "models_used": []}
    earlier = [{**last, **{k: x.get(k) for k in ("agent", "model", "outcome")}} for x in f.get("switched_from") or []]
    out = {
        "card_version": CARD_VERSION, "role": str(card.get("run_id") or "").split("/")[0], "path": None,
        "run": str(card.get("run_id") or "").split("/")[-1],
        **{k: f.get(k) for k in ("closed", "verdict", "duration_s", "feedback_rounds", "human_interventions",
                                 "autonomous_decisions", "violations", "role_version", "role_sha", "usage")},
        "drafts": [], "warnings": card.get("warnings") or [], "attempts": [*earlier, last],
        "verify": {"ok": f.get("verify_ok"), "verify_sha": None, "ts": None}, "files": [],
        "card": _worker(*(w.get(k) for k in OLD_WORKER_FIELDS)) if isinstance(w, dict) else None,
    }
    if card.get("absorbed_into") is not None:
        out["absorbed_into"] = card["absorbed_into"]
    return out


def _load(f):
    try:
        card = json.loads(Path(f).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return upgrade(card) if isinstance(card, dict) else None


def read_card(run):
    """The card, or None when the run has none (older runs) or it cannot be read."""
    return _load(Path(run) / "card.json")


def rebuild(run, meta, backfilled=False):
    """The card of a run that is already closed, from what its folder still says."""
    from a2a_lib.usage import missing
    old, v = read_card(run), meta.get("verify") or {}
    verify = (old or {}).get("verify") or {"ok": v.get("ok"), "verify_sha": v.get("verify_sha"), "ts": v.get("ts")}
    return build_card(run, meta, verify, missing(meta.get("usage"), meta.get("attempts") or []),
                      backfilled or bool((old or {}).get("backfilled")))


# ---------------------------------------------------------------- waiting for a decision
def pending_file(run):
    return Path(run).parent / PENDING_DIR / f"{Path(run).name}.json"


def write_card(run, card, pending=None):
    """pending: True = also put it in the waiting area; None = only refresh a copy that is already there."""
    f = pending_file(run)
    if pending or (pending is None and f.is_file()):
        f.parent.mkdir(exist_ok=True)
        atomic_write_json(f, card)
    atomic_write_json(Path(run) / "card.json", card)


def decisions(ws):
    """{run folder name: its last decision row} in one workspace."""
    return {r.get("run"): r for r in read_jsonl(Path(ws) / "_index.jsonl") if r.get("event") == "decision"}


def _workspaces():
    """Every workspace that may hold cards: the usual one of each role, and wherever runs were started."""
    out = {Path(r["path"]).parent for r in read_jsonl(STATE / "runs.jsonl") if r.get("path")}
    for role in registry().get("roles") or {}:
        try:
            out.add(role_ws(role))
        except SystemExit:      # not usable on this computer
            continue
    return sorted(out)


def pending_cards(role=None):
    """[(file, card)] waiting for a decision, oldest first."""
    out = []
    for ws in _workspaces():
        for f in (ws / PENDING_DIR).glob("*.json"):
            card = _load(f)
            if card is None:
                print(f"[a2a] skipped unreadable card {f.as_posix()}", file=sys.stderr)
            elif role in (None, card.get("role")):
                out.append((f, card))
    return sorted(out, key=lambda x: str(x[1].get("closed") or ""))


def _why_no_card(run, meta):
    """Why a run cannot have a card that waits for a decision, or None."""
    if meta.get("depth") == 0 or meta.get("mode") == "as":
        return "舊的 a2a as 紀錄，不是 worker 的 run"
    if meta.get("status") != "closed":
        return "還沒結案"
    if frozen.candidate_of(run, meta):
        return "候選版的試跑，不記決定"
    return None


def backfill(role=None, since=None):
    """Put closed runs without a waiting card or a decision into the waiting area."""
    done, known, runs = [], {}, {r.as_posix(): r for r in all_runs()}
    for name in [role] if role else registry().get("roles") or {}:
        try:
            runs.update({f.parent.as_posix(): f.parent for f in role_ws(name).glob("*/meta.json")})
        except SystemExit:
            continue
    for run in runs.values():
        try:
            meta = load_meta(run)
        except (OSError, ValueError):
            continue
        if role not in (None, meta.get("role")) or (since and str(meta.get("created", "")) < since):
            continue
        if _why_no_card(run, meta) or pending_file(run).is_file():
            continue
        ws = run.parent
        if ws not in known:
            known[ws] = decisions(ws)
        if run.name in known[ws] or (read_card(run) or {}).get("absorbed_into") is not None:
            continue
        write_card(run, rebuild(run, meta, backfilled=True), pending=True)
        done.append(meta["run_id"])
    return done


def _model(att):
    return att.get("model") or "/".join(att.get("models_used") or []) or "default"


def cmd_cards(a):
    """Cards waiting for a decision."""
    if a.role:
        a.role = a.role.lower()
        role_pkg(a.role)        # a name that is not registered is a typing mistake, not an empty list
    if a.since and not a.backfill:
        die("--since goes with --backfill")
    if a.backfill:
        done = backfill(a.role, a.since)
        print(f"backfilled {len(done)} card(s)", file=sys.stderr)
    cards = [c for _, c in pending_cards(a.role)]
    if a.json:
        print(json.dumps(cards, ensure_ascii=False, indent=2))
        return
    for c in cards:
        w = c.get("card") or {}
        models = " → ".join(f"{x.get('agent')}/{_model(x)}" for x in c.get("attempts") or []) or "-"
        ok = {True: "ok", False: "FAILED"}.get((c.get("verify") or {}).get("ok"), "-")
        print(f"{c.get('role')}/{c.get('run')}  v{c.get('role_version')}  {c.get('verdict')}  {models}  verify={ok}  "
              f"fb={c.get('feedback_rounds')} hi={c.get('human_interventions')} auto={c.get('autonomous_decisions')} "
              f"warnings={len(c.get('warnings') or [])}{'  NEW' if w.get('made_new') else ''}")
        if w.get("summary"):
            print(f"    {w['summary']}")
        if c.get("path"):
            print(f"    {c['path']}")
    if not cards:
        print("(no cards waiting)")


def cmd_decide(a):
    """Record what came of one or more runs, then take their cards out of the waiting area."""
    role = a.role.lower()
    pkg = role_pkg(role)
    version = int(a.version) if a.version.isdigit() else a.version
    sha, dirty = pkg_state(pkg)

    def warn(msg):
        print(f"a2a warning: {msg}", file=sys.stderr)

    if str(role_cfg(role).get("version")) != str(version):
        warn(f"角色 {role} 現在是 v{role_cfg(role).get('version')}，不是 v{version}；仍記為 v{version}")
    if dirty:
        warn(f"角色 {role} 有還沒 commit 的改動，" + (f"記下的 commit {sha} 不包含這些改動" if sha else "而且沒有任何 commit 可以記"))
    waiting = {c["run"]: (f, c) for f, c in pending_cards(role)}
    recorded, skipped = [], []
    for arg in dict.fromkeys(x.replace("\\", "/") for x in a.runs):      # intern\<run>, as typed on Windows
        name = Path(arg).name
        f, card = waiting.get(name, (None, None))
        why = None
        if arg != name and not Path(arg).is_absolute() and arg.split("/")[0] != role and not Path(arg).is_dir():
            why = f"不是角色 {role} 的 run"
        elif card is None:
            try:
                run = resolve_run(arg)
                meta = load_meta(run)
            except SystemExit:
                why = "找不到這個 run"
            else:
                why = f"不是角色 {role} 的 run" if meta.get("role") != role else _why_no_card(run, meta)
                if not why:
                    f, card = pending_file(run), rebuild(run, meta, backfilled=read_card(run) is None)
        if why:
            warn(f"跳過 {arg}：{why}")
            skipped.append({"run": arg, "why": why})
            continue
        ws = f.parent.parent
        before = decisions(ws).get(name)
        if before:
            warn(f"{name} 先前記為 {before.get('decision')}（v{before.get('version')}），以這次為準")
        append_ws_index(ws, {"event": "decision", "run": name, "decision": a.decision, "reason": a.reason,
                             "version": version, "commit": sha, "ts": now(), "card": card})
        f.unlink(missing_ok=True)       # last: a crash in between leaves a card to decide again, never a lost one
        recorded.append(name)
    print(json.dumps({"role": role, "version": version, "commit": sha, "decision": a.decision, "recorded": recorded,
                      "skipped": skipped, "waiting": len(pending_cards(role))}, ensure_ascii=False))
    if not recorded:
        sys.exit(1)


# ---------------------------------------------------------------- finished but not closed
UNCLOSED = ("done", "failed", "stalled", "needs_human", "boot_failed", "launch_failed")


def waiting_hours(meta):
    """Hours since the run got its present status. Runs from before 5.6.0 only know their last change."""
    since = meta.get("status_since") or meta.get("updated") or meta.get("created")
    try:
        return max(0.0, (datetime.fromisoformat(now()) - datetime.fromisoformat(since)).total_seconds() / 3600)
    except (TypeError, ValueError):
        return 0.0


def cmd_unclosed(a):
    """Runs that finished, failed or got stuck, and that nobody closed."""
    rows = []
    for run in all_runs():
        try:
            m = load_meta(run)
        except (OSError, ValueError):
            continue
        if m.get("status") not in UNCLOSED or m.get("depth") == 0 or (a.role and m.get("role") != a.role.lower()):
            continue
        h = waiting_hours(m)
        if h < a.hours:
            continue
        att = (m.get("attempts") or [{}])[-1]
        rows.append({"run_id": m["run_id"], "status": m["status"], "hours": round(h, 1), "agent": att.get("agent"),
                     "model": att.get("model"), "caller": (m.get("caller") or {}).get("role"),
                     "orphan": bool(m.get("orphan")), "candidate": bool(frozen.candidate_of(run, m)), "path": run.as_posix()})
    rows.sort(key=lambda r: -r["hours"])
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    for r in rows:
        print(f"{r['run_id']:<52} {r['status']:<13} {r['hours']:>7.1f} h  {r['agent'] or '-'}/{r['model'] or 'default'}"
              f"{'  ORPHAN' if r['orphan'] else ''}{'  CANDIDATE' if r['candidate'] else ''}")
    if not rows:
        print("(nothing waiting to be closed)")
