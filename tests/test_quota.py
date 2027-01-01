"""Exercise fresh-launch quota routing with private tmux and simulated CLI metadata."""
import json
import subprocess as sp
import unittest
from unittest.mock import patch

import hco_panel as panel
import test_models
import test_panel
import test_replacement

APP = test_panel.APP


def usage(value, status="SUCCESS"):
    groups = [
        dict(buckets=[dict(id="3p-weekly", window="weekly", remaining_fraction=1)]),
        dict(buckets=[dict(id="gemini-5h", window="5h", remaining_fraction=0),
                      dict(id="gemini-weekly", window="weekly", remaining_fraction=value)]),
    ]
    return dict(status=status, command=dict(name="usage", data=dict(groups=groups)))


class Quota(unittest.TestCase):
    def test_reject_unverified(self):
        missing = usage(1)
        missing["command"]["data"]["groups"].pop()
        duplicate = usage(.2)
        duplicate["command"]["data"]["groups"].append(usage(0)["command"]["data"]["groups"][1])
        wrong = usage(.5)
        wrong["command"]["data"]["groups"][1]["buckets"][1]["window"] = "5h"
        cases = [missing, duplicate, wrong, usage(.2, status="ERROR"), {}, None]
        cases.extend(usage(n) for n in (True, False, None, "0.2", -1, 1.1, float("nan")))
        for response in cases:
            with self.subTest(response=response), patch.object(panel.sp, "check_output",
                                                               return_value=json.dumps(response)):
                with self.assertRaisesRegex(ValueError, "cannot verify remaining weekly"):
                    panel.weekly_remaining(("/agy",))
        for exc in (OSError(), sp.TimeoutExpired("agy", 12), sp.CalledProcessError(1, "agy")):
            with self.subTest(error=type(exc)), patch.object(panel.sp, "check_output", side_effect=exc):
                with self.assertRaisesRegex(ValueError, "cannot verify remaining weekly"):
                    panel.weekly_remaining(("/agy",))

    def test_changed_executable(self):
        with patch.object(panel.sp, "check_output", return_value=json.dumps(usage(.1))), \
                patch.object(panel, "agy_identity", return_value=("/different",)):
            with self.assertRaisesRegex(ValueError, "changed during the quota check"):
                panel.weekly_remaining(("/agy",))


