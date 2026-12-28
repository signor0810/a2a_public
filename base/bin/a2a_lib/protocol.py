"""Runtime protocol state machine: snapshot, launch, call/send/reply/close/retry/adopt/inbox/ack/watch."""
import json
import os
import re
import secrets
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

import yaml

from a2a_lib import budget as bg
from a2a_lib import frozen
from a2a_lib import herdr as herdr_mod
from a2a_lib.adapters import get_adapter
from a2a_lib.card import (
    TEST_RECORD, UNCLOSED, build_card, closing_record, decisions, prepare_notes, waiting_hours, write_card,
)
from a2a_lib.herdr import (
    PANE_ENV, agent_gone, agent_info, agent_state, herdr, live_panes, notify, ring, screen,
)
from a2a_lib.store import (
    ACTIVE, ASSETS_DIR, CFG, LOCAL_CONFIG, REPLY_STATUS, ROOT, TOOL, active_cache_age_s, active_run_paths, active_runs_add,
    active_runs_remove, add_message_locked, all_runs, append_ws_index, asset_fingerprint,
    atomic_write_text, body_from, clear_pane_run, die, find_team, index_add, init_meta, journal,
    last_activity, list_notify_projects, load_meta, load_team, locked, my_run, now, parse_front_matter,
    candidate_ws, config_source, master_tool, parse_var_args, read_events, read_index, read_master_pane, record_master_pane,
    register_notify_project, registry, reindex_active_runs, resolve_role_vars, resolve_run, role_cfg, run_assets, engine_skills,
    role_mcp, role_model, role_pkg, role_ws, run_label, scan_ancestors, set_log_run, update_meta,
    write_events,
)



def snapshot(role, dest, run=None):
    """Copy the role to <run>/role/: the version frozen when `run` started, or the registered package
    (no run, or a run from before 5.3.0)."""
    src, info = None, None
    if run is not None:
        src, info, problem = frozen.lookup(run)
        if problem:
            raise OSError(problem)
    if src is None:
        info = frozen.pkg_info(role)
    stamp = dest / ".a2a_snapshot.json"
    # a frozen role is always copied again: the worker of an earlier attempt could write to <run>/role/
    same = (src is None and stamp.exists() and not info["dirty"]
            and json.loads(stamp.read_text(encoding="utf-8")).get("tag") == info["tag"])
    if not same:
        tmp = dest.with_name(dest.name + f".tmp{secrets.token_hex(2)}")
        frozen.copy_pkg(src or role_pkg(role), tmp)
        (tmp / ".a2a_snapshot.json").write_text(
            json.dumps({"tag": info["tag"], "source": info["source"], "taken": now()}), encoding="utf-8"
        )
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        os.replace(tmp, dest)
    return dest, {**{k: info[k] for k in ("version", "sha", "dirty", "tag")}, "snapshot": dest.as_posix()}


PENDING_BACKOFF_S = 20
PENDING_MAX_ATTEMPTS = 5


def _undelivered(res):
    return (f"{res}。訊息已存檔並排入補送：`a2a watch` 在跑就會自動補送；沒在跑就等 {PENDING_BACKOFF_S} 秒後執行 `a2a watch --once`。"
            "不要重送同一則訊息。")


def _deliver_after_lock(run, side, seq, text, target=None):
    """Ring receiver outside lock; if delivery fails, record pending under a short second lock."""
    if target is None:
        meta = load_meta(run)
        target = caller_target(meta) if side == "caller" else meta.get("agent")
    ok, res = ring(target, text)
    if not ok:
        def _add_pending(m):
            m.setdefault("pending", []).append({
                "seq": seq,
                "side": side,
                "text": text,
                "since": now(),
                "why": str(res)[:120],
                "attempts": 1,
                "next_try_ts": time.time() + PENDING_BACKOFF_S,
            })
        update_meta(run, _add_pending)
    return ok, res


def _emit_alerts(run, alerts_to_send):
    """Persist alert messages under lock, then ring and notify outside lock."""
    if not alerts_to_send:
        return
    pending_rings = []

    def _record(m):
        for what in alerts_to_send:
            if m.setdefault("alerted", {}).get(what):
                continue
            m["alerted"][what] = now()
            path, rec = add_message_locked(
                run,
                m,
                "sys",
                "alert",
                f"{what}\n\nrun: {m['run_id']}\npane: {m.get('pane')}\n",
                delivered=None,
            )
            pending_rings.append((
                what,
                rec["seq"],
                f"[A2A] alert from a2a（{m['run_id']}）：請讀 {path.as_posix()} 。",
                m["role"],
                m["run_id"],
                m.get("pane"),
            ))

    update_meta(run, _record)
    for what, seq, text, role, run_id, pane in pending_rings:
        _deliver_after_lock(run, "caller", seq, text)
        notify(f"A2A {role}：{what.split('：')[0]}", f"{run_id} pane {pane}")
        journal(run, f"[watch] {what}")


def asset_check(run, meta):
    hits = []
    new_fps = {}
    for name, a in (meta.get("assets") or {}).items():
        if a.get("write"):
            continue
        fp = asset_fingerprint(a["path"])
        if fp != a.get("fingerprint"):
            hits.append({
                "ts": now(),
                "package": a["path"],
                "changes": f"{a.get('fingerprint')} -> {fp}",
                "stashed": False,
                "kind": "asset",
            })
            new_fps[name] = fp
    return hits, new_fps


def assets_guard(run, meta):
    """Report read-only assets that changed during the run. They are used in place, unlike the role package:
    a run works from its own snapshot, so changing roles/ (improving a role) never concerns a run.
    Every run that uses the asset tells its own caller: one change can spoil several results."""
    hits, new_fps = asset_check(run, meta)
    if not hits:
        return hits

    def _record_hits(m):
        for name, fp in new_fps.items():
            if name in (m.get("assets") or {}):
                m["assets"][name]["fingerprint"] = fp
        m.setdefault("violations", []).extend(hits)
    update_meta(run, _record_hits)
    _emit_alerts(run, [
        f"violation：唯讀的角色資產在執行中被修改（無法自動還原，請自行檢查）：{h['package']}\n\n{h['changes']}"
        for h in hits
    ])
    return hits


def caller_target(meta):
    c = meta["caller"]
    if c.get("run"):
        pm = load_meta(c["run"])
        return pm.get("agent") or pm.get("pane")
    return c.get("pane")


