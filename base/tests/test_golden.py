"""Golden characterization tests for A2A v2 baseline (Step 1.1).

Run with A2A_RECORD_GOLDEN=1 once on the unmodified bin/a2a.py to record
golden snapshots under base/tests/golden/. Subsequent runs assert exact match.
"""
import json
import os
import re
import unittest
from pathlib import Path

from fixtures import IsolatedA2A

GOLDEN_DIR = Path(__file__).resolve().parent / "golden"
RECORD = os.environ.get("A2A_RECORD_GOLDEN") == "1"


def _portable(fx, node):
    """Same text on Windows and Linux: one spelling for paths, and rule lists without duplicates or order."""
    if isinstance(node, dict):
        return {k: _portable(fx, v) for k, v in node.items()}
    if isinstance(node, list):
        out = [_portable(fx, v) for v in node]
        if len(out) > 5 and all(isinstance(x, str) for x in out):
            # claudeMdExcludes lists every folder up to the root: keep those of the test itself
            return sorted({x for x in out if "<TMP>" in x}, key=lambda x: (x.casefold(), x))
        if len(out) > 5 and all(isinstance(x, dict) for x in out):
            return sorted(out, key=lambda x: json.dumps(x, sort_keys=True).casefold())
        return out
    if not isinstance(node, str):
        return node
    tmp = fx.tmp.as_posix()
    drive, rest = tmp.split(":", 1) if ":" in tmp else ("", tmp)
    regex = ".".join(re.escape(x) for x in rest.strip("/").split("/"))
    s = node.replace(str(fx.tmp), "<TMP>").replace(tmp, "<TMP>").replace(regex, "<TMP>")
    s = s.replace(f"//{drive.lower()}/{rest.lstrip('/')}", "/<TMP>").replace(rest, "<TMP>")
    return s.replace("\\", "/").replace("//<TMP>", "/<TMP>")


def _collect_ws_files(fx, ws_dir):
    out = {}
    for p in sorted(ws_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(ws_dir).as_posix()
        # Only capture workspace-level config/skill/mcp files (skip per-run dirs and _index.jsonl)
        top = rel.split("/", 1)[0]
        if top.startswith("2026") or top == "_index.jsonl":
            continue
        text = p.read_text(encoding="utf-8")
        out[rel] = _portable(fx, json.loads(text)) if p.suffix == ".json" else fx.normalize(text)
    return out


class GoldenCharacterizationTests(unittest.TestCase):
    def _assert_or_record(self, name, actual):
        GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
        path = GOLDEN_DIR / name
        if name.endswith(".json"):
            text = json.dumps(actual, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        else:
            text = actual
        if RECORD:
            path.write_text(text, encoding="utf-8")
            return
        self.assertTrue(path.exists(), f"Missing golden file: {path}")
        expected = path.read_text(encoding="utf-8")
        self.assertEqual(expected, text, f"Golden mismatch for {name}")

    def test_four_agents_launch_and_workspace_tree(self):
        fx = IsolatedA2A().setup()
        try:
            task_file = fx.proj_dir / "task.md"
            task_file.write_text("# Task\nCollect facts.\n", encoding="utf-8")
            commands = {}
            ws_trees = {}
            boots = {}
            with fx.activate() as a2a:
                for agent_key in ("claude", "agy", "cursor", "opencode"):
                    # Clean workspace between agent checks so each agent's prepared tree is isolated
                    ws_dir = fx.ws_root / "stock_data_collector_temp"
                    if ws_dir.exists():
                        import shutil
                        shutil.rmtree(ws_dir)
                    out_s, _ = fx.run_cli(a2a, [
                        "call", "stock_data_collector",
                        "--agent", agent_key,
                        "--file", str(task_file),
                    ])
                    res = json.loads(out_s)
                    run_dir = Path(res["run_dir"])
                    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
                    commands[agent_key] = fx.normalize(meta["attempts"][0]["command"])
                    ws_trees[agent_key] = _collect_ws_files(fx, ws_dir)
                    if agent_key == "claude":
                        boots["claude"] = fx.normalize((run_dir / "BOOT.md").read_text(encoding="utf-8"))
            self._assert_or_record("build_commands.json", commands)
            self._assert_or_record("workspace_trees.json", ws_trees)
            self._assert_or_record("boot_claude.md", boots["claude"])
        finally:
            fx.cleanup()

    def test_call_reply_close_lifecycle_and_history_and_team(self):
        fx = IsolatedA2A().setup()
        try:
            task_file = fx.proj_dir / "task.md"
            task_file.write_text("# Task\nCollect facts.\n", encoding="utf-8")
            result_file = fx.proj_dir / "res.md"
            result_file.write_text("---\nrun_id: stock\nstatus: succeeded\nrevision: 0\n---\n## 結論\nOK\n", encoding="utf-8")

            with fx.activate() as a2a:
                team_out, _ = fx.run_cli(a2a, ["team", "check"])
                call_out, _ = fx.run_cli(a2a, [
                    "call", "stock_data_collector", "--agent", "claude", "--file", str(task_file)
                ])
                call_res = json.loads(call_out)
                run_id = call_res["run_id"]
                run_dir = Path(call_res["run_dir"])

                meta_before = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
                sid = meta_before["attempts"][0]["session_id"]
                fx.seed_fake_session("claude", fx.ws_root / "stock_data_collector_temp", sid)

                (run_dir / "retro.md").write_text("## 這次做了什麼\nDone\n", encoding="utf-8")
                fx.run_cli(a2a, ["reply", "--type", "result", "--file", str(result_file), "--run", str(run_dir)])
                fx.run_cli(a2a, ["close", run_id, "--verdict", "accepted"])

                meta_after = json.loads(fx.normalize((run_dir / "meta.json").read_text(encoding="utf-8")))
                msgs_lines = [
                    json.loads(fx.normalize(l))
                    for l in (run_dir / "messages.jsonl").read_text(encoding="utf-8").splitlines()
                ]
                hist_out, _ = fx.run_cli(a2a, ["history", "stock_data_collector"])
                herdr_seq = [fx.normalize(" ".join(c)) for c in fx.herdr.calls]

            self._assert_or_record("team_check.txt", fx.normalize(team_out))
            self._assert_or_record("lifecycle_meta.json", meta_after)
            self._assert_or_record("lifecycle_messages.json", msgs_lines)
            self._assert_or_record("history.txt", fx.normalize(hist_out))
            self._assert_or_record("herdr_sequence.json", herdr_seq)
        finally:
            fx.cleanup()


if __name__ == "__main__":
    unittest.main()
