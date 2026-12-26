"""Tests for result.md YAML front matter parsing and validation (Step 2.4a)."""
import json
import unittest
from pathlib import Path

from fixtures import IsolatedA2A


class FrontMatterTests(unittest.TestCase):
    def _setup_run(self, fx, a2a):
        task = fx.proj_dir / "t.md"
        task.write_text("fm task", encoding="utf-8")
        res = json.loads(fx.run_cli(a2a, ["call", "runner", "--file", str(task)])[0])
        rdir = Path(res["run_dir"])
        (rdir / "retro.md").write_text("retro ok\n", encoding="utf-8")
        return rdir

    def test_valid_bom_crlf_and_artifacts_and_no_fm_warning(self):
        fx = IsolatedA2A().setup()
        try:
            with fx.activate() as a2a:
                rdir = self._setup_run(fx, a2a)
                (rdir / "work" / "out.txt").write_text("ok", encoding="utf-8")

                # 1) Plain text (no front matter) -> accepted with stderr warning, no result_meta
                _, err1 = fx.run_cli(a2a, ["reply", "--run", str(rdir), "--type", "result", "--text", "plain result"])
                self.assertIn("warning", err1.lower())
                meta1 = json.loads((rdir / "meta.json").read_text(encoding="utf-8"))
                self.assertNotIn("result_meta", meta1)

                # 2) Valid YAML front matter with BOM + CRLF + relative & URL & external artifacts
                rf = rdir / "work" / "res_ok.md"
                rf.write_bytes(
                    "\ufeff---\r\n"
                    f"run_id: {meta1['run_id']}\r\n"
                    "status: succeeded\r\n"
                    "revision: 0\r\n"
                    "artifacts:\r\n"
                    "  - work/out.txt\r\n"
                    "  - https://example.com/report.html\r\n"
                    f"  - {(fx.tmp / 'outside' / 'external.html').as_posix()}\r\n"
                    "---\r\n"
                    "## 結論\r\nDone.\r\n".encode("utf-8")
                )
                _, err2 = fx.run_cli(a2a, ["reply", "--run", str(rdir), "--type", "result", "--file", str(rf)])
                self.assertEqual(err2.strip(), "")
                meta2 = json.loads((rdir / "meta.json").read_text(encoding="utf-8"))
                self.assertEqual(meta2["result_meta"]["status"], "succeeded")
                self.assertEqual(meta2["result_meta"]["revision"], 0)
        finally:
            fx.cleanup()

    def test_invalid_front_matter_cases_rejected_exit_2(self):
        fx = IsolatedA2A().setup()
        try:
            with fx.activate() as a2a:
                rdir = self._setup_run(fx, a2a)

                bad_cases = [
                    ("unclosed", "---\nstatus: succeeded\n## Body\n"),
                    ("bad_yaml", "---\nstatus: succeeded\nbad: [1, 2\n---\nBody\n"),
                    ("non_mapping", "---\n- just\n- a\n- list\n---\nBody\n"),
                    ("bad_status", "---\nstatus: unknown_state\n---\nBody\n"),
                    ("bad_artifacts_type", "---\nstatus: partial\nartifacts: work/x.txt\n---\nBody\n"),
                    ("missing_rel_artifact", "---\nstatus: succeeded\nartifacts:\n  - work/does_not_exist.txt\n---\nBody\n"),
                    (
                        "missing_in_run_abs_artifact",
                        f"---\nstatus: succeeded\nartifacts:\n  - {(rdir / 'work' / 'missing_abs.txt').as_posix()}\n---\nBody\n",
                    ),
                ]
                for label, content in bad_cases:
                    f = rdir / "work" / f"{label}.md"
                    f.write_text(content, encoding="utf-8")
                    with self.subTest(case=label):
                        with self.assertRaises(SystemExit) as cm:
                            fx.run_cli(a2a, ["reply", "--run", str(rdir), "--type", "result", "--file", str(f)])
                        self.assertEqual(cm.exception.code, 2)
        finally:
            fx.cleanup()


if __name__ == "__main__":
    unittest.main()
