"""Disposable phase handoff with a real launcher, private tmux and simulated clients."""
from concurrent.futures import ThreadPoolExecutor
import json
import runpy
import unittest
from unittest.mock import patch

import hco_context as ctx
import hco_inbox as inbox
import hco_phase as phase
import test_launcher
import test_panel

APP = test_launcher.APP


class Phase(unittest.TestCase):
    setUp = test_launcher.Launcher.setUp
    cmd = test_launcher.Launcher.cmd
    operator = test_launcher.Launcher.operator
    review_fixture = test_launcher.Launcher.review_fixture
    check_stage = test_launcher.Launcher.check_stage
    archive_round = test_launcher.Launcher.archive_round
    prepare = test_panel.Panel.prepare
    launch = test_panel.Panel.launch
    start_tmux = test_launcher.Launcher.start_tmux
    attach = test_launcher.Launcher.attach
    team_calls = test_launcher.Launcher.team_calls

    def state(self):
        return phase.read(self.local / "demo")

    def lead(self, action, data, fail=False, role="lead"):
        with patch.dict(self.env, HCOM_PROCESS_ID=role, HCOM_DIR=str(self.folder / "bus")):
            return self.cmd(APP, "demo", action, stdin=json.dumps(data), fail=fail)

    def pending(self):
        self.prepare()
        self.default.unlink()
        self.launch("--coordination", "legacy", count=3)
        self.review_fixture()
        self.archive_round("plan", self.check_stage("plan"), 1)
        self.archive_round("final", self.check_stage("final"), 3)
        p = self.state()
        self.assertEqual(p["state"], "CLOSING")
        return dict(summary="done", risks="none", evidence="test.log", verify="run checks", settled=True,
                    version=p["version"], revision=p["target"]["final"], checks=[dict(name="CI", status="PASS")])

    def proposal(self, **kw):
        row = {k: "example " + k for k in phase.FIELDS}
        row.update(kw)
        row["version"] = self.state()["version"]
        return row

    def test_closure_restart_and_promotion(self):
        data = self.pending()
        originals = {p: p.read_bytes() for p in [self.folder/"PLAN.md", self.folder/"reviews/rounds.jsonl"]}
        self.lead("--close-phase", data, fail=True, role="review")
        self.lead("--close-phase", data)
        self.lead("--close-phase", data)
        item = self.proposal()
        self.lead("--record-proposal", item)
        self.lead("--record-proposal", item)
        self.lead("--record-proposal", dict(item, title="duplicate"), fail=True)
        for n in range(4):
            answer = dict(version=self.state()["version"], source=f"chat-{n}", id="P1", answer=f"answer {n}")
            self.lead("--record-proposal", answer)
            self.lead("--record-proposal", answer)
        self.lead("--record-proposal", self.proposal(title="Other idea", source="different", alert=True))
        self.assertIn("ALERT P2", self.cmd(APP, "demo", "-l"))
        self.archive_round("plan", self.check_stage("plan", passed=True), 5, fail=True)
        self.cmd(APP, "demo", "--extend-review", "final", "1", stdin="\n", fail=True)
        self.cmd(APP, "demo", "--stop")
        (self.base / "calls").unlink()
        view = self.folder/"PROPOSALS.md"
        view.unlink()
        self.assertIn("answer 3", self.cmd(APP, "demo", "--proposals", "P1"))
        self.assertFalse(view.exists())
        self.launch(count=3)
        self.assertIn("Other idea", view.read_text())
        self.assertEqual(len(self.state()["proposals"]["P1"]["answers"]), 4)
        self.assertIn("CLOSED", self.cmd(APP, "demo", "--phase-status"))
        self.assertEqual(originals, {p: p.read_bytes() for p in originals})
        self.assertEqual((self.folder/"STATUS.md").read_text().count(phase.BEGIN), 1)
        args = ("--start-proposal", "P1", "--as", "next")
        self.operator(*args, answer=b"no\n", fail=True)
        self.cmd(APP, "demo", *args, stdin="\n", fail=True)
        self.assertFalse((self.local/"next").exists())
        self.operator(*args)
        self.operator(*args)
        self.operator("--start-proposal", "P2", "--as", "next", fail=True)
        self.operator("--start-proposal", "P1", "--as", "another", fail=True)
        child = self.local/"next"
        plan = (child/"PLAN.md").read_text()
        self.assertIn("answer 3", plan)
        self.assertNotIn("Other idea", plan)
        self.assertFalse((child/"reviews/rounds.jsonl").exists())
        self.assertTrue(inbox.configure(child, None))
        self.assertEqual(phase.read(child)["state"], "ACTIVE")
        self.assertEqual(self.state()["state"], "CLOSED")
        self.assertEqual(originals, {p: p.read_bytes() for p in originals})

    def test_closure_guards(self):
        data = self.pending()
        tree = self.base / "worker"
        self.cmd("git", "worktree", "add", "-q", "--detach", tree, "HEAD")
        self.cmd(APP, "demo", "--worker", "A", tree, fail=True)
        self.assertNotIn("work-A", self.cmd("tmux", "list-windows"))
        for bad in [dict(settled=False), dict(version=0), dict(checks=[]),
                    dict(checks=[dict(name="unit", status="FAIL")])]:
            self.lead("--close-phase", dict(data, **bad), fail=True)
        source = self.repo/"late"
        source.write_text("changed")
        self.lead("--close-phase", data, fail=True)
        source.unlink()
        self.roles["work"] = dict(tag="work", name="work-other")
        (self.base/"members").write_text(json.dumps(list(self.roles.values())))
        self.lead("--close-phase", data, fail=True)
        del self.roles["work"]
        (self.base/"members").write_text(json.dumps(list(self.roles.values())))
        path = self.folder/"context/job.json"
        ctx.write(path, dict(jobs={"CI": "analyzed"}))
        self.lead("--close-phase", data, fail=True)
        ctx.write(path, dict(jobs={"CI": "recorded"}))
        self.lead("--close-phase", dict(data, checks=[dict(name="unit", status="FAIL",
                                                         disposition="User accepted in message 4")]))
        self.assertIn("FAIL", (self.folder/"STATUS.md").read_text())
        self.operator("--resume-phase", "new task", fail=True)

    def test_adoption_and_unreviewed(self):
        self.start_tmux()
        self.cmd(APP, "demo", "--init")
        folder = self.local/"demo"
        (folder/"phase.json").unlink()
        self.cmd(APP, "demo", "--init")
        self.assertIn("tracking off", self.cmd(APP, "demo", "--phase-status"))
        self.assertIsNone(self.state())
        self.operator("--adopt-phase")
        self.assertEqual(self.state()["state"], "ACTIVE")
        self.operator("--end-unreviewed", "Investigation ended")
        self.assertIn("UNREVIEWED", self.cmd(APP, "demo", "-l"))
        self.assertIn("Plan BLOCKED", self.cmd(APP, "demo", "--check-reviews", "final", fail=True))
        self.cmd(APP, "other", "--init", "-f", "2")
        self.cmd(APP, "other", "--end-unreviewed", "bypass", stdin="\n", fail=True)
        self.assertEqual(phase.read(self.local/"other")["state"], "ACTIVE")

    def test_early_approval_and_adoption(self):
        self.start_tmux()
        self.review_fixture()
        self.cmd(APP, "demo", "-f", "2", "--init")
        self.archive_round("plan", self.check_stage("plan"), 1)
        self.archive_round("final", self.check_stage("final"), 3)
        self.assertEqual(self.state()["state"], "ACTIVE")
        (self.local/"demo/phase.json").unlink()
        self.archive_round("final", self.check_stage("final"), 5)
        self.assertIsNone(self.state())
        self.operator("--adopt-phase", fail=True)
        self.assertIsNone(self.state())
        with inbox.database(self.local/"demo") as db:
            pending = inbox.pending(db)
            self.assertEqual(len(pending), 12)
            for row in pending:
                inbox.reconcile(db, row["id"], dict(recipient=row["recipient"], action="SUPERSEDED",
                                                    reason="Historical fixture, outcomes verified"), {})
        self.operator("--adopt-phase")
        self.assertEqual(self.state()["state"], "CLOSING")

    def test_accepted_snapshot_preserves_findings(self):
        data = self.pending()
        self.operator("--resume-phase", "Reproduce new defect")
        self.archive_round("final", data["revision"], 5, codex="CHANGES")
        self.archive_round("final", data["revision"], 7, codex="CHANGES", resolution="Tool unavailable")
        self.cmd(APP, "demo", "--accept-final", stdin="\n")
        p = self.state()
        data.update(version=p["version"])
        self.assertEqual(p["target"]["outcome"], "USER_ACCEPTED")
        prior = (self.folder/"reviews/decisions.jsonl").read_bytes()
        self.lead("--close-phase", data)
        self.assertIn("Tool unavailable", (self.folder/"STATUS.md").read_text())
        self.assertEqual(prior, (self.folder/"reviews/decisions.jsonl").read_bytes())

    def test_path_and_record_guards(self):
        self.cmd(APP, "demo", "--init")
        folder = self.local/"demo"
        original = self.state()
        phase.save(folder, self.state())
        with self.assertRaisesRegex(ValueError, "changed"):
            phase.save(folder, original)
        path = folder/"phase.json"
        path.write_text("{}")
        self.cmd(APP, "demo", "--phase-status", fail=True)
        path.unlink()
        path.symlink_to(folder/"PLAN.md")
        self.cmd(APP, "demo", "--proposals", fail=True)
        path.unlink()
        custom = folder/"PROPOSALS.md"
        custom.write_text("mine")
        custom.chmod(0o600)
        with self.assertRaisesRegex(ValueError, "Preserving"):
            phase.publish(folder, original)
        self.assertEqual(custom.read_text(), "mine")

    def test_promotion_race_and_lost_receipt(self):
        data = self.pending()
        self.lead("--close-phase", data)
        self.lead("--record-proposal", self.proposal())
        launcher = runpy.run_path(str(APP))
        # Simulate termination between child publication and the parent receipt.
        save = phase.save
        def interrupt_receipt(folder, record):
            if record["proposals"]["P1"].get("child"):
                raise OSError("interrupted")
            save(folder, record)
        with patch.object(phase, "save", side_effect=interrupt_receipt):
            with self.assertRaisesRegex(OSError, "interrupted"):
                phase.promote(self.folder, self.state(), "P1", "recovered",
                              launcher["initialize"], inbox.configure)
        self.assertTrue((self.folder.parent/"recovered/PLAN.md").exists())
        self.operator("--start-proposal", "P1", "--as", "unrelated", fail=True)
        self.operator("--start-proposal", "P1", "--as", "recovered")
        self.assertEqual(self.state()["proposals"]["P1"]["child"], "recovered")
        self.lead("--record-proposal", self.proposal(source="second"))
        def attempt(child):
            try:
                self.operator("--start-proposal", "P2", "--as", child)
                return child
            except AssertionError as error:
                self.assertRegex(str(error), "changed|already linked")
        with ThreadPoolExecutor(max_workers=2) as pool:
            winners = list(filter(None, pool.map(attempt, ["blue", "green"])))
        self.assertEqual(winners, [self.state()["proposals"]["P2"]["child"]])
        self.assertEqual(sum((self.local/name).exists() for name in ("blue", "green")), 1)
