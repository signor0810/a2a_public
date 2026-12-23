"""5.1.0: development files stay out of runs, new-role layout, skill isolation, `a2a dev`."""
import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import yaml

from fixtures import IsolatedA2A, _git

DEV_ITEMS = ("DEV.md", "DEV_PENDING.md", "_improve/n.md", ".claude/c.json", ".agents/a.json")


def write(path, text="x\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def to_one_repo(fx):
    """Switch the fixture to the a2a_public layout: one repo holding all role packages as subfolders."""
    def drop_readonly(fn, p, _):
        os.chmod(p, 0o700)
        fn(p)

    for pkg in fx.roles_root.iterdir():
        shutil.rmtree(pkg / ".git", onerror=drop_readonly)
    _git(fx.tmp, "init", "-q")
    _git(fx.tmp, "config", "user.name", "test")
    _git(fx.tmp, "config", "user.email", "test@example.com")
    _git(fx.tmp, "add", "roles")
    _git(fx.tmp, "commit", "-q", "-m", "init")


class Base(unittest.TestCase):
    def setUp(self):
        self.fx = IsolatedA2A().setup()
        self.task = self.fx.proj_dir / "t.md"
        self.task.write_text("task", encoding="utf-8")

    def tearDown(self):
        self.fx.cleanup()

    def cli(self, a2a, *argv):
        return self.fx.run_cli(a2a, list(argv))[0]

    def code(self, a2a, *argv):
        with self.assertRaises(SystemExit) as cm:
            self.fx.run_cli(a2a, list(argv))
        return cm.exception.code


class DevFilesStayOutTests(Base):
    """A1, in both layouts."""

    def add_dev_files(self, pkg):
        for rel in DEV_ITEMS:
            write(pkg / rel)

    def check_snapshot_and_state(self):
        pkg = self.fx.roles_root / "intern"
        write(pkg / "tools" / "DEV.md", "nested files are ordinary files\n")
        self.add_dev_files(pkg)
        _git(pkg, "add", "DEV.md", "DEV_PENDING.md", "tools/DEV.md")
        _git(pkg, "commit", "-q", "-m", "add", "--", ".")
        with self.fx.activate():
            from a2a_lib.protocol import snapshot
            from a2a_lib.store import pkg_state

            snap, _ = snapshot("intern", self.fx.tmp / "snap")
            before = pkg_state(pkg)
            self.assertEqual(before[1], "")                       # untracked dev folders are not DIRTY
            for rel in ("DEV.md", "DEV_PENDING.md"):
                write(pkg / rel, "edited\n")
            self.assertEqual(pkg_state(pkg), before)
            _git(pkg, "commit", "-q", "-m", "dev only", "--", "DEV.md", "DEV_PENDING.md")
            self.assertEqual(pkg_state(pkg), before)              # sha does not move either
        for rel in DEV_ITEMS:
            self.assertFalse((snap / rel).exists(), rel)
        self.assertTrue((snap / "tools" / "DEV.md").exists())
        self.assertTrue((snap / "ROLE.md").exists())

    def test_snapshot_and_state_own_repo(self):
        self.check_snapshot_and_state()

    def test_snapshot_and_state_subfolder(self):
        to_one_repo(self.fx)
        self.check_snapshot_and_state()

    def check_guard_keeps_dev_files(self):
        pkg = self.fx.roles_root / "intern"
        write(pkg / ".gitignore", "_improve/\n.claude/\n.agents/\n")
        write(pkg / "DEV.md", "committed\n")
        write(pkg / "old.md", "old\n")
        _git(pkg, "add", ".gitignore", "DEV.md", "old.md")
        _git(pkg, "commit", "-q", "-m", "add", "--", ".")
        with self.fx.activate() as a2a:
            run = Path(json.loads(self.cli(a2a, "call", "intern", "--file", str(self.task)))["run_dir"])
            from a2a_lib.protocol import guard_check
            from a2a_lib.store import load_meta

            self.add_dev_files(pkg)                               # the human is writing these during the run
            self.assertEqual(guard_check(run, load_meta(run)), [])
            write(pkg / "ROLE.md", "changed by the worker\n")
            write(pkg / "new file [1].txt")
            _git(pkg, "rm", "-q", "old.md")                       # deleted in the index too
            hits = guard_check(run, load_meta(run))
        self.assertEqual([h["kind"] for h in hits], ["stashed"])
        self.assertEqual((pkg / "ROLE.md").read_text(encoding="utf-8"), "# Intern\n")
        self.assertTrue((pkg / "old.md").exists())
        self.assertFalse((pkg / "new file [1].txt").exists())
        for rel in DEV_ITEMS:
            self.assertEqual((pkg / rel).read_text(encoding="utf-8"), "x\n", rel)
        _git(pkg, "stash", "pop")                                 # nothing was lost
        self.assertEqual((pkg / "ROLE.md").read_text(encoding="utf-8"), "changed by the worker\n")
        self.assertTrue((pkg / "new file [1].txt").exists())

    def test_guard_own_repo(self):
        self.check_guard_keeps_dev_files()

    def test_guard_subfolder(self):
        to_one_repo(self.fx)
        self.check_guard_keeps_dev_files()


class NewRoleLayoutTests(Base):
    """A2."""

    def check(self, pkg, name):
        self.assertFalse((pkg / "README.md").exists())
        dev = (pkg / "DEV.md").read_text(encoding="utf-8")
        for h in ("這個角色怎麼理解", "已有的功能", "怎麼測試", "維護注意"):
            self.assertIn(f"## {h}", dev)
        self.assertIn(name, dev)
        pending = (pkg / "DEV_PENDING.md").read_text(encoding="utf-8")
        for h in ("Inbox", "已排定", "延後", "不做"):
            self.assertIn(f"## {h}\n\n|", pending)
        ignored = (pkg / ".gitignore").read_text(encoding="utf-8").splitlines()
        for rule in ("_improve/", ".claude/", ".agents/", "assets/"):
            self.assertEqual(ignored.count(rule), 1, rule)
        for d in ("skills", "tools", "memory", "evals"):
            self.assertTrue(any((pkg / d).iterdir()), d)
        tracked = _git(pkg, "ls-files").splitlines()
        self.assertIn("DEV.md", tracked)
        self.assertIn("tools/.gitkeep", tracked)

    def test_skeleton_and_from(self):
        intern = self.fx.roles_root / "intern"
        write(intern / "README.md", "source readme\n")
        write(intern / "DEV.md", "SOURCE NOTES\n")
        write(intern / "_improve" / "n.md")
        with self.fx.activate() as a2a:
            alpha = Path(json.loads(self.cli(a2a, "new-role", "alpha"))["package"])
            role_md = (alpha / "ROLE.md").read_text(encoding="utf-8")
            self.assertIn("roles/_sop/create_role_guide.md", role_md)
            self.assertIn("roles/_sop/ROLE_EVOLUTION_SOP.md", role_md)
            self.check(alpha, "alpha")
            self.assertFalse((alpha / "_improve").exists())
            write(alpha / "README.md", "readme\n")
            write(alpha / "DEV.md", "SOURCE NOTES\n")
            write(alpha / "skills" / "s1" / "SKILL.md", "---\nname: s1\n---\n")
            beta = Path(json.loads(self.cli(a2a, "new-role", "beta", "--from", "alpha"))["package"])
        self.check(beta, "beta")
        self.assertNotIn("SOURCE NOTES", (beta / "DEV.md").read_text(encoding="utf-8"))
        self.assertTrue((beta / "skills" / "s1" / "SKILL.md").exists())


class IsolationTests(Base):
    """A3."""

    def home_skill(self, root, folder, front_name=None):
        write(root / folder / "SKILL.md", f"---\nname: {front_name or folder}\ndescription: d\n---\n")

    def test_claude_command_and_deny_rules(self):
        with self.fx.activate() as a2a:
            run = Path(json.loads(self.cli(a2a, "call", "intern", "--file", str(self.task)))["run_dir"])
        meta = json.loads((run / "meta.json").read_text(encoding="utf-8"))
        cmd = meta["attempts"][0]["command"]
        self.assertIn("--setting-sources project,local", cmd)
        self.assertEqual(cmd.count("--strict-mcp-config"), 1)     # also without any role MCP
        self.assertNotIn("--mcp-config", cmd)
        self.assertIn("--settings", cmd)
        settings = json.loads((Path(meta["ws"]) / ".a2a" / "claude_settings.json").read_text(encoding="utf-8"))
        self.assertTrue(any(r.startswith("Edit(") for r in settings["permissions"]["deny"]))

    def test_agy_hides_home_skills_but_not_the_roles_own(self):
        home = self.fx.tmp / "agy_home"
        extra = self.fx.tmp / "shared_skills"
        self.home_skill(home / "skills", "home-one")
        self.home_skill(home / "skills", "cite-sources")          # the role has a skill of the same name
        self.home_skill(extra, "folder-name", "listed-name")
        write(home / "skills.json", json.dumps({"entries": [{"path": extra.as_posix()}]}))
        with self.fx.activate() as a2a:
            run = Path(json.loads(self.cli(a2a, "call", "researcher", "--agent", "agy",
                                           "--file", str(self.task)))["run_dir"])
        meta = json.loads((run / "meta.json").read_text(encoding="utf-8"))
        got = json.loads((Path(meta["ws"]) / ".agents" / "skills.json").read_text(encoding="utf-8"))
        self.assertEqual(got, {"entries": [], "exclude": ["folder-name", "home-one", "listed-name"]})

    def test_agy_default_looks_at_home_and_userprofile(self):
        with self.fx.activate():
            from a2a_lib.adapters import get_adapter

            ad = get_adapter("agy")
            real_cfg = ad.cfg()
            real_cfg.pop("home_config")
            env = {"HOME": str(self.fx.tmp / "h1"), "USERPROFILE": str(self.fx.tmp / "h2")}
            with mock.patch.object(ad, "cfg", return_value=real_cfg), mock.patch.dict(os.environ, env):
                dirs = ad.home_config_dirs()
        for h in ("h1", "h2"):
            self.assertIn(self.fx.tmp / h / ".gemini" / "config", dirs)

    def test_missing_minimal_profile_is_refused(self):
        cfg_file = self.fx.root / "a2a.config.yaml"
        cfg = yaml.safe_load(cfg_file.read_text(encoding="utf-8"))
        cfg["vars"]["minimal_claude_dir"] = (self.fx.tmp / "nowhere").as_posix()
        cfg["agents"]["claude"]["profile"] = "minimal"
        cfg_file.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
        with self.fx.activate() as a2a:
            try:
                out = self.cli(a2a, "call", "intern", "--file", str(self.task))
            except SystemExit:
                out = ""
            self.assertNotEqual(self.code(a2a, "dev", "intern", "--print"), 0)
        self.assertFalse([c for c in self.fx.herdr.calls if c[:2] == ["pane", "split"]], out)
        self.assertFalse((self.fx.tmp / "nowhere").exists())


class CarriedSettingsTests(Base):
    """Only two items of the user's claude settings reach a worker."""

    HOOK = {"type": "command", "command": "powershell -File C:/x/herdr-agent-state.ps1"}

    def run_with(self, user_text):
        home = self.fx.tmp / "claude_home"
        if user_text is not None:
            write(home / "settings.json", user_text)
        with self.fx.activate() as a2a:
            run = Path(json.loads(self.cli(a2a, "call", "intern", "--file", str(self.task)))["run_dir"])
            doctor = json.loads(self.cli(a2a, "doctor"))
        meta = json.loads((run / "meta.json").read_text(encoding="utf-8"))
        got = json.loads((Path(meta["ws"]) / ".a2a" / "claude_settings.json").read_text(encoding="utf-8"))
        self.assertTrue(got["permissions"]["deny"])
        if user_text is not None:
            self.assertEqual((home / "settings.json").read_text(encoding="utf-8"), user_text)
        return got, any("skipDangerousModePermissionPrompt" in w for w in doctor["warnings"])

    def test_true_is_copied(self):
        got, warned = self.run_with(json.dumps({"skipDangerousModePermissionPrompt": True}))
        self.assertIs(got["skipDangerousModePermissionPrompt"], True)
        self.assertFalse(warned)

    def test_false_is_not_written(self):
        got, warned = self.run_with(json.dumps({"skipDangerousModePermissionPrompt": False}))
        self.assertEqual(set(got), {"permissions"})
        self.assertTrue(warned)

    def test_missing_file(self):
        got, warned = self.run_with(None)
        self.assertEqual(set(got), {"permissions"})
        self.assertTrue(warned)

    def test_broken_json(self):
        got, warned = self.run_with("{not json")
        self.assertEqual(set(got), {"permissions"})
        self.assertTrue(warned)

    def test_other_hooks_and_settings_stay_out(self):
        other = {"type": "command", "command": "python other.py"}
        got, _ = self.run_with(json.dumps({
            "model": "opus", "env": {"X": "1"}, "permissions": {"allow": ["Bash"], "deny": ["Read"]},
            "hooks": {"SessionStart": [{"matcher": "*", "hooks": [other, self.HOOK]}, {"hooks": [other]}],
                      "Stop": [{"hooks": [self.HOOK]}]},
        }))
        self.assertEqual(got["hooks"], {"SessionStart": [{"matcher": "*", "hooks": [self.HOOK]}]})
        self.assertEqual(set(got), {"permissions", "hooks"})
        self.assertNotIn("allow", got["permissions"])
        self.assertNotIn("Read", got["permissions"]["deny"])

    def test_config_dir_of_the_profile_wins(self):
        mine = self.fx.tmp / "profile_dir"
        write(mine / "settings.json", '{"skipDangerousModePermissionPrompt": true}')
        with self.fx.activate():
            from a2a_lib.adapters import get_adapter

            ad = get_adapter("claude")
            self.assertEqual(ad.carried_settings(), {})
            self.assertTrue(ad.carried_settings({"CLAUDE_CONFIG_DIR": str(mine)}))


class DevCommandTests(Base):
    """A4."""

    def setUp(self):
        super().setUp()
        self.pkg = self.fx.roles_root / "researcher"
        self.skill = self.pkg / "skills" / "cite-sources"
        self.link = self.pkg / ".claude" / "skills" / "cite-sources"

    def dev(self, *extra):
        """Run `a2a dev researcher` with a fake agent process; -> (argv, cwd, output)."""
        seen = {}

        class FakeProc:
            def __init__(self, argv, cwd=None, env=None):
                seen.update(argv=argv, cwd=cwd)

            def wait(self):
                return 0

        with self.fx.activate() as a2a, mock.patch.object(subprocess, "Popen", FakeProc):
            import a2a_lib.admin as admin

            real_run = subprocess.run          # subprocess.run is built on Popen: keep git working
            with mock.patch.object(admin, "subprocess", mock.Mock(Popen=FakeProc, run=real_run,
                                                                   list2cmdline=subprocess.list2cmdline)):
                out = self.cli(a2a, "dev", "researcher", *extra)
        return seen.get("argv"), seen.get("cwd"), out

    def test_print_only_has_no_side_effects(self):
        argv, _, out = self.dev("--print")
        self.assertIsNone(argv)
        self.assertIn("cite-sources", out)
        self.assertIn("--setting-sources project,local --strict-mcp-config", out)
        self.assertNotIn("dangerously", out)
        self.assertFalse((self.pkg / ".claude").exists())
        self.assertFalse((self.pkg / ".agents").exists())

    def test_links_are_live_and_removal_keeps_the_target(self):
        argv, cwd, _ = self.dev()
        self.assertEqual(Path(cwd), self.pkg)
        self.assertNotIn("--dangerously-skip-permissions", argv)
        for d in (".claude", ".agents"):
            write(self.skill / "note.md", "live\n")
            self.assertEqual((self.pkg / d / "skills" / "cite-sources" / "note.md").read_text(encoding="utf-8"), "live\n")
        self.dev()                                                 # second start: links are reused

        # the skill is renamed: the old link is stale and removed, the files stay
        moved = self.pkg / "skills" / "renamed"
        self.skill.rename(moved)
        self.dev()
        self.assertFalse(os.path.lexists(self.link))
        self.assertTrue((self.link.parent / "renamed" / "SKILL.md").exists())
        self.assertTrue((moved / "note.md").exists())

        # the SKILL.md goes away: the link is removed, the folder it pointed to is untouched
        (moved / "SKILL.md").rename(moved / "off.md")
        self.dev()
        self.assertFalse(os.path.lexists(self.link.parent / "renamed"))
        self.assertEqual(sorted(p.name for p in moved.iterdir()), ["note.md", "off.md"])

    def test_real_folders_and_foreign_links_are_left_alone(self):
        write(self.link / "mine.md", "mine\n")                    # a real folder with the skill's name
        foreign_target = self.fx.tmp / "elsewhere"
        write(foreign_target / "keep.md")
        with self.fx.activate():
            from a2a_lib.admin import _make_link

            _make_link(foreign_target, self.link.parent / "foreign")
        _, _, out = self.dev()
        self.assertIn("!", out)
        self.assertEqual((self.link / "mine.md").read_text(encoding="utf-8"), "mine\n")
        self.assertTrue((self.link.parent / "foreign" / "keep.md").exists())
        self.assertTrue((foreign_target / "keep.md").exists())

    def test_dev_session_does_not_dirty_the_package(self):
        write(self.pkg / "mcp.json", '{"mcpServers": {"m": {"command": "{python}"}}}\n')
        ry = self.pkg / "role.yaml"
        rc = yaml.safe_load(ry.read_text(encoding="utf-8"))
        rc["mcp"] = {"config": "mcp.json"}
        ry.write_text(yaml.safe_dump(rc, sort_keys=False), encoding="utf-8")
        _git(self.pkg, "add", "-A")
        _git(self.pkg, "commit", "-q", "-m", "mcp")
        argv, _, _ = self.dev()
        used = Path(argv[argv.index("--mcp-config") + 1])
        self.assertIn("m", json.loads(used.read_text(encoding="utf-8"))["mcpServers"])
        argv, _, _ = self.dev("--agent", "agy")
        self.assertIn("m", (self.pkg / ".agents" / "plugins" / "role" / "mcp_config.json").read_text(encoding="utf-8"))
        self.assertTrue((self.pkg / ".agents" / "skills.json").exists())
        with self.fx.activate():
            from a2a_lib.store import pkg_state

            self.assertEqual(pkg_state(self.pkg)[1], "")


if __name__ == "__main__":
    unittest.main()
