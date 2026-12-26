"""Tests for state/active_runs.json cache, reindex, and watch auto-calibration (Step 1.4)."""
import json
import time
import unittest
from pathlib import Path

from fixtures import IsolatedA2A


class ActiveRunsTests(unittest.TestCase):
    def test_active_runs_lifecycle_and_reindex(self):
        fx = IsolatedA2A().setup()
        try:
            task_file = fx.proj_dir / "task.md"
            task_file.write_text("# Task\nActive cache test.\n", encoding="utf-8")
            res_file = fx.proj_dir / "res.md"
            res_file.write_text("---\nrun_id: x\nstatus: succeeded\nrevision: 0\n---\nOK\n", encoding="utf-8")

            with fx.activate() as a2a:
                # Start two runs
                r1 = json.loads(fx.run_cli(a2a, ["call", "runner", "--no-launch", "--file", str(task_file)])[0])
                r2 = json.loads(fx.run_cli(a2a, ["call", "intern", "--no-launch", "--file", str(task_file)])[0])

                cache_file = fx.root / "state" / "active_runs.json"
                self.assertTrue(cache_file.exists())
                cache = json.loads(cache_file.read_text(encoding="utf-8"))
                self.assertEqual(set(cache["runs"]), {r1["run_dir"], r2["run_dir"]})

                # Close r1 -> removed from cache, r2 stays
                (Path(r1["run_dir"]) / "retro.md").write_text("done\n", encoding="utf-8")
                fx.run_cli(a2a, ["reply", "--type", "result", "--file", str(res_file), "--run", r1["run_dir"]])
                fx.run_cli(a2a, ["close", r1["run_id"], "--verdict", "accepted"])

                cache = json.loads(cache_file.read_text(encoding="utf-8"))
                self.assertEqual(cache["runs"], [r2["run_dir"]])

                # list --active only reads active_runs.json; verify deleting cache + running doctor --reindex restores it
                cache_file.unlink()
                self.assertFalse(cache_file.exists())
                doc_out, _ = fx.run_cli(a2a, ["doctor", "--reindex"])
                doc_json = json.loads(doc_out)
                self.assertEqual(doc_json["reindexed"], [r2["run_dir"]])
                self.assertTrue(cache_file.exists())

                # Corrupt cache with closed r1 and missing r2 -> doctor --reindex repairs based on meta.json
                cache_file.write_text(json.dumps({"runs": [r1["run_dir"]], "last_reindex_ts": 0}), encoding="utf-8")
                fx.run_cli(a2a, ["doctor", "--reindex"])
                cache = json.loads(cache_file.read_text(encoding="utf-8"))
                self.assertEqual(cache["runs"], [r2["run_dir"]])

                # watch_once auto-reindexes when last_reindex_ts > 600s old
                cache_file.write_text(json.dumps({"runs": [r1["run_dir"]], "last_reindex_ts": time.time() - 700}), encoding="utf-8")
                fx.run_cli(a2a, ["watch", "--once"])
                cache = json.loads(cache_file.read_text(encoding="utf-8"))
                self.assertEqual(cache["runs"], [r2["run_dir"]])
        finally:
            fx.cleanup()


if __name__ == "__main__":
    unittest.main()
