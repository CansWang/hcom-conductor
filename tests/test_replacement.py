"""Real disposable tmux teams with fake HCOM clients and no provider calls."""
import json
import os
import pty
import select
import sqlite3
import subprocess as sp
import unittest
from unittest.mock import patch

import hco_context as ctx
import hco_inbox as inbox
import hco_panel as panel
import test_launcher
import test_panel

APP = test_launcher.APP


class Replacement(unittest.TestCase):
    setUp = test_launcher.Launcher.setUp
    cmd = test_launcher.Launcher.cmd
    attach = test_launcher.Launcher.attach
    start_tmux = test_launcher.Launcher.start_tmux
    team_calls = test_launcher.Launcher.team_calls
    operator = test_launcher.Launcher.operator
    prepare = test_panel.Panel.prepare
    launch = test_panel.Panel.launch
    act = test_panel.Panel.act

    def start(self, *, single=False, legacy=False, yolo=False):
        self.prepare()
        if single:
            self.default.unlink()
        self.launch("--yolo" if yolo else "--no-yolo", "--coordination",
                    "legacy" if legacy else "managed", count=3 if single else 5,
                    answers=b"\n\n" if yolo and not single else b"")
        self.session = self.cmd("tmux", "list-sessions", "-F", "#{session_name}").strip()
        self.env["HCOM_DIR"] = str(self.folder / "bus")
        self.bus = self.folder / "bus/hcom.db"
        with sqlite3.connect(self.bus) as db:
            db.execute("""CREATE TABLE events(id INTEGER PRIMARY KEY, type TEXT, data TEXT,
                        instance TEXT GENERATED ALWAYS AS (json_extract(data, '$.from')),
                        timestamp TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%f+00:00')))""")
            db.execute("INSERT INTO events(type,data) VALUES('life','{}')")
        db.close()
        self.members = self.base / "members"
        # Newly launched clients register their actual pane under a new identity.
        script = test_panel.FAKE.replace("    tty.setraw(0)", '''    tag = args[args.index("--tag")+1]
    member = dict(name=tag+"-new", tag=tag, session_id="fresh",
                  tool="antigravity" if args[0]=="agy" else args[0], process_bound=True,
                  launch_context=dict(process_id="fresh",pane_id=os.environ["TMUX_PANE"]),
                  status="listening",unread_count=0,held_count=0)
    path = home/"members"
    path.write_text(json.dumps(json.loads(path.read_text())+[member]))
    tty.setraw(0)''')
        (self.base / "bin/hcom").write_text(script)

    def drop(self, role):
        self.cmd("tmux", "kill-window", "-t", self.session + ":" + role)
        self.missing = self.roles.pop(role)
        self.members.write_text(json.dumps(list(self.roles.values())))
        self.env.pop("HCOM_PROCESS_ID", None)
        self.replace = ("--replace-reviewer", role)

    def request(self, mid):
        with patch.dict(self.env, HCOM_PROCESS_ID="lead"):
            body = dict(id=mid, to=["review"], kind="review", stage="plan",
                        text="Please review", base=self.cmd("git", "rev-parse", "HEAD").strip())
            self.event = json.loads(self.cmd(APP, "demo", "--inbox", "send",
                                             stdin=json.dumps(body)))["routes"][0]["event"]
        with patch.dict(self.env, HCOM_PROCESS_ID="review"):
            self.cmd(APP, "demo", "--inbox", "claim", mid)

    def propose(self):
        self.request("first")
        self.act("review", "open")
        seats = set(self.roles) - {"lead"}
        for role in seats:
            self.act(role, "draft", text=role)
        self.act("review", "allocate", tasks={r: "Verify" for r in seats})
        for role in seats:
            self.act(role, "result", verdict="APPROVED", text="Evidence", blockers="")
        self.act("review", "propose", recommendation="Proceed", findings="None", verify="Repeat", dissent="None")
        with inbox.database(self.folder, readonly=True) as db:
            sha = panel.digest(panel.current(db)["report"])
        for role in seats:
            self.act(role, "confirm", sha256=sha)

    def test_panel_superseded_once(self):
        self.start(yolo=True)
        self.propose()
        self.drop("review-codex")
        prior = self.event
        with inbox.database(self.folder, readonly=True) as db:
            saved = panel.current(db)
        self.assertIn("Dry run", self.cmd(APP, "demo", *self.replace, "--dry-run"))
        self.operator(*self.replace, answer=b"no\n", fail=True)
        with inbox.database(self.folder, readonly=True) as db:
            self.assertEqual(saved, panel.current(db))
        notice = self.base / "notice"
        notice.unlink(missing_ok=True)
        self.assertIn("fresh request ID", self.operator(*self.replace))
        self.assertEqual(notice.read_text().splitlines(), ["@lead-lead"])
        call = self.team_calls(6)[-1]
        self.assertIn("--dangerously-bypass-approvals-and-sandbox", call)
        self.assertIn("Fresh replacement", call[-1])
        with inbox.database(self.folder, readonly=True) as db:
            self.assertIsNone(panel.current(db))
            self.assertEqual(json.loads(inbox.get(db, f"panel/superseded/{prior}")), saved)
            self.assertFalse(inbox.pending(db))
            self.assertEqual(db.execute("SELECT state FROM deliveries WHERE id='first'").fetchone()[0],
                             "SUPERSEDED")
        self.assertFalse((self.folder / "reviews/rounds.jsonl").exists())
        self.operator(*self.replace, fail=True)
        self.act("review", "open", fail=True)
        self.request("fresh")
        self.act("review", "open")
        with inbox.database(self.folder, readonly=True) as db:
            current = panel.current(db)
            self.assertNotEqual(current["request"], prior)
            self.assertEqual(current["drafts"], {})
            self.assertEqual(current["confirmations"], {})
            self.assertNotEqual(current["owners"]["review-codex"], saved["owners"]["review-codex"])
        with patch.dict(self.env, HCOM_PROCESS_ID="rcodex"):
            self.cmd(APP, "demo", "--panel-action", "draft",
                     stdin=json.dumps(dict(request=self.event, text="late")), fail=True)
        with patch.dict(self.env, HCOM_PROCESS_ID="fresh"):
            self.cmd(APP, "demo", "--panel-action", "draft",
                     stdin=json.dumps(dict(request=prior, text="stale")), fail=True)
            self.cmd(APP, "demo", "--panel-action", "draft",
                     stdin=json.dumps(dict(request=self.event, text="independent")))

    def test_sealed_chair_refused(self):
        self.start()
        self.propose()
        self.act("review", "deliver")
        self.drop("review")
        self.operator(*self.replace, fail=True)
        with inbox.database(self.folder, readonly=True) as db:
            self.assertTrue(panel.current(db)["sent"])
            self.assertTrue(inbox.pending(db))

    def test_legacy_retired_request(self):
        self.start(single=True, legacy=True)
        self.drop("review")
        target = "plan " + ctx.review_revision(self.folder, "plan") + " " + self.cmd("git", "rev-parse", "HEAD").strip()
        def post(sender, to, text, **fields):
            with sqlite3.connect(self.bus) as db:
                data = json.dumps({"from":sender, "delivered_to":[to], "sender_kind":"instance",
                                   "text":"Evidence\n"+text, **fields})
                event = db.execute("INSERT INTO events(type,data) VALUES('message',?)", (data,)).lastrowid
            db.close()
            return event
        old = post("lead", "new", "HCO-REVIEW " + target)
        self.assertIn("Verified fresh", self.operator(*self.replace))
        self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", self.team_calls(4)[-1])
        for event in (old, None):
            request = event or post("lead", "new", "HCO-REVIEW " + target)
            reply = post("new", "lead", "HCO-VERDICT " + target + " APPROVED", reply_to_local=request)
            row = dict(stage="plan", revision=target.split()[1], request=request, reply=reply,
                       codex="APPROVED", lead="APPROVED", assessment="ok", response="ok", resolution="ok")
            with patch.dict(self.env, HCOM_PROCESS_ID="lead"):
                self.cmd(APP, "demo", "--record-review", stdin=json.dumps(row), fail=bool(event))
        self.assertIn("Plan APPROVED", self.cmd(APP, "demo", "--check-reviews", "plan"))

    def test_agy_preflight_and_settings(self):
        self.start()
        self.drop("review")
        with patch.dict(self.env, TEST_RELEASE="1.5.32"):
            self.operator(*self.replace, fail=True)
        self.assertEqual(len(self.team_calls(5)), 5)
        self.assertIn("Verified fresh", self.operator(*self.replace))
        launch = self.team_calls(6)[-1]
        self.assertIn(panel.NEON, launch)
        self.assertNotIn("--dangerously-skip-permissions", launch)
        self.assertIn("Fresh replacement", (self.base/"notes").read_text())

    def test_operator_and_delivery_guards(self):
        self.start(single=True)
        self.operator("--replace-reviewer", "review", fail=True)
        self.request("single")
        self.drop("review")
        self.cmd(APP, "demo", *self.replace, stdin="\n", fail=True)
        self.operator(*self.replace, "--yolo", fail=True)
        self.operator("--replace-reviewer", "lead", fail=True)
        with patch.dict(self.env, HCOM_PROCESS_ID="lead"):
            self.operator(*self.replace, fail=True)
        self.members.write_text(json.dumps([*self.roles.values(),self.missing]))
        self.operator(*self.replace, fail=True)
        self.members.write_text(json.dumps(list(self.roles.values())))
        path = self.folder / "context/job.json"
        path.parent.mkdir(exist_ok=True, mode=0o700)
        ctx.write(path, dict(jobs=dict(ci="analyzed")))
        self.operator(*self.replace, fail=True)
        ctx.write(path, dict(jobs=dict(ci="recorded")))
        with inbox.database(self.folder) as db:
            db.execute("UPDATE deliveries SET transport='uncertain'")
        self.operator(*self.replace, fail=True)
        with inbox.database(self.folder) as db:
            db.execute("UPDATE deliveries SET transport='routed'")
        self.assertIn("Verified fresh", self.operator(*self.replace))
        self.assertEqual(json.loads(self.cmd(APP,"demo","--inbox","list"))["pending"], [])

    def test_change_during_confirmation(self):
        self.start()
        self.drop("review-claude")
        master, slave = pty.openpty()
        try:
            with sp.Popen([APP,"demo",*self.replace], cwd=self.repo, env=self.env,
                          stdin=slave,stdout=sp.PIPE,stderr=sp.PIPE,text=True) as proc:
                try:
                    self.assertTrue(select.select([proc.stdout], [], [], 5)[0])
                    self.assertIn("review-claude", proc.stdout.readline())
                    (self.folder / "PLAN.md").write_text("changed")
                    os.write(master,b"\n")
                    _, err = proc.communicate(timeout=5)
                    self.assertNotEqual(proc.returncode,0)
                    self.assertIn("changed",err)
                finally:
                    if proc.poll() is None:
                        proc.kill()
        finally:
            os.close(master)
            os.close(slave)
        self.assertEqual(len(self.team_calls(5)), 5)
        self.assertIn("Verified fresh", self.operator(*self.replace))
        self.assertIn("--append-system-prompt",self.team_calls(6)[-1])

    def test_closed_and_permission_drift(self):
        self.start(single=True)
        self.drop("review")
        self.cmd("tmux", "set-environment", "-t", self.session, "HCO_PERMISSION_MODE", "yolo")
        self.operator(*self.replace, fail=True)
        self.cmd("tmux", "set-environment", "-t", self.session, "HCO_PERMISSION_MODE", "default")
        path = self.folder / "phase.json"
        phase = ctx.read(path)
        phase.update(state="CLOSING", target=dict(base="a", plan="b", final="c", outcome="APPROVED"))
        ctx.write(path, phase)
        self.operator(*self.replace, fail=True)
        phase.update(state="CLOSED", handoff=dict(summary="done", evidence="log", risks="none",
                     verify="replay", checks=[dict(name="build", status="PASS")]))
        ctx.write(path, phase)
        self.operator(*self.replace, fail=True)
        self.assertEqual(ctx.read(path), phase)
        self.assertEqual(len(self.team_calls(3)), 3)

    def test_preserve_workers_and_failed_notice(self):
        self.start(single=True)
        self.request("one")
        self.drop("review")
        self.cmd("tmux", "new-window", "-d", "-t", self.session + ":", "-n", "work-A", "sleep 90")
        def surviving():
            return set(self.cmd("tmux", "list-panes", "-s", "-t", self.session, "-F",
                                "#{window_name}:#{pane_id}:#{pane_pid}").splitlines())
        original = surviving()
        (self.base / "fail-notice").touch()
        self.assertIn("Verified fresh", self.operator(*self.replace, fail=True))
        self.assertTrue(original < surviving())
        self.assertEqual(len(surviving()), len(original)+1)
        self.operator(*self.replace, fail=True)
        with inbox.database(self.folder, readonly=True) as db:
            self.assertFalse(inbox.pending(db))
            self.assertEqual(len(list(db.execute("SELECT 1 FROM journal WHERE action='retired'"))), 1)
        self.assertFalse((self.folder / "reviews/rounds.jsonl").exists())
