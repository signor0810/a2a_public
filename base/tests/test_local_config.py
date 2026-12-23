"""base/a2a.config.local.yaml is merged over a2a.config.yaml; a broken one stops with a clear message."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
PRINT = "import json; from a2a_lib.store import CFG; print(json.dumps(CFG))"


class LocalConfigTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="a2a_local_")
        self.root = Path(self._tmp.name)
        (self.root / "a2a.config.yaml").write_text(
            "max_depth: 3\nvars: {a: shared, b: shared}\nagents: {claude: {command_bin: claude, cwd_mode: run}}\n",
            encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def load(self, local=None):
        if local is not None:
            (self.root / "a2a.config.local.yaml").write_text(local, encoding="utf-8")
        env = dict(os.environ, A2A_ROOT=str(self.root), PYTHONPATH=str(BASE / "bin"), PYTHONIOENCODING="utf-8")
        return subprocess.run([sys.executable, "-c", PRINT], capture_output=True, text=True, encoding="utf-8", env=env)

    def cfg(self, local=None):
        p = self.load(local)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_without_local_file(self):
        self.assertEqual(self.cfg()["vars"], {"a": "shared", "b": "shared"})

    def test_deep_merge_local_wins(self):
        c = self.cfg("max_depth: 5\nvars: {b: local}\nrole_vars: {r1: {home: x}}\n"
                     "agents: {claude: {command_bin: other}}\n")
        self.assertEqual(c["max_depth"], 5)
        self.assertEqual(c["vars"], {"a": "shared", "b": "local"})
        self.assertEqual(c["agents"]["claude"], {"command_bin": "other", "cwd_mode": "run"})
        self.assertEqual(c["role_vars"], {"r1": {"home": "x"}})

    def test_empty_file_and_empty_section_change_nothing(self):
        self.assertEqual(self.cfg("")["max_depth"], 3)
        self.assertEqual(self.cfg("vars:\n")["vars"], {"a": "shared", "b": "shared"})

    def test_broken_file_is_an_error(self):
        for text in ("vars: [unclosed\n", "- a list\n"):
            p = self.load(text)
            self.assertNotEqual(p.returncode, 0, text)
            self.assertIn("a2a.config.local.yaml", p.stderr)


if __name__ == "__main__":
    unittest.main()
