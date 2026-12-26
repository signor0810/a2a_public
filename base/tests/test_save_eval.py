"""save-eval while other runs of the same role are open, and saving a case twice."""
import json
import unittest
from pathlib import Path

from fixtures import IsolatedA2A


class SaveEvalTests(unittest.TestCase):
    def setUp(self):
        self.fx = IsolatedA2A().setup()
        self.addCleanup(self.fx.cleanup)
        self.task = self.fx.proj_dir / "task.md"
        self.task.write_text("# Task\nx\n", encoding="utf-8")
        self.pkg = self.fx.roles_root / "runner"

    def delivered(self, a2a):
        r = json.loads(self.fx.run_cli(a2a, ["call", "runner", "--file", str(self.task)])[0])
        d = Path(r["run_dir"])
        (d / "retro.md").write_text("retro\n", encoding="utf-8")
        (d / "work").mkdir(exist_ok=True)
        (d / "work" / "result.md").write_text("done\n", encoding="utf-8")
        self.fx.run_cli(a2a, ["reply", "--type", "result", "--file", str(d / "work" / "result.md"), "--run", str(d)])
        return r["run_id"], d

    def close(self, a2a, rid, *extra):
        return json.loads(self.fx.run_cli(a2a, ["close", rid, "--verdict", "accepted", *extra])[0])

    def violations(self, d):
        return json.loads((d / "meta.json").read_text(encoding="utf-8")).get("violations") or []

    def test_close_and_save_one_after_the_other(self):
        with self.fx.activate() as a2a:
            (r1, _), (r2, d2) = self.delivered(a2a), self.delivered(a2a)
            c1 = Path(self.close(a2a, r1, "--save-eval")["eval_case"])
            c2 = Path(self.close(a2a, r2, "--save-eval")["eval_case"])
            self.assertTrue((c1 / "case.yaml").is_file() and (c2 / "case.yaml").is_file())
            self.assertEqual(self.violations(d2), [])

    def test_saving_again_keeps_files_added_by_hand(self):
        with self.fx.activate() as a2a:
            r1, _ = self.delivered(a2a)
            case = Path(self.close(a2a, r1, "--save-eval")["eval_case"])
            (case / "inputs").mkdir()
            (case / "inputs" / "a.txt").write_text("a", encoding="utf-8")
            self.fx.run_cli(a2a, ["save-eval", r1])
            self.assertTrue((case / "inputs" / "a.txt").is_file())

    def test_private_roles_come_from_registry_local(self):
        fx = IsolatedA2A().setup()
        self.addCleanup(fx.cleanup)
        with fx.activate():
            from a2a_lib import store
            shared = set(store.registry()["roles"])
            local = store.REGISTRY.with_name("registry.local.yaml")
            local.write_text("roles:\n  mine: ../elsewhere/mine\n", encoding="utf-8")
            self.assertEqual(set(store.registry()["roles"]), shared | {"mine"})
            self.assertNotIn("mine", store.REGISTRY.read_text(encoding="utf-8"))
            local.write_text("roles: [", encoding="utf-8")
            with self.assertRaises(SystemExit):
                store.registry()


if __name__ == "__main__":
    unittest.main()
