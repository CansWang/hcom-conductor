"""Replay a held lead's recovery against real managed inbox transactions."""
import unittest
from unittest.mock import patch

import hco_context as ctx
import hco_inbox as box
import test_inbox


class WorkerRecovery(unittest.TestCase):
    fixture = test_inbox.Inbox
    setUp = fixture.setUp
    make_bus = fixture.make_bus
    hold = fixture.hold
    run_action = fixture.run_action
    watch = fixture.watch

    def prepare(self, *tasks):
        self.agents["lead"][1]["status"] = "listening"
        self.run_action("lead", "list")  # Establish the current bus generation before dispatch.
        self.context = self.folder / "context"
        self.checkpoint = self.context / "lead1.json"
        self.reports = self.folder / "reports"
        self.reports.mkdir()
        self.launch = {}
        for task in tasks:
            role = "work-" + task
            self.agents[role] = (role + "1", dict(name="work-" + task, role=role, status="listening",
                                  launch_context=dict(process_id=role, pane_id=role)))
            mid = box.assignment(self.folder, "session", role, "tree", "rev", "Task")
            self.launch[task] = mid
            box.bind_worker(self.folder, mid, role)
            self.run_action(role, "claim", mid)
        self.hold(phase="recover", recovery="R", plan="rev")
        ctx.write(self.checkpoint, dict(team="team", session="lead1", role="lead", position=len(tasks),
                                       plan="rev", jobs={"worker-" + t: "running" for t in tasks}))

    def finish(self, task, *, complete=True):
        role = "work-" + task
        (self.reports / (task + ".md")).write_text("evidence " + task)
        msg = self.run_action(role, "send", id=task+"-report", to=["lead"], kind="work", task=task,
                              text="Hold. Worker report.", include_report=True)
        self.assertEqual(msg["routes"][0]["transport"], "queued")
        if complete:
            self.run_action(role, "complete", self.launch[task], result="recorded")

    def test_held_lead_reconciles_only_after_last_report(self):
        self.prepare("T1", "T2", "T4")
        self.finish("T4")
        self.hold(phase=None)
        self.run_action("lead", "claim", "T4-report")
        self.run_action("lead", "complete", "T4-report", result="already reviewed")
        self.agents.pop("work-T4")
        self.hold(phase="recover", recovery="R", plan="rev")
        self.finish("T2")
        with patch.object(ctx, "plan_id", return_value="rev"):
            self.assertFalse(self.watch(10, "recover")[1])
            self.finish("T1", complete=False)
            self.assertFalse(self.watch(20)[1])
            self.run_action("work-T1", "complete", self.launch["T1"], result="done")
            before = self.checkpoint.read_bytes()
            state = (self.context / "state.json").read_bytes()
            report, sent = self.watch(25, "diagnose")
            self.assertFalse(sent)
            self.assertEqual(state, (self.context / "state.json").read_bytes())
            report, sent = self.watch(30)
            self.assertEqual(len(sent), 1)
            self.assertIn("T1, T2, T4", report["rows"]["lead"]["label"])
            self.assertIn("@lead-bird", sent[0])
            for text in ("--context-agent show", "--inbox list", "hold", "verify", "No new assignment"):
                self.assertIn(text, sent[0][-1])
            self.assertFalse(self.watch(31, "recover")[1])
            self.assertEqual(before, self.checkpoint.read_bytes())
            self.assertEqual(ctx.read(self.context / "state.json")["agents"]["lead1"]["phase"], "recover")
            with box.database(self.folder, readonly=True) as db:
                self.assertEqual({r["id"] for r in box.pending(db)}, {"T1-report", "T2-report"})
            with self.assertRaisesRegex(ValueError, "paused"):
                self.run_action("lead", "claim", "T1-report")

    def test_evidence_must_match(self):
        self.prepare("T1")
        self.finish("T1")
        original = ctx.read(self.checkpoint)
        with patch.object(ctx, "plan_id", return_value="rev"):
            for change in (dict(team="other"), dict(session="stale"), dict(plan="old"), dict(position=0),
                           dict(jobs={"worker-T1": "running", "CI": "running"}),
                           dict(jobs={"worker-T1": "finished"})):
                with self.subTest(change=change):
                    ctx.write(self.checkpoint, dict(original, **change))
                    self.assertFalse(self.watch(10, "recover")[1])
            ctx.write(self.checkpoint, original)
            path = self.reports / "T1.md"
            path.write_text("changed")
            self.assertFalse(self.watch(10, "recover")[1])
            path.unlink()
            self.assertFalse(self.watch(10, "recover")[1])
            path.write_text("evidence T1")
            with box.database(self.folder) as db:
                db.execute("UPDATE messages SET author='stranger' WHERE id='T1-report'")
            self.assertFalse(self.watch(10, "recover")[1])
            with box.database(self.folder) as db:
                db.execute("UPDATE messages SET author=? WHERE id='T1-report'", (self.agents["work-T1"][0],))
            self.assertEqual(len(self.watch(10)[1]), 1)

    def test_busy_and_stale_revision_stay_protected(self):
        self.prepare("T1")
        self.finish("T1")
        self.assertFalse(self.watch(1, "recover")[1])
        with patch.object(ctx, "plan_id", return_value="rev"):
            for role in ("lead", "work-T1"):
                with patch.dict(self.agents[role][1], status="active"):
                    self.assertFalse(self.watch(2, "recover")[1])
            worker_note = self.context / (self.agents["work-T1"][0] + ".json")
            ctx.write(worker_note, dict(jobs={"CI": "running"}))
            self.assertFalse(self.watch(3, "recover")[1])
            ctx.write(worker_note, dict(jobs={"CI": "recorded"}))
            self.assertFalse(self.watch(3, "recover", typed=True)[1])
            with box.database(self.folder) as db:
                box.put(db, "gap", "missing events")
            self.assertFalse(self.watch(4, "recover")[1])
            with box.database(self.folder) as db:
                db.execute("DELETE FROM meta WHERE key='gap'")
            self.assertEqual(len(self.watch(5)[1]), 1)

    def test_recheck_before_wake(self):
        self.prepare("T1")
        self.finish("T1")
        def change(*args):
            (self.reports / "T1.md").write_text("report replaced")
            return True
        with patch.object(ctx, "plan_id", return_value="rev"), patch.object(ctx, "safe_notice", side_effect=change) as check:
            self.assertFalse(self.watch(1, "recover")[1])
            check.assert_called_once()
