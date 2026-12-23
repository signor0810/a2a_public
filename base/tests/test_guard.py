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


class SaveEvalGuardTests(unittest.TestCase):
    """E-8: two delivered runs of one role; saving a case from the first must not trip the guard of the second."""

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

    def stashes(self):
        import subprocess
        return subprocess.run(["git", "-C", str(self.pkg), "stash", "list"], capture_output=True, text=True).stdout

    def test_close_and_save_one_after_the_other(self):
        with self.fx.activate() as a2a:
            (r1, _), (r2, d2) = self.delivered(a2a), self.delivered(a2a)
            c1 = Path(self.close(a2a, r1, "--save-eval")["eval_case"])
            c2 = Path(self.close(a2a, r2, "--save-eval")["eval_case"])
            self.assertTrue((c1 / "case.yaml").is_file() and (c2 / "case.yaml").is_file())
            self.assertEqual(self.violations(d2), [])
            self.assertEqual(self.stashes(), "")

    def test_real_tampering_is_still_stashed_and_the_saved_case_stays(self):
        with self.fx.activate() as a2a:
            (r1, _), (r2, d2) = self.delivered(a2a), self.delivered(a2a)
            case = Path(self.close(a2a, r1, "--save-eval")["eval_case"])
            (self.pkg / "ROLE.md").write_text("# tampered\n", encoding="utf-8")
            fake = self.pkg / "evals" / "cases" / "fake"
            fake.mkdir()
            (fake / "result.md").write_text("fake\n", encoding="utf-8")
            self.close(a2a, r2)
            self.assertEqual((self.pkg / "ROLE.md").read_text(encoding="utf-8"), "# Runner\n")
            self.assertFalse((fake / "result.md").exists())
            self.assertTrue((case / "result.md").is_file())
            self.assertEqual([v["kind"] for v in self.violations(d2)], ["stashed"])

    def test_changing_a_saved_case_is_caught(self):
        with self.fx.activate() as a2a:
            (r1, _), (r2, d2) = self.delivered(a2a), self.delivered(a2a)
            case = Path(self.close(a2a, r1, "--save-eval")["eval_case"])
            (case / "result.md").write_text("changed\n", encoding="utf-8")
            self.close(a2a, r2)
            self.assertEqual([v["kind"] for v in self.violations(d2)], ["stashed"])

    def test_saving_again_keeps_files_added_by_hand(self):
        with self.fx.activate() as a2a:
            r1, _ = self.delivered(a2a)
            case = Path(self.close(a2a, r1, "--save-eval")["eval_case"])
            (case / "inputs").mkdir()
            (case / "inputs" / "a.txt").write_text("a", encoding="utf-8")
            self.fx.run_cli(a2a, ["save-eval", r1])
            self.assertTrue((case / "inputs" / "a.txt").is_file())

    def test_one_repo_for_all_roles(self):
        """Layout of this repo: the package is a subfolder; an unrelated case next to the saved one still shows."""
        import subprocess
        repo = self.fx.tmp / "mono"
        pkg = repo / "roles" / "x"
        (pkg / "evals").mkdir(parents=True)
        (pkg / "ROLE.md").write_text("# x\n", encoding="utf-8")
        for args in (["init", "-q"], ["config", "user.name", "t"], ["config", "user.email", "t@example.com"],
                     ["add", "-A"], ["commit", "-q", "-m", "x"]):
            subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
        with self.fx.activate():
            from a2a_lib import store
            ours = pkg / "evals" / "cases" / "ours"
            ours.mkdir(parents=True)
            (ours / "task.md").write_text("t\n", encoding="utf-8")
            store.record_saved_eval(pkg, "ours", ours)
            self.assertEqual(store.guard_state(pkg)[1], "")
            self.assertNotEqual(store.pkg_state(pkg)[1], "")        # `a2a roles` still says DIRTY: commit it
            other = pkg / "evals" / "cases" / "other"
            other.mkdir()
            (other / "task.md").write_text("t\n", encoding="utf-8")
            self.assertIn("evals/", store.guard_state(pkg)[1])
            self.assertTrue(store.stash_pkg(pkg, "m", store.guard_skip(pkg)))
            self.assertTrue((ours / "task.md").is_file())
            self.assertFalse((other / "task.md").exists())


class LocalRegistryTests(unittest.TestCase):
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
