"""Tests for herdr.ring per-pane lock/throttle, a2a notify, inbox, ack, and watch retry (Step 1.6)."""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from fixtures import BIN_DIR, IsolatedA2A


class RingAndNotifyTests(unittest.TestCase):
    def test_ten_concurrent_rings_throttled_and_safe_lock_name(self):
        fx = IsolatedA2A().setup()
        procs = []
        try:
            log_file = fx.tmp / "ring_calls.jsonl"
            helper_py = fx.tmp / "run_ring.py"
            helper_py.write_text(
                f"""import json, sys, time
from pathlib import Path
sys.path.insert(0, {str(BIN_DIR)!r})
import a2a_lib.herdr as h

log = Path({str(log_file)!r})
def fake_herdr(*args):
    if args[:2] == ("agent", "get"):
        return True, {{"result": {{"agent": {{"pane_id": "w0:p9", "agent_name": "master-abc", "agent_status": "working"}}}}}}
    if args[:2] == ("agent", "prompt"):
        with log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({{"ts": time.time(), "target": args[2], "text": args[3]}}) + "\\n")
        return True, {{}}
    return True, {{}}

h.herdr = fake_herdr
ok, res = h.ring(sys.argv[1], sys.argv[2])
assert ok, res
""",
                encoding="utf-8",
            )

            env = os.environ.copy()
            env["A2A_ROOT"] = str(fx.root)

            # Spawn 10 concurrent OS processes mixing pane_id ("w0:p9") and agent_name ("master-abc")
            for i in range(10):
                tgt = "w0:p9" if i % 2 == 0 else "master-abc"
                procs.append(subprocess.Popen(
                    [sys.executable, str(helper_py), tgt, f"bell-{i}"],
                    env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                ))
            results = [p.communicate(timeout=40) + (p.returncode,) for p in procs]
            for out, err, rc in results:
                self.assertEqual(rc, 0, f"ring proc failed: {out}\n{err}")

            # Verify safe lock filename was used (no ':' in ring state dir) and all 10 arrived >= 1.4s apart
            ring_files = list((fx.root / "state" / "ring").iterdir())
            self.assertTrue(any(f.name == "w0_p9.last" for f in ring_files))
            self.assertFalse(any(":" in f.name for f in ring_files))

            records = [json.loads(l) for l in log_file.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(records), 10)
            records.sort(key=lambda r: r["ts"])
            for a, b in zip(records, records[1:]):
                self.assertGreaterEqual(b["ts"] - a["ts"], 1.4, f"interval too short: {b['ts'] - a['ts']}")
        finally:
            for p in procs:
                if p.poll() is None:
                    p.kill()
                    p.wait()
            fx.cleanup()

    def test_notify_inbox_ack_and_watch_retry(self):
        fx = IsolatedA2A().setup()
        try:
            ext_file = fx.proj_dir / "job_summary.txt"
            ext_file.write_text("job finished 42 rows\n", encoding="utf-8")

            with fx.activate() as a2a:
                # Register master pane via inbox in projTest
                out_in, _ = fx.run_cli(a2a, ["inbox"])
                self.assertIn("(inbox empty)", out_in)
                self.assertTrue((fx.proj_dir / ".a2a" / "master_pane.json").exists())

                # 1. Notify when target pane has no live agent -> delivered=False, pending=True
                out_n1, _ = fx.run_cli(a2a, [
                    "notify", "--project", str(fx.proj_dir), "--source", "pm_job",
                    "--file", str(ext_file), "--text", "PM overnight job done",
                ])
                n1 = json.loads(out_n1)
                self.assertFalse(n1["delivered"])
                self.assertTrue(n1["pending"])
                self.assertEqual(n1["pane"], "w0:p1")

                # 2. Appears in inbox even before watch runs
                out_in2, _ = fx.run_cli(a2a, ["inbox"])
                self.assertIn(f"event:{n1['id']}", out_in2)
                self.assertIn("notify:pm_job", out_in2)

                # 3. Make w0:p1 live agent -> watch_once retries and delivers pending notify!
                fx.herdr.agents["w0:p1"] = {
                    "pane_id": "w0:p1", "agent_name": "master-top", "agent_status": "working",
                }
                watch_out, _ = fx.run_cli(a2a, ["watch", "--once"])
                self.assertIn(f"event:{n1['id']}: delivered pending notify", watch_out)

                # 4. Ack single event
                ack_out, _ = fx.run_cli(a2a, ["ack", f"event:{n1['id']}"])
                self.assertEqual(json.loads(ack_out)["acked_event"], n1["id"])
                out_in3, _ = fx.run_cli(a2a, ["inbox"])
                self.assertIn("(inbox empty)", out_in3)

                # 5. Notify again (now delivered=True) and ack via --events
                out_n2, _ = fx.run_cli(a2a, [
                    "notify", "--project", str(fx.proj_dir), "--source", "cron", "--text", "second event",
                ])
                n2 = json.loads(out_n2)
                self.assertTrue(n2["delivered"])
                self.assertFalse(n2["pending"])
                ack_all, _ = fx.run_cli(a2a, ["ack", "--events"])
                self.assertEqual(json.loads(ack_all)["acked_events"], [n2["id"]])
                out_in4, _ = fx.run_cli(a2a, ["inbox"])
                self.assertIn("(inbox empty)", out_in4)
        finally:
            fx.cleanup()


if __name__ == "__main__":
    unittest.main()
