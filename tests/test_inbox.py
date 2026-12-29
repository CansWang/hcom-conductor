"""Local transactions and simulated HCOM events. Never use a running team."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import hco_context as ctx
import hco_inbox as box


class Inbox(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        subprocess.run(["git", "init", "-q", root], check=True)
        (root / ".gitignore").write_text("/.hcom-local/\n")
        self.folder = root / ".hcom-local/demo"
        (self.folder / "bus").mkdir(parents=True)
        (self.folder / "PLAN.md").write_text("Example")
        self.bus = self.folder / "bus/hcom.db"
        self.make_bus()
        self.assertTrue(box.configure(self.folder, None, new=True))
        self.agents = {r: (r+"1", dict(name=n, role=r, launch_context=dict(process_id=r, pane_id=r)))
                       for r, n in (("lead", "lead-bird"), ("review", "review-owl"), ("work-A", "work-ant"))}
        self.env = patch.dict("os.environ", HCOM_DIR=str(self.folder / "bus"), HCOM_PROCESS_ID="lead")
        self.env.start()
        self.addCleanup(self.env.stop)
        for obj, name, value in ((ctx, "session_key", "team"), (box, "live", True),
                                 (box, "roster", self.agents), (ctx, "members",
                                 {k: a for k, a in self.agents.values()})):
            mock = patch.object(obj, name, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)
        self.hold()

    def make_bus(self):
        conn = sqlite3.connect(self.bus)
        with conn:
            conn.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, type TEXT, data TEXT)")
            conn.execute("INSERT INTO events VALUES (1,'life','{}')")
        conn.close()

    def event(self, **msg):
        conn = sqlite3.connect(self.bus)
        with conn:
            event = conn.execute("INSERT INTO events(type,data) VALUES ('message',?)",
                                 (json.dumps(msg),)).lastrowid
        conn.close()
        return event

    def hold(self, *roles, **fields):
        path = self.folder / "context"
        path.mkdir(mode=0o700, exist_ok=True)
        entries = {k: dict(name=a["name"], role=r, phase="deferred" if r in roles else None)
                   for r, (k, a) in self.agents.items()}
        entries["lead1"].update(fields)
        ctx.write(path / "state.json", dict(team="team", agents=entries))

    def run_action(self, role, *args, **data):
        with patch.dict("os.environ", HCOM_PROCESS_ID=role), patch.object(box, "read_input", return_value=data):
            out = StringIO()
            with redirect_stdout(out):
                box.command(self.folder, "session", args, lambda stage: "rev")
            return json.loads(out.getvalue())

    def test_long_review_roundtrip(self):
        text = "line @unexpected\r\n" + "✓" * 60000 + "\n"
        original = subprocess.check_output
        def send(args, **kwargs):
            if args[0] != "hcom":
                return original(args, **kwargs)
            self.assertEqual(args[2], "@review-owl")
            self.assertEqual(kwargs["input"].decode(), text)
            self.event(**{"from":"bird"}, delivered_to=["owl"], sender_kind="instance",
                       text=text, thread="hco-round1")
            raise OSError("lost receipt after send")
        data = dict(id="round1", to=["review"], text=text, kind="review")
        with patch.object(subprocess, "check_output", side_effect=send):
            for _ in range(2):
                routed = self.run_action("lead", "send", **data)
                self.assertEqual(routed["routes"][0]["event"], 2)
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            self.run_action("lead", "send", **dict(data, text="replacement"))
        self.assertEqual(self.run_action("review", "claim", "round1")["original"]["text"], text)
        with self.assertRaisesRegex(ValueError, "Already claimed"):
            self.run_action("review", "claim", "round1")
        def verdict(args, **kwargs):
            if args[0] != "hcom":
                return original(args, **kwargs)
            self.assertEqual(args[args.index("--reply-to") + 1], "2")
            self.event(**{"from": "owl"}, delivered_to=["bird"], sender_kind="instance",
                       text="verdict", thread="hco-verdict", reply_to_local=2)
            return json.dumps(dict(event_id=3, delivered_to=["bird"]))
        with patch.object(subprocess, "check_output", side_effect=verdict):
            reply = self.run_action("review", "send", id="verdict", to=["lead"],
                                    text="verdict", reply_to=2, kind="review")
        self.assertEqual(reply["routes"][0]["event"], 3)
        self.assertEqual(self.run_action("review", "complete", "round1", result="reply #3")["state"], "PROCESSED")
        self.assertEqual(self.run_action("review", "list")["pending"], [])

    def test_all_roles_draining(self):
        self.hold(*self.agents)
        for n, role in enumerate(self.agents):
            others = [r for r in self.agents if r != role]
            receipt = self.run_action(role, "send", id=str(n), text="details", to=others)
            self.assertEqual([r["transport"] for r in receipt["routes"]], ["queued", "queued"])
        self.assertEqual(len(self.run_action("lead", "list")["pending"]), 2)
        self.run_action("lead", "ack", "1")
        with self.assertRaisesRegex(ValueError, "paused"):
            self.run_action("lead", "claim", "1")
        self.hold()
        del self.agents["review"]
        self.assertEqual(self.run_action("lead", "list")["pending"][0]["state"], "ACKNOWLEDGED")
        self.run_action("lead", "claim", "1")
        with self.assertRaisesRegex(ValueError, "nonempty"):
            self.run_action("lead", "complete", "1")
        self.run_action("lead", "complete", "1", result="integration commit")
        self.assertEqual(len(self.run_action("work-A", "list")["pending"]), 2)

    def test_direct_import_reset(self):
        self.event(**{"from":"ant"}, delivered_to=["bird"], text="delivery")
        first = self.run_action("lead", "list")["pending"][0]["id"]
        self.assertEqual(len(self.run_action("lead", "list")["pending"]), 1)
        self.bus.rename(self.bus.with_suffix(".old"))
        self.make_bus()
        self.event(**{"from":"owl"}, delivered_to=["bird"], text="new")
        self.assertIn("history", self.run_action("lead", "list")["gap"])
        with box.database(self.folder) as db:
            self.assertEqual(len(box.pending(db)), 2)
            self.assertEqual(box.details(db, first)["original"]["text"], "delivery")
            with self.assertRaisesRegex(ValueError, "paused"):
                box.transition(db, first, "lead", "lead1", "claim", None, {}, None)
            box.reconcile(db, "history", dict(reason="compared archived events"), self.agents)
            self.assertFalse(box.get(db, "gap"))

    def test_rollback_oversize_and_links(self):
        data = dict(id="big", text="ü" * (box.LIMIT // 2 + 1))
        with self.assertRaises(sqlite3.OperationalError), box.database(self.folder) as db:
            box.submit(db, data, "bird", "lead1", {"review":"review1"})
            raise sqlite3.OperationalError("disk full")
        with box.database(self.folder) as db:
            self.assertFalse(box.pending(db))
            box.submit(db, data, "bird", "lead1", {"review":"review1"})
            self.assertEqual(box.pending(db)[0]["transport"], "blocked")
            self.assertEqual(box.details(db, "big")["original"], data)
        with self.assertRaisesRegex(ValueError, "outstanding"):
            box.configure(self.folder, "legacy")
        (self.folder / "coordination/inbox.sqlite3-wal").symlink_to(self.bus)
        with self.assertRaisesRegex(ValueError, "Unsafe"), box.database(self.folder):
            pass

    def test_concurrent_claim_and_transfer(self):
        self.hold("lead")
        self.run_action("review", "send", id="msg", text="review", to=["lead"])
        self.hold()
        def claim(i):
            try:
                with box.database(self.folder) as db:
                    box.transition(db, "msg", "lead", "lead1", "claim", None, {}, lambda stage: "rev")
                    return True
            except ValueError:
                return False
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(claim, range(2))), 1)
        with box.database(self.folder) as db:
            self.agents["lead"] = ("replacement", {})
            box.reconcile(db, "msg", dict(action="transfer", recipient="lead",
                                           reason="No commit or pending edit"), self.agents)
            self.assertEqual(box.pending(db)[0]["owner"], "replacement")
        self.assertFalse(claim(0))

    def test_dependencies_and_stale_revision(self):
        self.hold("lead")
        for mid in ("A", "B", "C"):
            self.run_action("work-A", "send", id=mid, text="delivery", to=["lead"],
                            after=["A"] if mid == "B" else [], revision="old" if mid == "C" else "rev")
        self.hold()
        with self.assertRaisesRegex(ValueError, "Dependency"):
            self.run_action("lead", "claim", "B")
        with self.assertRaisesRegex(ValueError, "Superseded"):
            self.run_action("lead", "claim", "C")
        self.run_action("lead", "claim", "A")
        self.run_action("lead", "complete", "A", result="integration evidence")
        self.run_action("lead", "claim", "B")

    def test_late_recovery_and_arrival(self):
        self.hold(phase="recover", recovery="B")
        self.run_action("work-A", "send", id="arrived", to=["lead"], text="ready")
        def reply(token):
            data = dict(recovery=token, jobs={}, note="review reconciled", settled=True)
            with patch("sys.stdin", StringIO(json.dumps(data))), redirect_stdout(StringIO()):
                ctx.agent_action(self.folder, "session", "recovered")
        with self.assertRaisesRegex(ValueError, "stale recovery"):
            reply("A")
        with self.assertRaisesRegex(ValueError, "paused"):
            self.run_action("lead", "claim", "arrived")
        self.agents["lead"][1]["status"] = "listening"
        real = ctx.run
        with patch.object(ctx, "run") as run:
            def hcom(*args, **kw):
                if args[:2] == ("hcom", "term"):
                    return json.dumps(dict(ready=True, prompt_empty=True, input_text=""))
                if args[:2] == ("hcom", "send"):
                    return "sent"
                self.assertNotEqual(args[0], "hcom")
                return real(*args, **kw)
            run.side_effect = hcom
            for _ in range(2):
                box.sweep(self.folder, "session", "team", self.agents)
            wakes = [call for call in run.call_args_list if call.args[:2] == ("hcom", "send")]
            self.assertEqual(len(wakes), 1)
            self.assertIn("--context-agent show", wakes[0].args[-1])
        reply("B")
        self.assertEqual(self.run_action("lead", "list")["next_candidate"], "arrived")
        with self.assertRaisesRegex(ValueError, "No recovery"):
            reply("B")
        self.run_action("lead", "claim", "arrived")

    def test_delayed_registration_and_review(self):
        key, agent = self.agents.pop("review")
        starting = dict(agent, session_id=None)
        send = subprocess.check_output
        notices = []
        def notify(args, **kwargs):
            if args[0] != "hcom":
                return send(args, **kwargs)
            if args[1] == "term":
                return json.dumps(dict(ready=True, prompt_empty=True, input_text=""))
            notices.append(args)
            return "sent"
        lead = self.agents["lead"][1]
        lead["status"] = "listening"
        with patch.object(ctx, "members", return_value={"starting": starting, "lead1": lead}), \
                patch.object(ctx, "plan_id", return_value="rev"), \
                patch.object(subprocess, "check_output", side_effect=notify):
            with self.assertRaisesRegex(ValueError, "Stored"):
                self.run_action("lead", "send", id="next", text="original", to=["review"], kind="review")
            self.assertNotIn("original", " ".join(notices[0]))
            self.agents["review"] = ("another", dict(agent, launch_context=dict(process_id="other", pane_id="review")))
            box.sweep(self.folder, "session", "team", self.agents)
            self.assertEqual(len(notices), 1)
            self.agents["review"] = (key, agent)
            box.sweep(self.folder, "session", "team", self.agents)
            box.sweep(self.folder, "session", "team", self.agents)
            self.assertEqual(len(notices), 2)
            self.assertIn("retry next", notices[1][-1])
        with self.assertRaisesRegex(ValueError, "Await original"):
            self.run_action("review", "claim", "next")

    def test_worker_exit_after_receipt(self):
        self.hold("lead")
        report = self.folder / "reports/A.md"
        report.parent.mkdir()
        report.write_bytes(b"test results\r\n")
        self.run_action("work-A", "send", to=["lead"], id="delivery", text="report", include_report=True)
        report.unlink()
        del self.agents["work-A"]
        self.hold()
        saved = self.run_action("lead", "claim", "delivery")["original"]["report"]
        self.assertEqual(saved["text"], "test results\r\n")

    def test_worker_during_lead_checkpoint(self):
        self.hold("lead")
        with self.assertRaisesRegex(ValueError, "draining"):
            box.assignment(self.folder, "session", "work-A", "tree", "rev", "Task")
        self.hold()
        mid = box.assignment(self.folder, "session", "work-A", "tree", "rev", "Task")
        box.bind_worker(self.folder, mid, "work-A")
        self.assertEqual(self.run_action("work-A", "claim", mid)["original"]["text"], "Task")

    def test_phase_holds_dispatch_and_claim(self):
        import hco_phase as phase
        p = phase.new(self.folder, target=dict(base="commit", plan="plan", final="rev", outcome="APPROVED"))
        self.hold("review")
        self.run_action("lead", "send", id="old", to=["review"], text="earlier")
        self.hold()
        p["state"] = phase.CLOSING
        phase.save(self.folder, p)
        for action, args in (("retry", ["old"]), ("send", [])):
            with self.assertRaisesRegex(ValueError, "Stored"):
                self.run_action("lead", action, *args, id="new", to=["review"], text="late")
        self.assertEqual(self.run_action("review", "show", "new")["original"]["text"], "late")
        self.assertIsNone(self.run_action("review", "list")["next_candidate"])
        self.run_action("review", "ack", "old")
        with self.assertRaisesRegex(ValueError, "CLOSING"):
            self.run_action("review", "claim", "old")
        with self.assertRaisesRegex(ValueError, "CLOSING"):
            box.assignment(self.folder, "session", "work-B", "/repo", "rev", "task")
        self.hold("lead")
        self.run_action("work-A", "send", id="report", to=["lead"], kind="evidence", text="results")
        self.hold()
        self.run_action("lead", "claim", "report")
        self.run_action("lead", "complete", "report", result="saved")
        with patch.object(box, "live", return_value=True), patch.object(box.sp, "check_output",
                        wraps=box.sp.check_output) as calls:
            box.sweep(self.folder, "session", "team", self.agents)
            self.assertFalse(any(c.args[0][0] == "hcom" for c in calls.call_args_list))

    def test_verified_continuations_only(self):
        self.hold("lead")
        with box.database(self.folder) as db:
            box.import_events(self.folder, db, self.agents)
            box.submit(db, dict(id="ask", text="check", stage="plan", revision="rev", kind="review"),
                       "bird", "lead1", {"review": "review1"})
            db.execute("UPDATE deliveries SET event=370, transport='routed', state='PROCESSING'")
        for mid, event in [("wrong", 369), ("reply", 370)]:
            with box.database(self.folder) as db:
                box.submit(db, dict(id=mid, text="review", reply_to=event, stage="plan", revision="rev",
                                    kind="review"), "owl", "review1", {"lead": "lead1"})
                db.execute("UPDATE deliveries SET event=400, transport='routed' WHERE id=?", (mid,))
        self.assertEqual(self.run_action("lead", "list")["next_candidate"], "reply")
        with self.assertRaisesRegex(ValueError, "paused"):
            self.run_action("lead", "claim", "wrong")
        self.hold(phase="recover", recovery="A")
        with self.assertRaisesRegex(ValueError, "paused"):
            self.run_action("lead", "claim", "reply")
        self.hold("lead")
        self.run_action("lead", "claim", "reply")
        self.run_action("lead", "complete", "reply", result="archived")
        self.assertIsNone(self.run_action("lead", "list")["next_candidate"])

    def test_bound_worker_result_during_drain(self):
        mid = box.assignment(self.folder, "session", "work-A", "tree", "rev", "Task")
        box.bind_worker(self.folder, mid, "work-A")
        self.run_action("work-A", "claim", mid)
        self.hold("lead")
        (self.folder / "reports").mkdir()
        (self.folder / "reports/A.md").write_text("verified")
        with patch.object(box, "dispatch", return_value=[]):
            self.run_action("work-A", "send", id="unrelated", to=["lead"], text="later", kind="evidence")
            self.run_action("work-A", "send", id="delivery", to=["lead"], text="report", include_report=True)
        self.assertEqual(self.run_action("lead", "list")["next_candidate"], "delivery")
        with self.assertRaisesRegex(ValueError, "paused"):
            self.run_action("lead", "claim", "unrelated")
        self.run_action("lead", "claim", "delivery")

    def watch(self, now, mode="automatic", *, typed=False, uncertain=False):
        real = ctx.run
        sent = []
        def run(*args, **kw):
            if args[:2] == ("hcom", "term"):
                return json.dumps(dict(ready=True, prompt_empty=not typed, input_text="draft" if typed else ""))
            if args[:2] == ("hcom", "send"):
                sent.append(args)
                if uncertain:
                    raise OSError("lost receipt")
                return "sent"
            return real(*args, **kw)
        with patch.object(ctx.time, "time", return_value=now), patch.object(ctx, "run", side_effect=run):
            result = ctx.watchdog(self.folder, "session", "team", self.agents, managed=True, mode=mode)
        return result, sent

    def test_notice_reservation_survives_crash(self):
        def reserve(_=None):
            with box.database(self.folder) as db:
                return box.reserve_notice(db, "ticket", dict(max_reminders=2, reminder_seconds=2))
        with patch.object(box.time, "time", return_value=100), ThreadPoolExecutor(max_workers=2) as pool:
            attempts = list(pool.map(reserve, range(2)))
        self.assertEqual(attempts.count(None), 1)
        first = next(x for x in attempts if x)
        with patch.object(box.time, "time", return_value=103):
            self.assertIsNone(reserve())
        with patch.object(box.time, "time", return_value=111):
            second = reserve()
        self.assertTrue(second)
        with box.database(self.folder) as db:
            self.assertFalse(box.finish_notice(db, "ticket", first, "late"))
            self.assertTrue(box.finish_notice(db, "ticket", second, "delivery uncertain"))
        with patch.object(box.time, "time", return_value=900):
            self.assertIsNone(reserve())

    def test_uncertain_notice_rechecks_owner_and_budget(self):
        self.hold("lead")
        self.run_action("work-A", "send", id="held", to=["lead"], text="never resend this")
        self.hold()
        self.agents["lead"][1]["status"] = "listening"
        real = ctx.run
        sends = []
        def send(*args, **kwargs):
            if args[:2] == ("hcom", "send"):
                sends.append(args)
                raise OSError("missing receipt")
            if args[:2] == ("hcom", "term"):
                return json.dumps(dict(ready=True, prompt_empty=True, input_text=""))
            return real(*args, **kwargs)
        with patch.object(ctx, "run", side_effect=send), patch.object(box.time, "time", return_value=10), \
                patch.object(ctx, "plan_id", return_value="rev"):
            for _ in range(2):
                box.sweep(self.folder, "session", "team", self.agents)
        self.assertEqual(len(sends), 1)
        self.assertNotIn("never resend", sends[0][-1])
        self.assertFalse(self.watch(11, "recover")[1])
        self.assertFalse(self.watch(190, "recover")[1])  # Real file differs from fixture revision.
        with patch.object(ctx, "plan_id", return_value="rev"):
            self.assertEqual(len(self.watch(191, "recover")[1]), 1)
        self.run_action("lead", "claim", "held")
        self.assertFalse(self.watch(400, "recover")[1])

    def test_idle_empty_recovery_budget(self):
        self.hold(phase="recover", recovery="R")
        self.agents["lead"][1].update(status="listening", unread_count=0)
        path = self.folder / "context/state.json"
        before = path.read_bytes()
        self.assertFalse(self.watch(100, "diagnose")[1])
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(self.watch(100)[1])
        self.assertFalse(self.watch(159)[1])
        result, sent = self.watch(160, uncertain=True)
        self.assertEqual(len(sent), 1)
        self.assertIn("uncertain", result["rows"]["lead"]["status"])
        self.assertFalse(self.watch(161, "recover")[1])
        for t in (340, 520):
            self.assertEqual(len(self.watch(t)[1]), 1)
        result, sent = self.watch(720)
        self.assertFalse(sent)
        self.assertEqual(result["health"], "ATTENTION")
        self.assertEqual(result["rows"]["lead"]["attempts"], 3)

    def test_safety_fences(self):
        self.hold(phase="recover", recovery="R")
        lead = self.agents["lead"][1]
        for status, unread in (("active", 0), ("listening", 1)):
            lead.update(status=status, unread_count=unread)
            self.assertFalse(self.watch(1, "recover")[1])
        lead.update(status="listening", unread_count=0)
        self.assertFalse(self.watch(2, "recover", typed=True)[1])
        path = self.folder / "context/lead1.json"
        for phase in ("running", "finished", "analyzed"):
            ctx.write(path, dict(jobs=dict(test=phase)))
            self.assertFalse(self.watch(3, "recover")[1])
        ctx.write(path, dict(jobs=dict(test="recorded")))
        with patch.object(ctx, "session_key", return_value="new"):
            self.assertFalse(self.watch(4, "recover")[1])
        with box.database(self.folder) as db:
            box.put(db, "gap", "missing")
        self.assertFalse(self.watch(5, "recover")[1])
        with box.database(self.folder) as db:
            db.execute("DELETE FROM meta WHERE key='gap'")
        self.assertEqual(len(self.watch(6, "recover")[1]), 1)

    def test_round_663_idle_chair(self):
        import hco_panel as panel
        self.agents["review-claude"] = ("peer", dict(name="rclaude-fox", status="active"))
        self.hold()
        self.agents["review"][1]["status"] = "listening"
        self.agents["lead"][1]["status"] = "listening"
        state = dict(team="team", request=663, owners={"review":"review1", "review-claude":"peer", "lead":"lead1"},
                     seats={"review":"agy", "review-claude":"claude"}, drafts={"review":"saved"}, tasks={},
                     revision="rev", base="base", stage="plan", notify={}, waits={})
        with box.database(self.folder) as db:
            box.put(db, panel.ACTIVE, json.dumps(state))
        result, sent = self.watch(1)
        self.assertFalse(sent)
        self.assertEqual(result["health"], "WAITING")
        self.assertEqual(result["waits"], ["lead -> review -> review-claude (panel #663 draft)"])
        self.assertEqual(set(result["rows"]), {"review-claude"})
        result, sent = self.watch(602, "recover")
        self.assertFalse(sent)
        self.assertEqual(result["health"], "ATTENTION")
        self.assertIn("no recorded progress", result["issues"][0])
        state["drafts"]["review-claude"] = "done"
        with box.database(self.folder) as db:
            box.put(db, panel.ACTIVE, json.dumps(state))
        result, sent = self.watch(603)
        self.assertFalse(sent)
        self.assertEqual(result["health"], "WAITING")
        self.assertEqual(set(result["rows"]), {"review"})
        self.assertIn("allocate", result["rows"]["review"]["label"])
        self.assertEqual(result["rows"]["review"]["age"], 0)

    def test_prerequisite_cycle_missing_and_failed(self):
        with box.database(self.folder) as db:
            for mid, dep in (("A", "B"), ("B", "A"), ("C", "missing"), ("D", "failed"), ("failed", None)):
                box.submit(db, dict(id=mid, text=mid, after=[dep] if dep else []), "owl", "review1", {"lead":"lead1"})
            db.execute("UPDATE deliveries SET state='FAILED' WHERE id='failed'")
        self.agents["lead"][1]["status"] = "listening"
        result, sent = self.watch(1, "recover")
        self.assertFalse(sent)
        self.assertEqual(result["health"], "ATTENTION")
        self.assertIn("lead (A) -> lead (B, SAVED)", result["waits"])
        for marker in ("Circular inbox wait", "missing prerequisite", "FAILED"):
            self.assertIn(marker, str(result["issues"]))

    def test_worker_milestone_and_job_protection(self):
        mid = box.assignment(self.folder, "session", "work-A", "tree", "rev", "Task")
        box.bind_worker(self.folder, mid, "work-A")
        self.run_action("work-A", "claim", mid)
        path = self.folder / "context/work-A1.json"
        self.agents["work-A"][1]["status"] = "listening"
        ctx.write(path, dict(jobs={"CI":"running"}))
        result, sent = self.watch(1, "recover")
        self.assertFalse(sent)
        self.assertIn("worker report", str(result["waits"]))
        ctx.write(path, dict(jobs={"CI":"finished"}))
        self.assertEqual(self.watch(599)[0]["health"], "WAITING")
        self.assertEqual(self.watch(608)[0]["health"], "WAITING")
        result, sent = self.watch(1200, "recover")
        self.assertEqual(result["health"], "ATTENTION")
        self.assertFalse(sent)
        self.run_action("work-A", "complete", mid, result="report")
        ctx.write(path, dict(jobs={"CI":"recorded"}))
        self.assertEqual(self.watch(1201)[0]["health"], "CLEAR")

    def test_final_reminder_rechecks_checkout(self):
        self.hold("lead")
        self.agents["lead"][1]["status"] = "listening"
        root = self.folder.parent.parent
        changed = root / "untracked"
        changed.write_text("reviewed")
        revision = ctx.review_revision(self.folder, "final")
        self.run_action("work-A", "send", id="final", to=["lead"], stage="final",
                        text="evidence", revision=revision)
        self.hold()
        changed.write_text("different")
        self.assertFalse(self.watch(1, "recover")[1])
        changed.write_text("reviewed")
        self.assertEqual(len(self.watch(2, "recover")[1]), 1)

    def test_released_queue_protects_busy_and_typed_input(self):
        self.hold("lead")
        self.run_action("work-A", "send", id="A", to=["lead"], text="result")
        self.hold()
        lead = self.agents["lead"][1]
        with patch.object(ctx, "plan_id", return_value="rev"):
            lead["status"] = "active"
            self.assertFalse(self.watch(1)[1])
            lead["status"] = "listening"
            self.assertFalse(self.watch(2, typed=True)[1])
            self.assertEqual(len(self.watch(3)[1]), 1)
            self.assertFalse(self.watch(4)[1])

    def test_panel_cycle_and_timeout(self):
        import hco_panel as panel
        for _, agent in self.agents.values():
            agent.update(status="listening", unread_count=0)
        state = dict(team="team", request=370, owners={"review":"review1", "lead":"lead1"},
                     seats={"review":"codex"}, drafts={}, tasks={}, revision="rev", base="base",
                     stage="plan", notify={}, waits={"review":dict(owner="lead"), "lead":dict(owner="review")})
        with box.database(self.folder) as db:
            box.put(db, panel.ACTIVE, json.dumps(state))
        result, sent = self.watch(1)
        self.assertFalse(sent)
        self.assertIn("Circular panel wait", result["issues"][0])
        self.assertFalse(self.watch(700)[1])
        self.assertEqual(self.watch(701)[0]["health"], "ATTENTION")

    def test_new_assignment_only_prompts_checkpoint(self):
        self.hold(phase="deferred", request="preparation")
        self.agents["lead"][1].update(status="listening", unread_count=0)
        self.run_action("work-A", "send", id="later", to=["lead"], text="new assignment")
        self.assertFalse(self.watch(1)[1])
        _, sent = self.watch(181)
        self.assertEqual(len(sent), 1)
        self.assertIn("--context-agent ready", sent[0][-1])
        self.assertNotIn("--inbox", sent[0][-1])
        self.assertIsNone(self.run_action("lead", "list")["next_candidate"])
        with self.assertRaisesRegex(ValueError, "paused"):
            self.run_action("lead", "claim", "later")
