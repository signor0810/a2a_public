"""Tests for a2a doctor (env, --clean-ws, --agent, --reindex) (Step 1.7a)."""
import json
import subprocess
import unittest
import uuid
from pathlib import Path

from fixtures import IsolatedA2A


class DoctorTests(unittest.TestCase):
    def test_doctor_env_clean_ws_and_agent_mocked(self):
        fx = IsolatedA2A().setup()
        try:
            # Plant residual files in runner_temp root & direct herdr agent prompt in projTest
            ws_runner = fx.ws_root / "runner_temp"
            (ws_runner / ".claude" / "skills").mkdir(parents=True)
            (ws_runner / ".claude" / "skills" / "old.txt").write_text("stale", encoding="utf-8")
            (ws_runner / ".a2a").mkdir()
            (ws_runner / ".a2a" / "claude_settings.json").write_text("{}", encoding="utf-8")
            (fx.proj_dir / "bad_bridge.py").write_text('subprocess.run(["herdr", "agent", "prompt", "w0:p1", "hi"])\n', encoding="utf-8")

            with fx.activate() as a2a:
                orig_sub = subprocess.run

                def fake_herdr_ver(cmd, *args, **kwargs):
                    if isinstance(cmd, list) and cmd == ["herdr", "--version"]:
                        return subprocess.CompletedProcess(cmd, 0, stdout="herdr 0.8.2\n", stderr="")
                    return orig_sub(cmd, *args, **kwargs)

                subprocess.run = fake_herdr_ver
                try:
                    env_out, _ = fx.run_cli(a2a, ["doctor"])
                finally:
                    subprocess.run = orig_sub
                env_json = json.loads(env_out)
                self.assertTrue(env_json["ok"])
                self.assertEqual(env_json["herdr"], "herdr 0.8.2")
                self.assertIn("runner", env_json["ancestor_inherit"])
                self.assertTrue(any("bad_bridge.py" in h for h in env_json["direct_herdr_prompt"]))

                # --clean-ws runner
                clean_out, _ = fx.run_cli(a2a, ["doctor", "--clean-ws", "runner"])
                clean_json = json.loads(clean_out)
                self.assertIn("runner", clean_json["cleaned"])
                self.assertFalse((ws_runner / ".claude").exists())
                self.assertFalse((ws_runner / ".a2a").exists())
                self.assertTrue((ws_runner / "_legacy").exists())

                # --agent claude (using mocked herdr + seeded fake session)
                fx.seed_fake_session("claude", fx.ws_root / "_doctor_temp", str(uuid.UUID(int=1)))
                doc_ag_out, _ = fx.run_cli(a2a, ["doctor", "--agent", "claude"])
                ag_json = json.loads(doc_ag_out)
                self.assertTrue(ag_json["ok"])
                self.assertEqual(ag_json["startup"], "ready")
                self.assertTrue(ag_json["session_collected"])
        finally:
            fx.cleanup()


if __name__ == "__main__":
    unittest.main()
