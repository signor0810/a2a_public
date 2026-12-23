"""Tests for att['cwd'] separation, cwd_mode=run, ancestor checks, and mixed-mode retry (Step 2.1)."""
import json
import subprocess
import unittest
from pathlib import Path

import yaml

from fixtures import IsolatedA2A


class CwdModeTests(unittest.TestCase):
    def _set_cwd_mode(self, fx, agent_key, mode):
        cfg_p = fx.root / "a2a.config.yaml"
        cfg = yaml.safe_load(cfg_p.read_text(encoding="utf-8"))
        cfg["agents"][agent_key]["cwd_mode"] = mode
        cfg_p.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    def test_run_mode_isolation_and_ws_root_refusal_and_ancestor_warning(self):
        fx = IsolatedA2A().setup()
        try:
            self._set_cwd_mode(fx, "claude", "run")
            ws_runner = fx.ws_root / "runner_temp"
            task = fx.proj_dir / "t.md"
            task.write_text("do task", encoding="utf-8")

            # 1) Clean launch in cwd_mode=run writes settings/skills inside <run>/, NOT <ws>/
            with fx.activate() as a2a:
                out, _ = fx.run_cli(a2a, ["call", "runner", "--agent", "claude", "--file", str(task)])
                res = json.loads(out)
                rdir = Path(res["run_dir"])
                meta = json.loads((rdir / "meta.json").read_text(encoding="utf-8"))
                self.assertEqual(meta["ws"], ws_runner.as_posix())
                self.assertEqual(meta["attempts"][0]["cwd"], rdir.as_posix())
                self.assertTrue((rdir / ".a2a" / "claude_settings.json").exists())
                self.assertTrue((rdir / ".claude" / "skills").exists())
                self.assertFalse((ws_runner / ".claude").exists())
                self.assertFalse((ws_runner / ".a2a").exists())

                # 2) Strict ancestor marker logs warning to journal without blocking
                (fx.ws_root / "CLAUDE.md").write_text("# strict ancestor\n", encoding="utf-8")
                fx.seed_fake_session("claude", fx.ws_root / "intern_temp", "sess-anc")
                out2, _ = fx.run_cli(a2a, ["call", "intern", "--agent", "claude", "--file", str(task)])
                res2 = json.loads(out2)
                rdir2 = Path(res2["run_dir"])
                meta2 = json.loads((rdir2 / "meta.json").read_text(encoding="utf-8"))
                self.assertEqual(meta2["status"], "working")
                jtxt = (rdir2 / "journal.md").read_text(encoding="utf-8")
                self.assertIn("上層祖先目錄存在 claude 會繼承的設定", jtxt)

                # doctor flags strict ancestor as problem
                orig_sub = subprocess.run
                subprocess.run = lambda cmd, *a, **kw: (
                    subprocess.CompletedProcess(cmd, 0, stdout="herdr 0.8.2\n", stderr="")
                    if cmd == ["herdr", "--version"] else orig_sub(cmd, *a, **kw)
                )
                try:
                    with self.assertRaises(SystemExit) as cm:
                        fx.run_cli(a2a, ["doctor"])
                    self.assertEqual(cm.exception.code, 1)
                finally:
                    subprocess.run = orig_sub
                (fx.ws_root / "CLAUDE.md").unlink()

                # 3) Marker in <ws> root causes launch_failed with --clean-ws instruction
                (fx.ws_root / "intern_temp" / ".claude").mkdir(parents=True, exist_ok=True)
                out3, _ = fx.run_cli(a2a, ["call", "intern", "--agent", "claude", "--file", str(task)])
                res3 = json.loads(out3)
                rdir3 = Path(res3["run_dir"])
                meta3 = json.loads((rdir3 / "meta.json").read_text(encoding="utf-8"))
                self.assertEqual(meta3["status"], "launch_failed")
                self.assertIn("doctor --clean-ws intern", (rdir3 / "journal.md").read_text(encoding="utf-8"))

                # 4) setup skips writing files into <ws> root when cwd_mode=run
                setup_out, _ = fx.run_cli(a2a, ["setup", "researcher", "--agent", "claude"])
                setup_res = json.loads(setup_out)
                self.assertTrue(setup_res.get("skipped"))
                self.assertFalse((fx.ws_root / "researcher_temp" / ".claude").exists())
        finally:
            fx.cleanup()

    def test_mixed_mode_retry_collects_sessions_from_attempt_cwd(self):
        fx = IsolatedA2A().setup()
        try:
            task = fx.proj_dir / "t.md"
            task.write_text("mixed retry", encoding="utf-8")
            ws_runner = fx.ws_root / "runner_temp"

            # Attempt 1: agy in ws mode
            with fx.activate() as a2a:
                fx.seed_fake_session("agy", ws_runner, "sess-w1_p1")
                out, _ = fx.run_cli(a2a, ["call", "runner", "--agent", "agy", "--file", str(task)])
                res = json.loads(out)
                rdir = Path(res["run_dir"])
                rid = res["run_id"]
                meta1 = json.loads((rdir / "meta.json").read_text(encoding="utf-8"))
                self.assertEqual(meta1["attempts"][0]["cwd"], ws_runner.as_posix())
                # Clean runner_temp before switching claude to run mode & retrying onto run_dir
                fx.run_cli(a2a, ["doctor", "--clean-ws", "runner"])

            self._set_cwd_mode(fx, "claude", "run")
            with fx.activate() as a2a:
                fx.seed_fake_session("claude", rdir, "sess-w1_p2")
                fx.run_cli(a2a, ["retry", rid, "--agent", "claude"])
                (rdir / "retro.md").write_text("done\n", encoding="utf-8")
                fx.run_cli(a2a, ["reply", "--run", str(rdir), "--type", "result", "--text", "ok"])
                fx.run_cli(a2a, ["close", rid, "--verdict", "accepted"])

            meta2 = json.loads((rdir / "meta.json").read_text(encoding="utf-8"))
            self.assertEqual(len(meta2["attempts"]), 2)
            self.assertEqual(meta2["attempts"][0]["cwd"], ws_runner.as_posix())
            self.assertEqual(meta2["attempts"][1]["cwd"], rdir.as_posix())
            self.assertTrue(Path(meta2["attempts"][0]["session_file"]).exists())
            self.assertTrue(Path(meta2["attempts"][1]["session_file"]).exists())
        finally:
            fx.cleanup()


if __name__ == "__main__":
    unittest.main()