class Launch(unittest.TestCase):
    setUp = test_panel.Panel.setUp
    cmd = test_panel.Panel.cmd
    start_tmux = test_panel.Panel.start_tmux
    team_calls = test_panel.Panel.team_calls
    attach = test_panel.Panel.attach
    prepare = test_panel.Panel.prepare
    launch = test_panel.Panel.launch
    failure = test_models.Models.failure
    operator = test_models.Models.operator
    act = test_panel.Panel.act
    request = test_replacement.Replacement.request

    def setup_panel(self, fraction, levels=("xhigh",)):
        self.prepare()
        test_models.catalogs(self, opus55=levels)
        self.default.write_text(self.default.read_text() + test_models.CARD)
        (self.base / "quota").write_text(json.dumps(usage(fraction)))

    def test_below_cutoff_and_reattach(self):
        self.setup_panel(.19999)
        saved = self.default.read_bytes()
        calls = self.launch("--no-yolo", count=5)
        roles = {a[a.index("--tag")+1]: a for a in calls if a}
        self.assertEqual(set(roles), {"lead", "review", "rcodex", "rclaude"})
        for tag, model in (("review", "claude-opus-5-5"), ("rclaude", "claude-opus-5-6")):
            self.assertEqual(roles[tag][0], "claude")
            for flag, expected in (("--model", model), ("--effort", "xhigh")):
                self.assertEqual(roles[tag][roles[tag].index(flag)+1], expected)
        self.assertIn("claude-opus-5-6", roles["lead"])
        self.assertIn("gpt-6.3-astra", roles["rcodex"])
        self.assertNotIn("--dangerously-skip-permissions", roles["review"])
        (self.base / "quota").unlink()
        self.attach(self.repo)
        status = self.cmd(APP, "demo", "-l")
        self.assertIn("Reviewers (chair first): claude, codex, claude", status)
        self.assertIn("review_chair: opus 5.5 -> claude-opus-5-5 (effort xhigh", status)
        self.assertIn("review_claude: opus 5.6 -> claude-opus-5-6 (effort xhigh", status)
        self.assertIn("weekly quota was below 20%", status)
        self.assertIn("worker: sonnet latest -> claude-sonnet-5-6", status)
        self.assertNotIn("review_agy", status)
        self.assertEqual((self.base / "agy-calls").read_text().splitlines(), ["--version", "usage"])
        self.assertEqual(saved, self.default.read_bytes())
        self.cmd(APP, "demo", "--stop")
        self.assertEqual((self.base / "exits").read_text().splitlines(),
                         ["rclaude", "rcodex", "review", "lead", "dashboard"])

    def start_fallback(self):
        self.setup_panel(.1)
        with patch.object(self, "prepare"):
            test_replacement.Replacement.start(self)

    def test_independent_votes(self):
        self.start_fallback()
        test_replacement.Replacement.propose(self)
        with panel.inbox.database(self.folder, readonly=True) as db:
            state = panel.current(db)
        self.assertEqual(state["seats"], {"review": "claude", "review-codex": "codex",
                                          "review-claude": "claude"})
        self.assertEqual(len(set(state["owners"].values())), 4)  # lead plus three reviewers
        self.assertEqual(panel.verified(state), "APPROVED")
        del state["confirmations"]["review-claude"]
        with self.assertRaisesRegex(ValueError, "Incomplete panel"):
            panel.verified(state)
        self.act("review", "deliver")

    def replace_seat(self, role, model):
        self.start_fallback()
        test_replacement.Replacement.drop(self, role)
        (self.base / "quota").unlink()
        if role == "review":
            test_models.catalogs(self)  # The peer is available but the chair is missing.
            self.assertIn("claude-opus-5-5 unavailable", self.failure(*self.replace, "--dry-run"))
            test_models.catalogs(self, opus55=["xhigh"])
        self.operator(*self.replace)
        call = self.team_calls(6)[-1]
        self.assertEqual(call[call.index("--model")+1], model)
        self.assertEqual(call[call.index("--effort")+1], "xhigh")
        self.assertEqual(call[call.index("--tag")+1], panel.tag(role))

    def test_replace_chair(self):
        self.replace_seat("review", "claude-opus-5-5")

    def test_replace_peer(self):
        self.replace_seat("review-claude", "claude-opus-5-6")

    def test_exact_cutoff_keeps_agy(self):
        self.setup_panel(.2)
        calls = self.launch("--no-yolo")
        self.assertIn("gemini-4-neon-xhigh", next(a for a in calls if a and a[0] == "agy"))
        self.assertIn("review-claude", self.roles)
        self.assertEqual((self.base / "agy-calls").read_text().splitlines().count("usage"), 1)

    def test_zero_without_codex(self):
        self.setup_panel(0)
        calls = self.launch("--reviewers", "agy", answers=b"\n\n", count=3)
        self.assertEqual(set(self.roles), {"lead", "review"})
        self.assertIn("--dangerously-skip-permissions", next(a for a in calls if "claude-opus-5-5" in a))

    def test_unavailable_fallback(self):
        self.setup_panel(.1, None)
        self.assertIn("opus 5.5 unavailable", self.failure("--no-yolo"))
        test_models.catalogs(self, opus55=["high"])
        self.assertIn("does not support effort xhigh", self.failure("--no-yolo"))
        test_models.catalogs(self, opus55=["xhigh"])
        tool = self.base / "bin/claude"
        tool.write_text(tool.read_text().replace("claude-opus-5-6", "claude-opus-5-7"))
        self.assertIn("review_claude opus 5.6 unavailable", self.failure("--no-yolo"))
        self.assertFalse((self.base / "calls").exists())

    def test_invalid_quota_blocks_launch(self):
        self.prepare()
        (self.base / "quota").write_text("invalid private account details")
        reason = self.failure("--no-yolo")
        self.assertIn("cannot verify remaining weekly", reason)
        self.assertNotIn("private account details", reason)
        self.assertFalse((self.base / "calls").exists())
        self.assertFalse((self.folder / "launch.json").exists())
