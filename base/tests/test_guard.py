"""Tests for scoped guard (.a2a/guard.json, other_role_dirty, dedup) (Step 1.5)."""
import json
import unittest
from pathlib import Path

from fixtures import IsolatedA2A


class ScopedGuardTests(unittest.TestCase):
    def test_guard_baseline_in_dot_a2a_and_other_role_dirty_dedup(self):
        fx = IsolatedA2A().setup()
        try:
            task_file = fx.proj_dir / "task.md"
            task_file.write_text("# Task\nGuard test.\n", encoding="utf-8")

            with fx.activate() as a2a:
                r1 = json.loads(fx.run_cli(a2a, ["call", "runner", "--file", str(task_file)])[0])
                r2 = json.loads(fx.run_cli(a2a, ["call", "intern", "--file", str(task_file)])[0])
                d1, d2 = Path(r1["run_dir"]), Path(r2["run_dir"])

                # Baseline is in .a2a/guard.json, NOT in meta.json
                self.assertTrue((d1 / ".a2a" / "guard.json").exists())
                m1 = json.loads((d1 / "meta.json").read_text(encoding="utf-8"))
                self.assertNotIn("pkg_baseline", m1)

                # Modify an unrelated role package (reporter) while runner & intern are running
                rep_readme = fx.roles_root / "reporter" / "ROLE.md"
                rep_readme.write_text("# Reporter modified\n", encoding="utf-8")

                # First watch tick: exactly 1 alert across both runs, reporter NOT stashed
                fx.run_cli(a2a, ["watch", "--once"])
                self.assertIn("modified", rep_readme.read_text(encoding="utf-8"))

                alerts_1 = list((d1 / "msgs").glob("*-alert.md"))
                alerts_2 = list((d2 / "msgs").glob("*-alert.md"))
                self.assertEqual(len(alerts_1) + len(alerts_2), 1)

                m1 = json.loads((d1 / "meta.json").read_text(encoding="utf-8"))
                self.assertEqual(m1["violations"][-1]["kind"], "other_role_dirty")
                self.assertFalse(m1["violations"][-1]["stashed"])

                # Second watch tick with no further changes: 0 new alerts
                fx.run_cli(a2a, ["watch", "--once"])
                self.assertEqual(
                    len(list((d1 / "msgs").glob("*-alert.md"))) + len(list((d2 / "msgs").glob("*-alert.md"))),
                    1,
                )

                # Now modify runner's OWN role package -> stashed + alert
                runner_role = fx.roles_root / "runner" / "ROLE.md"
                runner_role.write_text("# Runner tampered\n", encoding="utf-8")
                fx.run_cli(a2a, ["watch", "--once"])
                self.assertEqual(runner_role.read_text(encoding="utf-8"), "# Runner\n")
                m1 = json.loads((d1 / "meta.json").read_text(encoding="utf-8"))
                self.assertEqual(m1["violations"][-1]["kind"], "stashed")
                self.assertTrue(m1["violations"][-1]["stashed"])
        finally:
            fx.cleanup()


if __name__ == "__main__":
    unittest.main()
