"""bin/check_repo.py: every class of problem is caught, a clean tree passes."""
import contextlib
import importlib.util
import io
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "bin" / "check_repo.py"
spec = importlib.util.spec_from_file_location("check_repo", SCRIPT)
check_repo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_repo)


class CheckRepoTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="a2a_check_")
        self.root = Path(self._tmp.name)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        for d in ("", "base/", "roles/", "roles/r1/"):
            self.write(f"{d}DEV.md")
            self.write(f"{d}DEV_PENDING.md")
        self.write("roles/r1/role.yaml", "name: r1\n")
        self.write("base/bin/a2a.py", 'sub.add_parser("call")\n')
        self.write("README.md", "[dev](DEV.md#x) [web](https://x.invalid/a) `a2a call r1`\n")

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, rel, text="ok\n"):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def run_check(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = check_repo.main(["--root", str(self.root)])
        return code, out.getvalue()

    def assert_fails(self, needle):
        code, out = self.run_check()
        self.assertEqual(code, 1, out)
        self.assertIn(needle, out)

    def test_clean_tree_passes(self):
        code, out = self.run_check()
        self.assertEqual(code, 0, out)
        self.assertIn("no _improve/denylist.txt", out)

    def test_local_config_must_not_be_committed(self):
        self.write("base/a2a.config.local.yaml", "vars: {}\n")
        self.assert_fails("local config must stay out of git: base/a2a.config.local.yaml")
        self.write(".gitignore", "a2a.config.local.yaml\n")
        self.assertEqual(self.run_check()[0], 0)
        subprocess.run(["git", "-C", str(self.root), "add", "-f", "base/a2a.config.local.yaml"], check=True)
        self.assert_fails("local config must stay out of git")

    def test_private_role_must_be_ignored(self):
        subprocess.run(["git", "init", "-q", str(self.root / "roles" / "r1")], check=True)
        self.assert_fails("private role (own .git) is not ignored by this repo: roles/r1")
        exclude = self.root / ".git" / "info" / "exclude"
        exclude.parent.mkdir(exist_ok=True)
        exclude.write_text("roles/r1/\n", encoding="utf-8")
        self.assertEqual(self.run_check()[0], 0, self.run_check()[1])
        self.write("base/registry.local.yaml", "roles: {}\n")
        self.assert_fails("local config must stay out of git: base/registry.local.yaml")

    def test_missing_layer_doc(self):
        (self.root / "roles" / "r1" / "DEV_PENDING.md").unlink()
        self.assert_fails("missing roles/r1/DEV_PENDING.md")

    def test_readme_and_extra_entry_in_role(self):
        self.write("roles/r1/README.md")
        self.write("roles/r1/docs/x.md")
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("README not allowed: roles/r1/README.md", out)
        self.assertIn("roles/r1/docs", out)

    def test_broken_link(self):
        self.write("base/DEV.md", "[x](gone.md)\n")
        self.assert_fails("broken link gone.md")

    def test_unknown_command_inline_and_fenced(self):
        self.write("base/DEV.md", "`a2a nosuch x`\n\n```bash\npython base/bin/a2a.py other\n```\n")
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("a2a nosuch", out)
        self.assertIn("a2a other", out)

    def test_history_and_archive_are_not_link_checked(self):
        self.write("roles/r1/CHANGELOG.md", "[x](gone.md) `a2a promote`\n")
        self.write("role_draft/README.md", "[x](gone.md)\n")
        self.assertEqual(self.run_check()[0], 0)

    def test_lookalikes_pass(self):
        self.write("notes.txt", "D:/tool/cursor-agent/home/chats spec@vN.md git@host.invalid:x/y\n")
        self.assertEqual(self.run_check()[0], 0, self.run_check()[1])

    def test_secrets(self):
        # assembled at run time so this file itself stays clean
        cases = {
            "email": "someone" + "@" + "corp.test",
            "private IP": ".".join(["192", "168", "1", "20"]),
            "private key": "-----BEGIN " + "RSA PRIVATE KEY-----",
            "home path": "/".join(["", "home", "alice", "x"]),
        }
        for kind, text in cases.items():
            with self.subTest(kind=kind):
                self.write("notes.txt", f"x {text}\n")
                self.assert_fails(f"notes.txt:1: {kind}")

    def test_denylist_without_echoing_the_string(self):
        self.write(".gitignore", "_improve/\n")
        self.write("_improve/denylist.txt", "# comment\nSecretCo\n")
        self.write("notes.txt", "made at secretco\n")
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("notes.txt:1: string from denylist", out)
        self.assertNotIn("secretco", out.lower())


if __name__ == "__main__":
    unittest.main()
