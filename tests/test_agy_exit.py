"""Test Antigravity exit confirmation in a private tmux session."""
import runpy
import subprocess as sp
import unittest
from unittest.mock import patch

import hco_context as ctx
import hco_inbox as inbox
import test_panel

APP = test_panel.APP
CONFIRMING_CLIENT = test_panel.FAKE.replace('    with (home/"exits")', r'''
    if args and args[0] == "agy":
        import select
        # The second key is accepted only after the idle client redraws its footer.
        assert not select.select([0], [], [], .15)[0]
        print(">\r\n────────────\r\npress ctrl+d again to exit     Gemini Neon · xhigh", flush=True)
        assert os.read(0, 1) == bytes([4])
        assert not select.select([0], [], [], .35)[0]
    with (home/"exits")''')


class ExitPrompt(unittest.TestCase):
    def test_only_idle_footer(self):
        check = runpy.run_path(str(APP))["agy_exit_prompt"]
        hint = "press ctrl+d again to exit"
        for screen, expected in [
            (f">\n─────\n{hint}", True),
            (f" > \n─────\nPress Ctrl+D again to exit    Gemini Neon · xhigh", True),
            (f"message says: {hint}", False),
            (f">\n─────\n{hint}\nworking", False),
            (f"> unfinished text\n─────\n{hint}", False),
            (">\n─────\npress ctrl+c again to exit", False),
        ]:
            with self.subTest(screen=screen), patch.object(ctx, "run", return_value=screen):
                self.assertIs(check("%7"), expected)
        with patch.object(ctx, "run", side_effect=sp.CalledProcessError(1, "tmux")):
            self.assertFalse(check("%7"))

    def test_recheck_before_confirming(self):
        confirm = runpy.run_path(str(APP))["confirm_agy_exit"]
        original = ("key", "%7", "123")
        for change in ("agent", "team", "pane", "pid", "prompt"):
            agents = {"review": ("new" if change == "agent" else "key", {"tool": "antigravity"})}
            panes = {"review": ("%8" if change == "pane" else "%7", "456" if change == "pid" else "123")}
            with self.subTest(change=change), patch.object(ctx, "run") as command, \
                    patch.object(inbox, "roster", return_value=agents), \
                    patch.object(ctx, "session_key", return_value="new" if change == "team" else "team"), \
                    patch.dict(confirm.__globals__, stop_panes=lambda *a, **kw: panes,
                               agy_exit_prompt=lambda pane, it=iter([True, False]): next(it)):
                if change == "prompt":
                    self.assertFalse(confirm(None, "demo", "team", "review", original))
                else:
                    with self.assertRaisesRegex(ValueError, "reviewer changed"):
                        confirm(None, "demo", "team", "review", original)
                command.assert_not_called()


class Shutdown(unittest.TestCase):
    setUp = test_panel.Panel.setUp
    cmd = test_panel.Panel.cmd
    attach = test_panel.Panel.attach
    start_tmux = test_panel.Panel.start_tmux
    team_calls = test_panel.Panel.team_calls
    prepare = test_panel.Panel.prepare
    launch = test_panel.Panel.launch

    def test_stop_agy_confirmation(self):
        with patch.object(test_panel, "FAKE", CONFIRMING_CLIENT):
            self.prepare()
            self.launch("--no-yolo")
        self.assertIn("Dry run only", self.cmd(APP, "demo", "--stop", "--dry-run"))
        self.assertFalse((self.base / "exits").exists())
        self.assertIn("Stopped demo", self.cmd(APP, "demo", "--stop"))
        self.assertEqual((self.base / "exits").read_text().splitlines(),
                         ["rclaude", "rcodex", "review", "lead", "dashboard"])