def write_boot(run, meta, skills, skill_dirs):
    snap = Path(meta["role_snapshot"])
    rc = yaml.safe_load((snap / "role.yaml").read_text(encoding="utf-8"))
    prev = meta["attempts"][:-1]
    caller_role = (meta.get("caller") or {}).get("role")
    parent_name = Path(meta["parent_run"]).name if meta.get("parent_run") else None
    caller_desc = (
        f"被 **{caller_role}** 呼叫（caller run：`{caller_role}/{parent_name}`，你的 depth = {meta.get('depth')}）。"
        if caller_role and parent_name
        else (f"被 **{caller_role}** 呼叫。" if caller_role else "被最上層呼叫。")
    )
    lines = [
        f"# 啟動說明 — {meta['run_id']}",
        "",
        f"你是 A2A agent，角色 **{meta['role']}**（role 版本 {meta['role_version']}，{meta.get('role_sha')}），"
        f"{caller_desc}",
        f"目的：{(rc.get('purpose') or '').strip()}",
        "",
        "依序讀：",
        "",
    ]
    reads = [(ROOT / "BASE_AGENT.md").as_posix(), (snap / "ROLE.md").as_posix()]
    reads += [f"{(snap / m).as_posix()}（角色記憶，唯讀）" for m in (rc.get("memory") or {}).get("read", [])]
    reads.append(f"任務：{(Path(run) / 'task.md').as_posix()}")
    lines += [f"{i}. {x}" for i, x in enumerate(reads, 1)]
    vars_map = meta.get("vars")
    if vars_map is None:
        vars_map, _ = resolve_role_vars(meta["role"], rc, strict=False)
    lines += [
        "",
        "## 你的角色能力（唯讀副本）",
        "",
        f"- 永久 skills（已載入到 {', '.join(skill_dirs) or '—'}）：{', '.join(skills) or '（無）'}",
        *(["- 派工與驗收手冊：skill `a2a`（引擎提供，不在 role/ 裡；要派工、收件、驗收子 run 時先讀它）"] if "a2a" in skills else []),
        f"- 永久工具：`{(snap / 'tools').as_posix()}/`",
        f"- 角色專屬 MCP（已在啟動時接上）：{', '.join(meta.get('mcp_servers') or []) or '（無）'}"
        + (
            "。MCP server 可能要 30 秒左右才就緒：工具清單裡還沒看到時先做別的準備，再檢查；"
            "超過 2 分鐘仍看不到才回報 failed。工具名稱可能帶前綴（例如 role_twse-local）。"
            if meta.get("mcp_servers")
            else ""
        ),
        *(
            [
                "- 角色變數（vars）："
                + "、".join(
                    f"`{k}` = `{'null' if info['value'] is None else info['value']}`（{info['source']}）"
                    for k, info in vars_map.items()
                )
            ]
            if vars_map
            else []
        ),
        f"- 想要新 skill、或要改既有 skill：寫在 `{(Path(run) / 'skills_draft').as_posix()}/<name>/SKILL.md` 並直接使用；"
        "不要改上面任何檔案（改了也會被還原）。",
        f"- 新的驗證方法：放 `{(Path(run) / 'validation_draft').as_posix()}/<name>/`，試跑結果寫在裡面的 `{TEST_RECORD}`。",
        f"- 進度寫在 `{(Path(run) / 'progress.md').as_posix()}`，待辦寫在 `{(Path(run) / 'todo.md').as_posix()}`。",
        "",
    ]
    lines += (
        [
            "## 角色資產（不在快照裡；直接在原處使用）",
            "",
            *[
                f"- `{n}`：`{a['path']}`（{'可寫' if a['write'] else '唯讀'}）"
                + (f"：{a['desc']}" if a["desc"] else "")
                for n, a in (meta.get("assets") or {}).items()
            ],
            "- 這些是大型資料庫或工具，用 skill 裡寫的方式呼叫。**不要把整份資料複製到 run 目錄**；"
            "查詢結果、需要的子集才放 `work/`。唯讀的資產在執行中被改動會發出 violation 警報。",
            "",
        ]
        if meta.get("assets")
        else []
    )
    if "can_call" not in rc or rc["can_call"] is None:
        can_call_desc = "隊伍內皆可叫（不限制）"
    elif rc["can_call"] == []:
        can_call_desc = "（無，單向 worker）"
    else:
        can_call_desc = rc["can_call"]
    lines += [
        f"- 你的 run 目錄（工作區）：`{Path(run).as_posix()}`",
        f"- 回覆、記錄、收件匣：`{TOOL} reply|note|inbox|ack ... --run {Path(run).as_posix()}`",
        f"- 呼叫別人：`{TOOL} call <role> --file <任務檔> --from-run {Path(run).as_posix()}`",
        f"- 你可以呼叫：{can_call_desc}",
        "",
    ]
    edits = frozen.edits_of(run)
    if edits:
        lines += [f"- 這次可以改的角色包：`{edits.as_posix()}`（不含 `{ASSETS_DIR}/`）。`roles/` 的其他檔案都唯讀。", ""]
    if prev:
        lines += [
            "## 這是第 %d 次 attempt，前面的 attempt 失敗了" % len(meta["attempts"]),
            "先讀 progress.md、todo.md、journal.md 和 work/，從前一個 attempt 停下的地方接著做，不要從頭來。",
            "",
        ]
        for p in prev:
            lines.append(f"- attempt {p['n']}: {p['agent']}/{p['model']} → {p.get('outcome')}")
        lines.append("")
    lines.append("讀完立即開始工作。")
    (Path(run) / "BOOT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def capture_session_id(att):
    if not att.get("session_id") and att.get("agent_name"):
        att["session_id"] = ((agent_info(att["agent_name"]) or {}).get("agent_session") or {}).get("value")
    if not att.get("session_id") and att.get("agent"):
        att["session_id"] = get_adapter(att["agent"]).discover_session_id(att)
    return att.get("session_id")


def launch(run, meta, agent_key, model, direction, chosen_by="call"):
    rc = frozen.run_role_cfg(run, meta)
    rt = rc.get("runtime") or {}
    if agent_key not in rt.get("allowed_agents", [agent_key]):
        die(f"agent '{agent_key}' not in allowed_agents of role {meta['role']}")
    adapter = get_adapter(agent_key)
    caps = adapter.capabilities()
    ws = Path(meta["ws"])
    cwd_mode = caps.get("cwd_mode", "ws")
    cwd = Path(run) if cwd_mode == "run" else ws

    try:
        snap, info = snapshot(meta["role"], Path(run) / "role", run=run)
    except OSError as e:
        meta.update(update_meta(run, lambda m: m.update({"status": "launch_failed"})))
        journal(run, f"[a2a] 準備角色快照失敗：{e}")
        return False, f"prepare failed: {e}"

    (Path(run) / "skills_draft").mkdir(exist_ok=True)
    model = model or CFG["agents"][agent_key].get("default_model")
    mcp = role_mcp(snap)
    if mcp and not caps["supports_mcp"]:
        meta.update(update_meta(run, lambda m: m.update({
            "role_version": info["version"],
            "role_sha": info["sha"],
            "role_dirty": info["dirty"],
            "role_snapshot": info["snapshot"],
            "mcp_servers": sorted(mcp),
            "status": "launch_failed",
        })))
        journal(run, f"[a2a] 角色需要 MCP {sorted(mcp)}，但 a2a.config.yaml 的 {agent_key} 沒有設定 mcp:")
        return False, f"agent '{agent_key}' cannot load MCP servers {sorted(mcp)}"

    assets = run_assets(yaml.safe_load((snap / "role.yaml").read_text(encoding="utf-8")), meta["role"], frozen.candidate_of(run, meta))
    bad = [f"{n}（{a['path']}）" for n, a in assets.items() if a["unresolved"] or not Path(a["path"]).exists()]
    if bad:
        meta.update(update_meta(run, lambda m: m.update({
            "role_version": info["version"],
            "role_sha": info["sha"],
            "role_dirty": info["dirty"],
            "role_snapshot": info["snapshot"],
            "mcp_servers": sorted(mcp),
            "status": "launch_failed",
        })))
        journal(run, f"[a2a] 角色資產不存在或路徑變數沒設定：{bad}")
        return False, f"missing assets: {bad}"

    asset_meta = {
        n: {
            "path": a["path"],
            "write": a["write"],
            "desc": a["desc"],
            "fingerprint": asset_fingerprint(a["path"]),
        }
        for n, a in assets.items()
    }
    perm = rt.get("permission_mode", "auto")
    try:
        extra_env, not_isolated = adapter.isolation(cwd)
        strays = [m for m in adapter.inherit_markers() if (ws / m).exists()]
        if strays and cwd_mode == "run" and adapter.reads_above and not_isolated and not extra_env:
            # with cwd_mode ws, a2a itself writes such files there, so it only warns (below)
            where = "" if ws.resolve() == role_ws(meta["role"]).resolve() else f' --workspace "{ws.as_posix()}"'
            msg = (f"角色工作區有 {agent_key} 會讀的設定，而且它沒有隔離：{strays}（{ws.as_posix()}）。"
                   f"執行 `a2a doctor --clean-ws {meta['role']}{where}` 搬走再重試")
            meta.update(update_meta(run, lambda m: m.update({"status": "launch_failed"})))
            journal(run, f"[a2a] 沒有啟動：{msg}")
            return False, msg
        sid = adapter.prepare_session(cwd)
        eng = engine_skills(yaml.safe_load((snap / "role.yaml").read_text(encoding="utf-8")))
        ctx = adapter.prepare_workspace(cwd, snap, mcp, assets, CFG.get("vars") or {}, perm, model=model, engine_skills=eng, env=extra_env,
                                        edits=frozen.edits_of(run))
    except OSError as e:
        meta.update(update_meta(run, lambda m: m.update({"status": "launch_failed"})))
        journal(run, f"[a2a] 準備執行工作目錄失敗：{e}")
        return False, f"prepare failed: {e}"
    if not_isolated:
        above = [f"{d.as_posix()}/{m}" for d, m in scan_ancestors(cwd.parent, adapter.inherit_markers())]
        if above:
            not_isolated += f"；上層資料夾也有它會讀的設定：{above}"
        journal(run, f"[a2a] 沒有完全隔離：{not_isolated}")
        print(f"a2a warning: {not_isolated}", file=sys.stderr)
    skills = ctx.get("skills", [])
    ctx["session_id"] = sid
    cmd = adapter.build_command(CFG["agents"][agent_key], model, perm, ctx)
    att = {
        "n": len(meta["attempts"]) + 1,
        "agent": agent_key,
        "model": model,
        "chosen_by": chosen_by,
        "cwd": cwd.as_posix(),
        "command": cmd,
        "started": now(),
        "pane": None,
        "agent_name": None,
        "outcome": None,
        "session_id": sid,
    }
    if extra_env:
        att["env"] = extra_env
    att["isolated"] = not not_isolated

    def _pre_split(m):
        m.update({
            "role_version": info["version"],
            "role_sha": info["sha"],
            "role_dirty": info["dirty"],
            "role_snapshot": info["snapshot"],
            "mcp_servers": sorted(mcp),
            "assets": asset_meta,
        })
        m["attempts"].append(dict(att))

    meta.update(update_meta(run, _pre_split))

    split = ["pane", "split", "--direction", direction, "--cwd", cwd.as_posix(), "--no-focus"]
    anchor = caller_target(meta)
    anchor_pane = anchor if (anchor and ":" in str(anchor)) else ((agent_info(anchor) or {}).get("pane_id") if anchor else None)
    split += ["--pane", anchor_pane] if anchor_pane else ["--current"]
    for k, v in (("A2A_ROOT", ROOT.as_posix()), ("A2A_RUN_DIR", Path(run).as_posix()), ("A2A_ROLE", meta["role"]),
                 *PANE_ENV):
        split += ["--env", f"{k}={v}"]
    if LOCAL_CONFIG:     # the pane does not inherit this shell's environment; the worker must read the same config
        split += ["--env", f"A2A_LOCAL_CONFIG={LOCAL_CONFIG.as_posix()}"]
    for k, v in extra_env.items():
        split += ["--env", f"{k}={v}"]
    ok, res = herdr(*split)
    if not ok:
        def _split_fail(m):
            m["attempts"][-1]["outcome"] = "launch_failed"
            m["status"] = "launch_failed"
        meta.update(update_meta(run, _split_fail))
        die(f"pane split failed: {res}", 1)
    pane = res["result"]["pane"]["pane_id"]

    def _set_pane(m):
        m["attempts"][-1]["pane"] = m["pane"] = pane
    meta.update(update_meta(run, _set_pane))

    herdr("pane", "rename", pane, f"{meta['role']}·{meta['run_id'][-4:]}")
    herdr("pane", "run", pane, cmd)
    journal(run, f"[a2a] attempt {att['n']}：{cmd}（pane {pane}）")

    st = adapter.handle_startup(pane, herdr_mod, CFG.get("launch_timeout_s", 90), run, att=att)
    if att.get("input_unverified"):
        journal(run, f"[a2a] 找不到 {agent_key} 自己的 log，只能靠 Herdr 的狀態判斷它能不能接收輸入")
    if st != "ready":
        status_val = "needs_human" if st == "blocked" else "launch_failed"
        def _startup_fail(m):
            m["attempts"][-1]["outcome"] = m["status"] = status_val
        meta.update(update_meta(run, _startup_fail))
        notify(f"A2A {meta['role']} 啟動卡住", f"{meta['run_id']}：{st}，pane {pane}")
        return False, st

    name = re.sub(r"[^a-z0-9_-]", "-", f"{meta['role'][:16]}-{secrets.token_hex(3)}".lower())
    herdr("agent", "rename", pane, name)

    def _set_agent(m):
        m["attempts"][-1]["agent_name"] = m["agent"] = name
    meta.update(update_meta(run, _set_agent))

    write_boot(run, meta, skills, caps["skills_dirs"])
    boot_ts = time.time()
    ok, res, first_sid = adapter.send_first_prompt(
        herdr_mod, name, pane, f"[A2A] 你是 {meta['role']}。請讀 {(Path(run) / 'BOOT.md').as_posix()} 並照做。", att)
    first_note = res if isinstance(res, str) else None
    if not ok:
        for _ in range(20):
            if last_activity(run) > boot_ts:
                ok, res = True, "herdr reported idle, but the run dir shows activity"
                journal(run, "[a2a] Herdr 狀態顯示 idle，但 run 目錄有活動，視為已開始工作")
                break
            time.sleep(2)
    if first_note:      # after the check above: the journal counts as run activity
        journal(run, f"[a2a] 第一句話：{first_note}")

    att_snap = dict(meta["attempts"][-1])
    att_snap["session_id"] = att_snap.get("session_id") or first_sid
    captured_sid = capture_session_id(att_snap)
    journal(run, f"[a2a] session id：{captured_sid}")

    def _finish_launch(m):
        if captured_sid and not m["attempts"][-1].get("session_id"):
            m["attempts"][-1]["session_id"] = captured_sid
        m["attempts"][-1]["outcome"] = "running" if ok else "boot_failed"
        m["status"] = "working" if ok else "boot_failed"
    meta.update(update_meta(run, _finish_launch))

    if not ok:
        tail = "\n".join(line for line in screen(pane).splitlines() if line.strip())[-1200:]
        journal(run, f"[a2a] 開機失敗，畫面最後幾行：\n```\n{tail}\n```")
        _emit_alerts(run, [f"boot_failed：agent 沒有開始工作，可能卡在登入或對話框（pane {pane}）\n\n{tail}"])
        meta.update(load_meta(run))
    return ok, res


def _candidate(a, parent):
    """The folder given with --candidate, checked; None for a normal call."""
    if not getattr(a, "candidate", None):
        return None
    if parent:      # its role.yaml decides permissions, and a worker can write one
        die("--candidate is only for the top-level pane, not for a worker", 2)
    pkg = Path(a.candidate).expanduser().resolve()
    if not (pkg / "role.yaml").is_file():
        die(f"--candidate: no role.yaml in {pkg.as_posix()}", 2)
    if pkg == role_pkg(a.role):
        die("--candidate must be a copy, not the registered role itself", 2)
    name = frozen.pkg_cfg(pkg).get("name")
    if name != a.role:
        die(f"--candidate: that folder is role '{name}', not '{a.role}'", 2)
    if a.workspace and Path(a.workspace).expanduser().resolve() == role_ws(a.role):
        die("--candidate: do not use the role's own workspace; leave --workspace out", 2)
    return pkg


def _role_to_edit(a, role_vars, parent, candidate):
    """The role named with `--var edit_role=<role>` on a call of the role editor, checked; None otherwise."""
    v = role_vars.get("edit_role") or {}
    if a.role != frozen.ROLE_EDITOR or not v.get("value"):
        return None
    if v["source"] != "call":
        die("edit_role may only be given with --var on the call itself, not in a config or role.yaml", 2)
    if parent:      # opening a role package is a person's decision
        die("--var edit_role is only for the top-level pane, not for a worker", 2)
    if candidate:
        die("--var edit_role cannot be used with --candidate: a trial must not change registered roles", 2)
    name = str(v["value"])
    if name not in (registry().get("roles") or {}):
        die(f"--var edit_role: role '{name}' is not registered", 2)
    return name


def cmd_call(a):
    a.role = a.role.lower()  # role names are lowercase; accept `a2a call NewsCollecter`
    parent = my_run(a)
    pm0 = load_meta(parent) if parent else None
    me = pm0["role"] if pm0 else None
    new_depth = 1 if not parent else ((pm0.get("depth") if isinstance(pm0.get("depth"), int) else 1) + 1)
    team_path = (pm0.get("team") if pm0 else None) or (None if parent else find_team())
    team = load_team(team_path) if team_path else None
    if team and a.role not in team["roles"]:
        die(
            f"role '{a.role}' is not in the team of project '{team.get('project')}' "
            f"({Path(team_path).as_posix()}: roles={team['roles']}). Add it there, or run from another folder."
        )
    ov = (team or {}).get("overrides", {}).get(a.role) or {}
    src = {k: f"--{k}" for k in ("agent", "model", "workspace") if getattr(a, k)}       # where each setting comes from
    a.agent = a.agent or ov.get("agent")
    if not a.model and a.agent == ov.get("agent", a.agent):
        a.model = ov.get("model")
    candidate = _candidate(a, parent)
    a.workspace = a.workspace or (candidate_ws(a.role).as_posix() if candidate else ov.get("workspace"))
    rc = frozen.pkg_cfg(candidate) if candidate else role_cfg(a.role)
    for k in ("agent", "model", "workspace"):
        if k not in src and getattr(a, k):
            src[k] = "--candidate" if candidate and k == "workspace" else "a2a_team.yaml"

    cb = rc.get("callable_by")
    if cb and "master" in cb:
        die("callable_by must not contain 'master' (removed in v3)", 2)
    if parent:
        caller_rc = frozen.run_role_cfg(parent, pm0)
        cc = caller_rc.get("can_call")
        if cc and "master" in cc:
            die("can_call must not contain 'master' (removed in v3)", 2)
        if "can_call" in caller_rc and cc is not None and a.role not in cc:
            die(f"role '{me}' may not call '{a.role}' (can_call: {cc})")
    if cb and me is not None and me not in cb:
        die(f"role '{a.role}' is not callable by '{me}' (callable_by: {cb})")
    chain, r = [], parent
    while r:
        m = load_meta(r)
        chain.append(m["role"])
        r = m.get("parent_run")
    # v3.3: the same role may appear again in the chain (each call is a new instance);
    # runaway delegation is bounded by max_depth only.
    max_depth = bg.max_depth(parent)
    if new_depth > max_depth:
        die(f"depth limit {max_depth} reached (depth {new_depth}): {' <- '.join(chain)}")

    rt = rc.get("runtime") or {}
    want = a.agent or (rt.get("default") or {}).get("agent", "claude")
    if not a.no_launch and want not in rt.get("allowed_agents", [want]):
        die(f"agent '{want}' not in allowed_agents of role {a.role}: {rt.get('allowed_agents')}")
    if not a.no_launch and want not in CFG["agents"]:
        die(f"agent '{want}' not defined in a2a.config.yaml")
    bg.check_requires(a.role, rc)
    if parent:
        if getattr(a, "budget", None):
            die("--budget is only for the root call; change a running tree with `a2a budget <run> --set k=v`", 2)
        bg.check_call_budget(parent)
        root_budget = None
    else:
        budget_src = {}
        root_budget = bg.resolve_budget(team, getattr(a, "budget", None), budget_src)
    if not a.no_launch:
        bg.preflight_model(want, role_model(rt, want, a.model))
        bg.preflight_role(a.role, rc, want, candidate)

    # Validate vars & task body BEFORE creating any run directory
    call_overrides = parse_var_args(getattr(a, "var", None) or [])
    resolved_vars, _ = resolve_role_vars(a.role, rc, call_overrides=call_overrides, strict=True)
    edits = _role_to_edit(a, resolved_vars, parent, candidate)
    task = body_from(a)
    if not parent and team_path:
        record_master_pane(Path(team_path).parent)
        from a2a_lib.store import guide_stale
        st = guide_stale(team_path)
        if st:
            print(f"a2a warning: {st}", file=sys.stderr)

    want_model = role_model(rt, want, a.model)
    label = run_label(want, want_model)
    ws = role_ws(a.role, a.workspace)
    ws.mkdir(parents=True, exist_ok=True)
    while True:
        tag = secrets.token_hex(2)
        run = ws / f"{datetime.now():%Y%m%d-%H%M%S}_{label}_{tag}"
        if not run.exists():
            break
    (run / "work").mkdir(parents=True)
    try:
        role_ver = frozen.freeze(run, a.role, candidate, edits)["version"]
    except (OSError, TimeoutError) as e:
        shutil.rmtree(run, ignore_errors=True)
        die(f"cannot keep a copy of role '{a.role}' for this run: {e}", 2)
    set_log_run(run)
    caller = {
        "role": me,
        "run": parent.as_posix() if parent else None,
        "pane": pm0.get("pane") if pm0 else os.environ.get("HERDR_PANE_ID"),
    }
    meta = {
        "run_id": f"{a.role}/{run.name}",
        "role": a.role,
        "role_version": role_ver,
        "role_frozen": True,
        "depth": new_depth,
        "status": "starting",
        "caller": caller,
        "parent_run": caller["run"],
        "children": [],
        "ws": ws.as_posix(),
        "path": run.as_posix(),
        "created": now(),
        "attempts": [],
        "agent": None,
        "pane": None,
        "msg_seq": 0,
        "cursor": {"caller": 0, "callee": 0},
        "pending": [],
        "feedback_rounds": 0,
        "verdict": None,
        "reviewed": False,
        "vars": resolved_vars,
        "project": (team or {}).get("project"),
        "team": Path(team_path).as_posix() if team_path else None,
        "engine": bg.ENGINE_VERSION,
        "protocol": bg.PROTOCOL_VERSION,
    }
    in_role = "candidate role.yaml" if candidate else "role.yaml"
    default_model = CFG["agents"].get(want, {}).get("default_model")
    meta["settings"] = {
        "agent": {"value": want, "source": src.get("agent") or (in_role if (rt.get("default") or {}).get("agent") else "built-in")},
        "model": {"value": want_model or default_model, "source": src.get("model") or (
            in_role if want_model else config_source("agents", want, "default_model") if default_model else "agent's own default")},
        "workspace": {"value": ws.as_posix(), "source": src.get("workspace") or (
            in_role if rc.get("workspace") else config_source("workspace_fallback"))},
    }
    if root_budget is not None:
        meta["budget"] = root_budget
        meta["settings"]["budget"] = {k: {"value": v, "source": budget_src[k]} for k, v in root_budget.items()}
    trial = {"candidate": candidate.as_posix()} if candidate else {}
    meta.update(trial)
    (run / "task.md").write_text(task, encoding="utf-8")
    (run / "journal.md").write_text(f"# Journal — {meta['run_id']}\n\n角色 {a.role}，由 {me or '最上層'} 呼叫。\n", encoding="utf-8")
    prepare_notes(run)
    meta = init_meta(run, meta, initial_msg=("down", "task", task, True))
    active_runs_add(run)
    index_add({"path": run.as_posix(), "run_id": meta["run_id"], "role": a.role, "parent": caller["run"], "created": meta["created"], **trial})
    append_ws_index(
        ws,
        {
            "event": "start",
            "run": run.name,
            "created": meta["created"],
            "caller": me,
            "parent": caller["run"],
            "agent": want,
            "model": want_model,
            "role_version": role_ver,
            "engine": bg.ENGINE_VERSION,
            **trial,
        },
    )
    if parent:
        def _add_child(pm):
            pm["children"].append(run.as_posix())
            if pm["status"] == "working":
                pm["status"] = "waiting_child"
        update_meta(parent, _add_child)

    out = {"run_id": meta["run_id"], "run_dir": run.as_posix()}
    if not a.no_launch:
        d = (rc.get("runtime") or {}).get("default") or {}
        ok, res = launch(
            run,
            meta,
            a.agent or d.get("agent", "claude"),
            role_model(rc.get("runtime") or {}, a.agent or d.get("agent", "claude"), a.model),
            a.direction or CFG.get("default_direction", "right"),
        )
        out.update({"agent": meta["agent"], "pane": meta["pane"], "status": meta["status"], "note": None if ok else str(res)})
    else:
        meta = update_meta(run, lambda m: m.update({"status": "pending_launch"}))
        out["status"] = "pending_launch"
    print(json.dumps(out, ensure_ascii=False))


def cmd_send(a):
    run = resolve_run(a.target)
    set_log_run(run)
    raw_body = body_from(a)
    info = {}

    def _prepare_send(m):
        if m["status"] == "closed":
            die("run is closed")
        body = raw_body
        if a.type == "feedback":
            m["feedback_rounds"] += 1
            n = m["feedback_rounds"]
            mx = (frozen.run_role_cfg(run, m).get("limits") or {}).get("max_feedback_rounds", 3)
            head = f"[feedback #{n} / 上限 {mx}]\n"
            if n > mx:
                head += "已超過上限：依 BASE_AGENT §7 不要再修改，改送 needs_human 說明你的判斷。\n"
            body = head + "\n" + body
        m["cursor"]["caller"] = m["msg_seq"]
        path, rec = add_message_locked(run, m, "down", a.type, body, delivered=None)
        m["status"] = "working"
        info["seq"] = rec["seq"]
        info["path"] = path
        info["target"] = m.get("agent")
        info["caller_role"] = m["caller"]["role"]

    update_meta(run, _prepare_send)
    ring_text = f"[A2A] {a.type} from {info['caller_role'] or 'caller'}：請讀 {info['path'].as_posix()} 。"
    ok, res = _deliver_after_lock(run, "callee", info["seq"], ring_text, target=info["target"])
    print(json.dumps({"seq": info["seq"], "file": info["path"].as_posix(), "delivered": ok, "note": None if ok else _undelivered(res)}, ensure_ascii=False))


def save_transcript(run, meta, suffix=""):
    if not meta.get("pane"):
        return
    ok, res = herdr("pane", "read", meta["pane"], "--source", "recent-unwrapped", "--lines", "5000")
    if ok and res:
        text = res if isinstance(res, str) else json.dumps(res, ensure_ascii=False)
        (Path(run) / f"transcript{suffix}.txt").write_text(text, encoding="utf-8")


def _close_tree_children(run):
    """Post-order: close every open descendant of `run` as abandoned."""
    closed = []
    for c in load_meta(run).get("children") or []:
        cp = Path(c)
        if not (cp / "meta.json").exists():
            continue
        closed += _close_tree_children(cp)
        if load_meta(cp).get("status") != "closed":
            import argparse
            import contextlib
            import io
            with contextlib.redirect_stdout(io.StringIO()):
                cmd_close(argparse.Namespace(target=cp.as_posix(), verdict="abandoned", force=True, keep_pane=False,
                                             recursive=False, no_verify=True, save_eval=False))
            closed.append(load_meta(cp)["run_id"])
    return closed


def cmd_close(a):
    run = resolve_run(a.target)
    set_log_run(run)
    meta = load_meta(run)
    if meta.get("depth") == 0 or meta.get("mode") == "as":
        # legacy: runs made by the removed `a2a as` command (top-level pane, no agent of its own)
        meta = _close_as_run(run, meta, a.verdict if a.verdict in ("accepted", "abandoned") else "abandoned")
        print(json.dumps({"run_id": meta["run_id"], "status": "closed", "verdict": meta["verdict"], "legacy_as": True}, ensure_ascii=False))
        return
    tree_closed = []
    if getattr(a, "recursive", False):
        tree_closed = _close_tree_children(run)
        meta = load_meta(run)
    closed_before = meta["status"] == "closed"
    still = [c for c in meta["children"] if load_meta(c)["status"] != "closed"]
    if still and not a.force:
        die(f"children still open (close them first, or --recursive / --force): {still}")
    warnings, verified = [], None
    if a.verdict == "accepted":
        if not getattr(a, "no_verify", False) and bg.verify_specs(run):
            # Always re-run at accept: a cached {"ok": true} lives in meta.json, which the worker can write.
            rec = bg.run_verify(run)
            verified = {"ok": rec["ok"], "verify_sha": bg.verify_sha(rec), "ts": rec["ts"]}
            meta = update_meta(run, lambda m: m.update({"verify": bg.verify_meta(rec)}))
            if not rec["ok"]:
                bad = [r["cmd"] for r in rec["results"] if not r["ok"]]
                die(f"verify failed {bad} (see {Path(run).as_posix()}/verify.json); fix, reject, or close with --no-verify", 2)
        cf = bg.child_failures(meta)
        if cf and not bg.result_has_degraded(run):
            warnings.append(f"accepted with failed/abandoned children but result.md has no `degraded:` list: {[c['run'] for c in cf]}")
            meta = update_meta(run, lambda m: m.update({"child_failures": cf}))
    assets_guard(run, meta)
    meta = load_meta(run)
    if a.verdict == "accepted" and meta.get("violations"):
        kinds = sorted({v.get("kind", "?") for v in meta["violations"]})
        warnings.append(f"accepted although read-only assets changed during this run ({', '.join(kinds)}); "
                        f"check meta.json violations before trusting or promoting it")
    save_transcript(run, meta)
    captured_sid = None
    if meta["attempts"] and not meta["attempts"][-1].get("session_id"):
        att_copy = dict(meta["attempts"][-1])
        captured_sid = capture_session_id(att_copy)
        if captured_sid:
            journal(run, f"[a2a] session id（結案前補抓）：{captured_sid}")
    if meta.get("pane") and not a.keep_pane:
        herdr("pane", "close", meta["pane"])
        time.sleep(1)
    session_file = None
    if meta["attempts"]:
        att_copy = dict(meta["attempts"][-1])
        if captured_sid:
            att_copy["session_id"] = captured_sid
        session_file = get_adapter(att_copy["agent"]).collect_session(meta, att_copy, Path(run) / "sessions")
        captured_sid = att_copy.get("session_id")       # collecting may have found the right one
    j = (Path(run) / "journal.md").read_text(encoding="utf-8")

    def _finish_close(m):
        closed_ts = now()
        m.update({
            "verdict": a.verdict,
            "status": "closed",
            "closed": closed_ts,
            "duration_s": int((datetime.fromisoformat(closed_ts) - datetime.fromisoformat(m["created"])).total_seconds()),
            "human_interventions": j.count("[人類介入]"),
            "pending": [],
        })
        m["cursor"] = {"caller": m["msg_seq"], "callee": m["msg_seq"]}
        if m["attempts"]:
            if captured_sid:
                m["attempts"][-1]["session_id"] = captured_sid
            if session_file is not None:
                m["attempts"][-1]["session_file"] = session_file
            if m["attempts"][-1]["outcome"] == "running":
                m["attempts"][-1].update({"outcome": "completed", "ended": closed_ts})

    meta = update_meta(run, _finish_close)
    no_usage = []
    try:
        from a2a_lib.usage import missing, run_usage
        u = run_usage(run, meta)
        if u:
            meta = update_meta(run, lambda m: m.update({"usage": u}))
        no_usage = missing(u, meta["attempts"])
        warnings += no_usage
    except Exception as e:  # usage is informational; never block a close
        journal(run, f"[a2a] token 用量讀取失敗：{e}")
    record, worker, card = closing_record(run, meta, verified), None, None
    try:
        card = build_card(run, meta, verified, no_usage)
        worker, record["warnings"] = card["card"], card["warnings"]
        # a trial has nothing to decide, and a run closed again keeps the decision it already has
        waits = "candidate" not in card and not (closed_before and Path(run).name in decisions(meta["ws"]))
        write_card(run, card, pending=waits)
    except Exception as e:  # the card is for later review; never block a close
        journal(run, f"[a2a] run 卡寫入失敗：{e}")
    active_runs_remove(run)
    journal(run, f"[close] caller 結案，verdict={a.verdict}")
    index_add({"path": run.as_posix(), "event": "close", "verdict": a.verdict, "ts": now()})
    append_ws_index(
        Path(meta["ws"]),
        {
            "event": "close",
            **record,
            "card": worker,         # also here: `a2a prune` deletes the run folder with its card
        },
    )
    out = {"run_id": meta["run_id"], "status": "closed", "verdict": a.verdict}
    if tree_closed:
        out["tree_closed"] = tree_closed
    if getattr(a, "save_eval", False):
        if a.verdict != "accepted":
            warnings.append("--save-eval ignored: only accepted runs become eval cases")
        elif frozen.candidate_of(run, meta):
            warnings.append("--save-eval ignored: a candidate run does not change the registered role")
        else:
            out["eval_case"] = bg.save_eval(run, meta).as_posix()
    if warnings:
        for w in warnings:
            print(f"a2a warning: {w}", file=sys.stderr)
        out["warnings"] = warnings
    print(json.dumps(out, ensure_ascii=False))


def cmd_save_eval(a):
    run = resolve_run(a.target)
    meta = load_meta(run)
    if meta.get("verdict") != "accepted":
        die(f"{meta['run_id']} is not closed as accepted (verdict={meta.get('verdict')})", 2)
    if frozen.candidate_of(run, meta):
        die("this run tried out a candidate copy; it does not become a case of the registered role", 2)
    print(json.dumps({"run_id": meta["run_id"], "eval_case": bg.save_eval(run, meta).as_posix()}, ensure_ascii=False))


def cmd_retry(a):
    run = resolve_run(a.target)
    set_log_run(run)
    m0 = load_meta(run)
    if m0.get("depth") == 0 or m0.get("mode") == "as":
        die("legacy top-level `a2a as` run cannot be retried; close it with `a2a close`", 2)
    src, _, problem = frozen.lookup(run, m0)
    if problem:
        die(f"cannot retry: {problem}. Start a new run with `a2a call`.", 2)
    if src is None and m0["status"] != "closed":
        old = "這個 run 沒有凍結的角色（5.3.0 以前開的），retry 會用角色現在的內容"
        print(f"a2a warning: {old}", file=sys.stderr)
        journal(run, f"[a2a] {old}")
    holder = {}

    def _mark_retrying(m):
        if m["status"] == "closed":
            die("run is closed")
        rt = frozen.run_role_cfg(run, m).get("runtime") or {}
        if a.fallback:
            used = {(x["agent"], x["model"]) for x in m["attempts"]}
            chain = [rt.get("default") or {}] + (rt.get("fallbacks") or [])
            nxt = next((c for c in chain if (c.get("agent"), c.get("model")) not in used), None)
            if not nxt:
                die("no unused fallback left in runtime.fallbacks")
            agent_key, model = nxt["agent"], nxt.get("model")
        elif a.agent:
            agent_key, model = a.agent, role_model(rt, a.agent, a.model)
        else:
            die("give --fallback or --agent [--model]")
        holder["prev_status"] = m["status"]
        holder["old_pane"] = m.get("pane")
        holder["n"] = len(m["attempts"])
        holder["agent_key"] = agent_key
        holder["model"] = model
        m["status"] = "retrying"
        m["agent"] = None
        m["pane"] = None

    meta = update_meta(run, _mark_retrying)
    n = holder["n"]
    old_pane = holder["old_pane"]
    if old_pane:
        ok, res = herdr("pane", "read", old_pane, "--source", "recent-unwrapped", "--lines", "5000")
        if ok and res:
            text = res if isinstance(res, str) else json.dumps(res, ensure_ascii=False)
            (Path(run) / f"transcript_a{n}.txt").write_text(text, encoding="utf-8")
    captured_sid = None
    if meta["attempts"]:
        att_copy = dict(meta["attempts"][-1])
        captured_sid = capture_session_id(att_copy)
    if old_pane:
        herdr("pane", "close", old_pane)
        time.sleep(1)
    session_file = None
    if meta["attempts"]:
        att_copy = dict(meta["attempts"][-1])
        if captured_sid:
            att_copy["session_id"] = captured_sid
        session_file = get_adapter(att_copy["agent"]).collect_session(meta, att_copy, Path(run) / "sessions")
        captured_sid = att_copy.get("session_id")       # collecting may have found the right one

    def _finish_old(m):
        if m["attempts"]:
            if captured_sid:
                m["attempts"][-1]["session_id"] = captured_sid
            if session_file is not None:
                m["attempts"][-1]["session_file"] = session_file
            m["attempts"][-1].update({"ended": now(), "outcome": m["attempts"][-1].get("outcome") or "abandoned"})
            if m["attempts"][-1]["outcome"] == "running":
                m["attempts"][-1]["outcome"] = f"replaced ({holder['prev_status']})"
        m["pending"] = []

    meta = update_meta(run, _finish_old)
    journal(run, f"[a2a] retry：attempt {n} → {holder['agent_key']}/{holder['model']}")
    ok, res = launch(run, meta, holder["agent_key"], holder["model"], a.direction or CFG.get("default_direction", "right"),
                     "retry --fallback" if a.fallback else "retry --agent")
    print(json.dumps({
        "run_id": meta["run_id"],
        "attempt": n + 1,
        "agent": holder["agent_key"],
        "model": holder["model"],
        "status": meta["status"],
        "note": None if ok else str(res),
    }, ensure_ascii=False))


def _close_as_run(run, meta, verdict):
    assets_guard(run, meta)
    meta = load_meta(run)
    save_transcript(run, meta)
    j = (Path(run) / "journal.md").read_text(encoding="utf-8")

    def _finish_as(m):
        closed_ts = now()
        m.update({
            "verdict": verdict,
            "status": "closed",
            "closed": closed_ts,
            "duration_s": int((datetime.fromisoformat(closed_ts) - datetime.fromisoformat(m["created"])).total_seconds()),
            "human_interventions": j.count("[人類介入]"),
            "pending": [],
        })

    meta = update_meta(run, _finish_as)
    active_runs_remove(run)
    clear_pane_run(meta.get("pane"))
    journal(run, f"[as:end] 角色套用結束（不關閉 pane），verdict={verdict}")
    index_add({"path": Path(run).as_posix(), "event": "close", "verdict": verdict, "ts": now()})
    append_ws_index(
        Path(meta["ws"]),
        {
            "event": "close",
            "run": Path(run).name,
            "closed": meta["closed"],
            "verdict": verdict,
            "duration_s": meta["duration_s"],
            "feedback_rounds": 0,
            "human_interventions": meta["human_interventions"],
            "violations": len(meta.get("violations", [])),
            "role_version": meta.get("role_version"),
            "role_sha": meta.get("role_sha"),
            "attempts": [
                {
                    "agent": "top-pane",
                    "model": "as",
                    "session_id": None,
                    "outcome": verdict,
                }
            ],
        },
    )
    return meta


def _has_running_child(meta):
    """A parent that fanned out stays idle while children work: that is waiting, not stalled.
    (The first child's reply flips waiting_child -> working although the others are still running.)"""
    for c in meta.get("children") or []:
        try:
            if load_meta(Path(c)).get("status") in ACTIVE:
                return True
        except (OSError, ValueError, KeyError):
            continue
    return False


def cmd_adopt(a):
    run = resolve_run(a.target)
    # The adopted run becomes the root of its own tree: carry the old tree's budget over,
    # or check_call_budget would fall back to the 1-hour defaults mid-way through a long job.
    _, old_root = bg.tree_root(run)
    old_budget = dict(old_root.get("budget") or {})

    def _adopt(m):
        pr = m["caller"].get("run")
        if pr:
            try:
                pm = load_meta(pr)
                is_d0 = (pm.get("depth") == 0 or pm.get("mode") == "as")
                if not (is_d0 and (pm.get("status") == "closed" or m.get("orphan"))):
                    die("only top-level runs or orphaned children of closed/gone depth-0 runs can be adopted")
            except OSError:
                pass
        m["caller"]["pane"] = os.environ.get("HERDR_PANE_ID")
        m["caller"]["run"] = None
        m["parent_run"] = None
        m.pop("orphan", None)
        if old_budget and not m.get("budget"):
            m["budget"] = old_budget
    meta = update_meta(run, _adopt)
    print(json.dumps({"run_id": meta["run_id"], "caller_pane": meta["caller"]["pane"]}, ensure_ascii=False))


def cmd_reply(a):
    run = resolve_run(a.run)
    set_log_run(run)
    body = body_from(a)
    meta0 = load_meta(run)
    if meta0.get("depth") == 0 or meta0.get("mode") == "as":
        die("legacy top-level `a2a as` run has no caller; close it with `a2a close`")
    assets_guard(run, meta0)
    result_meta = None
    if a.type == "result":
        if not (run / "retro.md").exists():
            die("write retro.md before sending a result (BASE_AGENT §6)")
        try:
            fm, _ = parse_front_matter(body)
        except ValueError as e:
            die(f"invalid result front matter: {e}", 2)
        if fm is None:
            print("a2a warning: result.md 缺少 YAML front matter（建議依 BASE_AGENT §9 補上）", file=sys.stderr)
        else:
            if "status" in fm and fm["status"] not in ("succeeded", "partial"):
                die(f"invalid result front matter status: {fm['status']!r} (expected 'succeeded' or 'partial')", 2)
            if "artifacts" in fm:
                arts = fm["artifacts"]
                if not isinstance(arts, list) or not all(isinstance(x, str) and x.strip() for x in arts):
                    die("result front matter 'artifacts' must be a list of non-empty strings", 2)
                run_res = Path(run).resolve()
                for art in arts:
                    s = art.strip()
                    if re.match(r"^(https?|file)://", s, re.I):
                        continue
                    ap = Path(s)
                    if not ap.is_absolute():
                        if not (run_res / ap).resolve().exists():
                            die(f"result front matter artifact not found in run dir: {s}", 2)
                    else:
                        try:
                            ap_res = ap.resolve()
                            if ap_res.is_relative_to(run_res) and not ap_res.exists():
                                die(f"result front matter artifact not found in run dir: {s}", 2)
                        except OSError:
                            pass
            result_meta = fm
        cf = bg.child_failures(meta0)
        if cf and not (fm or {}).get("degraded"):
            print("a2a warning: 有子 run 失敗或被放棄，但 result.md front matter 沒有 `degraded:` 清單說明缺了什麼："
                  f"{[c['run'] for c in cf]}", file=sys.stderr)
            update_meta(run, lambda m: m.update({"child_failures": cf}))
        (run / "result.md").write_text(body, encoding="utf-8")
    if a.type == "failed":
        body = f"reason: {a.reason}\n\n{body}"

    info = {}

    def _record_reply(m):
        m["cursor"]["callee"] = m["msg_seq"]
        path, rec = add_message_locked(run, m, "up", a.type, body, delivered=None)
        m["status"] = REPLY_STATUS[a.type]
        if result_meta is not None:
            m["result_meta"] = result_meta
        info["path"] = path
        info["rec"] = rec
        info["role"] = m["role"]
        info["run_id"] = m["run_id"]
        info["pane"] = m.get("pane")
        info["caller_role"] = m["caller"]["role"]
        info["parent_run"] = m.get("parent_run")
        info["status"] = m["status"]

    update_meta(run, _record_reply)
    journal(run, f"[reply:{a.type}] → {info['caller_role'] or '最上層'}（{info['path'].name}）")
    if a.type == "needs_human":
        notify(f"A2A {info['role']} 需要你", f"{info['run_id']}：到 pane {info['pane']} 處理")
    if a.type == "progress" and not a.ring:
        ok, res = False, "progress is not rung"
    else:
        ring_text = f"[A2A] {a.type} from {info['role']}（{info['run_id']}）：請讀 {info['path'].as_posix()} 。"
        if a.type == "result":      # the caller may be a worker (TOOL works anywhere) or the top-level pane
            tool = TOOL if info["parent_run"] else master_tool()
            ring_text += f"（驗收後結案：{tool} close {info['run_id']} --verdict accepted，不採用改 rejected）"
        ok, res = _deliver_after_lock(run, "caller", info["rec"]["seq"], ring_text)
    if info["parent_run"] and a.type != "progress":
        def _wake_parent(pm):
            if pm["status"] == "waiting_child":
                pm["status"] = "working"
        update_meta(info["parent_run"], _wake_parent)
    print(json.dumps({"seq": info["rec"]["seq"], "file": info["path"].as_posix(), "status": info["status"], "delivered": ok, "note": None if ok else _undelivered(res)}, ensure_ascii=False))


def cmd_note(a):
    journal(resolve_run(a.run), a.text)
    print("ok")


def unread(run, meta, side):
    want = "down" if side == "callee" else ("up", "sys")
    return [m for m in read_index(run) if m["seq"] > meta["cursor"][side] and m["dir"] in want]


def cmd_inbox(a):
    me = my_run(a)
    rows = []
    ev_rows = []
    if me:
        m = load_meta(me)
        seen_runs = set()
        for x in unread(me, m, "callee"):
            rows.append((me, m, x))
        for c in m["children"]:
            cm = load_meta(c)
            seen_runs.add(Path(c).resolve().as_posix())
            for x in unread(c, cm, "caller"):
                rows.append((Path(c), cm, x))
        if m.get("depth") == 0 or m.get("mode") == "as":
            pane = os.environ.get("HERDR_PANE_ID") or m.get("pane")
            tf = find_team() or (Path(m["team"]) if m.get("team") and Path(m["team"]).exists() else None)
            if tf:
                record_master_pane(tf.parent)
                for ev in read_events(tf.parent):
                    if not ev.get("acked"):
                        ev_rows.append((tf.parent, ev))
            for r in active_run_paths():
                rp = r.resolve().as_posix()
                if rp in seen_runs or rp == me.resolve().as_posix():
                    continue
                rm = load_meta(r)
                if rm["caller"].get("run") or rm["status"] == "closed":
                    continue
                if not a.all and rm["caller"].get("pane") != pane:
                    continue
                rows += [(r, rm, x) for x in unread(r, rm, "caller")]
    else:
        pane = os.environ.get("HERDR_PANE_ID")
        tf = find_team()
        if tf:
            record_master_pane(tf.parent)
            for ev in read_events(tf.parent):
                if not ev.get("acked"):
                    ev_rows.append((tf.parent, ev))
        for r in active_run_paths():
            m = load_meta(r)
            if m["caller"].get("run") or m["status"] == "closed":
                continue
            if not a.all and m["caller"].get("pane") != pane:
                continue
            rows += [(r, m, x) for x in unread(r, m, "caller")]
    if not rows and not ev_rows:
        print("(inbox empty)")
    for r, m, x in rows:
        print(f"{m['run_id']:<40} #{x['seq']:<3} {x['type']:<12} {(Path(r) / x['file']).as_posix()}")
    for proj, ev in ev_rows:
        ev_path = (Path(proj) / ".a2a" / "events" / ev["file"]).as_posix()
        print(f"{'event:' + ev['id']:<40} {'-':<4} {'notify:' + ev['source']:<12} {ev_path}")


def cmd_ack(a):
    if getattr(a, "events", False):
        tf = find_team()
        if not tf:
            die("no a2a_team.yaml found for --events")
        proj = tf.parent
        idx_path = proj / ".a2a" / "events" / "index.jsonl"
        acked = []
        with locked(idx_path):
            events = read_events(proj)
            for ev in events:
                if not ev.get("acked"):
                    ev["acked"] = True
                    ev["pending"] = False
                    acked.append(ev["id"])
            write_events(proj, events)
        print(json.dumps({"acked_events": acked, "count": len(acked)}, ensure_ascii=False))
        return
    if a.target and a.target.isdigit() and a.seq is None:
        # `a2a ack 3 --run R`: a bare number is a message seq on my own run (workers tried this naturally)
        a.seq, a.target = int(a.target), (getattr(a, "run", None) or os.environ.get("A2A_RUN_DIR") or None)
    if not a.target:
        a.target = getattr(a, "run", None) or os.environ.get("A2A_RUN_DIR") or None
    if not a.target:
        die("give a run target (run id or folder), event:<id>, or --events")
    if a.target.startswith("event:"):
        eid = a.target[len("event:"):]
        tf = find_team()
        if not tf:
            die("no a2a_team.yaml found for event ack")
        proj = tf.parent
        idx_path = proj / ".a2a" / "events" / "index.jsonl"
        found = False
        with locked(idx_path):
            events = read_events(proj)
            for ev in events:
                if ev["id"] == eid:
                    ev["acked"] = True
                    ev["pending"] = False
                    found = True
            if found:
                write_events(proj, events)
        if not found:
            die(f"event not found: {eid}")
        print(json.dumps({"acked_event": eid}, ensure_ascii=False))
        return
    target = resolve_run(a.target)
    me = my_run(a)
    side = "callee" if me and me == target else "caller"
    def _ack(m):
        m["cursor"][side] = a.seq if a.seq is not None else m["msg_seq"]
        m["pending"] = [x for x in m.get("pending", []) if not (x["side"] == side and x["seq"] <= m["cursor"][side])]
    meta = update_meta(target, _ack)
    print(json.dumps({"run_id": meta["run_id"], "side": side, "cursor": meta["cursor"][side]}))


def cmd_notify(a):
    proj = Path(a.project).resolve()
    if not proj.is_dir():
        die(f"project dir not found: {proj}")
    safe_src = re.sub(r"[^A-Za-z0-9._-]+", "-", a.source).strip("-") or "ext"
    eid = f"{datetime.now():%Y%m%d-%H%M%S}-{os.urandom(2).hex()}-{safe_src}"
    ev_dir = proj / ".a2a" / "events"
    ev_dir.mkdir(parents=True, exist_ok=True)
    ev_file = ev_dir / f"{eid}.md"
    lines = [f"# Notify: {a.source}", f"- ts: {now()}", f"- summary: {a.text}"]
    if a.file:
        src_p = Path(a.file)
        lines.append(f"- file: {src_p.as_posix()}")
        if src_p.is_file():
            lines.extend(["", src_p.read_text(encoding="utf-8", errors="replace")])
    atomic_write_text(ev_file, "\n".join(lines) + "\n")

    pane = a.pane or read_master_pane(proj)
    idx_path = ev_dir / "index.jsonl"
    rec = {
        "id": eid,
        "ts": now(),
        "source": a.source,
        "file": ev_file.name,
        "text": a.text,
        "pane": a.pane,
        "delivered": None,
        "acked": False,
        "pending": False,
    }
    with locked(idx_path):
        events = read_events(proj)
        events.append(rec)
        write_events(proj, events)
    register_notify_project(proj)

    ring_text = f"[A2A] notify from {a.source}：{a.text}（請讀 {ev_file.as_posix()}）"
    ok, res = ring(pane, ring_text) if pane else (False, "no master pane registered")

    def _update_delivery():
        with locked(idx_path):
            events = read_events(proj)
            for ev in events:
                if ev["id"] == eid:
                    ev["delivered"] = ok
                    ev["pending"] = not ok
            write_events(proj, events)

    _update_delivery()
    print(json.dumps({
        "id": eid,
        "file": ev_file.as_posix(),
        "pane": pane,
        "delivered": ok,
        "pending": not ok,
        "note": None if ok else str(res),
    }, ensure_ascii=False))


def cmd_status(a):
    run = resolve_run(a.target)
    meta = load_meta(run)
    print(json.dumps({**meta, "last_messages": read_index(run)[-a.last:]}, ensure_ascii=False, indent=2))


def cmd_list(a):
    src = active_run_paths() if a.active else all_runs()
    metas = [load_meta(r) for r in src]
    if a.active:
        metas = [m for m in metas if m["status"] != "closed"]
    kids = {}
    for m in metas:
        kids.setdefault(m.get("parent_run"), []).append(m)
    paths = {m["path"] for m in metas}

    def show(m, d):
        flags = f" [{m['project']}]" if m.get("project") else ""
        flags += " ORPHAN" if m.get("orphan") else ""
        flags += " CANDIDATE" if m.get("candidate") else ""
        flags += f" pending={len(m['pending'])}" if m.get("pending") else ""
        if d == 0 and m.get("budget") and not m.get("parent_run"):
            flags += f" tree={len(bg.tree_runs(m['path']))}/{m['budget'].get('max_tree_runs') or '∞'}"
        att = m["attempts"][-1] if m["attempts"] else {}
        ag_disp = att.get("agent") or ("top-pane" if m.get("mode") == "as" else "-")
        md_disp = att.get("model") if att else ("as" if m.get("mode") == "as" else None)
        print(
            f"{'  ' * d}{m['run_id']:<{44 - 2 * d}} {m['status']:<15} "
            f"{ag_disp + '/' + str(md_disp):<16} {m.get('pane') or '-':<7}{flags}"
        )
        for c in sorted(kids.get(m["path"], []), key=lambda x: x["created"]):
            show(c, d + 1)

    roots = [m for m in metas if not m.get("parent_run") or m["parent_run"] not in paths]
    for m in sorted(roots, key=lambda x: x["created"]):
        show(m, 0)
    if not metas:
        print("(no runs)")


def alert(run, meta, what):
    """Compat helper: emit a single alert via _emit_alerts."""
    _emit_alerts(run, [what])


_watch_ticks = 0


def _remind_unclosed(run, meta):
    """Tell the caller once that a finished run was left open. Runs from before 5.6.0 are left alone: they do not
    know since when, and all of them would ring at once."""
    limit = float((CFG.get("watch") or {}).get("unclosed_alert_h", 24) or 0)
    since = meta.get("status_since")
    if not limit or not since or meta["status"] not in UNCLOSED or meta.get("depth") == 0 or waiting_hours(meta) <= limit:
        return False
    what = f"unclosed：{since} 起狀態是 {meta['status']}，一直沒有結案。請驗收後 a2a close，或用 a2a unclosed 看全部"
    if what in (meta.get("alerted") or {}):
        return False
    _emit_alerts(run, [what])
    return True


def watch_once():
    global _watch_ticks
    _watch_ticks += 1
    if _watch_ticks % 30 == 0 or active_cache_age_s() > 600:
        reindex_active_runs()
    panes = live_panes()
    active = active_run_paths()
    report = []
    for r in active:
        meta = load_meta(r)
        if meta["status"] == "closed":
            continue
        set_log_run(r)
        wa = bg.wall_alert(r, meta)
        if wa:
            if meta.get("depth") == 0 or meta.get("mode") == "as":
                notify(f"A2A {meta['role']}：budget", wa[1])  # depth 0 has no caller pane to ring
                journal(r, f"[watch] {wa[1]}")
            else:
                _emit_alerts(r, [wa[1]])
            meta = update_meta(r, lambda m: m.update({"budget_wall_alerted": wa[0]}))
            report.append(f"{meta['run_id']}: {wa[1]}")
        if _remind_unclosed(r, meta):
            report.append(f"{meta['run_id']}: reminded the caller, {meta['status']} but not closed")
            meta = load_meta(r)
        viol = bool(assets_guard(r, meta))
        if viol:
            report.append(f"{meta['run_id']}: read-only asset VIOLATION")
            meta = load_meta(r)

        delivered_seqs, retried, exhausted = [], {}, []
        for p in list(meta.get("pending", [])):
            if p["seq"] <= (meta.get("cursor") or {}).get(p["side"], 0):
                delivered_seqs.append(p["seq"])  # receiver already acked it: drop, do not type it again
                continue
            if p.get("exhausted") or time.time() < p.get("next_try_ts", 0):
                continue
            target = caller_target(meta) if p["side"] == "caller" else meta.get("agent")
            ok, _ = ring(target, p["text"])
            if ok:
                delivered_seqs.append(p["seq"])
                report.append(f"{meta['run_id']}: delivered pending #{p['seq']}")
            else:
                n = p.get("attempts", 1) + 1
                if n >= PENDING_MAX_ATTEMPTS:
                    exhausted.append(p["seq"])
                    report.append(f"{meta['run_id']}: pending #{p['seq']} gave up after {n} tries")
                retried[p["seq"]] = (n, time.time() + min(300, PENDING_BACKOFF_S * 2 ** (n - 1)))
        if delivered_seqs or retried:
            def _upd_pending(m):
                keep = []
                for x in m.get("pending", []):
                    if x["seq"] in delivered_seqs:
                        continue
                    if x["seq"] in retried:
                        x["attempts"], x["next_try_ts"] = retried[x["seq"]]
                        x["exhausted"] = x["seq"] in exhausted
                    keep.append(x)
                m["pending"] = keep
            meta = update_meta(r, _upd_pending)
        for seq in exhausted:
            notify(f"A2A {meta['role']}：通知送不到", f"{meta['run_id']} 訊息 #{seq} 重送 {PENDING_MAX_ATTEMPTS} 次仍失敗，已停止重送；請用 a2a inbox 查看")

        if meta.get("depth") == 0 or meta.get("mode") == "as":
            if panes is not None and meta.get("pane") not in panes:
                _close_as_run(r, meta, "abandoned")
                report.append(f"{meta['run_id']}: auto-closed abandoned (depth-0 pane {meta.get('pane')} gone)")
                for c in meta.get("children", []):
                    cp = Path(c)
                    if not (cp / "meta.json").exists():
                        continue
                    cm = load_meta(cp)
                    if cm.get("status") != "closed" and not cm.get("orphan"):
                        cm = update_meta(cp, lambda m: m.update({"orphan": True}))
                        report.append(f"{cm['run_id']}: ORPHAN (depth-0 parent pane {meta.get('pane')} gone)")
            elif viol or delivered_seqs:
                report.append(f"{meta['run_id']}: status={meta['status']}")
            continue

        new_status = None
        new_alert = None
        if meta["status"] in ACTIVE and meta.get("agent"):
            st = agent_state(meta["agent"])
            idle_min = (frozen.run_role_cfg(r, meta).get("limits") or {}).get("idle_alert_min", CFG["watch"]["idle_alert_min"])
            if st is None and panes is None:
                pass  # Herdr unreachable this tick: decide nothing
            elif st is None and agent_gone(meta["agent"]):
                new_status = "stalled"
                new_alert = "stalled：agent 或 pane 已不存在"
            elif st == "blocked" and meta["status"] != "needs_human":
                new_status = "needs_human"
                new_alert = "needs_human：agent 停在對話框，沒有先送訊息"
            elif (meta["status"] == "working" and st in ("idle", "done") and not _has_running_child(meta)
                  and time.time() - last_activity(r) > idle_min * 60):
                new_status = "stalled"
                new_alert = f"stalled：超過 {idle_min} 分鐘沒有任何進度"

        set_orphan = panes is not None and not meta["caller"].get("run") and meta["caller"].get("pane") not in panes and not meta.get("orphan")
        if new_status or set_orphan:
            def _apply_watch(m):
                if new_status:
                    m["status"] = new_status
                if set_orphan:
                    m["orphan"] = True
            meta = update_meta(r, _apply_watch)
            if new_alert:
                _emit_alerts(r, [new_alert])
            if set_orphan:
                report.append(f"{meta['run_id']}: ORPHAN (caller pane {meta['caller'].get('pane')} gone)")
            report.append(f"{meta['run_id']}: status={meta['status']}")
        elif viol or delivered_seqs:
            report.append(f"{meta['run_id']}: status={meta['status']}")
    for proj in list_notify_projects():
        idx_path = proj / ".a2a" / "events" / "index.jsonl"
        if not idx_path.exists():
            continue
        events = read_events(proj)
        pending_evs = [ev for ev in events if ev.get("pending") and not ev.get("acked")]
        if not pending_evs:
            continue
        default_pane = read_master_pane(proj)
        delivered_ids = []
        for ev in pending_evs:
            target = ev.get("pane") or default_pane
            ev_path = proj / ".a2a" / "events" / ev["file"]
            ring_text = f"[A2A] notify from {ev['source']}：{ev['text']}（請讀 {ev_path.as_posix()}）"
            ok, _ = ring(target, ring_text) if target else (False, "no pane")
            if ok:
                delivered_ids.append(ev["id"])
                report.append(f"event:{ev['id']}: delivered pending notify")
        if delivered_ids:
            with locked(idx_path):
                cur = read_events(proj)
                for ev in cur:
                    if ev["id"] in delivered_ids:
                        ev["delivered"] = True
                        ev["pending"] = False
                write_events(proj, cur)
    set_log_run(None)
    return report


def cmd_watch(a):
    while True:
        for line in watch_once():
            print(f"{now()} {line}", flush=True)
        if a.once:
            return
        time.sleep(a.interval or CFG["watch"]["interval_s"])
