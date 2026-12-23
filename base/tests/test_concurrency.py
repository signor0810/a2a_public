"""Concurrency, locking, atomic write, and 1.3 bug-fix tests."""
import json
import multiprocessing
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

from fixtures import BIN_DIR, IsolatedA2A


def _worker_reply_process(a2a_root, run_dir, idx):
    """Subprocess worker that runs `a2a reply --type progress` concurrently."""
    env = os.environ.copy()
    env["A2A_ROOT"] = str(a2a_root)
    env["A2A_NO_RING"] = "1"
    env["A2A_DRY_HERDR"] = "1"
    if str(BIN_DIR) not in sys.path:
        sys.path.insert(0, str(BIN_DIR))
    p = subprocess.run(
        [sys.executable, str(BIN_DIR / "a2a.py"), "reply", "--type", "progress", "--text", f"msg-{idx}", "--run", str(run_dir)],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return p.returncode, p.stdout, p.stderr


class ConcurrencyAndBugFixTests(unittest.TestCase):
    def test_pid_alive_and_stale_lock_handling(self):
        fx = IsolatedA2A().setup()
        try:
            with fx.activate():
                from a2a_lib.store import _pid_alive, locked

                # Current process is alive
                self.assertTrue(_pid_alive(os.getpid()))
                # Invalid / exited subprocess PID is dead
                p = subprocess.Popen([sys.executable, "-c", "pass"])
                p.wait(timeout=10)
                self.assertFalse(_pid_alive(p.pid))

                # 1. Live PID + old mtime must NOT be stolen -> TimeoutError
                target = fx.root / "state" / "test_live.json"
                lock_path = Path(str(target) + ".lock")
                lock_path.write_text(json.dumps({"pid": os.getpid(), "host": __import__("socket").gethostname(), "ts": 0}), encoding="utf-8")
                old = time.time() - 60
                os.utime(lock_path, (old, old))
                with self.assertRaises(TimeoutError):
                    with locked(target, timeout=0.08, stale=10.0):
                        pass
                lock_path.unlink(missing_ok=True)

                # 2. Empty/partial fresh lock must be waited (not stolen while age <= stale)
                lock_path.write_text("", encoding="utf-8")
                with self.assertRaises(TimeoutError):
                    with locked(target, timeout=0.08, stale=10.0):
                        pass
                lock_path.unlink(missing_ok=True)

                # 3. Dead PID + old mtime MUST be stolen cleanly
                lock_path.write_text(json.dumps({"pid": p.pid, "host": __import__("socket").gethostname(), "ts": 0}), encoding="utf-8")
                os.utime(lock_path, (old, old))
                with locked(target, timeout=1.0, stale=10.0):
                    self.assertTrue(lock_path.exists())
                self.assertFalse(lock_path.exists())
        finally:
            fx.cleanup()

    def test_cmd_call_missing_file_creates_no_run_dir(self):
        fx = IsolatedA2A().setup()
        try:
            with fx.activate() as a2a:
                ws = fx.ws_root / "runner_temp"
                self.assertFalse(ws.exists())
                with self.assertRaises(FileNotFoundError):
                    fx.run_cli(a2a, ["call", "runner", "--file", str(fx.proj_dir / "does_not_exist.md")])
                self.assertFalse(ws.exists(), "cmd_call created workspace before reading --file")
        finally:
            fx.cleanup()

    def test_team_report_empty_mcp_json_is_false(self):
        fx = IsolatedA2A().setup()
        try:
            with fx.activate():
                from a2a_lib.admin import team_report

                _, rows, _, _ = team_report(fx.proj_dir / "a2a_team.yaml")
                by_role = {r["role"]: r for r in rows}
                self.assertFalse(by_role["intern"]["mcp"])
                self.assertTrue(by_role["stock_data_collector"]["mcp"])
        finally:
            fx.cleanup()

    def test_cmd_retry_sets_retrying_before_closing_pane(self):
        fx = IsolatedA2A().setup()
        try:
            task_file = fx.proj_dir / "task.md"
            task_file.write_text("# Task\nRun.\n", encoding="utf-8")
            with fx.activate() as a2a:
                out_s, _ = fx.run_cli(a2a, ["call", "runner", "--agent", "claude", "--file", str(task_file)])
                run_dir = Path(json.loads(out_s)["run_dir"])
                observed_statuses = []
                orig_handle = fx.herdr.handle

                def spy_handle(args):
                    if tuple(args[:2]) == ("pane", "close"):
                        m = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
                        observed_statuses.append((m["status"], m["agent"], m["pane"]))
                    return orig_handle(args)

                fx.herdr.handle = spy_handle
                fx.run_cli(a2a, ["retry", str(run_dir), "--agent", "agy"])
                self.assertEqual(observed_statuses, [("retrying", None, None)])
        finally:
            fx.cleanup()

    def test_five_concurrent_replies_sequential_msg_seq(self):
        fx = IsolatedA2A().setup()
        try:
            task_file = fx.proj_dir / "task.md"
            task_file.write_text("# Task\nParent + children.\n", encoding="utf-8")
            with fx.activate() as a2a:
                p_out, _ = fx.run_cli(a2a, ["call", "researcher", "--no-launch", "--file", str(task_file)])
                parent_dir = Path(json.loads(p_out)["run_dir"])
                child_dirs = []
                for i in range(5):
                    c_out, _ = fx.run_cli(a2a, [
                        "call", "runner", "--no-launch", "--from-run", str(parent_dir), "--file", str(task_file)
                    ])
                    child_dirs.append(Path(json.loads(c_out)["run_dir"]))
                    (child_dirs[-1] / "retro.md").write_text("done\n", encoding="utf-8")

            # Launch 5 concurrent subprocesses replying to the SAME parent run AND 5 children replying result (updating parent waiting_child -> working)
            procs = []
            env = os.environ.copy()
            env["A2A_ROOT"] = str(fx.root)
            env["A2A_NO_RING"] = "1"
            env["A2A_DRY_HERDR"] = "1"
            res_file = fx.proj_dir / "child_res.md"
            res_file.write_text("---\nrun_id: x\nstatus: succeeded\nrevision: 0\n---\nok\n", encoding="utf-8")
            for i in range(5):
                procs.append(subprocess.Popen(
                    [sys.executable, str(BIN_DIR / "a2a.py"), "reply", "--type", "progress",
                     "--text", f"p-{i}", "--run", str(parent_dir)],
                    env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                ))
            for i, cdir in enumerate(child_dirs):
                procs.append(subprocess.Popen(
                    [sys.executable, str(BIN_DIR / "a2a.py"), "reply", "--type", "result",
                     "--file", str(res_file), "--run", str(cdir)],
                    env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                ))
            for p in procs:
                out, err = p.communicate(timeout=20)
                self.assertEqual(p.returncode, 0, f"subprocess failed: {out}\n{err}")

            meta = json.loads((parent_dir / "meta.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["msg_seq"], 6)
            seqs = [json.loads(l)["seq"] for l in (parent_dir / "messages.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(seqs, [1, 2, 3, 4, 5, 6])
        finally:
            fx.cleanup()


if __name__ == "__main__":
    unittest.main()
