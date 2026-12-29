"""Predecessor documents in isolated Git and tmux fixtures."""
import json
import os
import runpy
import unittest
from unittest.mock import patch

import test_launcher
import test_panel

APP = test_launcher.APP


class Prior(unittest.TestCase):
    setUp = test_launcher.Launcher.setUp
    cmd = test_launcher.Launcher.cmd
    start_tmux = test_launcher.Launcher.start_tmux
    attach = test_launcher.Launcher.attach
    team_calls = test_launcher.Launcher.team_calls
    operator = test_launcher.Launcher.operator

    def seed(self):
        self.start_tmux()
        self.cmd(APP, "old", "--init")
        old = self.local / "old"
        (old / "phase.json").unlink()
        (old / "STATUS.md").write_text("Completed A. B pending.")
        (old / "reports/A.md").write_text("Worker evidence")
        (old / "reviews/decisions.jsonl").write_text('{"action":"EXTEND"}\n')
        (old / "reviews/panel/final/7").mkdir(parents=True)
        (old / "reviews/panel/final/7/CRITIQUE.md").write_text("Issue B")
        (old / "bus/sensitive.md").write_text("private bus")
        (old / "reports/debug.log").write_text("private log")
        (old / "prior").mkdir()
        (old / "prior/README.md").write_text("grandparent")
        self.cmd(APP, "recent", "--init")
        (self.local / "recent/PROPOSALS.md").write_text("P1 recommendation")
        return old

    def test_multiple_frozen_sources(self):
        old = self.seed()
        self.cmd(APP, "-P", "old", "demo", "--init", "-p", "2", "--prior", "recent")
        dest = self.local / "demo"
        prior = dest / "prior"
        listing = (prior / "README.md").read_text()
        self.assertLess(listing.index("## old"), listing.index("## recent"))
        self.assertIn("No phase record", listing)
        for rel in ("old/reports/A.md", "old/reviews/decisions.jsonl", "old/reviews/panel/final/7/CRITIQUE.md",
                    "recent/phase.json", "recent/PROPOSALS.md", "old/PLAN.md", "old/STATUS.md"):
            copy = prior / rel
            self.assertIn(rel, listing)
            self.assertFalse(copy.is_symlink() or copy.samefile(self.local / rel))
            self.assertEqual(copy.read_bytes(), (self.local / rel).read_bytes())
            self.assertEqual(copy.stat().st_mode & 0o777, 0o400)
        for rel in ("old/bus", "old/reports/debug.log", "old/prior", "recent/coordination", "recent/team.toml"):
            self.assertFalse((prior / rel).exists())
        self.assertEqual(json.loads((dest/"reviews/required.json").read_text())["plan"], 2)
        self.assertFalse((dest/"reviews/decisions.jsonl").exists())
        self.assertEqual(json.loads((dest/"phase.json").read_text())["proposals"], {})
        (old / "STATUS.md").write_text("Edited after snapshot")
        self.cmd(APP, "demo", "--init", "-P", "old", "-P", "recent")
        self.cmd(APP, "demo", "--init", "-P", "recent", fail=True)
        self.assertIn("B pending", (prior/"old/STATUS.md").read_text())
        self.assertEqual(self.cmd("git", "status", "--porcelain"), "?? .gitignore\n")
        self.operator("--remove", answer=b"\n\n")
        self.assertFalse(dest.exists())
        self.assertEqual((old/"STATUS.md").read_text(), "Edited after snapshot")

    def test_briefing_only_once(self):
        self.seed()
        self.cmd(APP, "demo", "--init", "--prior", "old")
        session, _ = self.attach(self.repo, "--context", "off")
        calls = self.team_calls(3)
        lead = next(args for args in calls if "lead" in args)
        first = lead[lead.index("--hcom-prompt") + 1]
        self.assertIn("read-only historical briefing", first)
        self.assertIn("prior/README.md", first)
        self.assertIn("stop and wait", first)
        self.assertNotIn("Completed A", first)
        for args in calls:
            if "lead" not in args:
                self.assertNotIn("--hcom-prompt", args)
        self.assertIn("Prior snapshots: old", self.cmd(APP, "demo", "-l"))
        self.cmd(APP, "demo", "--prior", "recent", "--init", fail=True)
        self.assertEqual(self.attach(self.repo)[0], session)
        self.cmd("tmux", "kill-session", "-t", session)
        (self.base/"calls").unlink()
        self.attach(self.repo, "--context", "off")
        lead = next(args for args in self.team_calls(3) if "lead" in args)
        self.assertIn("prior/README.md", lead[-1])
        self.assertNotIn("--hcom-prompt", lead)

    def test_explicit_goal_and_prior(self):
        self.seed()
        self.attach(self.repo, "--context", "off", "-P", "old", "Explain test coverage")
        lead = next(args for args in self.team_calls(3) if "lead" in args)
        first = lead[lead.index("--hcom-prompt") + 1]
        self.assertLess(first.index("historical briefing"), first.index("Explain test coverage"))
        self.assertIn("Explain test coverage", (self.local/"demo/PLAN.md").read_text())

    def test_invalid_sources_and_commands(self):
        old = self.seed()
        for args in (["-P", "../old"], ["-P", "demo"], ["-P", "old", "-P", "old"],
                     ["--prior", "old", "-P", "missing"], ["--prior", "old", "--list"],
                     ["-P", "old", "--stop"], ["-P", "old", "--worker", "A", "tree"],
                     ["-P", "old", "--proposals"]):
            with self.subTest(args=args):
                self.cmd(APP, "demo", *args, *(["--init"] if len(args) in (2, 4) else []), fail=True)
                self.assertFalse((self.local/"demo").exists())
        (self.local/"alias").symlink_to(old)
        self.cmd(APP, "demo", "--init", "-P", "alias", fail=True)
        for name in ("reports/link.md", "reviews/nested", "PROPOSALS.md"):
            link = old / name
            link.symlink_to(old if name.endswith("nested") else self.ignore)
            self.cmd(APP, "demo", "--init", "-P", "old", fail=True)
            link.unlink()
        os.link(self.ignore, old/"reports/hard.md")
        self.cmd(APP, "demo", "--init", "-P", "old", fail=True)
        self.assertFalse((self.local/"demo").exists())

    def test_panel_briefing_is_lead_only(self):
        test_panel.Panel.prepare(self)
        self.cmd(APP, "history", "--init")
        calls = test_panel.Panel.launch(self, "--panel", "-P", "history", "--no-yolo")
        self.assertEqual(len(calls), 5)
        self.assertEqual([args[0] for args in calls if "--hcom-prompt" in args], ["claude"])
        self.assertIn("prior/README.md", next(args for args in calls if "lead" in args)[-1])
        self.assertNotIn("prior/README.md", (self.base/"notes").read_text())

    def test_source_survives_staged_failure(self):
        old = self.seed()
        launcher = runpy.run_path(str(APP))
        stage = launcher["stage_priors"]
        dest = self.local/"demo"
        docs = launcher["capture_priors"](dest, ["old"])
        with self.assertRaisesRegex(OSError, "interrupted"):
            with stage(dest, ["old"], docs):
                raise OSError("interrupted")
        self.assertFalse(dest.exists())
        self.assertEqual(list(self.local.glob(".prior-*")), [])
        self.assertEqual((old/"STATUS.md").read_text(), "Completed A. B pending.")

    def test_limits_and_integrity(self):
        self.seed()
        launcher = runpy.run_path(str(APP))
        capture = launcher["capture_priors"]
        with patch.dict(capture.__globals__, PRIOR_LIMIT=1), self.assertRaisesRegex(SystemExit, "exceed"):
            capture(self.local/"demo", ["old"])
        self.cmd(APP, "demo", "--init", "-P", "old")
        prior = self.local/"demo/prior"
        doc = prior/"old/PLAN.md"
        doc.chmod(0o600)
        doc.write_text("Altered")
        doc.chmod(0o400)
        self.cmd(APP, "demo", "--init", "-P", "old", fail=True)
        doc.unlink()
        doc.symlink_to(self.ignore)
        self.cmd(APP, "demo", "--init", "-P", "old", fail=True)
