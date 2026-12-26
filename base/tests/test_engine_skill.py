"""C: the a2a caller manual is held by the engine and injected only into roles that may call others."""
import json
import subprocess
import unittest
from pathlib import Path

from fixtures import IsolatedA2A


class EngineSkillTests(unittest.TestCase):
    def setUp(self):
        self.fx = IsolatedA2A().setup()
        self.task = self.fx.proj_dir / "t.md"
        self.task.write_text("task", encoding="utf-8")

    def tearDown(self):
        self.fx.cleanup()

    def call(self, a2a, role):
        return Path(json.loads(self.fx.run_cli(a2a, ["call", role, "--file", str(self.task)])[0])["run_dir"])

    def test_injected_for_callers_not_for_one_way_workers(self):
        # researcher carries its own (stale) a2a skill: it must not reach role/ and the engine copy must win
        own = self.fx.roles_root / "researcher" / "skills" / "a2a"
        own.mkdir(parents=True)
        (own / "SKILL.md").write_text("---\nname: a2a\n---\nSTALE COPY\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(own.parent.parent), "add", "-A"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(own.parent.parent), "commit", "-qm", "stale"], check=True, capture_output=True)
        with self.fx.activate() as a2a:
            r = self.call(a2a, "researcher")      # can_call: [runner], claude
            w = self.call(a2a, "runner")          # can_call: [], agy
        self.assertFalse((r / "role" / "skills" / "a2a").exists())
        got = (r.parent / ".claude" / "skills" / "a2a" / "SKILL.md").read_text(encoding="utf-8")
        self.assertNotIn("STALE COPY", got)
        self.assertIn("引擎提供", got)
        self.assertIn("skill `a2a`", (r / "BOOT.md").read_text(encoding="utf-8"))
        self.assertFalse((w.parent / ".agents" / "skills" / "a2a").exists())
        self.assertNotIn("skill `a2a`", (w / "BOOT.md").read_text(encoding="utf-8"))

    def test_team_check_warns_about_role_copy(self):
        own = self.fx.roles_root / "researcher" / "skills" / "a2a"
        own.mkdir(parents=True)
        (own / "SKILL.md").write_text("x", encoding="utf-8")
        with self.fx.activate() as a2a:
            out, _ = self.fx.run_cli(a2a, ["team", "check"])
        self.assertIn("skills/a2a", out)


if __name__ == "__main__":
    unittest.main()
