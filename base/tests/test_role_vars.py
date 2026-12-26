"""Tests for role-owned vars defaults, 3-tier resolution, --var overrides, null handling, legacy list compat, and retry preservation (v3.1-A1)."""
import json
import subprocess
import unittest
from pathlib import Path

import yaml

from fixtures import IsolatedA2A


class RoleVarsTests(unittest.TestCase):
    def _set_cfg(self, fx, **updates):
        p = fx.root / "a2a.config.yaml"
        cfg = yaml.safe_load(p.read_text(encoding="utf-8"))
        for k, v in updates.items():
            cfg[k] = v
        p.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    def test_three_tier_priority_null_undeclared_and_retry(self):
        fx = IsolatedA2A().setup()
        try:
            task = fx.proj_dir / "t.md"
            task.write_text("vars task", encoding="utf-8")

            # Set machine-level role_vars override for reporter.internal_share_dir
            machine_internal = (fx.vars_dir / "machine_internal").as_posix()
            Path(machine_internal).mkdir(parents=True)
            call_share = (fx.vars_dir / "call_share").as_posix()
            Path(call_share).mkdir(parents=True)
            self._set_cfg(fx, role_vars={"reporter": {"internal_share_dir": machine_internal}})

            with fx.activate() as a2a:
                # 1) Undeclared var -> exit 2 in call and as
                with self.assertRaises(SystemExit) as cm:
                    fx.run_cli(a2a, ["call", "reporter", "--file", str(task), "--var", "undeclared_var=123"])
                self.assertEqual(cm.exception.code, 2)
                with self.assertRaises(SystemExit) as cm:
                    fx.run_cli(a2a, ["as", "reporter", "--var", "undeclared_var=123"])
                self.assertEqual(cm.exception.code, 2)

                # 2) call with --var override + explicit null override:
                #    share_repo -> call, internal_share_dir -> machine, libreoffice -> role default (null), poppler -> call (null)
                out, _ = fx.run_cli(a2a, [
                    "call", "reporter", "--file", str(task),
                    "--var", f"share_repo={call_share}",
                    "--var", "poppler=null",
                ])
                res = json.loads(out)
                rdir = Path(res["run_dir"])
                meta = json.loads((rdir / "meta.json").read_text(encoding="utf-8"))
                self.assertEqual(meta["vars"]["share_repo"], {"value": call_share, "source": "call"})
                self.assertEqual(meta["vars"]["internal_share_dir"], {"value": machine_internal, "source": "machine"})
                self.assertEqual(meta["vars"]["libreoffice"], {"value": None, "source": "role default"})
                self.assertEqual(meta["vars"]["poppler"], {"value": None, "source": "call"})

                boot = (rdir / "BOOT.md").read_text(encoding="utf-8")
                self.assertIn(f"`share_repo` = `{call_share}`（call）", boot)
                self.assertIn(f"`internal_share_dir` = `{machine_internal}`（machine）", boot)
                self.assertIn("`libreoffice` = `null`（role default）", boot)
                self.assertIn("`poppler` = `null`（call）", boot)

                # 3) retry preserves resolved meta['vars'] & BOOT source labels across attempts
                fx.seed_fake_session("claude", fx.ws_root / "reporter_temp", "sess-r1")
                fx.run_cli(a2a, ["retry", res["run_id"], "--agent", "agy"])
                meta_r = json.loads((rdir / "meta.json").read_text(encoding="utf-8"))
                self.assertEqual(meta_r["vars"]["share_repo"], {"value": call_share, "source": "call"})
                boot_r = (rdir / "BOOT.md").read_text(encoding="utf-8")
                self.assertIn(f"`share_repo` = `{call_share}`（call）", boot_r)
                self.assertIn(f"`internal_share_dir` = `{machine_internal}`（machine）", boot_r)
                fx.seed_fake_session("agy", fx.ws_root / "reporter_temp", "sess-w1_p2")
                (rdir / "retro.md").write_text("retro\n", encoding="utf-8")
                fx.run_cli(a2a, ["reply", "--run", str(rdir), "--type", "result", "--text", "ok"])
                fx.run_cli(a2a, ["close", res["run_id"], "--verdict", "accepted"])

        finally:
            fx.cleanup()

    def test_legacy_list_compat_and_roles_team_doctor_reporting(self):
        fx = IsolatedA2A().setup()
        try:
            # Configure intern with legacy list vars: [legacy_dir]
            ry = fx.roles_root / "intern" / "role.yaml"
            rc = yaml.safe_load(ry.read_text(encoding="utf-8"))
            rc["vars"] = ["legacy_dir"]
            ry.write_text(yaml.safe_dump(rc, sort_keys=False), encoding="utf-8")

            task = fx.proj_dir / "t.md"
            task.write_text("legacy task", encoding="utf-8")

            # Missing machine var in legacy list mode -> exit 2 on call
            with fx.activate() as a2a:
                with self.assertRaises(SystemExit) as cm:
                    fx.run_cli(a2a, ["call", "intern", "--file", str(task)])
                self.assertEqual(cm.exception.code, 2)

            # Set global vars['legacy_dir'] to a non-existent path -> resolved (machine), team_check & doctor warn (NOT problem/exit 1)
            missing_dir = (fx.vars_dir / "does_not_exist").as_posix()
            cfg_p = fx.root / "a2a.config.yaml"
            cfg = yaml.safe_load(cfg_p.read_text(encoding="utf-8"))
            cfg["vars"]["legacy_dir"] = missing_dir
            cfg_p.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

            with fx.activate() as a2a:
                # call succeeds cleanly with source=machine
                out, _ = fx.run_cli(a2a, ["call", "intern", "--file", str(task)])
                rdir = Path(json.loads(out)["run_dir"])
                meta = json.loads((rdir / "meta.json").read_text(encoding="utf-8"))
                self.assertEqual(meta["vars"]["legacy_dir"], {"value": missing_dir, "source": "machine"})

                # roles & team check show final values and sources; warning for missing_dir only (not libreoffice=null)
                roles_out, _ = fx.run_cli(a2a, ["roles"])
                self.assertIn("vars={", roles_out)
                self.assertIn("libreoffice=null(role default)", roles_out)
                self.assertIn("legacy_dir=", roles_out)

                tc_out, _ = fx.run_cli(a2a, ["team", "check"])
                self.assertIn("libreoffice=null (role default)", tc_out)
                self.assertIn("intern：vars.legacy_dir 路徑不存在", tc_out)
                self.assertNotIn("libreoffice 路徑不存在", tc_out)

                orig_sub = subprocess.run
                subprocess.run = lambda cmd, *a, **kw: (
                    subprocess.CompletedProcess(cmd, 0, stdout="herdr 0.8.2\n", stderr="")
                    if cmd == ["herdr", "--version"] else orig_sub(cmd, *a, **kw)
                )
                try:
                    doc_out, _ = fx.run_cli(a2a, ["doctor"])
                finally:
                    subprocess.run = orig_sub
                doc = json.loads(doc_out)
                self.assertTrue(doc["ok"])
                self.assertEqual(doc["role_vars"]["reporter"]["libreoffice"], {"value": None, "source": "role default", "exists": None})
                self.assertFalse(doc["role_vars"]["intern"]["legacy_dir"]["exists"])
                self.assertFalse(any("libreoffice" in w for w in doc["warnings"]))
        finally:
            fx.cleanup()


if __name__ == "__main__":
    unittest.main()
