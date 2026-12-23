"""V5: tree budget, call preflight, versions/requires, retry guard, close --recursive, verify, child failures, save-eval."""
import json
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import yaml

from fixtures import IsolatedA2A


def _meta(d):
    return json.loads((Path(d) / "meta.json").read_text(encoding="utf-8"))


class V5Tests(unittest.TestCase):
    def setUp(self):
        self.fx = IsolatedA2A().setup()
        self.task = self.fx.proj_dir / "t.md"
        self.task.write_text("v5 task", encoding="utf-8")

    def tearDown(self):
        self.fx.cleanup()

    def call(self, a2a, *args):
        return json.loads(self.fx.run_cli(a2a, ["call", *args, "--file", str(self.task)])[0])

    def exit_code(self, a2a, argv):
        with self.assertRaises(SystemExit) as cm:
            self.fx.run_cli(a2a, argv)
        return cm.exception.code

    def set_role(self, role, **kv):
        ry = self.fx.roles_root / role / "role.yaml"
        rc = yaml.safe_load(ry.read_text(encoding="utf-8"))
        rc.update(kv)
        ry.write_text(yaml.safe_dump(rc, sort_keys=False, allow_unicode=True), encoding="utf-8")

    def reply_result(self, a2a, run_dir, front=""):
        (Path(run_dir) / "retro.md").write_text("ok", encoding="utf-8")
        self.fx.run_cli(a2a, ["reply", "--run", run_dir, "--type", "result", "--text", f"---\nstatus: succeeded\n{front}---\ndone"])

    # ------------------------------------------------------------ budget
    def test_budget_defaults_children_tree_and_live_raise(self):
        with self.fx.activate() as a2a:
            root = self.call(a2a, "intern")
            rm = _meta(root["run_dir"])
            self.assertEqual(rm["budget"], {"max_children": 6, "max_tree_runs": 15, "max_tree_wall_s": 3600})
            self.assertEqual((rm["engine"], rm["protocol"]), ("5.1.1", 3))
            for _ in range(6):
                self.call(a2a, "runner", "--from-run", root["run_dir"])
            self.assertEqual(self.exit_code(a2a, ["call", "runner", "--from-run", root["run_dir"], "--file", str(self.task)]), 2)
            # a child may not set its own budget
            kid = _meta(root["run_dir"])["children"][0]
            self.assertEqual(self.exit_code(a2a, ["call", "runner", "--from-run", kid, "--budget", "max_children=9", "--file", str(self.task)]), 2)
            # raise live on the tree (from any run in it); units are accepted for wall time
            out, _ = self.fx.run_cli(a2a, ["budget", kid, "--set", "max_children=0", "--set", "max_tree_wall_s=3d"])
            b = json.loads(out)
            self.assertEqual(b["budget"]["max_children"], 0)
            self.assertEqual(b["budget"]["max_tree_wall_s"], 3 * 86400)
            self.assertEqual(b["tree_runs"], 7)
            self.call(a2a, "runner", "--from-run", root["run_dir"])  # now allowed

    def test_budget_tree_limit_and_sources(self):
        team_f = self.fx.proj_dir / "a2a_team.yaml"
        t = yaml.safe_load(team_f.read_text(encoding="utf-8"))
        t["budget"] = {"max_tree_runs": 3, "max_tree_wall_s": "72h"}
        team_f.write_text(yaml.safe_dump(t, sort_keys=False), encoding="utf-8")
        with self.fx.activate() as a2a:
            root = self.call(a2a, "intern")
            b = _meta(root["run_dir"])["budget"]
            self.assertEqual((b["max_tree_runs"], b["max_tree_wall_s"], b["max_children"]), (3, 72 * 3600, 6))
            c1 = self.call(a2a, "intern", "--from-run", root["run_dir"])
            self.call(a2a, "runner", "--from-run", c1["run_dir"])
            # 3 runs in the tree -> the 4th (even deeper / elsewhere) is refused
            self.assertEqual(self.exit_code(a2a, ["call", "runner", "--from-run", root["run_dir"], "--file", str(self.task)]), 2)
            # --budget on a root call overrides the team file
            r2 = self.call(a2a, "intern", "--budget", "max_tree_runs=0", "--budget", "max_tree_wall_s=0")
            self.assertEqual(_meta(r2["run_dir"])["budget"]["max_tree_runs"], 0)
            self.assertEqual(self.exit_code(a2a, ["call", "intern", "--budget", "max_tree_wall_s=3x", "--file", str(self.task)]), 2)
            self.assertEqual(self.exit_code(a2a, ["call", "intern", "--budget", "bogus=1", "--file", str(self.task)]), 2)

    def test_wall_alert_is_warning_once(self):
        with self.fx.activate() as a2a:
            from a2a_lib import budget as bg
            m = {"run_id": "x/y", "created": (datetime(2026, 12, 6, 12, 0) - timedelta(hours=2)).astimezone().isoformat(),
                 "budget": {"max_tree_wall_s": 3600}}
            self.assertIsNotNone(bg.wall_alert(None, m))
            self.assertIsNone(bg.wall_alert(None, dict(m, budget_wall_alerted=3600)))
            self.assertIsNone(bg.wall_alert(None, dict(m, budget={"max_tree_wall_s": 0})))
            self.assertIsNone(bg.wall_alert(None, dict(m, parent_run="p")))
            self.assertEqual(bg.parse_budget_value("max_tree_wall_s", "3d"), 259200)

    # ------------------------------------------------------------ preflight
    def test_preflight_model_and_assets_create_no_run_dir(self):
        self.fx.model_lists["agy"] = "gemini-4-medium\tGemini 4 Hydrogen (Medium)\n"
        ws = self.fx.ws_root / "runner_temp"
        before = set(ws.iterdir()) if ws.exists() else set()
        with self.fx.activate() as a2a:
            code = self.exit_code(a2a, ["call", "runner", "--agent", "agy", "--model", "Gemini 4 Hydrogen", "--file", str(self.task)])
            self.assertEqual(code, 2)
            after = set(ws.iterdir()) if ws.exists() else set()
            self.assertEqual(before, after)
            ok = self.call(a2a, "runner", "--agent", "agy", "--model", "Gemini 4 Hydrogen (Medium)")
            self.assertTrue(Path(ok["run_dir"]).exists())
            self.set_role("runner", assets={"data": {"path": "D:/definitely/missing/v5"}})
            n = len(list(ws.iterdir()))
            self.assertEqual(self.exit_code(a2a, ["call", "runner", "--file", str(self.task)]), 2)
            self.assertEqual(n, len(list(ws.iterdir())))

    def test_requires_protocol_and_engine(self):
        with self.fx.activate() as a2a:
            self.set_role("runner", requires={"protocol": 99})
            self.assertEqual(self.exit_code(a2a, ["call", "runner", "--file", str(self.task)]), 2)
            self.set_role("runner", requires={"protocol": [2, 3], "engine": ">=5.0 <6"})
            self.call(a2a, "runner")
            self.set_role("runner", requires={"engine": ">=6"})
            self.assertEqual(self.exit_code(a2a, ["call", "runner", "--file", str(self.task)]), 2)

    # ------------------------------------------------------------ retry / close
    def test_close_recursive(self):
        with self.fx.activate() as a2a:
            self.assertEqual(self.exit_code(a2a, ["as", "intern"]), 2)          # `a2a as` was removed
            c1 = self.call(a2a, "intern")
            self.assertEqual(_meta(c1["run_dir"])["budget"]["max_tree_runs"], 15)
            c2 = self.call(a2a, "intern", "--from-run", c1["run_dir"])
            c3 = self.call(a2a, "runner", "--from-run", c2["run_dir"])
            self.assertEqual(self.exit_code(a2a, ["close", c1["run_id"], "--verdict", "abandoned"]), 2)
            out, _ = self.fx.run_cli(a2a, ["close", c1["run_id"], "--verdict", "abandoned", "--recursive"])
            res = json.loads(out)
            self.assertEqual(res["tree_closed"], [c3["run_id"], c2["run_id"]])
            for r in (c1, c2, c3):
                self.assertEqual((_meta(r["run_dir"])["status"], _meta(r["run_dir"])["verdict"]), ("closed", "abandoned"))

    # ------------------------------------------------------------ verify
    def test_verify_runs_role_check_at_accept(self):
        pkg = self.fx.roles_root / "runner"
        (pkg / "tools").mkdir(exist_ok=True)
        (pkg / "tools" / "v5check.py").write_text(
            "import sys, pathlib\nsys.exit(0 if pathlib.Path(sys.argv[1], 'ok.txt').exists() else 3)\n", encoding="utf-8")
        self.set_role("runner", verify=["tools/v5check.py {work}"])
        with self.fx.activate() as a2a:
            r = self.call(a2a, "runner")
            self.reply_result(a2a, r["run_dir"])
            self.assertEqual(self.exit_code(a2a, ["close", r["run_id"], "--verdict", "accepted"]), 2)
            self.assertFalse(json.loads((Path(r["run_dir"]) / "verify.json").read_text(encoding="utf-8"))["ok"])
            (Path(r["run_dir"]) / "work" / "ok.txt").write_text("y", encoding="utf-8")
            out, _ = self.fx.run_cli(a2a, ["verify", r["run_id"]])
            self.assertTrue(json.loads(out)["ok"])
            out, _ = self.fx.run_cli(a2a, ["close", r["run_id"], "--verdict", "accepted"])
            self.assertEqual(json.loads(out)["verdict"], "accepted")
            # a script outside the role package is refused
            self.set_role("runner", verify=["../../evil.py"])
            r2 = self.call(a2a, "runner")
            self.reply_result(a2a, r2["run_dir"])
            self.assertEqual(self.exit_code(a2a, ["close", r2["run_id"], "--verdict", "accepted"]), 2)
            out, _ = self.fx.run_cli(a2a, ["close", r2["run_id"], "--verdict", "accepted", "--no-verify"])
            self.assertEqual(json.loads(out)["verdict"], "accepted")

    # ------------------------------------------------------------ partial failure + save-eval
    def test_child_failure_warning_and_save_eval(self):
        with self.fx.activate() as a2a:
            p = self.call(a2a, "intern")
            c = self.call(a2a, "runner", "--from-run", p["run_dir"])
            self.fx.run_cli(a2a, ["close", c["run_id"], "--verdict", "rejected"])
            self.reply_result(a2a, p["run_dir"])
            self.assertEqual(_meta(p["run_dir"])["child_failures"][0]["run"], c["run_id"])
            out, err = self.fx.run_cli(a2a, ["close", p["run_id"], "--verdict", "accepted", "--save-eval"])
            res = json.loads(out)
            self.assertIn("degraded", res["warnings"][0])
            case = Path(res["eval_case"])
            self.assertTrue((case / "task.md").exists() and (case / "result.md").exists() and (case / "case.yaml").exists())
            self.assertEqual(case.parent, self.fx.roles_root / "intern" / "evals" / "cases")
            # with degraded listed: no warning
            p2 = self.call(a2a, "intern")
            c2 = self.call(a2a, "runner", "--from-run", p2["run_dir"])
            self.fx.run_cli(a2a, ["close", c2["run_id"], "--verdict", "abandoned"])
            self.reply_result(a2a, p2["run_dir"], front=f"degraded:\n  - {{child: {c2['run_id']}, missing: [x]}}\n")
            out, _ = self.fx.run_cli(a2a, ["close", p2["run_id"], "--verdict", "accepted"])
            self.assertNotIn("warnings", json.loads(out))
            # save-eval also works while another run of the same role is open (5.1.1)
            p3 = self.call(a2a, "intern")
            p4 = self.call(a2a, "intern")
            self.reply_result(a2a, p3["run_dir"])
            self.fx.run_cli(a2a, ["close", p3["run_id"], "--verdict", "accepted"])
            out, _ = self.fx.run_cli(a2a, ["save-eval", p3["run_id"]])
            self.fx.run_cli(a2a, ["close", p4["run_id"], "--verdict", "abandoned"])
            self.assertTrue(Path(json.loads(out)["eval_case"]).exists())
            self.assertEqual(_meta(p4["run_dir"]).get("violations") or [], [])

    def test_watch_idle_skips_guard_scan(self):
        with self.fx.activate() as a2a:
            from a2a_lib import protocol
            calls = []
            orig = protocol.guard_baseline
            protocol.guard_baseline = lambda: calls.append(1) or orig()
            try:
                protocol.watch_once()
                self.assertEqual(calls, [])
                self.call(a2a, "runner")
                calls.clear()
                protocol.watch_once()
                self.assertEqual(len(calls), 1)
            finally:
                protocol.guard_baseline = orig

    def test_guide_stamp_detects_stale_a2a_md(self):
        with self.fx.activate() as a2a:
            self.fx.run_cli(a2a, ["team", "check", "--write-guide"])
            g = (self.fx.proj_dir / "A2A.md").read_text(encoding="utf-8")
            self.assertTrue(g.startswith("<!-- a2a-guide-source sha256:"))
            out, _ = self.fx.run_cli(a2a, ["team", "check"])
            self.assertNotIn("A2A.md is older", out)
            _, err = self.fx.run_cli(a2a, ["call", "intern", "--file", str(self.task)])
            self.assertNotIn("A2A.md is older", err)
            team_f = self.fx.proj_dir / "a2a_team.yaml"
            t = yaml.safe_load(team_f.read_text(encoding="utf-8"))
            t.setdefault("overrides", {})["intern"] = {"agent": "agy"}
            team_f.write_text(yaml.safe_dump(t, sort_keys=False), encoding="utf-8")
            out, _ = self.fx.run_cli(a2a, ["team", "check"])
            self.assertIn("A2A.md is older", out)
            _, err = self.fx.run_cli(a2a, ["call", "runner", "--file", str(self.task)])
            self.assertIn("A2A.md is older", err)
            self.fx.run_cli(a2a, ["team", "check", "--write-guide"])
            out, _ = self.fx.run_cli(a2a, ["team", "check"])
            self.assertNotIn("A2A.md is older", out)


if __name__ == "__main__":
    unittest.main()
