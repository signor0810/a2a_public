"""Tests for v3 permission model: 3-state can_call, callable_by, no 'master', depth/cycle, no 'None' rendering (Step 2.2)."""
import json
import unittest
from pathlib import Path

import yaml

from fixtures import IsolatedA2A


class PermissionModelTests(unittest.TestCase):
    def _set_role_fields(self, fx, role_name, **updates):
        ry = fx.roles_root / role_name / "role.yaml"
        rc = yaml.safe_load(ry.read_text(encoding="utf-8"))
        for k, v in updates.items():
            if v is None and k == "__del_can_call":
                rc.pop("can_call", None)
            elif v is None and k == "__del_callable_by":
                rc.pop("callable_by", None)
            else:
                rc[k] = v
        ry.write_text(yaml.safe_dump(rc, sort_keys=False), encoding="utf-8")

    def test_three_state_can_call_and_callable_by_and_no_none_strings(self):
        fx = IsolatedA2A().setup()
        try:
            task = fx.proj_dir / "t.md"
            task.write_text("check perms", encoding="utf-8")
            with fx.activate() as a2a:
                # 1) Untyped top-level call: caller.role is None, depth is 1, NEVER renders "None"
                out, _ = fx.run_cli(a2a, ["call", "intern", "--file", str(task)])
                intern_res = json.loads(out)
                intern_dir = Path(intern_res["run_dir"])
                meta = json.loads((intern_dir / "meta.json").read_text(encoding="utf-8"))
                self.assertIsNone(meta["caller"]["role"])
                self.assertEqual(meta["depth"], 1)
                boot = (intern_dir / "BOOT.md").read_text(encoding="utf-8")
                self.assertIn("被最上層呼叫", boot)
                self.assertIn("隊伍內皆可叫（不限制）", boot)
                self.assertNotIn("None", boot)
                jtxt = (intern_dir / "journal.md").read_text(encoding="utf-8")
                self.assertIn("最上層", jtxt)
                self.assertNotIn("None", jtxt)

                # send & reply render "caller" / "最上層", NEVER "None"
                fx.run_cli(a2a, ["send", intern_res["run_id"], "--type", "answer", "--text", "ok"])
                (intern_dir / "retro.md").write_text("retro\n", encoding="utf-8")
                fx.run_cli(a2a, ["reply", "--run", str(intern_dir), "--type", "result", "--text", "done"])
                jtxt2 = (intern_dir / "journal.md").read_text(encoding="utf-8")
                self.assertNotIn("None", jtxt2)
                msgs = [json.loads(l) for l in (intern_dir / "messages.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
                self.assertEqual(msgs[0]["from"], "caller")
                self.assertEqual(msgs[-1]["to"], "caller")

                # 2) intern has omitted can_call -> can call runner (in team), depth=2
                out_c, _ = fx.run_cli(a2a, ["call", "runner", "--from-run", str(intern_dir), "--file", str(task)])
                child_res = json.loads(out_c)
                cmeta = json.loads((Path(child_res["run_dir"]) / "meta.json").read_text(encoding="utf-8"))
                self.assertEqual(cmeta["depth"], 2)
                self.assertEqual(cmeta["caller"]["role"], "intern")

                # 3) runner has can_call: [] -> forbidden to call researcher
                with self.assertRaises(SystemExit) as cm:
                    fx.run_cli(a2a, ["call", "researcher", "--from-run", child_res["run_dir"], "--file", str(task)])
                self.assertEqual(cm.exception.code, 2)

                # 4) v3.3: same role may call itself (new instance); only max_depth bounds the chain
                same = json.loads(fx.run_cli(a2a, ["call", "intern", "--from-run", str(intern_dir), "--file", str(task)])[0])
                smeta = json.loads((Path(same["run_dir"]) / "meta.json").read_text(encoding="utf-8"))
                self.assertEqual(smeta["caller"]["role"], "intern")
                self.assertNotEqual(same["run_dir"], str(intern_dir))
                # same-role chain keeps going until max_depth (3), then refused
                cur = same["run_dir"]
                while json.loads((Path(cur) / "meta.json").read_text(encoding="utf-8"))["depth"] < 3:
                    cur = json.loads(fx.run_cli(a2a, ["call", "intern", "--from-run", cur, "--file", str(task)])[0])["run_dir"]
                with self.assertRaises(SystemExit) as cm:
                    fx.run_cli(a2a, ["call", "intern", "--from-run", cur, "--file", str(task)])
                self.assertEqual(cm.exception.code, 2)

                # 5) callable_by: [researcher] rejects intern, but ALLOWS untyped top-level
                self._set_role_fields(fx, "reporter", callable_by=["researcher"])
                with self.assertRaises(SystemExit) as cm:
                    fx.run_cli(a2a, ["call", "reporter", "--from-run", str(intern_dir), "--file", str(task)])
                self.assertEqual(cm.exception.code, 2)
                top_rep_out, _ = fx.run_cli(a2a, ["call", "reporter", "--file", str(task)])
                self.assertEqual(json.loads(top_rep_out)["status"], "working")

                # 6) roles prints '*' for omitted can_call
                roles_out, _ = fx.run_cli(a2a, ["roles"])
                self.assertIn("can_call=*", roles_out)

                # 7) "master" in callable_by or can_call causes exit 2 in BOTH call and team check
                self._set_role_fields(fx, "reporter", callable_by=["master"])
                with self.assertRaises(SystemExit) as cm:
                    fx.run_cli(a2a, ["call", "reporter", "--file", str(task)])
                self.assertEqual(cm.exception.code, 2)
                with self.assertRaises(SystemExit) as cm:
                    fx.run_cli(a2a, ["team", "check"])
                self.assertEqual(cm.exception.code, 2)
        finally:
            fx.cleanup()

    def test_depth_limit_and_depth0_cycle(self):
        fx = IsolatedA2A().setup()
        try:
            task = fx.proj_dir / "t.md"
            task.write_text("depth", encoding="utf-8")
            # Allow chain: intern -> researcher -> runner (with runner allowed to call reporter)
            self._set_role_fields(fx, "runner", can_call=["reporter", "stock_data_collector"])
            with fx.activate() as a2a:
                # Simulate depth-0 run (role=intern)
                d0 = fx.ws_root / "intern_temp" / "d0_as"
                d0.mkdir(parents=True)
                (d0 / "meta.json").write_text(json.dumps({
                    "run_id": "intern/d0_as", "role": "intern", "depth": 0, "status": "working",
                    "caller": {"role": None, "run": None, "pane": None}, "parent_run": None,
                    "children": [], "ws": (fx.ws_root / "intern_temp").as_posix(), "path": d0.as_posix(),
                    "pane": "w0:p1", "agent": None, "team": (fx.proj_dir / "a2a_team.yaml").as_posix(),
                }), encoding="utf-8")

                # v3.3: depth-0 role may call its own role (depth 1)
                self_call = json.loads(fx.run_cli(a2a, ["call", "intern", "--from-run", str(d0), "--file", str(task)])[0])["run_dir"]
                self.assertEqual(json.loads((Path(self_call) / "meta.json").read_text(encoding="utf-8"))["depth"], 1)

                # Depth 1 (researcher) -> Depth 2 (runner) -> Depth 3 (reporter) allowed when max_depth=3
                r1 = json.loads(fx.run_cli(a2a, ["call", "researcher", "--from-run", str(d0), "--file", str(task)])[0])["run_dir"]
                self.assertEqual(json.loads((Path(r1) / "meta.json").read_text(encoding="utf-8"))["depth"], 1)
                r2 = json.loads(fx.run_cli(a2a, ["call", "runner", "--from-run", r1, "--file", str(task)])[0])["run_dir"]
                self.assertEqual(json.loads((Path(r2) / "meta.json").read_text(encoding="utf-8"))["depth"], 2)
                r3 = json.loads(fx.run_cli(a2a, ["call", "reporter", "--from-run", r2, "--file", str(task)])[0])["run_dir"]
                self.assertEqual(json.loads((Path(r3) / "meta.json").read_text(encoding="utf-8"))["depth"], 3)

                # Depth 4 exceeds max_depth=3 -> exit 2
                self._set_role_fields(fx, "reporter", can_call=["stock_data_collector"])
                with self.assertRaises(SystemExit) as cm:
                    fx.run_cli(a2a, ["call", "stock_data_collector", "--from-run", r3, "--file", str(task)])
                self.assertEqual(cm.exception.code, 2)
        finally:
            fx.cleanup()


if __name__ == "__main__":
    unittest.main()
