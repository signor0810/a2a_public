"""Fixes from the 2026-12-11 red-team review (reviews/redteam_agy_20261211.md):
Herdr outage is not "pane gone", pending rings back off / give up / clear on ack,
verify comes from the registered role package, workers cannot raise the tree budget."""
import json
import os
import unittest
from pathlib import Path

import yaml

from fixtures import IsolatedA2A


def _meta(d):
    return json.loads((Path(d) / "meta.json").read_text(encoding="utf-8"))


def _set_meta(d, **kv):
    m = _meta(d)
    m.update(kv)
    (Path(d) / "meta.json").write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")


class RedTeamFixTests(unittest.TestCase):
    def setUp(self):
        self.fx = IsolatedA2A().setup()
        self.task = self.fx.proj_dir / "t.md"
        self.task.write_text("task", encoding="utf-8")

    def tearDown(self):
        self.fx.cleanup()

    def call(self, a2a, *args):
        return json.loads(self.fx.run_cli(a2a, ["call", *args, "--file", str(self.task)])[0])

    def exit_code(self, a2a, argv):
        with self.assertRaises(SystemExit) as cm:
            self.fx.run_cli(a2a, argv)
        return cm.exception.code

    def test_herdr_outage_is_not_pane_gone(self):
        fx = self.fx
        fx.herdr.panes["w0:p99"] = {"pane_id": "w0:p99", "cwd": fx.proj_dir.as_posix()}
        with fx.activate(herdr_pane="w0:p99") as a2a:
            c_dir = Path(self.call(a2a, "runner")["run_dir"])
            fx.herdr.down = True
            fx.run_cli(a2a, ["watch", "--once"])
            cm = _meta(c_dir)
            self.assertFalse(cm.get("orphan"))
            self.assertNotEqual(cm["status"], "stalled")
            # Herdr back: a worker whose agent is really gone is stalled; a closed caller pane makes it an orphan
            fx.herdr.down = False
            fx.herdr.agents.pop(cm["pane"], None)
            fx.herdr.panes.pop("w0:p99")
            fx.run_cli(a2a, ["watch", "--once"])
            cm = _meta(c_dir)
            self.assertEqual(cm["status"], "stalled")
            self.assertTrue(cm.get("orphan"))

    def test_pending_backs_off_gives_up_and_clears_on_ack(self):
        fx = self.fx
        with fx.activate() as a2a:  # w0:p1 has no agent: rings to the caller fail
            r = self.call(a2a, "intern")
            (Path(r["run_dir"]) / "retro.md").write_text("ok", encoding="utf-8")
            fx.run_cli(a2a, ["reply", "--run", r["run_dir"], "--type", "result", "--text", "---\nstatus: succeeded\n---\nx"])
            p = _meta(r["run_dir"])["pending"]
            self.assertEqual((len(p), p[0]["attempts"]), (1, 1))
            # inside the backoff window watch does not ring again
            n_prompts = sum(1 for c in fx.herdr.calls if c[:2] == ["agent", "prompt"])
            fx.run_cli(a2a, ["watch", "--once"])
            self.assertEqual(_meta(r["run_dir"])["pending"][0]["attempts"], 1)
            # past the window: retried, then gives up after the cap and notifies once
            for _ in range(6):
                m = _meta(r["run_dir"])
                for x in m["pending"]:
                    x["next_try_ts"] = 0
                _set_meta(r["run_dir"], pending=m["pending"])
                fx.run_cli(a2a, ["watch", "--once"])
            px = _meta(r["run_dir"])["pending"][0]
            self.assertTrue(px["exhausted"])
            self.assertEqual(px["attempts"], 5)
            self.assertEqual(sum(1 for c in fx.herdr.calls if c[:2] == ["notification", "show"] and "通知送不到" in c[2]), 1)
            self.assertEqual(sum(1 for c in fx.herdr.calls if c[:2] == ["agent", "prompt"]), n_prompts)
            # the caller acks: pending is cleared
            fx.run_cli(a2a, ["ack", r["run_id"]])
            self.assertEqual(_meta(r["run_dir"])["pending"], [])

    def test_call_role_name_is_case_insensitive(self):
        with self.fx.activate() as a2a:
            r = self.call(a2a, "Intern")  # users type `a2a call NewsCollecter`
            self.assertTrue(r["run_id"].startswith("intern/"))

    def test_worker_ack_bare_number_means_seq_on_own_run(self):
        fx = self.fx
        with fx.activate() as a2a:
            r = self.call(a2a, "intern")
            fx.run_cli(a2a, ["send", r["run_id"], "--type", "task", "--text", "more"])
            out, _ = fx.run_cli(a2a, ["ack", "1", "--run", r["run_dir"]])  # what a worker typed in the 1_NEWS trial
            out = json.loads(out)
            self.assertEqual((out["side"], out["cursor"]), ("callee", 1))
            out, _ = fx.run_cli(a2a, ["ack", "--run", r["run_dir"]])  # no target: my run, everything
            self.assertEqual(json.loads(out)["cursor"], _meta(r["run_dir"])["msg_seq"])

    def test_watch_drops_pending_already_acked(self):
        fx = self.fx
        with fx.activate() as a2a:
            r = self.call(a2a, "intern")
            (Path(r["run_dir"]) / "retro.md").write_text("ok", encoding="utf-8")
            fx.run_cli(a2a, ["reply", "--run", r["run_dir"], "--type", "result", "--text", "---\nstatus: succeeded\n---\nx"])
            m = _meta(r["run_dir"])
            m["cursor"]["caller"] = m["msg_seq"]  # read through another path, pending left behind
            _set_meta(r["run_dir"], cursor=m["cursor"])
            fx.run_cli(a2a, ["watch", "--once"])
            self.assertEqual(_meta(r["run_dir"])["pending"], [])

    def test_verify_ignores_edits_to_run_snapshot(self):
        fx = self.fx
        pkg = fx.roles_root / "runner"
        (pkg / "tools").mkdir(exist_ok=True)
        (pkg / "tools" / "chk.py").write_text(
            "import sys, pathlib\nsys.exit(0 if pathlib.Path(sys.argv[1], 'ok.txt').exists() else 3)\n", encoding="utf-8")
        ry = pkg / "role.yaml"
        rc = yaml.safe_load(ry.read_text(encoding="utf-8"))
        rc["verify"] = ["tools/chk.py {work}"]
        ry.write_text(yaml.safe_dump(rc, sort_keys=False, allow_unicode=True), encoding="utf-8")
        with fx.activate() as a2a:
            r = self.call(a2a, "runner")
            snap = Path(r["run_dir"]) / "role"
            # the worker removes verify: from its snapshot and makes the script always pass
            sy = snap / "role.yaml"
            s = yaml.safe_load(sy.read_text(encoding="utf-8"))
            s.pop("verify", None)
            sy.write_text(yaml.safe_dump(s), encoding="utf-8")
            (snap / "tools").mkdir(exist_ok=True)
            (snap / "tools" / "chk.py").write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
            self.assertEqual(self.exit_code(a2a, ["verify", r["run_id"]]), 1)
            rec = json.loads((Path(r["run_dir"]) / "verify.json").read_text(encoding="utf-8"))
            self.assertFalse(rec["ok"])
            self.assertIn("/state/frozen/pkg/", rec["role_pkg"])

    def test_worker_cannot_raise_budget(self):
        fx = self.fx
        with fx.activate() as a2a:
            root = self.call(a2a, "intern")
            os.environ["A2A_RUN_DIR"] = root["run_dir"]
            try:
                self.assertEqual(self.exit_code(a2a, ["budget", root["run_id"], "--set", "max_tree_runs=0"]), 2)
                out, _ = fx.run_cli(a2a, ["budget", root["run_id"]])  # reading is still allowed
                self.assertEqual(json.loads(out)["budget"]["max_tree_runs"], 15)
            finally:
                os.environ.pop("A2A_RUN_DIR", None)

    # ------------------------------------------------------------ Linux
    def test_claude_asset_deny_posix_path_is_absolute(self):
        import tempfile
        with self.fx.activate():
            from a2a_lib.adapters import get_adapter
            ws = Path(tempfile.mkdtemp(dir=self.fx.tmp))
            (ws / ".a2a").mkdir()
            get_adapter("claude")._apply_asset_deny(ws, {"data": {"path": "/opt/company/data.db"}})
            deny = json.loads((ws / ".a2a" / "claude_settings.json").read_text(encoding="utf-8"))["permissions"]["deny"]
            self.assertIn("Edit(//opt/company/data.db)", deny)  # "//" = filesystem root in Claude rules

    def test_boot_tool_uses_real_interpreter_and_doctor_flags_missing_cli(self):
        import sys
        with self.fx.activate() as a2a:
            from a2a_lib import store
            self.assertTrue(store.TOOL.startswith(Path(store.CFG.get("vars", {}).get("python") or sys.executable).as_posix()))
            store.CFG.setdefault("agents", {}).setdefault("opencode", {})["command_bin"] = "autopilot_agent_alias_only"
            try:
                rep = json.loads(self.fx.run_cli(a2a, ["doctor"])[0])
            except SystemExit:
                self.fail("doctor must only warn on a missing CLI")
            self.assertIsNone(rep["agents"]["opencode"]["found"])
            self.assertTrue(any("agents.opencode.command_bin" in w and "alias" in w for w in rep["warnings"]))

    # ------------------------------------------------------------ round 2
    def test_torn_jsonl_line_is_skipped(self):
        fx = self.fx
        with fx.activate() as a2a:
            r = self.call(a2a, "intern")
            with (fx.root / "state" / "runs.jsonl").open("a", encoding="utf-8") as f:
                f.write('{"path": "half-writ\n')
            with (Path(r["run_dir"]) / "messages.jsonl").open("a", encoding="utf-8") as f:
                f.write('{"seq": 9, "dir"\n')
            out, _ = fx.run_cli(a2a, ["list"])
            self.assertIn(r["run_id"], out)
            fx.run_cli(a2a, ["watch", "--once"])
            fx.run_cli(a2a, ["status", r["run_id"]])

    def test_adopt_keeps_tree_budget(self):
        fx = self.fx
        fx.herdr.panes["w0:p99"] = {"pane_id": "w0:p99", "cwd": fx.proj_dir.as_posix()}
        with fx.activate(herdr_pane="w0:p99") as a2a:
            root = self.call(a2a, "intern")
            fx.run_cli(a2a, ["budget", root["run_id"], "--set", "max_tree_runs=40", "--set", "max_tree_wall_s=3d"])
            fx.herdr.panes.pop("w0:p99")                      # the top pane that called it is gone
            fx.run_cli(a2a, ["watch", "--once"])
            os.environ["HERDR_PANE_ID"] = "w0:p1"
            fx.run_cli(a2a, ["adopt", root["run_id"]])
            m = _meta(root["run_dir"])
            self.assertEqual(m["caller"]["pane"], "w0:p1")
            self.assertEqual((m["budget"]["max_tree_runs"], m["budget"]["max_tree_wall_s"]), (40, 3 * 86400))
            kid = self.call(a2a, "runner", "--from-run", root["run_dir"])
            self.assertEqual(self.exit_code(a2a, ["adopt", kid["run_id"]]), 2)   # a live parent keeps its child

    def test_parent_with_running_child_is_not_stalled(self):
        fx = self.fx
        with fx.activate() as a2a:
            p = self.call(a2a, "intern")
            c1 = self.call(a2a, "runner", "--from-run", p["run_dir"])
            c2 = self.call(a2a, "runner", "--from-run", p["run_dir"])  # keeps running
            (Path(c1["run_dir"]) / "retro.md").write_text("ok", encoding="utf-8")
            fx.run_cli(a2a, ["reply", "--run", c1["run_dir"], "--type", "result", "--text", "---\nstatus: succeeded\n---\nx"])
            self.assertEqual(_meta(p["run_dir"])["status"], "working")
            old = 1_000_000_000  # parent folder untouched for ages, agent idle
            for f in (Path(p["run_dir"]) / "journal.md", Path(p["run_dir"]) / "messages.jsonl"):
                os.utime(f, (old, old))
            fx.herdr.agents[_meta(p["run_dir"])["pane"]]["agent_status"] = "idle"
            fx.run_cli(a2a, ["watch", "--once"])
            self.assertEqual(_meta(p["run_dir"])["status"], "working")
            # control: once the last child is closed, the same idle parent is stalled
            fx.run_cli(a2a, ["close", c2["run_id"], "--verdict", "abandoned"])
            for f in (Path(p["run_dir"]) / "journal.md", Path(p["run_dir"]) / "messages.jsonl"):
                os.utime(f, (old, old))
            fx.run_cli(a2a, ["watch", "--once"])
            self.assertEqual(_meta(p["run_dir"])["status"], "stalled")

    def test_lock_release_keeps_a_lock_taken_over_by_someone_else(self):
        with self.fx.activate():
            from a2a_lib.store import locked
            target = self.fx.tmp / "x"
            lp = Path(str(target) + ".lock")
            with locked(target):
                lp.write_text(json.dumps({"pid": 1, "host": "other", "ts": 0, "token": "theirs"}), encoding="utf-8")
            self.assertTrue(lp.exists())
            lp.unlink()

    def test_agy_session_id_found_on_disk(self):
        with self.fx.activate():
            from a2a_lib.adapters import get_adapter
            ad = get_adapter("agy")
            conv = self.fx.tmp / "agyhome" / "conversations"
            conv.mkdir(parents=True)
            ad.cfg = lambda: {"session_root": conv.as_posix(), "command_bin": "agy"}
            for sid, txt in (("aaa", "other run"), ("bbb", "請讀 D:/scratch/intern_temp/run_x/BOOT.md")):
                d = conv.parent / "brain" / sid / ".system_generated" / "logs"
                d.mkdir(parents=True)
                (d / "transcript.jsonl").write_text(json.dumps({"text": txt}, ensure_ascii=False), encoding="utf-8")
            att = {"cwd": "D:/scratch/intern_temp/run_x", "started": "2000-01-01T00:00:00+00:00"}
            self.assertEqual(ad.discover_session_id(att), "bbb")

    def test_role_packages_denied_but_assets_usable(self):
        """Package files (also of a package outside roles_root) are write- and shell-denied; assets/ stays
        usable from the shell, and the run's own write: true asset is not write-denied."""
        import tempfile
        fx = self.fx
        with fx.activate():
            from a2a_lib import adapters, store
            ext = fx.tmp / "ext_pkg"
            (ext / "assets" / "db").mkdir(parents=True)
            (ext / "assets" / "bin").mkdir()
            (ext / "ROLE.md").write_text("x", encoding="utf-8")
            store.register_role("ext", ext)
            ws = Path(tempfile.mkdtemp(dir=fx.tmp))
            (ws / ".a2a").mkdir()
            assets = {"db": {"path": (ext / "assets" / "db").as_posix(), "write": True},
                      "bin": {"path": (ext / "assets" / "bin").as_posix(), "write": False}}
            adapters.get_adapter("claude").prepare_workspace(ws, ws, {}, assets, {}, "auto")
            deny = json.loads((ws / ".a2a" / "claude_settings.json").read_text(encoding="utf-8"))["permissions"]["deny"]
            self.assertTrue(any(d.startswith("Edit(") and "ext_pkg/ROLE.md" in d for d in deny), deny)
            self.assertTrue(any(d.startswith("PowerShell(") and "ext_pkg/ROLE.md" in d for d in deny), deny)
            self.assertTrue(any(d.startswith("Edit(") and "ext_pkg/assets/bin" in d for d in deny), deny)
            self.assertFalse(any("ext_pkg/assets/db" in d for d in deny), deny)
            self.assertFalse(any(d.startswith(("Bash(", "PowerShell(")) and "assets" in d for d in deny), deny)
            sdc = [d for d in deny if "stock_data_collector" in d]
            self.assertTrue(sdc)
            self.assertFalse(any(d.startswith("Bash(") and "/assets" in d for d in sdc), sdc)

    def test_prune_dry_run_then_delete_old_closed_runs_only(self):
        fx = self.fx
        with fx.activate() as a2a:
            old = self.call(a2a, "intern")
            fx.run_cli(a2a, ["close", old["run_id"], "--verdict", "abandoned"])
            _set_meta(old["run_dir"], closed="2000-01-01T00:00:00+00:00")
            fx.run_cli(a2a, ["decide", "intern", old["run_id"], "--version", "1", "--decision", "seen"])
            parent = self.call(a2a, "intern")  # open tree: its closed child must be kept
            kid = self.call(a2a, "runner", "--from-run", parent["run_dir"])
            fx.run_cli(a2a, ["close", kid["run_id"], "--verdict", "abandoned"])
            _set_meta(kid["run_dir"], closed="2000-01-01T00:00:00+00:00")
            rep = json.loads(fx.run_cli(a2a, ["prune", "--days", "30"])[0])
            self.assertEqual(rep["runs"], [Path(old["run_dir"]).as_posix()])
            self.assertEqual(rep["kept_open_tree"], [Path(kid["run_dir"]).as_posix()])
            self.assertFalse(rep["deleted"])
            self.assertTrue(Path(old["run_dir"]).exists())
            rep = json.loads(fx.run_cli(a2a, ["prune", "--days", "30", "--yes"])[0])
            self.assertTrue(rep["deleted"])
            self.assertFalse(Path(old["run_dir"]).exists())
            self.assertTrue(Path(kid["run_dir"]).exists())
            out, _ = fx.run_cli(a2a, ["list"])
            self.assertNotIn(old["run_id"], out)


if __name__ == "__main__":
    unittest.main()
