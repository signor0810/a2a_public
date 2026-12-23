"""v3.2: token usage parsers, model-name check, agy /a2a skill file."""
import json
import tempfile
import unittest
from pathlib import Path

import sys

import fixtures

sys.path.insert(0, str(fixtures.BIN_DIR))
from a2a_lib import usage as U  # noqa: E402


def check_model_name(model, models):
    fx = fixtures.IsolatedA2A().setup()
    try:
        with fx.activate():
            from a2a_lib.admin import check_model_name as f
            return f(model, models)
    finally:
        fx.cleanup()


def _w(lines, suffix=".jsonl"):
    d = Path(tempfile.mkdtemp())
    f = d / f"t{suffix}"
    if suffix == ".json":
        f.write_text(json.dumps(lines), encoding="utf-8")
    else:
        f.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    return f


class UsageParserTests(unittest.TestCase):
    def test_claude_dedupes_content_blocks(self):
        u = {"input_tokens": 10, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 1000, "output_tokens": 5}
        f = _w([
            {"type": "user", "sessionId": "s"},
            {"type": "assistant", "requestId": "r1", "message": {"id": "m1", "model": "claude-sonnet-5-5", "usage": u}},
            {"type": "assistant", "requestId": "r1", "message": {"id": "m1", "model": "claude-sonnet-5-5", "usage": u}},
            {"type": "assistant", "requestId": "r2", "message": {"id": "m2", "model": "claude-sonnet-5-5", "usage": u}},
        ])
        s, kind = U.parse_file(f)
        self.assertEqual(kind, "claude")
        self.assertEqual((s["calls"], s["input"], s["cache_create"], s["cache_read"], s["output"]), (2, 20, 200, 2000, 10))
        self.assertEqual(s["peak_context"], 1110)

    def test_agy_transcript_full(self):
        f = _w([
            {"step_index": 0, "type": "USER_INPUT"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "model": "gemini-4-hydrogen-medium",
             "input_tokens": 13361, "cache_read_tokens": 0, "output_tokens": 113},
            {"step_index": 2, "type": "GENERIC"},
            {"step_index": 3, "type": "PLANNER_RESPONSE", "model": "gemini-4-hydrogen-medium",
             "input_tokens": 3222, "cache_read_tokens": 11312, "output_tokens": 556},
        ])
        s, kind = U.parse_file(f)
        self.assertEqual(kind, "agy")
        self.assertEqual((s["calls"], s["input"], s["cache_read"], s["output"]), (2, 16583, 11312, 669))
        self.assertEqual(s["peak_context"], 14534)
        self.assertIsNone(s["cache_create"])  # V5: not reported, not zero
        self.assertIn("—", U.fmt_row("agy", s))
        # merged with a claude-like row: sum keeps the reported part and marks it partial; mixed agents flagged by run_usage
        m = U.merge({"calls": 1, "input": 1, "cache_create": 5, "cache_read": 0, "output": 1, "peak_context": 6, "models": []}, s)
        self.assertEqual(m["cache_create"], 5)
        self.assertIn("5*", U.fmt_row("mix", m))

    def test_opencode_export(self):
        f = _w({"messages": [
            {"info": {"role": "user"}},
            {"info": {"role": "assistant", "modelID": "qwen-local",
                      "tokens": {"input": 50, "output": 7, "reasoning": 3, "cache": {"read": 400, "write": 20}}}},
        ]}, suffix=".json")
        s, kind = U.parse_file(f)
        self.assertEqual(kind, "opencode")
        self.assertEqual((s["calls"], s["input"], s["cache_create"], s["cache_read"], s["output"]), (1, 50, 20, 400, 10))


class ModelNameTests(unittest.TestCase):
    MODELS = [("gemini-4-hydrogen-medium", "Gemini 4 Hydrogen (Medium)"),
              ("gemini-4-hydrogen-high", "Gemini 4 Hydrogen (High)")]

    def test_exact_name_or_id(self):
        self.assertEqual(check_model_name("Gemini 4 Hydrogen (Medium)", self.MODELS), (True, []))
        self.assertEqual(check_model_name("gemini-4-hydrogen-high", self.MODELS), (True, []))

    def test_missing_suffix_suggests(self):
        ok, sugg = check_model_name("Gemini 4 Hydrogen", self.MODELS)
        self.assertFalse(ok)
        self.assertIn("Gemini 4 Hydrogen (Medium)", sugg)

    def test_unknown_list_passes(self):
        self.assertEqual(check_model_name("anything", None), (True, []))


class AgySlashSkillTests(unittest.TestCase):
    def test_team_init_writes_agy_skill(self):
        fx = fixtures.IsolatedA2A().setup()
        try:
            with fx.activate() as a2a:
                fx.run_cli(a2a, ["team", "init", "--roles", "intern", "--dir", str(fx.proj_dir), "--force"])
            f = fx.proj_dir / ".agents" / "skills" / "a2a" / "SKILL.md"
            self.assertTrue(f.exists(), "agy /a2a skill not written")
            text = f.read_text(encoding="utf-8")
            self.assertTrue(text.startswith("---\nname: a2a\n"))
            self.assertIn("call <角色> --file", text)
        finally:
            fx.cleanup()


if __name__ == "__main__":
    unittest.main()
