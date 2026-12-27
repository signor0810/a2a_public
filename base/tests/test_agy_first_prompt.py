"""agy can lose the first prompt: Herdr reports it idle before agy can take input (agy 1.6.4, Herdr 0.9.5).
The engine waits for agy's own log to say it is ready, and takes HandleUserInput in that log as proof
the prompt arrived; Herdr's working state is not proof. A fake agy writes that log here."""
import json
import time
import unittest
from pathlib import Path

from fixtures import IsolatedA2A

CONV = "0123abcd-4567-89ef-0123-456789abcdef"


class FakeAgy:
    """Plays agy's log on top of MockHerdr.

    ready_after: sleeps between `pane run` and the "CLI ready" line (None: no log at all).
    drop: how many prompts are lost before one is taken (a lost prompt still flashes Herdr to working).
    in_box: a lost prompt stays typed in the input box, so only Enter is missing."""

    def __init__(self, fx, ready_after=0, drop=0, in_box=False):
        self.fx, self.ready_after, self.drop, self.in_box = fx, ready_after, drop, in_box
        self.cwd, self.log, self.ready, self.sleeps, self.prompts = {}, None, False, 0, []
        self._handle = fx.herdr.handle
        fx.herdr.handle = self.handle

    def _write(self, line):
        with self.log.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    def _take(self, text):
        self._write(f'I1227 10:00:05.000000 1 input_loop.go:225] HandleUserInput called with text: "{text}"')
        self._write(f"I1227 10:00:05.100000 1 server.go:1563] Created conversation {CONV} (backend=X)")
        for ag in self.fx.herdr.agents.values():    # answered at once; doctor's wait for idle is in real time
            ag["agent_status"] = "idle"

    def sleep(self, _s):
        self.sleeps += 1
        if self.log and not self.ready and self.sleeps >= self.ready_after:
            self.ready = True
            self._write("I1227 10:00:01.000000 1 common.go:604] Starting CLI program")
            self._write("CLI ready for user input")

    def handle(self, args):
        rc, out = self._handle(args)
        cmd = tuple(args[:2])
        if cmd == ("pane", "split") and rc == 0:
            self.cwd[json.loads(out)["result"]["pane"]["pane_id"]] = args[args.index("--cwd") + 1]
        elif cmd == ("pane", "run") and self.ready_after is not None:
            d = Path.home() / ".gemini" / "antigravity-cli" / "log"
            d.mkdir(parents=True, exist_ok=True)
            self.log = d / f"cli-20261227_10000{len(list(d.iterdir()))}.log"
            self._write(f"I1227 10:00:00.000000 1 server.go:407] Creating CLI server backend: "
                        f"product=antigravity workspaceDirs=[{self.cwd[args[2]]}] appDataDir=x")
            self.ready = False
            self.sleep(0)
        elif cmd == ("agent", "prompt"):
            self.prompts.append(args[3])
            if self.log and self.ready and len(self.prompts) > self.drop:
                self._take(args[3])
            elif self.in_box:
                self.fx.herdr.screen_text = f"> {args[3]}"
        elif cmd == ("agent", "send-keys") and self.in_box and self.log and self.ready:
            self._take(self.prompts[-1])
        return rc, out


class AgyFirstPromptTests(unittest.TestCase):
    def setUp(self):
        self.fx = IsolatedA2A().setup()
        self.task = self.fx.proj_dir / "t.md"
        self.task.write_text("do it", encoding="utf-8")

    def tearDown(self):
        self.fx.cleanup()

    def call(self, agent="agy", **kw):
        with self.fx.activate() as a2a:
            agy = FakeAgy(self.fx, **kw)
            time.sleep = agy.sleep
            out, _ = self.fx.run_cli(a2a, ["call", "intern", "--agent", agent, "--file", str(self.task)])
        run = Path(json.loads(out)["run_dir"])
        meta = json.loads((run / "meta.json").read_text(encoding="utf-8"))
        return agy, meta, (run / "journal.md").read_text(encoding="utf-8")

    def test_waits_for_agy_log_before_the_first_prompt(self):
        agy, meta, _ = self.call(ready_after=4)
        self.assertEqual(meta["status"], "working")
        self.assertEqual(len(agy.prompts), 1)               # sent once, after the ready line
        self.assertEqual(meta["attempts"][0]["session_id"], CONV)   # from agy's log, not Herdr's guess

    def test_lost_prompt_is_sent_once_more(self):
        agy, meta, journal = self.call(drop=1)
        self.assertEqual(meta["status"], "working")
        self.assertEqual(len(agy.prompts), 2)
        self.assertEqual(meta["attempts"][0]["session_id"], CONV)
        self.assertIn("sending it again", journal)

    def test_prompt_left_in_the_input_box_gets_enter_not_a_second_copy(self):
        agy, meta, journal = self.call(drop=1, in_box=True)
        self.assertEqual(meta["status"], "working")
        self.assertEqual(len(agy.prompts), 1)
        self.assertIn("pressing Enter again", journal)

    def test_prompt_never_taken_is_a_boot_failure(self):
        agy, meta, journal = self.call(drop=5)
        self.assertEqual(meta["status"], "boot_failed")     # Herdr said working; the log says otherwise
        self.assertEqual(len(agy.prompts), 2)               # one retry, no more
        self.assertIn("did not take the first prompt", journal)

    def test_no_agy_log_falls_back_to_herdr(self):
        agy, meta, journal = self.call(ready_after=None)
        self.assertEqual(meta["status"], "working")
        self.assertEqual(len(agy.prompts), 1)
        self.assertIn("找不到 agy 自己的 log", journal)

    def test_claude_launch_is_unchanged(self):
        agy, meta, journal = self.call(agent="claude", ready_after=None)
        from a2a_lib.adapters import AgentAdapter
        from a2a_lib.adapters.claude import ClaudeAdapter
        self.assertIs(ClaudeAdapter.handle_startup, AgentAdapter.handle_startup)
        self.assertIs(ClaudeAdapter.send_first_prompt, AgentAdapter.send_first_prompt)
        self.assertEqual(meta["status"], "working")
        self.assertEqual(len(agy.prompts), 1)
        self.assertNotIn("第一句話", journal)
        self.assertNotIn("send-keys", [c[1] for c in self.fx.herdr.calls if c[0] == "agent"])

    def test_doctor_agent_agy_uses_the_same_checks(self):
        with self.fx.activate() as a2a:
            agy = FakeAgy(self.fx, ready_after=3, drop=1)
            time.sleep = agy.sleep
            self.fx.seed_fake_session("agy", Path("unused"), CONV)
            out, _ = self.fx.run_cli(a2a, ["doctor", "--agent", "agy"])
        res = json.loads(out)
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["input_verified"])
        self.assertEqual(res["first_prompt"]["result"], "taken after sending it again")
        self.assertEqual(res["session_id"], CONV)
        self.assertEqual(len(agy.prompts), 2)


if __name__ == "__main__":
    unittest.main()
