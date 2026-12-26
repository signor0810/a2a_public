"""D: new-role copies intern (promote / review-pack were removed 2026-12-13)."""
import json
import subprocess
import unittest
from pathlib import Path

import yaml

from fixtures import IsolatedA2A


class EvolveTests(unittest.TestCase):
    def setUp(self):
        self.fx = IsolatedA2A().setup()
        self.task = self.fx.proj_dir / "t.md"
        self.task.write_text("profile the csv", encoding="utf-8")

    def tearDown(self):
        self.fx.cleanup()

    def cli(self, a2a, *argv):
        return json.loads(self.fx.run_cli(a2a, list(argv))[0])

    def code(self, a2a, *argv):
        with self.assertRaises(SystemExit) as cm:
            self.fx.run_cli(a2a, list(argv))
        return cm.exception.code

    def finish(self, a2a, role):
        r = self.cli(a2a, "call", role, "--file", str(self.task))
        d = Path(r["run_dir"])
        (d / "work" / "out.md").write_text("x", encoding="utf-8")
        (d / "retro.md").write_text("建議：把 profile 步驟做成 skill", encoding="utf-8")
        self.fx.run_cli(a2a, ["reply", "--run", str(d), "--type", "result", "--text", "---\nstatus: succeeded\n---\ndone"])
        self.fx.run_cli(a2a, ["close", r["run_id"], "--verdict", "accepted"])
        return r

    def test_new_role_copies_intern(self):
        own = self.fx.roles_root / "intern" / "skills" / "a2a"
        own.mkdir(parents=True)
        (own / "SKILL.md").write_text("old", encoding="utf-8")
        with self.fx.activate() as a2a:
            out = self.cli(a2a, "new-role", "alpha")
        pkg = Path(out["package"])
        rc = yaml.safe_load((pkg / "role.yaml").read_text(encoding="utf-8"))
        self.assertEqual((rc["name"], rc["version"]), ("alpha", 1))
        self.assertNotIn("workspace", rc)                                   # every machine uses its own workspace_fallback
        self.assertIn("TODO", rc["purpose"])
        self.assertEqual(rc["runtime"]["default"]["agent"], "claude")      # inherited from intern
        role_md = (pkg / "ROLE.md").read_text(encoding="utf-8")
        self.assertIn("# alpha", role_md)                                   # skeleton, not intern's ROLE.md
        self.assertIn("## 完成條件", role_md)
        self.assertEqual(rc["can_call"], [])
        self.assertFalse((pkg / "skills" / "a2a").exists())
        self.assertFalse((pkg / "skills" / "TEMPLATE_SKILL.md").exists())
        self.assertTrue((pkg / ".git").exists())   # commit needs a git identity, absent in the isolated root
        self.assertIn("alpha:", (self.fx.root / "registry.yaml").read_text(encoding="utf-8"))
        with self.fx.activate() as a2a:
            self.assertNotEqual(self.code(a2a, "new-role", "alpha"), 0)
            self.assertNotEqual(self.code(a2a, "new-role", "beta", "--from", "nosuch"), 0)


if __name__ == "__main__":
    unittest.main()
