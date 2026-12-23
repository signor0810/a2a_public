"""Tests for agent profile=minimal build_env, split --env propagation, and session collection (Step 2.4b)."""
import json
import re
import unittest
from pathlib import Path

import yaml

from fixtures import IsolatedA2A


class ProfileMinimalTests(unittest.TestCase):
    def test_build_env_and_claude_minimal_session_collection(self):
        fx = IsolatedA2A().setup()
        try:
            min_claude = fx.tmp / "profiles" / "minimal" / "claude"
            min_claude.mkdir(parents=True)   # a missing profile folder is refused at launch
            cfg_p = fx.root / "a2a.config.yaml"
            cfg = yaml.safe_load(cfg_p.read_text(encoding="utf-8"))
            cfg["vars"]["minimal_claude_dir"] = min_claude.as_posix()
            cfg["agents"]["claude"]["cwd_mode"] = "run"
            cfg["agents"]["claude"]["profile"] = "minimal"
            cfg_p.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

            task = fx.proj_dir / "t.md"
            task.write_text("minimal profile task", encoding="utf-8")

            with fx.activate() as a2a:
                from a2a_lib.adapters import get_adapter

                self.assertEqual(
                    get_adapter("claude").build_env("minimal", cfg["vars"]),
                    {"CLAUDE_CONFIG_DIR": min_claude.as_posix()},
                )
                self.assertEqual(
                    get_adapter("opencode").build_env("minimal", {}),
                    {"OPENCODE_CONFIG_DIR": "D:/a2a_profiles/minimal/opencode"},
                )
                self.assertEqual(
                    get_adapter("cursor").build_env("minimal", {}),
                    {"CURSOR_CONFIG_DIR": "D:/a2a_profiles/minimal/cursor"},
                )
                self.assertEqual(get_adapter("agy").build_env("minimal", {}), {})

                res = json.loads(fx.run_cli(a2a, ["call", "intern", "--agent", "claude", "--file", str(task)])[0])
                rdir = Path(res["run_dir"])
                split_calls = [c for c in fx.herdr.calls if c[:2] == ["pane", "split"]]
                self.assertTrue(split_calls)
                self.assertIn(f"CLAUDE_CONFIG_DIR={min_claude.as_posix()}", split_calls[-1])

                meta = json.loads((rdir / "meta.json").read_text(encoding="utf-8"))
                att = meta["attempts"][0]
                self.assertEqual(att["profile"], "minimal")
                self.assertEqual(att["env"], {"CLAUDE_CONFIG_DIR": min_claude.as_posix()})

                # Seed session .jsonl ONLY inside minimal profile directory (NOT default session_src)
                sid = att["session_id"]
                slug = re.sub(r"[^A-Za-z0-9]", "-", str(rdir))
                min_sess = min_claude / "projects" / slug / f"{sid}.jsonl"
                min_sess.parent.mkdir(parents=True, exist_ok=True)
                min_sess.write_text('{"type":"user","minimal":true}\n', encoding="utf-8")

                (rdir / "retro.md").write_text("retro\n", encoding="utf-8")
                fx.run_cli(a2a, ["reply", "--run", str(rdir), "--type", "result", "--text", "ok"])
                fx.run_cli(a2a, ["close", res["run_id"], "--verdict", "accepted"])

                meta_closed = json.loads((rdir / "meta.json").read_text(encoding="utf-8"))
                collected = Path(meta_closed["attempts"][0]["session_file"])
                self.assertTrue(collected.exists())
                self.assertIn("minimal", collected.read_text(encoding="utf-8"))
        finally:
            fx.cleanup()


if __name__ == "__main__":
    unittest.main()
