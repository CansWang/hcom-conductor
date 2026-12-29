"""Checkout-wide proposal browser with disposable Git checkouts."""
import os
import pty
import runpy
import select
import subprocess
import unittest
from unittest.mock import patch

import hco_phase as phase
import test_launcher

APP = test_launcher.APP


class Backlog(unittest.TestCase):
    setUp = test_launcher.Launcher.setUp
    cmd = test_launcher.Launcher.cmd

    def feature(self, name, state=phase.CLOSED):
        self.cmd(APP, name, "--init")
        folder = self.local / name
        p = phase.read(folder)
        p.update(state=state)
        if state != phase.ACTIVE:
            p["target"] = dict(base="base", plan="plan", final="final", outcome="APPROVED")
        if state == phase.CLOSED:
            p["handoff"] = dict(summary="done", risks="none", evidence="log", verify="test",
                                checks=[dict(name="CI", status="PASS")])
        item = {field: "example " + field for field in phase.FIELDS}
        item.update(title=name + " idea", answers=[], priority="high")
        p["proposals"]["P1"] = item
        phase.save(folder, p)
        return folder

    def browse(self, answers, fail=False):
        master, slave = pty.openpty()
        try:
            os.write(master, answers)
            result = subprocess.run([APP, "--backlog"], cwd=self.repo, env=self.env, stdin=slave,
                                    stdout=slave, stderr=subprocess.PIPE, timeout=10)
            self.assertEqual(result.returncode == 0, not fail, result.stderr)
            out = b""
            while select.select([master], [], [], 0)[0]:
                out += os.read(master, 4096)
            return out.decode()
        finally:
            os.close(slave)
            os.close(master)

    def test_empty_and_options(self):
        self.assertIn("No deferred proposals", self.cmd(APP, "--backlog"))
        for args in (("demo",), ("--panel",), ("--context", "assist"), ("--init",), ("--remove",)):
            with self.subTest(args=args):
                self.cmd(APP, "--backlog", *args, fail=True)
        self.assertFalse(self.local.exists())

    def test_summary_and_read_only(self):
        self.feature("alpha", phase.ACTIVE)
        self.feature("beta", phase.CLOSING)
        c = self.feature("closed")
        p = phase.read(c)
        item = p["proposals"]["P1"]
        p["proposals"]["P10"] = dict(item, title="Later", alert=True)
        p["proposals"]["P2"] = dict(item, title="Earlier", reservation=dict(child="retry", version=1))
        item["child"] = "linked"
        phase.save(c, p)
        (self.feature("legacy") / "phase.json").unlink()
        before = {f: f.read_bytes() for f in self.local.rglob("*") if f.is_file()}
        out = self.cmd(APP, "--backlog", stdin="1\nnew\n\n")
        for text in ("alpha · ACTIVE", "beta · CLOSING", "closed · CLOSED", "high", "Retry retry",
                     "ALERT Later", "legacy · No phase record"):
            self.assertIn(text, out)
        self.assertLess(out.index("Earlier"), out.index("Later"))
        self.assertNotIn("closed idea", out)
        self.assertNotIn("example question", out)
        self.assertIn("once the phase is closed", self.browse(b"1\n\n"))
        with patch.dict(self.env, HCOM_PROCESS_ID="lead"):
            self.assertNotIn("Row number for details", self.browse(b"\n"))
        self.assertEqual(before, {f: f.read_bytes() for f in self.local.rglob("*") if f.is_file()})

    def test_interrupted_start(self):
        folder = self.feature("demo")
        p = phase.read(folder)
        p["proposals"]["P1"]["reservation"] = dict(child="retry", version=p["version"])
        phase.save(folder, p)
        self.browse(b"1\n\n\n")
        self.assertFalse((self.local / "retry").exists())
        self.assertIn("Prepared hco retry", self.browse(b"1\ny\n\n"))
        self.assertEqual(phase.read(folder)["proposals"]["P1"]["child"], "retry")

    def test_unsafe_records_skipped(self):
        good = self.feature("good")
        bad = self.feature("bad") / "phase.json"
        bad.write_text("{")
        link = self.feature("link") / "phase.json"
        link.unlink()
        link.symlink_to(good / "phase.json")
        tracked = self.feature("tracked")
        self.cmd("git", "add", "-f", tracked / "PLAN.md")
        result = subprocess.run([APP, "--backlog"], cwd=self.repo, env=self.env, capture_output=True,
                                text=True, check=True, timeout=10)
        self.assertIn("good idea", result.stdout)
        for name in ("bad", "link", "tracked"):
            self.assertIn("skipped " + name, result.stderr)
            self.assertNotIn(name + " idea", result.stdout)

    def test_selection_and_confirmation(self):
        self.feature("alpha")
        parent = self.feature("beta")
        saved = phase.read(parent)
        out = self.browse(b"99\n2\n\n\n")
        self.assertIn("Choose a row", out)
        self.assertIn("example recommendation", out)
        self.browse(b"2\n../invalid\n", fail=True)
        self.browse(b"2\nnext\nno\n", fail=True)
        self.assertEqual(phase.read(parent), saved)
        self.assertFalse((self.local / "next").exists())
        out = self.browse(b"2\nnext\n\n")
        self.assertIn("Prepared hco next", out)
        child = self.local / "next"
        self.assertEqual(phase.read(child)["origin"]["feature"], "beta")
        self.assertIn("beta idea", (child / "PLAN.md").read_text())
        self.assertFalse((child / "launch.json").exists())
        self.assertNotIn("beta idea", self.cmd(APP, "--backlog"))

    def test_changed_selection_rejected(self):
        folder = self.feature("demo")
        original = phase.read(folder)
        updated = phase.read(folder)
        updated["proposals"]["P1"]["title"] = "Revised scope"
        phase.save(folder, updated)
        launcher = runpy.run_path(str(APP))
        with self.assertRaisesRegex(ValueError, "Proposals changed"):
            launcher["start_proposal"](folder, "P1", "next", expected=original)
        self.assertFalse((self.local / "next").exists())
