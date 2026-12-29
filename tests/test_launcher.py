"""Use disposable Git repositories, a private tmux socket and simulated agents."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import pty
import runpy
import select
import shlex
import shutil
import signal
import sqlite3
import subprocess as sp
import tempfile
import time
import unittest
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / "hcom-project"


def baseline(case, repo):
    if sp.run(["git", "rev-parse", "--verify", "--quiet", "HEAD"], env=case.env, cwd=repo,
              stdout=sp.DEVNULL).returncode:
        case.cmd("git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                 "commit", "--allow-empty", "-qm", "baseline", cwd=repo)
    return case.cmd("git", "rev-parse", "HEAD", cwd=repo).strip()


class Launcher(unittest.TestCase):
    def setUp(self):
        space = tempfile.TemporaryDirectory(prefix="hc-")
        self.addCleanup(space.cleanup)
        self.base = Path(space.name).resolve()
        self.repo = self.base / "repo space"
        self.local = self.repo / ".hcom-local"
        self.ignore = self.repo / ".gitignore"
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("GIT_", "TMUX", "HCOM_"))}
        self.env.update(HOME=str(self.base), GIT_CONFIG_NOSYSTEM="1",
                        XDG_CONFIG_HOME=str(self.base), TERM="xterm-256color")
        self.cmd("git", "init", "-q", self.repo, cwd=self.base)

    def cmd(self, *argv, cwd=None, fail=False, stdin=None):
        result = sp.run(argv, env=self.env, cwd=cwd or self.repo,
                        input=stdin, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode == 0, not fail, (argv, result.stdout, result.stderr))
        return result.stdout

    def operator(self, *args, answer=b"\n", fail=False):
        master, slave = pty.openpty()
        try:
            os.write(master, answer)
            result = sp.run([APP, "demo", *args], cwd=self.repo, env=self.env, stdin=slave,
                            text=True, capture_output=True, timeout=10)
            self.assertEqual(result.returncode == 0, not fail, (args, result.stdout, result.stderr))
            return result.stdout
        finally:
            os.close(slave)
            os.close(master)

    def test_first_launch(self):
        self.cmd(APP, "demo", "Initial request", "--init")
        self.assertEqual(self.ignore.read_bytes(), b"/.hcom-local/\n")
        self.assertEqual(self.cmd("git", "status", "--porcelain"), "?? .gitignore\n")
        feature = self.local / "demo"
        self.assertEqual({p.name for p in feature.iterdir()},
                         {"PLAN.md", "STATUS.md", "bus", "reviews", "reports", "coordination", "phase.json"})
        self.assertIn("Initial request", (feature / "PLAN.md").read_text())
        self.cmd("git", "check-ignore", "-q", feature / "PLAN.md")

    def test_repeat_and_repair(self):
        self.ignore.write_bytes(b"build/\r\ncache/")
        sub = self.repo / "sub"
        sub.mkdir()
        self.cmd(APP, "a", "--init", cwd=sub)
        (self.local / "PROTOCOL.md").write_text("Custom")
        plan = self.local / "a/PLAN.md"
        plan.write_text("Keep this plan")
        (self.local / "a/reports").rmdir()
        self.cmd(APP, "--install", self.repo, cwd=self.base)
        self.cmd(APP, "a", "--init")
        self.cmd(APP, "b", "--init")
        self.cmd(APP, "a", "Replace", "--init", fail=True)
        self.assertEqual(self.ignore.read_bytes(), b"build/\r\ncache/\r\n/.hcom-local/\r\n")
        self.assertEqual((self.local / "PROTOCOL.md").read_text(), "Custom")
        self.assertEqual(plan.read_text(), "Keep this plan")
        self.assertTrue((self.local / "a/reports").is_dir())

    def test_concurrent_features(self):
        names = ("alpha", "beta", "gamma")
        with ThreadPoolExecutor(max_workers=len(names)) as pool:
            list(pool.map(lambda name: self.cmd(APP, name, "--init"), names))
        self.assertEqual(self.ignore.read_bytes(), b"/.hcom-local/\n")
        for name in names:
            self.assertTrue((self.local / name / "PLAN.md").is_file())

    def test_existing_rule(self):
        self.ignore.write_bytes(b"# local work\n.hcom-local/\n")
        before = self.ignore.read_bytes()
        self.cmd(APP, "demo", "--init")
        self.assertEqual(self.ignore.read_bytes(), before)

    def test_local_link_and_exclude(self):
        (self.repo / ".git/info/exclude").write_text("/.hcom-local/\n/hcom-project\n")
        link = self.repo / "hcom-project"
        link.symlink_to(APP)
        self.cmd(link, "a", "--init", cwd=self.base)
        self.assertTrue((self.local / "a/PLAN.md").is_file())
        self.assertFalse(self.ignore.exists())
        self.assertEqual(self.cmd("git", "status", "--porcelain"), "")

    def test_refuse_unsafe_targets(self):
        self.cmd(APP, "../bad", "--init", fail=True)
        self.local.symlink_to(self.base)
        self.cmd(APP, "a", "--init", fail=True)
        self.local.unlink()
        self.ignore.symlink_to(self.base / "external")
        self.cmd(APP, "a", "--init", fail=True)
        self.assertFalse((self.base / "external").exists())
        self.ignore.unlink()
        (self.local / "tracked").write_text("keep")
        self.cmd("git", "add", ".hcom-local/tracked")
        self.cmd(APP, "a", "--init", fail=True)
        self.assertFalse(self.ignore.exists())

    def test_monitor_is_read_only(self):
        self.cmd(APP, "missing", "--list", fail=True)
        self.cmd(APP, "missing", "--codex", fail=True)
        self.assertFalse(self.local.exists())
        self.assertFalse(self.ignore.exists())

    def start_tmux(self):
        tools = self.base / "bin"
        tools.mkdir()
        tmux = shutil.which("tmux")
        self.assertTrue(tmux, "Install tmux for the integration test")
        socket = self.base / "test.sock"
        wrapper = tools / "tmux"
        wrapper.write_text('#!/bin/sh\nexec ' + shlex.join([tmux, "-f", "/dev/null", "-S", str(socket)]) + ' "$@"\n')
        wrapper.chmod(0o700)
        self.addCleanup(sp.run, [tmux, "-S", socket, "kill-server"], stderr=sp.DEVNULL)
        self.env["PATH"] = f"{tools}:{self.env['PATH']}"
        fake = tools / "hcom"
        fake.write_text("""#!/usr/bin/env python3
import json, os, sys, time
if sys.argv[1:] == ['list', '--json'] and not os.path.exists(os.environ['HOME'] + '/members'):
    print("[]")
    sys.exit(0)
with open(os.environ['HOME'] + '/calls', 'a') as stream:
    print(json.dumps([os.getcwd(), os.environ['HCOM_DIR'], sys.argv[1:]]), file=stream)
time.sleep(45)
""")
        fake.chmod(0o700)
        for name in ("codex", "claude"):
            (tools / name).symlink_to(fake)

    def attach(self, repo, *args, answers=b"", project="demo"):
        master, slave = pty.openpty()
        try:
            with sp.Popen([APP, project, *args], cwd=repo, env=self.env,
                          stdin=slave, stdout=slave, stderr=slave) as client:
                try:
                    if answers:
                        os.write(master, answers)
                    for _ in range(120):
                        if client.poll() is not None:
                            self.fail(os.read(master, 4096))
                        query = sp.run(["tmux", "list-clients", "-F", "#{session_name}:#{window_name}"],
                                       env=self.env, capture_output=True, text=True)
                        if query.stdout.strip():
                            session, name = query.stdout.strip().split(":")
                            self.cmd("tmux", "detach-client", "-s", session)
                            self.assertEqual(client.wait(timeout=3), 0)
                            return session, name
                        time.sleep(.025)
                    self.fail("Timeout waiting for tmux attachment")
                finally:
                    if client.poll() is None:
                        client.kill()
        finally:
            os.close(master)
            os.close(slave)

    def team_calls(self, count):
        log = self.base / "calls"
        for _ in range(200):
            lines = log.read_text().splitlines() if log.exists() else []
            if len(lines) >= count:
                return [json.loads(line)[2] for line in lines]
            time.sleep(.01)
        self.fail(f"Expected {count} launches, saw {len(lines)}")

    def stop_team(self, *options):
        """Real private tmux with clients that accept only the native quit keys."""
        self.start_tmux()
        fake = self.base / "bin/hcom"
        fake.write_text('''#!/usr/bin/env python3
import json, os, sys, tty
from pathlib import Path
home = Path(os.environ["HOME"])
args = sys.argv[1:]
if args == ["list", "--json"]:
    print((home / "members").read_text())
elif args[:1] == ["term"]:
    draft = (home / "draft").exists()
    print(json.dumps(dict(ready=True, prompt_empty=not draft, input_text="text" if draft else "")))
else:
    role = args[args.index("--tag")+1] if args else "dashboard"
    tty.setraw(0)
    with (home / "calls").open("a") as stream:
        print(json.dumps(["", "", role]), file=stream)
    for _ in range(1 if role=="dashboard" else 2):
        if os.read(0,1) != bytes([4]):
            (home / "wrong-input").touch()
            sys.exit(1)
    if role=="review" and (home / "refuse").exists():
        import time
        time.sleep(30)
    with (home / "exits").open("a") as log:
        print(role, file=log)
''')
        self.members = self.base / "members"
        self.members.write_text("[]")
        session, _ = self.attach(self.repo, "--context", "off", *options)
        self.team_calls(3)
        self.session = session
        self.folder = self.local / "demo"
        self.roster = []
        for role in ("review", "lead"):
            pane = self.cmd("tmux", "display-message", "-p", "-t", session+":"+role, "#{pane_id}").strip()
            self.roster.append(dict(name=role+"-bird", tag=role, tool="claude" if role=="lead" else "codex",
                                    session_id=role, launch_context=dict(process_id=role, pane_id=pane),
                                    process_bound=True, status="listening", unread_count=0, held_count=0))
        self.members.write_text(json.dumps(self.roster))
        self.exits = self.base / "exits"
        self.addCleanup(lambda: self.assertFalse((self.base / "wrong-input").exists()))

    def test_stop_cli_and_stopped(self):
        for options in [("--stop",), ("demo", "--dry-run"), ("demo", "--stop", "--remove"),
                        ("demo", "goal", "--stop"), ("demo", "--stop", "--max-workers", "0"),
                        ("demo", "--stop", "--context", "off"), ("demo", "--stop", "--coordination", "legacy"),
                        ("demo", "--stop", "--yolo"), ("demo", "--stop")]:
            self.cmd(APP, *options, fail=True)
        self.assertFalse(self.local.exists())
        self.start_tmux()
        self.cmd(APP, "demo", "--init")
        self.assertIn("already stopped", self.cmd(APP, "demo", "--stop"))

    def test_stop_idle(self):
        self.stop_team()
        session = self.session
        self.cmd("tmux", "new-session", "-d", "-s", "hc-aaaaaaaaaaaa-other", "-n", "work-1", "sleep 40")
        kept = self.folder / "reports/keep.md"
        kept.write_text("keep")
        before = {p: p.read_bytes() for p in self.folder.rglob("*") if p.is_file()}
        dry = self.cmd(APP, "demo", "--stop", "--dry-run")
        self.assertIn("Dry run", dry)
        self.assertIn("lead: idle", dry)
        self.assertFalse(self.exits.exists())
        self.assertIn("Stopped demo", self.cmd(APP, "demo", "--stop"))
        self.assertEqual(self.exits.read_text().splitlines(), ["review", "lead", "dashboard"])
        self.cmd("tmux", "has-session", "-t", "="+session, fail=True)
        self.cmd("tmux", "has-session", "-t", "=hc-aaaaaaaaaaaa-other")
        self.assertEqual(before, {p: p.read_bytes() for p in self.folder.rglob("*") if p.is_file()})

    def test_stop_busy_checkpoint(self):
        import hco_context as ctx
        self.stop_team()
        with patch.dict(os.environ, {**self.env, "HCOM_DIR": str(self.folder / "bus")}):
            team = ctx.session_key(self.folder, self.session)
            key = next(k for k, a in ctx.members(self.session).items() if a["role"] == "lead")
        path = self.folder / "context"
        ctx.write(path / "state.json", {"team":team, "agents":{key:{"phase":"recover"}}})
        ctx.write(path / (key + ".json"), {"jobs":{"CI":"finished"}})
        report = self.cmd(APP, "demo", "--stop", "--dry-run")
        self.assertIn("context recover", report)
        self.assertIn("job 'CI' finished", report)
        self.assertIn("One confirmation", report)
        self.cmd(APP, "demo", "--stop", stdin="stop\n", fail=True)
        self.assertFalse(self.exits.exists())

    def test_stop_before_first_turn(self):
        self.stop_team()
        self.roster[0]["session_id"] = ""
        self.members.write_text(json.dumps(self.roster))
        self.assertIn("review: idle", self.cmd(APP, "demo", "--stop", "--dry-run"))
        self.assertFalse(self.exits.exists())

    def test_stop_timeout_keeps_remaining_windows(self):
        self.stop_team()
        (self.base / "refuse").touch()
        self.assertIn("review did not exit", self.stop_refusal())
        self.assertFalse(self.exits.exists())
        self.assertEqual(len(self.cmd("tmux", "list-panes", "-s", "-t", "="+self.session).splitlines()), 3)

    def test_stop_single_confirmation(self):
        self.stop_team("--coordination", "legacy")
        self.roster[0].update(status="active")
        self.roster[1].update(unread_count=1)
        self.members.write_text(json.dumps(self.roster))
        dry = self.cmd(APP, "demo", "--stop", "--dry-run")
        self.assertIn("WARNING", dry)
        self.assertIn("active", dry)
        self.assertIn("unread_count=1", dry)
        for answer in ("", " \n", "stop\n", "stop\nother\n"):
            self.cmd(APP, "demo", "--stop", stdin=answer, fail=True)
            self.assertFalse(self.exits.exists())
        out = self.cmd(APP, "demo", "--stop", stdin="\n")
        self.assertIn("Press Enter to stop demo", out)
        self.assertEqual(self.exits.read_text().splitlines(), ["review", "lead", "dashboard"])

    def stop_refusal(self, *options):
        result = sp.run([APP, "demo", "--stop", *options], cwd=self.repo, env=self.env,
                        input="\n", text=True, capture_output=True, timeout=25)
        self.assertNotEqual(result.returncode, 0)
        return result.stderr

    def test_stop_worker_is_absolute(self):
        self.stop_team()
        self.cmd("tmux", "new-window", "-d", "-t", self.session+":", "-n", "work-A", "sleep 40")
        self.assertIn("Zero workers", self.stop_refusal())
        self.cmd("tmux", "set-option", "-p", "-t", self.session+":work-A", "@hco_task", "A")
        self.cmd("tmux", "rename-window", "-t", self.session+":work-A", "renamed")
        self.assertIn("Zero workers", self.stop_refusal("--dry-run"))
        self.cmd("tmux", "kill-window", "-t", self.session+":renamed")
        self.members.write_text(json.dumps(self.roster+[dict(tag="work", status="listening")]))
        self.assertIn("Zero workers", self.stop_refusal())
        self.assertFalse(self.exits.exists())

    def test_stop_recheck_while_prompting(self):
        self.stop_team()
        self.roster[0]["held_count"] = 1
        self.members.write_text(json.dumps(self.roster))
        with sp.Popen([APP, "demo", "--stop"], cwd=self.repo, env=self.env,
                      stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE, text=True) as proc:
            try:
                self.assertTrue(select.select([proc.stdout], [], [], 5)[0])
                self.assertIn("0 workers", proc.stdout.readline())
                self.cmd("tmux", "new-window", "-d", "-t", self.session+":", "-n", "work-X", "sleep 40")
                out, err = proc.communicate("\n", timeout=5)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn("Zero workers", err)
                self.assertFalse(self.exits.exists())
            finally:
                if proc.poll() is None:
                    proc.kill()

    def test_stop_pending_and_unknown(self):
        self.stop_team()
        with sqlite3.connect(self.folder / "coordination/inbox.sqlite3") as db:
            db.execute("INSERT INTO messages VALUES(1,'m','a','b','{}',0)")
            db.execute("INSERT INTO deliveries(id,recipient,owner,state,transport) VALUES('m','lead','k','SAVED','waiting')")
        self.assertIn("unfinished deliveries", self.cmd(APP, "demo", "--stop", "--dry-run"))
        (self.base / "draft").touch()
        self.assertIn("unsent input", self.stop_refusal())
        (self.base / "draft").unlink()
        self.members.write_text("[]")
        self.assertIn("Cannot match", self.stop_refusal())
        self.assertFalse(self.exits.exists())

    def test_saved_projects(self):
        self.start_tmux()
        self.assertIn("No saved", self.cmd(APP, "-l"))
        self.cmd(APP, "missing", "--remove", stdin="\n\n", fail=True)
        self.assertFalse(self.local.exists())
        self.assertFalse(self.ignore.exists())
        self.cmd(APP, "z-last", "--init")
        self.cmd(APP, "alpha", "--init")
        (self.local / "unrelated").mkdir()
        (self.local / "linked").symlink_to(self.local / "alpha")
        sub = self.repo / "sub"
        sub.mkdir()
        listing = self.cmd(APP, "--projects", cwd=sub)
        self.assertEqual(listing, self.cmd(APP, "--list"))
        self.assertEqual(listing.count("stopped"), 2)
        self.assertLess(listing.index("alpha"), listing.index("z-last"))
        self.assertNotIn("unrelated", listing)
        self.assertNotIn("linked", listing)
        self.assertFalse((self.base / "calls").exists())

    def test_remove_selection(self):
        self.start_tmux()
        self.cmd(APP, "keep", "--init")
        self.cmd(APP, "old", "--init", "-p", "2")
        old = self.local / "old"
        keep = self.local / "keep/PLAN.md"
        original = keep.read_bytes()
        (old / "reviews/old.md").write_text("History")
        (old / "reports/link").symlink_to(keep.parent)
        self.cmd(APP, "--remove", stdin="\n")
        for choice in ("0\n", "3\n", "abc\n", "2\n", "2\nkeep\n", "2\nold\n", "2\n\n", "2\n\nno\n"):
            self.cmd(APP, "-r", stdin=choice, fail=True)
            self.assertTrue(old.exists())
            self.assertEqual(keep.read_bytes(), original)
        removed = self.cmd(APP, "--remove", stdin="2\n\n\n")
        self.assertIn(f"Press Enter again to delete {old}", removed)
        self.assertIn(f"Removed {old}", removed)
        self.assertNotIn("old", self.cmd(APP, "-l"))
        self.assertFalse(old.exists())
        self.assertEqual(keep.read_bytes(), original)
        self.assertTrue((self.local / "PROTOCOL.md").is_file())
        self.assertEqual(self.ignore.read_bytes(), b"/.hcom-local/\n")
        for cancel in ("", "\n", "keep\n", "\n \n"):
            self.cmd(APP, "keep", "--remove", stdin=cancel, fail=True)
            self.assertEqual(keep.read_bytes(), original)
        self.cmd(APP, "keep", "--remove", stdin="\n\n")
        self.assertFalse(keep.parent.exists())
        self.assertTrue(self.local.exists())
        self.assertFalse((self.base / "calls").exists())

    def test_remove_running_team(self):
        self.start_tmux()
        session, _ = self.attach(self.repo)
        self.team_calls(3)
        self.assertIn("running", self.cmd(APP, "-l"))
        self.cmd(APP, "demo", "--remove", stdin="\n\n", fail=True)
        self.assertIn("Claude Code", self.cmd(APP, "demo", "-l"))
        self.cmd("tmux", "rename-session", "-t", session, "renamed")
        self.assertIn("running", self.cmd(APP, "-l"))
        self.cmd(APP, "--remove", stdin="1\n\n\n", fail=True)
        self.assertTrue((self.local / "demo/PLAN.md").is_file())

    def test_remove_rechecks_after_confirmation(self):
        self.start_tmux()
        self.cmd(APP, "demo", "--init")
        with sp.Popen([APP, "demo", "--remove"], env=self.env, cwd=self.repo, text=True,
                      stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE) as process:
            try:
                self.assertTrue(select.select([process.stdout], [], [], 5)[0])
                self.assertIn("Permanently delete", process.stdout.readline())
                self.attach(self.repo)
                self.team_calls(3)
                _, error = process.communicate("\n\n", timeout=5)
                self.assertNotEqual(process.returncode, 0)
                self.assertIn("Team is running", error)
                self.assertTrue((self.local / "demo/PLAN.md").is_file())
            finally:
                if process.poll() is None:
                    process.kill()

    def test_remove_safeguards(self):
        self.start_tmux()
        self.cmd(APP, "demo", "--init")
        folder = self.local / "demo"
        (self.local / "linked").symlink_to(folder)
        (self.local / "unknown").mkdir()
        for name in ("linked", "unknown", "../demo"):
            self.cmd(APP, name, "--remove", stdin="\n\n", fail=True)
        for extra in (["--init"], ["--list"], ["--yolo"], ["-j", "1"], ["-p", "2"], ["goal"]):
            self.cmd(APP, "demo", "--remove", *extra, stdin="\n\n", fail=True)
        self.cmd(APP, "demo", "--remove", cwd=folder, stdin="\n\n", fail=True)
        (folder / "reports/.git").write_text("nested worktree")
        self.cmd(APP, "demo", "--remove", stdin="\n\n", fail=True)
        (folder / "reports/.git").unlink()
        self.ignore.write_text("")
        self.cmd(APP, "demo", "--remove", stdin="\n\n", fail=True)
        self.cmd("git", "add", folder / "PLAN.md")
        self.ignore.write_text("/.hcom-local/\n")
        self.cmd(APP, "demo", "--remove", stdin="\n\n", fail=True)
        self.assertTrue((folder / "PLAN.md").is_file())

    def test_remove_unknown_session_state(self):
        self.start_tmux()
        self.cmd(APP, "demo", "--init")
        (self.base / "bin/tmux").write_text("#!/bin/sh\necho unavailable >&2\nexit 1\n")
        self.assertIn("unknown", self.cmd(APP, "--projects"))
        self.cmd(APP, "demo", "--remove", stdin="\n\n", fail=True)
        self.assertTrue((self.local / "demo/PLAN.md").is_file())

    def test_idle_before_assignment(self):
        self.start_tmux()
        self.env["HCO_PERMISSION_MODE"] = "yolo"
        self.cmd(APP, "demo", "Old request", "--init")
        before = (self.local / "demo/PLAN.md").read_bytes()
        self.attach(self.repo)
        calls = self.team_calls(3)
        self.assertEqual(len(calls), 3)
        for args in calls:
            self.assertNotIn("--hcom-prompt", args)
            self.assertNotIn("--dangerously-skip-permissions", args)
            self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", args)
        lead = next(a for a in calls if "lead" in a)
        review = next(a for a in calls if "review" in a)
        self.assertIn("--append-system-prompt", lead)
        self.assertIn("Wait for an explicit user task", lead[-1])
        self.assertIn("--record-review", lead[-1])
        self.assertIn("Stop work and wait for the user", lead[-1])
        self.assertIn("--hcom-system-prompt", review)
        self.assertIn("Stay idle", review[-1])
        self.assertIn("sandbox_workspace_write.network_access=false", review)
        self.assertEqual(before, (self.local / "demo/PLAN.md").read_bytes())
        self.cmd(APP, "demo", "--yolo", fail=True)
        self.assertIn("Team permissions: default", self.cmd(APP, "demo", "-l"))

    def test_yolo_is_scoped_to_live_team(self):
        tree, = self.prepare_workers(1)
        session, _ = self.attach(self.repo, "--yolo", "-j", "1")
        self.assertIn("Team permissions: YOLO", self.cmd(APP, "demo", "-l"))
        self.assertIn("YOLO", self.cmd("tmux", "show-options", "-t", session, "-v", "status-left"))
        self.approved_plan()
        self.assertEqual(self.attach(self.repo), (session, "lead"))
        self.cmd(APP, "demo", "--worker", "A", tree)
        calls = self.team_calls(4)
        self.assertEqual(len(calls), 4)
        self.assertIn([], calls)
        for role in ("lead", "review", "work"):
            args = next(a for a in calls if role in a)
            self.assertEqual("--hcom-prompt" in args, role == "work")
            self.assertEqual("--dangerously-skip-permissions" in args, role != "review")
            self.assertEqual("--dangerously-bypass-approvals-and-sandbox" in args, role == "review")
        self.cmd("tmux", "new-session", "-d", "-s", "keep-test-server")
        self.cmd("tmux", "kill-session", "-t", session)
        self.attach(self.repo)
        for args in self.team_calls(7)[4:]:
            self.assertNotIn("--hcom-prompt", args)
            self.assertFalse(any(a.startswith("--dangerously-") for a in args))
        self.assertIn("Team permissions: default", self.cmd(APP, "demo", "-l"))
        self.assertNotIn("YOLO", self.cmd("tmux", "show-options", "-t", session, "-v", "status-left"))

        # Let the monitor release both locks before removing its heartbeat directory.
        import hco_context as ctx
        self.path = self.local / "demo/context"
        self.cmd("tmux", "kill-session", "-t", session)
        self.wait_context(lambda: not ctx.running(self.path, "supervisor.lock") and not ctx.running(self.path))

    def test_startup_only_options(self):
        for option in (["--init"], ["--install", self.repo], ["--list"], ["--view", "lead"],
                       ["--worker", "A", self.repo]):
            with self.subTest(option=option):
                self.cmd(APP, "demo", "--yolo", *option, fail=True)
        self.cmd(APP, "demo", "   ", fail=True)
        self.assertFalse(self.local.exists())

    def test_live_windows_and_worktrees(self):
        self.start_tmux()
        other = self.base / "other" / self.repo.name
        self.cmd("git", "init", "-q", other)
        session, role = self.attach(self.repo, "Feature request")
        self.assertEqual(role, "lead")
        second, _ = self.attach(other)
        self.assertNotEqual(session, second)
        self.assertEqual(self.attach(self.repo), (session, "lead"))
        for flag, expected in (("--codex", "review"), ("--dashboard", "dashboard"), ("--claude", "lead")):
            self.assertEqual(self.attach(self.repo, flag), (session, expected))
        self.cmd("git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                 "commit", "--allow-empty", "-qm", "baseline")
        tree = self.base / "worker"
        self.cmd("git", "worktree", "add", "-qb", "task", tree)
        self.approved_plan()
        worker = (APP, "demo", "--worker", "A")
        self.cmd(*worker, self.repo, fail=True)
        self.cmd(*worker, other, fail=True)
        (tree / "dirty").touch()
        self.cmd(*worker, tree, fail=True)
        (tree / "dirty").unlink()
        self.cmd(*worker, tree)
        self.cmd(*worker, tree, fail=True)
        self.assertEqual(self.attach(self.repo, "--view", "work-A"), (session, "work-A"))
        self.assertIn("work-A", self.cmd(APP, "demo", "--list"))
        self.assertNotIn("work-A", self.cmd(APP, "demo", "--list", cwd=other))
        calls = [json.loads(line) for line in (self.base / "calls").read_text().splitlines()]
        self.assertEqual(len(calls), 7)
        for cwd, bus, args in calls:
            root = self.repo if Path(cwd) == tree else Path(cwd)
            self.assertEqual(Path(bus), root / ".hcom-local/demo/bus")
            if args:
                self.assertIn("--run-here", args)
                role = args[args.index("--tag") + 1]
                flag = {"lead": "--append-system-prompt", "review": "--hcom-system-prompt",
                        "work": "--hcom-prompt"}[role]
                self.assertIn(str(Path(bus).parent / "PLAN.md"), args[args.index(flag) + 1])
                self.assertFalse(any(a.startswith("--dangerously-") for a in args))
                if role == "lead" and root == self.repo:
                    self.assertIn("Feature request", args[args.index("--hcom-prompt") + 1])
                elif role != "work":
                    self.assertNotIn("--hcom-prompt", args)

    def prepare_workers(self, count):
        self.start_tmux()
        self.cmd("git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                 "commit", "--allow-empty", "-qm", "baseline")
        trees = [self.base / f"worker-{n}" for n in range(count)]
        for n, tree in enumerate(trees):
            self.cmd("git", "worktree", "add", "-qb", f"task{n}", tree)
        return trees

    def wait_for_worker(self, tree):
        # tmux can return before the worker has opened its log. Confirm startup
        # before closing the window or letting fixture cleanup remove the log.
        calls = self.base / "calls"
        for _ in range(200):
            if calls.exists() and any(line.startswith("[" + json.dumps(str(tree)) + ",")
                                      for line in calls.read_text().splitlines()):
                return
            time.sleep(.01)
        self.fail(f"Worker did not start in {tree}")

    def test_review_options(self):
        for args in [("-p", "0"), ("-f", "-1"), ("-p", "two"), ("-f", "2", "--list"),
                     ("-p", "2", "--check-reviews", "plan"), ("--check-reviews", "final")]:
            self.cmd(APP, "demo", *args, fail=True)
        self.assertFalse(self.local.exists())
        self.cmd(APP, "demo", "--init", "--plan-reviews", "2", "-j", "2")
        path = self.local / "demo/reviews/required.json"
        self.assertEqual(json.loads(path.read_text()), {"plan": 2, "final": 1})
        self.cmd(APP, "demo", "--final-reviews", "3", "--init")
        self.cmd(APP, "demo", "--init")
        self.assertEqual(json.loads(path.read_text()), {"plan": 2, "final": 3})
        self.cmd("git", "check-ignore", "-q", path)
        self.cmd(APP, "other", "--init")
        self.assertFalse((self.local / "other/reviews/required.json").exists())
        path.write_text('{"plan": true, "final": 3}')
        self.cmd(APP, "demo", "--init", fail=True)

    def check_stage(self, stage, passed=False):
        output = self.cmd(APP, "demo", "--check-reviews", stage, fail=not passed)
        self.assertIn(stage + ":", output)
        return output.split("current revision ")[-1].split()[0]

    def record_review(self, stage, revision, event, lead="APPROVED", codex="APPROVED", *, legacy=False, repo=None):
        root = repo or self.repo
        row = dict(stage=stage, revision=revision, request=event, reply=event+1, lead=lead, codex=codex)
        if not legacy:
            base = baseline(self, root)
            target = f"{stage} {revision} {base}"
            row.update(single=dict(version=1, lead="lead-bird", review="review-owl", request=event,
                                   reply=event+1, reply_to=event, base=base),
                       request_text=f"Review\nHCO-REVIEW {target}",
                       comments=f"Checked\nHCO-VERDICT {target} {codex}")
        with (root / ".hcom-local/demo/reviews/rounds.jsonl").open("a") as log:
            print(json.dumps(row), file=log)

    def approved_plan(self, repo=None):
        root = repo or self.repo
        revision = self.cmd("git", "hash-object", ".hcom-local/demo/PLAN.md", cwd=root).strip()
        self.record_review("plan", revision, 1, repo=root)

    def review_fixture(self):
        baseline(self, self.repo)
        self.cmd(APP, "demo", "--init")
        folder = self.local / "demo"
        db = sqlite3.connect(folder / "bus/hcom.db")
        try:
            db.execute("""CREATE TABLE events(id INTEGER PRIMARY KEY, type TEXT, data TEXT,
                         instance TEXT, timestamp TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%f+00:00')))""")
            for event in range(1, 13):
                text = f"Review request {event}" if event % 2 else f"Comment {event}\n- edge case ✓"
                event_data = {"text": text, "from": "bird" if event % 2 else "owl",
                              "delivered_to": ["owl" if event % 2 else "bird"], "sender_kind": "instance"}
                if not event % 2:
                    event_data["reply_to_local"] = event - 1
                db.execute("INSERT INTO events(id,type,data,instance) VALUES (?, 'message', ?, ?)",
                           (event, json.dumps(event_data), event_data["from"]))
            db.commit()
        finally:
            db.close()
        # Isolate archive fixtures from any concurrently running simulated teams.
        tools = self.base / "archive-bin"
        tools.mkdir()
        (tools / "tmux").write_text("""#!/bin/sh
case "$*" in
    *HCOM_DIR) echo "HCOM_DIR=$HCOM_DIR";;
    *session_created*) echo '1:2:100';;
    *pane_dead*) printf '%%1|0|lead|\\n%%2|0|review|\\n';;
    *) exit 1;;
esac
""")
        members = [dict(name=f"{role}-{name}", tag=role, tool=client, process_bound=True,
                        session_id=role, launch_context=dict(process_id=role, pane_id=pane))
                   for role, name, client, pane in (("lead","bird","claude","%1"), ("review","owl","codex","%2"))]
        (tools / "hcom").write_text("#!/bin/sh\necho '" + json.dumps(members) + "'\n")
        for tool in tools.iterdir():
            tool.chmod(0o700)
        return folder / "reviews"

    def archive_round(self, stage, revision, event, fail=False, *, mutate=None, actor="lead", **extra):
        row = dict(stage=stage, revision=revision, request=event, reply=event+1,
                   lead="APPROVED", codex="APPROVED", assessment="Independent analysis",
                   response="Accepted the comment", resolution="Added regression coverage")
        row.update(extra)
        bus = self.local / "demo/bus"
        base = self.cmd("git", "rev-parse", "HEAD").strip()
        target = f"{stage} {revision} {base}"
        with sqlite3.connect(bus / "hcom.db") as db:
            for n, footer in ((event, "HCO-REVIEW " + target),
                              (event+1, f"HCO-VERDICT {target} {row['codex']}")):
                raw = db.execute("SELECT data FROM events WHERE id=?", (n,)).fetchone()
                if raw:
                    msg = json.loads(raw[0])
                    msg["text"] = msg["text"].split("\nHCO-")[0] + "\n" + footer
                    if mutate:
                        mutate(n, msg)
                    db.execute("UPDATE events SET data=? WHERE id=?", (json.dumps(msg), n))
        db.close()
        with patch.dict(self.env, HCOM_DIR=str(bus), HCOM_PROCESS_ID=actor,
                        PATH=f"{self.base}/archive-bin:{self.env['PATH']}"):
            return self.cmd(APP, "demo", "--record-review", stdin=json.dumps(row), fail=fail)

    def test_markdown_history(self):
        reviews = self.review_fixture()
        plan = self.check_stage("plan")
        self.archive_round("plan", plan, 1, codex="CHANGES", resolution="Still open")
        self.check_stage("plan")
        self.archive_round("plan", plan, 3)
        final = self.check_stage("final")
        self.archive_round("final", final, 5)
        self.check_stage("final", passed=True)
        first = (reviews / "planning/round-01.md").read_text()
        for text in ("Comment 2\n> - edge case ✓", "Review request 1", "Independent analysis",
                     "Accepted the comment", "Still open", "APPROVED", "CHANGES", plan, "../README.md"):
            self.assertIn(text, first)
        self.assertNotIn("Comment 4", first)
        self.assertIn("Added regression coverage", (reviews / "planning/round-02.md").read_text())
        page = reviews / "final/round-01.md"
        before = page.read_bytes()
        self.assertIn(b"Comment 6", before)
        self.archive_round("plan", plan, 7, fail=True)
        self.operator("--resume-phase", "Recheck original requirements")
        self.archive_round("plan", plan, 7)
        self.check_stage("final")
        self.archive_round("final", final, 9)
        self.check_stage("final", passed=True)
        self.assertEqual(page.read_bytes(), before)
        self.assertIn("Comment 10", (reviews / "final/round-02.md").read_text())
        index = reviews / "README.md"
        contents = index.read_text()
        for link in ("planning/round-01.md", "planning/round-02.md", "final/round-01.md",
                     "final/round-02.md", "superseded"):
            self.assertIn(link, contents)
        self.cmd("git", "check-ignore", "-q", page)
        page.unlink()
        index.unlink()
        (reviews.parent / "bus/hcom.db").unlink()
        self.assertEqual(self.cmd(APP, "demo", "--reviews").strip(), str(index))
        self.assertEqual(page.read_bytes(), before)
        self.assertEqual(index.read_text(), contents)

    def test_markdown_safeguards(self):
        reviews = self.review_fixture()
        rev = self.check_stage("plan")
        self.archive_round("plan", rev, 1, response=" ", fail=True)
        self.archive_round("plan", rev, 15, fail=True)
        self.assertFalse((reviews / "rounds.jsonl").exists())
        target = reviews / "planning/round-01.md"
        target.symlink_to(self.ignore)
        self.archive_round("plan", rev, 1, fail=True)
        self.assertEqual(self.ignore.read_text(), "/.hcom-local/\n")
        target.unlink()
        self.archive_round("plan", rev, 1)
        self.archive_round("plan", rev, 1, fail=True)
        self.assertEqual(len((reviews / "rounds.jsonl").read_text().splitlines()), 1)
        target.write_text("Personal annotation")
        self.cmd(APP, "demo", "--reviews")
        self.assertEqual(target.read_text(), "Personal annotation")
        (reviews / "README.md").write_text("Preserve local index")
        self.cmd(APP, "demo", "--reviews", fail=True)
        self.assertEqual((reviews / "README.md").read_text(), "Preserve local index")

    def test_markdown_legacy(self):
        self.cmd(APP, "demo", "-p", "1", "--init")
        self.record_review("plan", self.check_stage("plan"), 1, legacy=True)
        self.cmd(APP, "demo", "--reviews")
        self.assertIn("Unverified historical", self.cmd(APP, "demo", "--check-reviews", "plan", fail=True))
        page = self.local / "demo/reviews/planning/round-01.md"
        self.assertIn("Not recorded", page.read_text())
        self.assertIn("APPROVED", page.read_text())

    def test_default_dispatch_and_base(self):
        tree, = self.prepare_workers(1)
        self.attach(self.repo, "--context", "off")
        worker = (APP, "demo", "--worker", "A", tree)
        self.assertIn("Plan BLOCKED", self.cmd(APP, "demo", "-l"))
        self.assertIn("Plan BLOCKED", self.cmd(*worker, fail=True))
        self.assertEqual(json.loads(self.cmd(APP, "demo", "--inbox", "list"))["pending"], [])
        self.approved_plan()
        self.check_stage("plan", passed=True)
        self.cmd("git", "checkout", "--orphan", "foreign", cwd=tree)
        self.cmd("git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                 "commit", "--allow-empty", "-qm", "foreign", cwd=tree)
        self.assertIn("Plan BLOCKED", self.cmd(*worker, fail=True))
        self.assertEqual(len(self.team_calls(3)), 3)
        self.cmd("git", "checkout", "task0", cwd=tree)
        for checkout in (self.repo, tree):
            self.cmd("git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                     "commit", "--allow-empty", "-qm", "descendant", cwd=checkout)
        self.cmd(*worker)
        self.wait_for_worker(tree)

    def test_accepted_plan_worker_history(self):
        tree, _, _ = self.blocked_plan()
        self.cmd(APP, "demo", "--accept-plan", stdin="\n")
        self.attach(self.repo, "--context", "off")
        self.cmd("git", "checkout", "--orphan", "different", cwd=tree)
        self.cmd("git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                 "commit", "--allow-empty", "-qm", "unrelated", cwd=tree)
        self.check_stage("plan", passed=True)
        self.assertIn("Plan BLOCKED", self.cmd(APP, "demo", "--worker", "A", tree, fail=True))
        self.assertEqual(len(self.team_calls(3)), 3)

    def test_single_exchange_guards(self):
        reviews = self.review_fixture()
        log = reviews / "rounds.jsonl"
        for stage, first in (("plan", 1), ("final", 3)):
            revision = self.check_stage(stage)
            original = log.read_bytes() if log.exists() else None
            cases = [
                ("lead", 0, {"from": "other"}), ("recipient", 0, {"delivered_to": ["peer"]}),
                ("sender", 1, {"from": "other"}), ("external", 1, {"sender_kind": "external"}),
                ("broadcast", 1, {"delivered_to": ["bird", "other"]}),
                ("unlinked", 1, {"reply_to_local": first+10}), ("request-link", 0, {"reply_to_local": 9}),
                ("verdict", 1, {"text": "CHANGES. Missing error handling."}),
            ]
            source = reviews.parent / "bus/hcom.db"
            with sqlite3.connect(source) as db:
                for label, offset, fields in cases:
                    with self.subTest(stage=stage, label=label):
                        n = first + offset
                        saved = db.execute("SELECT data FROM events WHERE id=?", (n,)).fetchone()[0]
                        self.archive_round(stage, revision, first, fail=True,
                                           mutate=lambda i, msg: msg.update(fields) if i == n else None)
                        db.execute("UPDATE events SET data=? WHERE id=?", (saved, n))
                        db.commit()
                for before, after in ((stage, "other"), (revision, "a"*40),
                                      (baseline(self, self.repo), "f"*40), ("APPROVED", "CHANGES")):
                    with self.subTest(stage=stage, field=before):
                        self.archive_round(stage, revision, first, fail=True, mutate=lambda i, msg:
                                           msg.update(text=msg["text"].replace(before, after)))
                self.archive_round(stage, "a"*40, first, fail=True)
                self.archive_round(stage, revision, first, actor="review", fail=True)
                for field, invalid in (("instance", "stranger"), ("timestamp", "1970-01-01T00:00:00Z")):
                    with self.subTest(stage=stage, field=field):
                        previous = db.execute(f"SELECT {field} FROM events WHERE id=?", (first,)).fetchone()[0]
                        db.execute(f"UPDATE events SET {field}=? WHERE id=?", (invalid, first))
                        db.commit()
                        self.archive_round(stage, revision, first, fail=True)
                        db.execute(f"UPDATE events SET {field}=? WHERE id=?", (previous, first))
                        db.commit()
                self.assertEqual(log.read_bytes() if log.exists() else None, original)
            db.close()
            self.archive_round(stage, revision, first)
            self.check_stage(stage, passed=True)
        evidence = log.read_bytes()
        (reviews.parent / "bus/hcom.db").unlink()
        self.check_stage("final", passed=True)
        log.write_bytes(evidence.replace(b" APPROVED\"", b" CHANGES\""))
        self.cmd(APP, "demo", "--check-reviews", "final", fail=True)
        log.write_bytes(evidence)
        self.cmd("git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                 "commit", "--allow-empty", "-qm", "same contents")
        self.assertEqual(revision, self.check_stage("final"))

    def test_historical_reconciliation(self):
        self.cmd(APP, "demo", "--init", "-p", "2")
        revision = self.check_stage("plan")
        self.record_review("plan", revision, 1, legacy=True)
        self.record_review("plan", revision, 3)
        self.assertIn("Unverified historical", self.cmd(APP, "demo", "--check-reviews", "plan", fail=True))
        log = self.local / "demo/reviews/rounds.jsonl"
        original = log.read_bytes()
        self.record_review("plan", revision, 5)
        self.check_stage("plan", passed=True)
        self.assertTrue(log.read_bytes().startswith(original))

    def test_reattach_missing_reviewer(self):
        self.start_tmux()
        session, _ = self.attach(self.repo, "--context", "off")
        self.cmd("tmux", "kill-window", "-t", session + ":review")
        status = sp.run([APP, "demo", "-l"], cwd=self.repo, env=self.env, capture_output=True, text=True)
        self.assertEqual(status.returncode, 0)
        self.assertIn("degraded review team", status.stderr)
        self.assertEqual(self.attach(self.repo), (session, "lead"))
        self.assertNotIn("review", self.cmd("tmux", "list-windows", "-t", session, "-F", "#{window_name}"))

    def test_review_worker_gate(self):
        tree, = self.prepare_workers(1)
        self.attach(self.repo, "-p", "2", "-f", "3", "-j", "1", "--yolo")
        for args in self.team_calls(3):
            if "lead" in args or "review" in args:
                self.assertIn("planning 2, final 3", args[-1])
                self.assertNotIn("--hcom-prompt", args)
        self.cmd(APP, "demo", "-p", "1", "--init", fail=True)
        self.cmd(APP, "demo", "-f", "1", fail=True)
        revision = self.check_stage("plan")
        self.record_review("plan", revision, 1)
        self.assertIn("plan 1/2, final 0/3", self.cmd(APP, "demo", "-l"))
        self.cmd(APP, "demo", "--worker", "A", tree, fail=True)
        self.record_review("plan", revision, 3, codex="CHANGES")
        self.cmd(APP, "demo", "--worker", "A", tree, fail=True)
        self.record_review("plan", revision, 5)
        (self.local / "demo/PLAN.md").write_text("Changed after review")
        self.cmd(APP, "demo", "--worker", "A", tree, fail=True)
        self.record_review("plan", self.check_stage("plan"), 7)
        self.cmd(APP, "demo", "--worker", "A", tree)
        self.wait_for_worker(tree)

    def test_final_reviews(self):
        self.cmd(APP, "demo", "--init", "-f", "2")
        plan = self.check_stage("plan")
        self.record_review("plan", plan, 1)
        before = self.check_stage("final")
        self.record_review("final", before, 3)
        self.assertEqual(before, self.check_stage("final"))
        self.record_review("final", before, 5, lead="CHANGES")
        self.check_stage("final")
        source = self.repo / "new file"
        source.write_text("fixed")
        after = self.check_stage("final")
        self.assertNotEqual(before, after)
        self.record_review("final", after, 7)
        self.check_stage("final", passed=True)
        self.cmd("git", "add", source)
        staged = self.check_stage("final")
        self.record_review("final", staged, 9)
        self.check_stage("final", passed=True)
        source.write_text("unstaged edit")
        current = self.check_stage("final")
        self.record_review("final", current, 11)
        self.check_stage("final", passed=True)
        self.record_review("plan", plan, 13)
        self.assertIn("final: 0/2", self.cmd(APP, "demo", "--check-reviews", "final", fail=True))

    def test_review_records_and_limit(self):
        self.cmd(APP, "demo", "--init")
        (self.local / ".review-limit").write_text("3")
        self.cmd(APP, "demo", "--init", "-p", "4", fail=True)
        self.cmd(APP, "demo", "--init", "-f", "4", fail=True)
        self.cmd(APP, "demo", "--init", "-p", "2")
        rev = self.check_stage("plan")
        log = self.local / "demo/reviews/rounds.jsonl"
        self.record_review("final", rev, 1)
        self.cmd(APP, "demo", "--check-reviews", "final", fail=True)
        log.unlink()
        self.record_review("plan", rev, 1)
        first = log.read_text()
        self.record_review("plan", rev, 1)
        self.cmd(APP, "demo", "--check-reviews", "plan", fail=True)
        log.write_text(first)
        self.record_review("plan", rev, 3, codex="CHANGES")
        self.record_review("plan", rev, 5, lead="CHANGES")
        self.check_stage("plan")
        self.record_review("plan", rev, 7)
        self.cmd(APP, "demo", "--check-reviews", "plan", fail=True)

    def test_worker_limit_options(self):
        self.cmd(APP, "demo", "--max-workers", "-1", "--init", fail=True)
        self.cmd(APP, "demo", "-j", "abc", "--init", fail=True)
        self.cmd(APP, "demo", "--list", "-j", "5", fail=True)
        self.cmd(APP, "demo", "--worker", "A", self.repo, "-j", "5", fail=True)
        self.assertFalse(self.local.exists())
        self.cmd(APP, "demo", "--max-workers", "2", "Feature request", "--init")
        self.assertIn("Feature request", (self.local / "demo/PLAN.md").read_text())
        self.cmd(APP, "demo", "--init")
        limit = self.local / "demo/max-workers"
        self.assertEqual(limit.read_text().strip(), "2")
        self.cmd("git", "check-ignore", "-q", limit)
        self.assertFalse((self.local / "other/max-workers").exists())
        limit.unlink()
        limit.symlink_to(self.ignore)
        self.cmd(APP, "demo", "-j", "0", "--init", fail=True)
        self.assertEqual(self.ignore.read_text(), "/.hcom-local/\n")

    def test_cpu_quota(self):
        slots = runpy.run_path(str(APP))["cpu_slots"]
        root = self.base / "cgroup"
        leaf = root / "group/child"
        leaf.mkdir(parents=True)
        membership = self.base / "membership"
        membership.write_text("0::/group/child\n")
        with patch("os.sched_getaffinity", return_value=set(range(8))):
            self.assertEqual(slots(root, membership), 8)
            (leaf / "cpu.max").write_text("max 100000\n")
            (leaf.parent / "cpu.max").write_text("250000 100000\n")
            self.assertEqual(slots(root, membership), 2)
            (leaf / "cpu.max").write_text("50000 100000\n")
            self.assertEqual(slots(root, membership), 1)

    def test_last_slot_race_and_release(self):
        trees = self.prepare_workers(2)
        session, _ = self.attach(self.repo, "--max-workers", "1")
        self.approved_plan()
        self.assertIn("Workers: 0/1", self.cmd(APP, "demo", "-l"))

        def request(n):
            return sp.run([APP, "demo", "--worker", str(n), trees[n]], cwd=self.repo,
                          env=self.env, capture_output=True, text=True, timeout=10)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(request, range(2)))
        self.assertEqual(sorted(r.returncode for r in results), [0, 1], results)
        pending = next(i for i, r in enumerate(results) if r.returncode)
        self.wait_for_worker(trees[1-pending])
        self.assertIn("No worker started", results[pending].stderr)
        self.assertIn("Workers: 1/1", self.cmd(APP, "demo", "-l"))
        self.cmd("tmux", "rename-window", "-t", f"{session}:work-{1-pending}", "renamed")
        self.assertIn("No worker started", request(pending).stderr)
        self.cmd(APP, "demo", "--init", "-j", "0")
        self.assertIn("Workers: 1/0", self.cmd(APP, "demo", "-l"))
        self.cmd("tmux", "kill-window", "-t", session + ":renamed")
        self.assertIn("Workers: 0/0", self.cmd(APP, "demo", "-l"))
        self.assertIn("No worker started", request(pending).stderr)
        self.cmd(APP, "demo", "--init", "-j", "1")
        self.assertEqual(request(pending).returncode, 0)
        self.wait_for_worker(trees[pending])
        self.assertIn("Workers: 1/1", self.cmd(APP, "demo", "-l"))
        leader = next(args[-1] for _, _, args in map(json.loads, (self.base / "calls").read_text().splitlines())
                      if "lead" in args)
        self.assertIn("initial feature limit is 1", leader)
        self.assertIn("Never change or bypass", leader)

    def test_shared_cpu_limit(self):
        first, = self.prepare_workers(1)
        session, _ = self.attach(self.repo)
        self.approved_plan()
        self.assertIn("Workers: 0/3", self.cmd(APP, "demo", "--list"))
        self.cmd(APP, "demo", "--worker", "A", first)
        other = self.base / "other"
        self.cmd("git", "init", "-q", other)
        self.attach(other, "-j", "8")
        self.cmd("git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                 "commit", "--allow-empty", "-qm", "other baseline", cwd=other)
        other_tree = self.base / "other-task"
        self.cmd("git", "worktree", "add", "-qb", "other-task", other_tree, cwd=other)
        one_cpu = ["python3", "-c", "import os,sys; os.sched_setaffinity(0, {min(os.sched_getaffinity(0))}); "
                   "os.execv(sys.argv[1], sys.argv[1:])", str(APP), "demo"]
        self.approved_plan(other)
        usage = self.cmd(*one_cpu, "-l", cwd=other)
        self.assertIn("0/8 in this feature, 1/1 CPU slots", usage)
        self.cmd(*one_cpu, "--worker", "B", other_tree, cwd=other, fail=True)
        self.cmd("tmux", "kill-window", "-t", session + ":work-A")
        self.cmd(*one_cpu, "--worker", "B", other_tree, cwd=other)
        self.wait_for_worker(other_tree)
        self.assertIn("1/8 in this feature, 1/1 CPU slots", self.cmd(*one_cpu, "-l", cwd=other))

    def blocked_plan(self, limit=3):
        tree, = self.prepare_workers(1)
        reviews = self.review_fixture()
        if limit:
            (self.local / ".review-limit").write_text(str(limit))
        self.cmd(APP, "demo", "--init", "-p", "3", "-f", "2")
        for event in (1, 3, 5):
            rev = self.check_stage("plan")
            self.archive_round("plan", rev, event, lead="CHANGES", codex="CHANGES",
                               resolution="R3-03 check load")
            (reviews.parent / "PLAN.md").write_text(f"Revised after event {event}")
        return tree, reviews, self.check_stage("plan")

    def test_accept_plan_dispatch_and_final(self):
        tree, reviews, rev = self.blocked_plan(4)  # existing team raised its local ceiling
        self.attach(self.repo)
        for args in self.team_calls(3):
            if "lead" in args or "review" in args:
                self.assertIn("live planning ceiling", args[-1])
                self.assertIn("USER_ACCEPTED", args[-1])
                self.assertNotIn("At most 4 rounds per stage", args[-1])
        log = reviews / "rounds.jsonl"
        original = log.read_bytes()
        self.cmd(APP, "demo", "--worker", "A", tree, fail=True)
        self.cmd(APP, "demo", "--accept-plan", stdin="\n")
        self.assertEqual(original, log.read_bytes())
        self.assertIn("USER_ACCEPTED", self.cmd(APP, "demo", "-l"))
        self.assertIn("R3-03", self.cmd(APP, "demo", "--check-reviews", "plan"))
        self.cmd(APP, "demo", "--worker", "A", tree)
        self.wait_for_worker(tree)
        worker = next(a for a in self.team_calls(4) if "work" in a)
        self.assertIn("USER_ACCEPTED", worker[-1])
        self.assertIn(rev, worker[-1])
        self.cmd("git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                 "commit", "--allow-empty", "-qm", "integrate")
        final = self.check_stage("final")
        self.archive_round("final", final, 7)
        self.check_stage("final")
        self.archive_round("final", final, 9, codex="CHANGES")
        self.check_stage("final")
        self.archive_round("final", final, 11)
        self.check_stage("final", passed=True)
        self.assertIn("R3-03 check load", (reviews / "README.md").read_text())
        (reviews.parent / "PLAN.md").write_text("New scope")
        self.check_stage("plan")
        self.assertIn("Plan BLOCKED", self.cmd(APP, "demo", "--check-reviews", "final", fail=True))

    def test_accept_plan_stale_base_and_history(self):
        tree, reviews, rev = self.blocked_plan()
        self.cmd(APP, "demo", "--accept-plan", stdin="\n")
        self.check_stage("plan", passed=True)
        branch = self.cmd("git", "branch", "--show-current").strip()
        self.cmd("git", "checkout", "--orphan", "different")
        self.cmd("git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                 "commit", "--allow-empty", "-qm", "unrelated")
        self.check_stage("plan")
        self.attach(self.repo)
        self.cmd(APP, "demo", "--worker", "A", tree, fail=True)
        self.cmd("git", "checkout", branch)
        self.check_stage("plan", passed=True)
        log = reviews / "rounds.jsonl"
        log.write_bytes(log.read_bytes().splitlines(keepends=True)[0])
        self.cmd(APP, "demo", "--check-reviews", "plan", fail=True)
        self.cmd(APP, "demo", "--worker", "A", tree, fail=True)

    def test_extend_plan_live(self):
        _, reviews, rev = self.blocked_plan()
        self.attach(self.repo)
        self.archive_round("plan", rev, 7, fail=True)
        for answer in ("", "yes\n"):
            self.cmd(APP, "demo", "--extend-review", "plan", "1", stdin=answer, fail=True)
        self.assertFalse((reviews / "decisions.jsonl").exists())
        out = self.cmd(APP, "demo", "--extend-review", "plan", "1", stdin="\n")
        self.assertIn("3 → 4 rounds", out)
        self.assertIn("Press Enter to confirm", out)
        self.assertIn("previous version", out)
        item = json.loads((reviews / "decisions.jsonl").read_text())
        self.assertEqual(item["revision"], rev)
        self.assertIn("R3-03 check load", item["findings"])
        self.assertEqual((self.local / ".review-limit").read_text(), "3")
        self.assertIn("ceiling 4", self.cmd(APP, "demo", "-l"))
        self.assertEqual(json.loads((reviews / "required.json").read_text()), {"plan": 3, "final": 2})
        self.cmd(APP, "demo", "--init", "-p", "4", fail=True)
        self.cmd(APP, "other", "--init", "-p", "4", fail=True)
        self.check_stage("plan")
        self.archive_round("plan", rev, 7, codex="CHANGES")
        self.archive_round("plan", rev, 9, fail=True)
        self.cmd(APP, "demo", "--extend-review", "plan", "2", stdin="\n")
        (reviews.parent / "PLAN.md").write_text("Revised scope")
        new = self.check_stage("plan")
        self.archive_round("plan", new, 9)
        self.assertIn("Plan APPROVED", self.cmd(APP, "demo", "--check-reviews", "plan"))
        self.cmd(APP, "demo", "--accept-plan", stdin="\n", fail=True)
        self.assertIn("final: 0/2", self.cmd(APP, "demo", "--check-reviews", "final", fail=True))

    def test_decision_guards(self):
        _, reviews, rev = self.blocked_plan(None)
        path = reviews / "decisions.jsonl"
        self.archive_round("plan", rev, 7, fail=True)
        for args in (("--extend-review", "plan", "0"), ("--extend-review", "plan", "-1"),
                     ("--extend-review", "final", "1"), ("--accept-plan", "-j", "2"),
                     ("--accept-plan", "--init"), ("--accept-plan", "unrelated")):
            self.cmd(APP, "demo", *args, stdin="\n", fail=True)
        for note in ("", " \n", "yes\n", f"{rev[:12]}\n", "badrevision issue\n"):
            self.cmd(APP, "demo", "--accept-plan", stdin=note, fail=True)
        self.assertFalse(path.exists())
        self.cmd(APP, "other", "--init")
        self.cmd(APP, "other", "--accept-plan", stdin="\n", fail=True)
        path.symlink_to(self.ignore)
        self.cmd(APP, "demo", "--accept-plan", stdin="\n", fail=True)
        self.assertEqual(self.ignore.read_text(), "/.hcom-local/\n")
        path.unlink()
        path.write_text('{"after":3,"action":"USER_ACCEPTED"}\n')
        self.cmd(APP, "demo", "--check-reviews", "plan", fail=True)

    def test_new_decision_resets_final(self):
        _, reviews, rev = self.blocked_plan()
        self.cmd(APP, "demo", "--accept-plan", stdin="\n")
        final = self.check_stage("final")
        self.archive_round("final", final, 7)
        (reviews.parent / "PLAN.md").write_text("Changed revision")
        new = self.check_stage("plan")
        self.archive_round("final", final, 9, fail=True)
        self.cmd(APP, "demo", "--accept-plan", stdin="\n")
        latest = json.loads((reviews / "decisions.jsonl").read_text().splitlines()[-1])
        self.assertIn("R3-03 check load", latest["findings"])
        self.assertNotIn("Added regression coverage", latest["findings"])
        self.assertIn("final: 0/2", self.cmd(APP, "demo", "--check-reviews", "final", fail=True))
        self.archive_round("final", self.check_stage("final"), 9)
        self.assertIn("superseded", (reviews / "README.md").read_text())
        self.check_stage("final")

    def test_decision_interrupt_and_legacy_findings(self):
        _, reviews, _ = self.blocked_plan()
        log = reviews / "rounds.jsonl"
        rows = [json.loads(line) for line in log.read_text().splitlines()]
        del rows[-1]["resolution"]
        log.write_text("".join(json.dumps(row) + "\n" for row in rows))
        original = log.read_bytes()
        args = [APP, "demo", "--extend-review", "plan", "2"]
        with sp.Popen(args, env=self.env, cwd=self.repo, stdin=sp.PIPE, stdout=sp.PIPE,
                      stderr=sp.PIPE, text=True) as proc:
            try:
                self.assertTrue(select.select([proc.stdout], [], [], 5)[0])
                proc.send_signal(signal.SIGINT)
                self.assertNotEqual(proc.wait(timeout=5), 0)
                self.assertIn("Decision cancelled", proc.stderr.read())
            finally:
                if proc.poll() is None:
                    proc.kill()
        self.assertFalse((reviews / "decisions.jsonl").exists())
        out = self.cmd(*args, stdin="\n")
        self.assertIn("3 → 5 rounds", out)
        self.assertIn("Comment 6", out)
        item = json.loads((reviews / "decisions.jsonl").read_text())
        self.assertIn("Independent analysis", item["findings"])
        self.assertIn("Comment 6", item["findings"])
        self.assertNotIn("Comment 4", item["findings"])
        self.assertEqual(log.read_bytes(), original)

    def test_decision_rechecks_during_confirmation(self):
        _, reviews, rev = self.blocked_plan()
        with sp.Popen([APP, "demo", "--accept-plan"], env=self.env, cwd=self.repo, text=True,
                      stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE) as process:
            try:
                self.assertTrue(select.select([process.stdout], [], [], 5)[0])
                self.assertIn(rev[:12], process.stdout.readline())
                (reviews.parent / "PLAN.md").write_text("Changed while reading the prompt")
                _, error = process.communicate("\n", timeout=5)
                self.assertNotEqual(process.returncode, 0)
                self.assertIn("state changed", error)
                self.assertFalse((reviews / "decisions.jsonl").exists())
            finally:
                if process.poll() is None:
                    process.kill()

    def blocked_final(self, limit=None, rounds=3):
        self.prepare_workers(0)
        reviews = self.review_fixture()
        if limit:
            (self.local / ".review-limit").write_text(str(limit))
        self.archive_round("plan", self.check_stage("plan"), 1)
        rev = self.check_stage("final")
        for event in range(3, 3 + 2 * rounds, 2):
            self.archive_round("final", rev, event, codex="CHANGES", resolution="Timeout test failed")
        return reviews, rev

    def test_accept_final_preserves_evidence(self):
        reviews, rev = self.blocked_final()
        self.attach(self.repo)
        for args in self.team_calls(3):
            if "lead" in args or "review" in args:
                self.assertIn("--accept-final", args[-1])
                self.assertIn("--extend-review final N", args[-1])
                self.assertIn("live final ceiling", args[-1])
        original = (reviews / "rounds.jsonl").read_bytes()
        out = self.cmd(APP, "demo", "--accept-final", stdin="\n")
        self.assertIn("Timeout test failed", out)
        self.assertIn("Failed tests remain failures", out)
        self.assertIn("Press Enter to confirm", out)
        result = self.cmd(APP, "demo", "--check-reviews", "final")
        self.assertIn("Plan APPROVED", result)
        self.assertIn("Final USER_ACCEPTED", result)
        self.assertIn("Timeout test failed", result)
        self.assertIn("Final USER_ACCEPTED ceiling 3", self.cmd(APP, "demo", "-l"))
        self.cmd(APP, "demo", "--reviews")
        self.assertIn("final USER_ACCEPTED", (reviews / "README.md").read_text())
        self.assertIn("Timeout test failed", (reviews / "final/round-03.md").read_text())
        self.assertEqual((reviews / "rounds.jsonl").read_bytes(), original)
        self.assertEqual(json.loads((reviews / "decisions.jsonl").read_text())["stage"], "final")
        self.cmd(APP, "demo", "--accept-final", stdin="\n", fail=True)

    def test_final_acceptance_stale(self):
        reviews, rev = self.blocked_final()
        self.cmd(APP, "demo", "--accept-final", stdin="\n")
        source = self.repo / "source"
        source.write_text("untracked")
        new = self.check_stage("final")
        self.cmd(APP, "demo", "--accept-final", stdin="\n", fail=True)
        self.cmd("git", "add", source)
        self.check_stage("final")
        source.write_text("unstaged")
        self.check_stage("final")
        self.cmd("git", "reset", "--quiet", "HEAD", "--", source)
        source.unlink()
        self.check_stage("final", passed=True)
        self.cmd("git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                 "commit", "--allow-empty", "-qm", "new base")
        self.check_stage("final")
        (reviews.parent / "PLAN.md").write_text("Changed scope")
        self.cmd(APP, "demo", "--extend-review", "final", "1", stdin="\n", fail=True)
        self.assertIn("Plan BLOCKED", self.cmd(APP, "demo", "--check-reviews", "final", fail=True))

    def test_extend_final_live_and_reset(self):
        reviews, rev = self.blocked_final(limit=3)
        self.attach(self.repo)
        self.archive_round("final", rev, 9, fail=True)
        self.cmd(APP, "demo", "--extend-review", "final", "1", stdin="\n")
        report = self.cmd(APP, "demo", "-l")
        self.assertIn("Plan APPROVED ceiling 3", report)
        self.assertIn("Final BLOCKED ceiling 4", report)
        self.assertEqual((self.local / ".review-limit").read_text(), "3")
        self.assertFalse((reviews / "required.json").exists())
        self.archive_round("final", rev, 9, lead="CHANGES")
        self.archive_round("final", rev, 11, fail=True)
        (self.repo / "fix").write_text("fixed")
        new = self.check_stage("final")
        out = self.cmd(APP, "demo", "--extend-review", "final", "2", stdin="\n")
        self.assertIn("4 → 6 rounds", out)
        self.archive_round("final", new, 11)
        self.assertIn("Final APPROVED", self.cmd(APP, "demo", "--check-reviews", "final"))
        self.cmd(APP, "demo", "--accept-final", stdin="\n", fail=True)
        self.record_review("plan", self.check_stage("plan", passed=True), 13)
        report = self.cmd(APP, "demo", "--check-reviews", "final", fail=True)
        self.assertIn("final: 0/1", report)
        self.assertIn("Final ceiling: 3", report)
        self.cmd(APP, "demo", "--reviews")
        self.assertIn("superseded", (reviews / "README.md").read_text())

    def test_final_decision_guards(self):
        reviews, rev = self.blocked_final(rounds=2)
        for args in (("--accept-final",), ("--extend-review", "final", "1"),
                     ("--accept-final", "--accept-plan"), ("--extend-review", "final", "0"),
                     ("--extend-review", "other", "1"), ("--accept-final", "-f", "2")):
            self.cmd(APP, "demo", *args, stdin="\n", fail=True)
        self.archive_round("final", rev, 7, lead="CHANGES")
        self.archive_round("final", rev, 9, fail=True)
        for text in ("", "yes\n", f"{rev[:12]}\n", "wrongprefix issue\n"):
            self.cmd(APP, "demo", "--accept-final", stdin=text, fail=True)
            self.cmd(APP, "demo", "--extend-review", "final", "2", stdin=text, fail=True)
        self.assertFalse((reviews / "decisions.jsonl").exists())
        self.cmd(APP, "demo", "--extend-review", "final", "2", stdin="\n")
        self.cmd(APP, "demo", "--extend-review", "final", "2", stdin="\n", fail=True)
        self.cmd(APP, "demo", "--accept-final", stdin="\n")
        self.check_stage("final", passed=True)
        self.archive_round("final", rev, 9, codex="CHANGES", fail=True)
        self.operator("--resume-phase", "Late defect in the original scope")
        self.archive_round("final", rev, 9, codex="CHANGES")
        self.check_stage("final")

    def test_final_with_legacy_plan_acceptance(self):
        _, reviews, plan = self.blocked_plan()
        self.cmd(APP, "demo", "--accept-plan", stdin="\n")
        log = reviews / "decisions.jsonl"
        item = json.loads(log.read_text())
        del item["stage"]  # HCO originally recorded plan decisions without a stage
        log.write_text(json.dumps(item) + "\n")
        rev = self.check_stage("final")
        for event in (7, 9, 11):
            self.archive_round("final", rev, event, codex="CHANGES")
        self.cmd(APP, "demo", "--accept-final", stdin="\n")
        report = self.cmd(APP, "demo", "--check-reviews", "final")
        self.assertIn("Plan USER_ACCEPTED", report)
        self.assertIn("Final USER_ACCEPTED", report)
        self.assertIn("3/2 required rounds", report)
        self.operator("--resume-phase", "Correct planning evidence")
        (reviews.parent / "PLAN.md").write_text("New plan")
        new = self.check_stage("plan")
        self.cmd(APP, "demo", "--accept-plan", stdin="\n")
        latest = json.loads((reviews / "decisions.jsonl").read_text().splitlines()[-1])
        self.assertIn("R3-03 check load", latest["findings"])
        self.assertNotIn("Added regression coverage", latest["findings"])
        self.assertIn("final: 0/2", self.cmd(APP, "demo", "--check-reviews", "final", fail=True))

    def test_final_confirmation_race(self):
        reviews, rev = self.blocked_final(limit=2, rounds=2)
        with sp.Popen([APP, "demo", "--accept-final"], env=self.env, cwd=self.repo, text=True,
                      stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE) as process:
            try:
                self.assertTrue(select.select([process.stdout], [], [], 5)[0])
                self.assertIn(rev[:12], process.stdout.readline())
                (self.repo / "updated").write_text("Changed while confirming")
                _, error = process.communicate("\n", timeout=5)
                self.assertNotEqual(process.returncode, 0)
                self.assertIn("changed since review", error)
                self.assertFalse((reviews / "decisions.jsonl").exists())
            finally:
                if process.poll() is None:
                    process.kill()

    def test_final_higher_minimum(self):
        reviews, rev = self.blocked_final()
        self.cmd(APP, "demo", "--init", "-f", "4")
        report = self.cmd(APP, "demo", "--check-reviews", "final", fail=True)
        self.assertIn("Final ceiling: 4", report)
        self.cmd(APP, "demo", "--accept-final", stdin="\n", fail=True)
        self.archive_round("final", rev, 9, codex="CHANGES")
        self.cmd(APP, "demo", "--extend-review", "final", "1", stdin="\n")
        self.archive_round("final", rev, 11, lead="CHANGES")
        self.cmd(APP, "demo", "--accept-final", stdin="\n")
        self.check_stage("final", passed=True)
        self.assertEqual(json.loads((reviews / "required.json").read_text()), {"plan": 1, "final": 4})

    def test_final_decision_invalid_record(self):
        reviews, rev = self.blocked_final()
        self.cmd(APP, "demo", "--accept-final", stdin="\n")
        log = reviews / "decisions.jsonl"
        decision = json.loads(log.read_text())
        for field, value in (("stage", "typo"), ("revision", "0" * 64), ("reply", 100)):
            with self.subTest(field=field):
                log.write_text(json.dumps({**decision, field: value}) + "\n")
                self.cmd(APP, "demo", "--check-reviews", "final", fail=True)

    def test_report_agent_instructions(self):
        self.start_tmux()
        self.attach(self.repo)
        calls = self.team_calls(3)
        for role in ("lead", "review"):
            prompt = next(args[-1] for args in calls if role in args)
            for rule in ("Every planning and final review", "TL;DR", "five-year-old",
                         "Blocker B1", "Goal, Example, Expected, Actual, Impact, Evidence, Fix, Verify",
                         "fenced text diagram", "both verdicts", "risks and recommendation",
                         "without rewriting evidence"):
                self.assertIn(rule, prompt, role)

    def report_fixture(self):
        reviews = self.review_fixture()
        (self.local / ".review-limit").write_text("1")
        issue = """TL;DR One click can place two orders.
Blocker B1 — High — Duplicate order
Goal Place one order per click.
Example The store saved order 42, but the reply arrived late.
Expected One order.
Actual Two orders.
```text
Expected   click -> order 42 -> receipt
Actual     click -> order 42 -> late reply -> retry -> order 43 [break]
```
Impact The customer may pay twice.
Evidence Simulated retry test failed.
Fix Reuse the same order number.
Verify Repeat the test and count one saved order."""
        passed = "TL;DR One click saves one order.\nEvidence The single-click check passed."
        with sqlite3.connect(reviews.parent / "bus/hcom.db") as db:
            for event, body in ((2, issue), (4, passed), (6, passed)):
                db.execute("UPDATE events SET data=json_set(data, '$.text', ?) WHERE id=?", (body, event))
        db.close()
        return reviews, issue, passed

    def test_report_plan_blocker(self):
        reviews, issue, passed = self.report_fixture()
        plan = self.check_stage("plan")
        self.archive_round("plan", plan, 1, codex="CHANGES", assessment=passed, resolution=issue)
        report = self.cmd(APP, "demo", "--check-reviews", "plan", fail=True)
        for part in ("Codex requested changes", "Claude APPROVED / Codex CHANGES", issue,
                     "Accept  ->", "Extend  ->", "Pause   ->"):
            self.assertIn(part, report)
        self.assertNotIn("Report gaps", report)
        page = (reviews / "planning/round-01.md").read_text()
        self.assertLess(page.index("Resolution and open issues"), page.index("Codex comments"))
        self.assertIn("> Actual     click -> order 42", page)
        self.assertIn("Changes requested", page)
        (reviews.parent / "PLAN.md").write_text("Changed after review")
        stale = self.cmd(APP, "demo", "--check-reviews", "plan", fail=True)
        self.assertIn("Previous review only", stale)
        self.assertIn("Accept  ->", stale)

    def test_report_final_and_pass(self):
        reviews, issue, passed = self.report_fixture()
        self.archive_round("plan", self.check_stage("plan"), 3, assessment=passed, resolution=passed)
        report = self.cmd(APP, "demo", "--check-reviews", "plan")
        self.assertIn("Both reviewers approved this version", report)
        self.assertNotIn("Report gaps", report)
        self.assertNotIn("Accept  ->", report)
        self.assertIn("Both approved this round", (reviews / "planning/round-01.md").read_text())
        rev = self.check_stage("final")
        self.archive_round("final", rev, 5, lead="CHANGES", assessment=issue, resolution=issue)
        result = self.cmd(APP, "demo", "--check-reviews", "final", fail=True)
        self.assertIn("Claude requested changes", result)
        self.assertIn("Simulated retry test failed", result)
        self.assertIn("Accept  ->", result)
        self.assertNotIn("Report gaps", result)
        (self.repo / "changed").write_text("new implementation")
        stale = self.cmd(APP, "demo", "--check-reviews", "final", fail=True)
        self.assertIn("implementation changed after review", stale)
        self.assertNotIn("Accept  ->", stale)
        self.assertIn("Extend  ->", stale)

    def test_report_each_blocker_and_role(self):
        reviews, issue, _ = self.report_fixture()
        extra = "\nBlocker B2 — Missing email\nGoal Send a receipt."
        self.archive_round("plan", self.check_stage("plan"), 1, lead="CHANGES", codex="CHANGES",
                           assessment="Blocker B3 — Missing evidence", resolution=issue + extra)
        report = self.cmd(APP, "demo", "--check-reviews", "plan", fail=True)
        self.assertIn("Lead missing TL;DR", report)
        self.assertIn("Summary missing blocker B3", report)
        self.assertIn("Summary blocker 2 missing Example", report)
        self.assertIn("Verify, drawing", report)
        self.assertNotIn("Summary blocker 1 missing", report)
        self.assertNotIn("Codex missing", report)
        self.assertIn("Blocker B2", (reviews / "planning/round-01.md").read_text())

    def test_report_legacy_and_minimum(self):
        self.cmd(APP, "demo", "--init", "-p", "2")
        rev = self.check_stage("plan")
        self.record_review("plan", rev, 1)
        report = self.cmd(APP, "demo", "--check-reviews", "plan", fail=True)
        self.assertIn("more required rounds remain", report)
        self.assertNotIn("requested changes", report)
        self.record_review("plan", rev, 3, codex="CHANGES", legacy=True)
        log = self.local / "demo/reviews/rounds.jsonl"
        original = log.read_bytes()
        report = self.cmd(APP, "demo", "--check-reviews", "plan", fail=True)
        self.assertIn("No explanation was recorded", report)
        self.assertIn("Codex missing report", report)
        self.assertNotIn("No rounds remain", report)
        self.assertEqual(log.read_bytes(), original)

    def test_context_options(self):
        for args in (("--prepare-threshold", "0"), ("--prepare-threshold", "101"),
                     ("--prepare-threshold", "0.75"), ("--context", "bad"),
                     ("--context-interval", "0"), ("--context", "observe", "--list"),
                     ("--context", "auto", "--remove"), ("--context", "observe", "--accept-final")):
            self.cmd(APP, "demo", *args, fail=True)
        self.assertFalse(self.local.exists())
        self.cmd(APP, "demo", "--init", "--context", "assist", "--prepare-threshold", "68")
        path = self.local / "demo/context"
        self.assertEqual(json.loads((path / "settings.json").read_text()),
                         dict(mode="assist", threshold=68, interval=30))
        self.cmd(APP, "demo", "--init", "--prepare-threshold", "90")
        self.assertEqual(json.loads((path / "settings.json").read_text())["mode"], "assist")
        self.cmd(APP, "other", "--init")
        self.assertFalse((self.local / "other/context").exists())
        self.cmd(APP, "other", "--init", "--context", "assist")
        saved = self.local / "other/context/settings.json"
        self.assertEqual(json.loads(saved.read_text())["threshold"], 65)
        self.cmd(APP, "other", "--init", "--prepare-threshold", "75")
        self.cmd(APP, "other", "--init", "--context-interval", "20")
        self.assertEqual(json.loads(saved.read_text())["threshold"], 75)
        self.assertEqual(path.stat().st_mode & 0o077, 0)
        (path / "settings.json").unlink()
        (path / "settings.json").symlink_to(self.ignore)
        self.cmd(APP, "demo", "--init", "--context", "assist", fail=True)
        path.rename(path.with_name("backup"))
        path.symlink_to(self.base)
        self.cmd(APP, "demo", "--init", "--context", "observe", fail=True)
        self.assertFalse((self.base / "settings.json").exists())

    def context_team(self, *options):
        self.start_tmux()
        fake = self.base / "bin/hcom"
        original = fake.read_text()
        fake.write_text(original.replace("with open(os.environ", """from pathlib import Path
home = Path(os.environ['HOME'])
args = sys.argv[1:]
if args[:1] == ['list']:
    print((home / ('members' if args[-1] == '--json' else 'usage')).read_text())
    sys.exit(0)
if args[:1] == ['send']:
    with (home / 'sent').open('a') as out:
        print(json.dumps(args), file=out)
    sys.exit(0)
if args[:1] == ['term']:
    if 'inject' in args:
        (home / 'UNSAFE').touch()
    print(json.dumps(dict(ready=True, prompt_empty=True, input_text='')))
    sys.exit(0)
if args[:1] == ['events']:
    print(json.dumps(dict(id=1,ts=1)))
    sys.exit(0)
with open(os.environ"""))
        self.members = self.base / "members"
        self.members.write_text("[]")
        self.session, _ = self.attach(self.repo, "--context-interval", "1", *options)
        self.team_calls(3)
        self.path = self.local / "demo/context"
        pane = self.cmd("tmux", "display-message", "-p", "-t", self.session + ":lead", "#{pane_id}").strip()
        self.transcript = self.base / "lead.jsonl"
        self.agent = dict(name="lead-bird", tag="lead", tool="claude", session_id="lead",
                          launch_context=dict(process_id="process", pane_id=pane), process_bound=True,
                          status="active", unread_count=0, transcript_path=str(self.transcript))
        self.members.write_text(json.dumps([self.agent]))
        self.messages = self.base / "sent"
        self.addCleanup(self.stop_context)

    def stop_context(self):
        self.cmd(APP, "demo", "--init", "--context", "off")
        self.wait_context(lambda: self.monitor_free())
        self.assertFalse((self.base / "UNSAFE").exists())

    def monitor_free(self):
        import fcntl
        with (self.path / "monitor.lock").open() as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return True
            except BlockingIOError:
                return False

    def wait_context(self, condition):
        for _ in range(150):
            if condition():
                return
            time.sleep(.05)
        self.fail(f"Monitor timed out: {self.context_state()}")

    def context_state(self):
        state = self.path / "state.json"
        return json.loads(state.read_text()) if state.exists() else {}

    def agent_state(self):
        return next(iter(self.context_state().get("agents", {}).values()), {})

    def sample_context(self, pct):
        from datetime import datetime, timezone
        stamp = datetime.now(timezone.utc)
        (self.base / "usage").write_text(json.dumps(dict(context_tokens=pct, context_window=100)))
        with self.transcript.open("a") as file:
            print(json.dumps(dict(type="assistant", sessionId="lead", timestamp=stamp.isoformat(),
                                  message=dict(usage=dict(input_tokens=pct)))), file=file)
        self.wait_context(lambda: self.agent_state().get("last") == stamp.timestamp())

    def test_profile_live_settings(self):
        tree, = self.prepare_workers(1)
        self.cmd(APP, "--install", self.repo)
        profile = self.local / "small.toml"
        profile.write_text('version=1\ncoordination="legacy"\nmax_workers=0\n'
                           '[context]\nmode="observe"\nprepare_threshold=56\ninterval=1\n')
        profile.chmod(0o600)
        sub = self.repo / "sub"
        sub.mkdir()
        session, _ = self.attach(sub, "--config", "small.toml")
        self.path = self.local / "demo/context"
        self.wait_context(lambda: self.context_state().get("config", {}).get("threshold") == 56)
        self.approved_plan()
        self.assertIn("Coordination: legacy", self.cmd(APP, "demo", "-l"))
        self.cmd(APP, "demo", "--worker", "a", tree, fail=True)
        self.assertEqual(len(self.team_calls(3)), 3)
        profile.write_text('version=1\n[context]\nmode="off"\nprepare_threshold=43\n')
        self.attach(self.repo, "--config", "small.toml", project="other")
        self.assertIn("prepare at 43%", self.cmd(APP, "other", "-l"))
        self.cmd(APP, "demo", "--prepare-threshold", "70")
        self.wait_context(lambda: self.context_state()["config"]["threshold"] == 70)
        self.assertIn("prepare at 43%", self.cmd(APP, "other", "-l"))
        self.cmd(APP, "demo", "--init", "-j", "1")
        self.cmd(APP, "demo", "--worker", "a", tree)
        self.wait_for_worker(tree)
        self.assertIn("Workers: 1/1", self.cmd(APP, "demo", "-l"))
        self.cmd(APP, "demo", "--context", "off")
        self.wait_context(self.monitor_free)
        self.cmd(APP, "demo", "--context", "observe")
        self.wait_context(lambda: not self.monitor_free())
        self.assertIn("prepare at 70%, sample every 1s", self.cmd(APP, "demo", "-l"))
        self.cmd("tmux", "kill-session", "-t", session)
        self.wait_context(self.monitor_free)
        self.attach(self.repo, "--context", "off")
        status = self.cmd(APP, "demo", "-l")
        self.assertIn("prepare at 70%, sample every 30s", status)
        self.assertIn("Workers: 0/1", status)

    def test_profile_confirmation_race(self):
        self.start_tmux()
        self.cmd(APP, "--install", self.repo)
        path = self.local / "ask.toml"
        path.write_text("version=1\nyolo=true\nmax_workers=1\n")
        path.chmod(0o600)
        master, slave = pty.openpty()
        try:
            with sp.Popen([APP, "demo", "--config", "ask.toml"], cwd=self.repo, env=self.env,
                          stdin=slave, stdout=sp.PIPE, stderr=sp.STDOUT) as child:
                try:
                    self.assertTrue(select.select([child.stdout], [], [], 4)[0])
                    self.assertIn(b"defaults to YOLO", child.stdout.readline())
                    path.write_text("version=1\nyolo=true\nmax_workers=2\n")
                    os.write(master, b"\n\n")
                    log = child.communicate(timeout=5)[0]
                    self.assertNotEqual(child.returncode, 0)
                    self.assertIn(b"settings changed", log)
                finally:
                    if child.poll() is None:
                        child.kill()
        finally:
            os.close(master)
            os.close(slave)
        self.assertFalse((self.local / "demo").exists())
        self.assertFalse((self.base / "calls").exists())

    def supervisor_state(self, filename="supervisor.json"):
        path = self.path / filename
        return json.loads(path.read_text()) if path.exists() else {}

    def healthy_child(self, previous=None):
        record = self.supervisor_state()
        pulse = self.supervisor_state("heartbeat.json")
        return (record.get("status") == "running" and record["instance"] != previous
                and pulse.get("instance") == record["instance"] and pulse.get("success") and not pulse["error"])

    def monitor_signal(self, field, sig):
        # Signal only the descriptor-verified process in this test's disposable team.
        import hco_context as ctx
        record = self.supervisor_state()
        self.assertTrue(ctx.active_child(self.path, self.context_state()["team"], record,
                                         self.supervisor_state("heartbeat.json")))
        os.kill(record[field], sig)

    def test_supervisor_restart_preserves_team(self):
        self.context_team("--context", "assist", "--prepare-threshold", "69")
        self.sample_context(81)
        self.sample_context(82)
        self.wait_context(self.messages.exists)
        self.wait_context(self.healthy_child)
        token = self.agent_state()["request"]
        note = json.dumps(dict(note="keep", jobs={"CI":"running"}, request=token))
        with patch.dict(self.env, HCOM_DIR=str(self.local/"demo/bus"), HCOM_PROCESS_ID="process"):
            self.cmd(APP, "demo", "--context-agent", "defer", stdin=note)
            self.cmd(APP, "demo", "--restart-monitor", fail=True)
        old = self.supervisor_state()
        panes = ("tmux", "list-panes", "-s", "-t", self.session, "-F", "#{pane_id} #{pane_pid}")
        initial = self.cmd(*panes)
        checkpoint, = [p for p in self.path.glob("*.json") if len(p.stem) == 64]
        saved = checkpoint.read_bytes()
        self.assertIn("successful sweep", self.cmd(APP, "demo", "--restart-monitor"))
        new = self.supervisor_state()
        self.assertEqual(old["parent"], new["parent"])
        self.assertNotEqual(old["child"], new["child"])
        self.assertEqual(new["restarts"], [])
        self.assertTrue(self.healthy_child(old["instance"]))
        self.assertEqual(initial, self.cmd(*panes))
        self.assertEqual(saved, checkpoint.read_bytes())
        self.assertEqual(self.agent_state()["request"], token)
        self.assertEqual(self.context_state()["config"]["threshold"], 69)
        self.assertEqual(len(self.messages.read_text().splitlines()), 1)
        self.assertIn("Supervisor active", self.cmd(APP, "demo", "--diagnose"))

    def test_supervisor_crash_budget(self):
        self.context_team("--context", "observe")
        self.wait_context(self.healthy_child)
        for index, delay in enumerate([1, 2, 4], start=1):
            old = self.supervisor_state()
            self.monitor_signal("child", signal.SIGKILL)
            self.wait_context(lambda: self.supervisor_state()["status"] == "backoff")
            self.assertEqual(self.supervisor_state()["delay"], delay)
            self.wait_context(lambda: self.healthy_child(old["instance"]))
            self.assertEqual(len(self.supervisor_state()["restarts"]), index)
        self.monitor_signal("child", signal.SIGKILL)
        self.wait_context(lambda: self.supervisor_state()["status"] == "exhausted")
        self.wait_context(self.monitor_free)
        self.assertIn("restart limit reached", self.cmd(APP, "demo", "-l"))
        self.attach(self.repo)
        self.assertTrue(self.monitor_free())
        self.assertFalse(self.messages.exists())

    def test_supervisor_restart_guardrails(self):
        import fcntl
        self.context_team("--context", "observe")
        self.wait_context(self.healthy_child)
        old = self.supervisor_state()
        fd = os.open(self.path.parent, os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            self.cmd(APP, "demo", "--restart-monitor", fail=True)
        finally:
            os.close(fd)
        self.cmd(APP, "demo", "--restart-monitor", "--context", "assist", fail=True)
        self.assertFalse((self.path/"restart.json").exists())
        self.monitor_signal("parent", signal.SIGKILL)
        self.wait_context(lambda: "no verified supervisor" in self.cmd(APP, "demo", "-l"))
        self.cmd(APP, "demo", "--restart-monitor", fail=True)
        self.attach(self.repo)
        self.assertFalse(self.monitor_free())
        self.assertEqual(old["instance"], self.supervisor_state("heartbeat.json")["instance"])
        self.cmd(APP, "demo", "--context", "off")
        self.wait_context(self.monitor_free)
        self.cmd(APP, "demo", "--restart-monitor", fail=True)
        self.assertTrue(self.monitor_free())

    def test_supervisor_frozen_monitor(self):
        import hco_context as ctx
        self.context_team("--context", "observe")
        self.wait_context(self.healthy_child)
        initial = self.supervisor_state()
        self.monitor_signal("child", signal.SIGSTOP)
        try:
            pulse = self.supervisor_state("heartbeat.json")
            with ctx.locked(self.path):
                self.assertIn("Supervisor active", self.cmd(APP, "demo", "-l"))
                self.cmd(APP, "demo", "--restart-monitor", fail=True)
            ctx.write(self.path / "heartbeat.json", dict(pulse, success=time.time() - 60))
            self.assertIn("no successful sweep", self.cmd(APP, "demo", "-l"))
            self.cmd(APP, "demo", "--restart-monitor", fail=True)
            ctx.write(self.path / "heartbeat.json", dict(pulse, version=999))
            self.cmd(APP, "demo", "--restart-monitor", fail=True)
            self.assertFalse((self.path / "restart.json").exists())
            self.assertEqual(self.supervisor_state()["child"], initial["child"])
            self.assertFalse(self.monitor_free())
        finally:
            os.kill(initial["child"], signal.SIGCONT)
        self.wait_context(lambda: self.supervisor_state("heartbeat.json").get("version") == ctx.MONITOR_VERSION)

    def test_supervisor_concurrent_restart(self):
        self.context_team("--context", "observe")
        self.wait_context(self.healthy_child)
        self.monitor_signal("child", signal.SIGSTOP)
        cmd = [APP, "demo", "--restart-monitor"]
        with sp.Popen(cmd, cwd=self.repo, env=self.env, text=True, stdout=sp.PIPE, stderr=sp.PIPE) as first:
            try:
                self.wait_context(lambda: (self.path / "restart.json").exists())
                ticket = self.supervisor_state("restart.json")["ticket"]
                self.cmd(*cmd, fail=True)
                self.assertEqual(self.supervisor_state("restart.json")["ticket"], ticket)
            finally:
                self.monitor_signal("child", signal.SIGCONT)
            out, err = first.communicate(timeout=8)
            self.assertEqual(first.returncode, 0, (out, err))
        self.assertEqual(self.supervisor_state()["replacement"], ticket)
        self.assertEqual(self.supervisor_state()["restarts"], [])
        self.assertFalse(self.messages.exists())

    def test_supervisor_failure_and_recovery(self):
        self.context_team("--context", "observe")
        self.wait_context(self.healthy_child)
        self.members.write_text("invalid")
        pulse = lambda: self.supervisor_state("heartbeat.json")
        self.wait_context(lambda: pulse()["error"])
        failed = pulse()
        self.assertLess(failed["success"], failed["attempt"])
        self.assertIn("sweep failed", self.cmd(APP, "demo", "-l"))
        self.cmd(APP, "demo", "--restart-monitor", fail=True)
        self.assertNotEqual(failed["instance"], pulse()["instance"])
        self.assertIsNone(pulse()["success"])
        self.members.write_text(json.dumps([self.agent]))
        self.wait_context(self.healthy_child)
        self.assertFalse(self.messages.exists())

    def test_supervisor_stop_during_backoff(self):
        import hco_context as ctx
        self.stop_team("--context", "observe")
        self.path = self.folder / "context"
        self.wait_context(self.healthy_child)
        before = self.supervisor_state()
        self.monitor_signal("child", signal.SIGKILL)
        self.wait_context(lambda: self.supervisor_state()["status"] == "backoff")
        self.cmd(APP, "demo", "--stop")
        self.wait_context(lambda: not ctx.running(self.path, "supervisor.lock"))
        self.assertTrue(self.monitor_free())
        self.assertEqual(self.supervisor_state()["instance"], before["instance"])

    def test_context_default_launch(self):
        self.start_tmux()
        self.session, _ = self.attach(self.repo)
        self.path = self.local / "demo/context"
        self.wait_context(lambda: self.context_state().get("poll"))
        self.assertEqual(self.context_state()["config"], dict(mode="assist", threshold=65, interval=30))
        self.assertFalse(self.monitor_free())
        self.assertIn("Context: assist, prepare at 65%", self.cmd(APP, "demo", "-l"))
        self.assertEqual(self.attach(self.repo)[0], self.session)
        calls = self.team_calls(3)
        self.assertEqual(len(calls), 3)
        for args in calls:
            if args:
                self.assertIn("--context-agent show", " ".join(args))
        self.cmd(APP, "demo", "--context", "off")
        self.wait_context(self.monitor_free)
        self.assertEqual(self.attach(self.repo)[0], self.session)
        self.assertTrue(self.monitor_free())
        self.assertIn("Context: off", self.cmd(APP, "demo", "-l"))

    def test_context_legacy_reattach(self):
        self.start_tmux()
        self.cmd(APP, "demo", "--init")
        self.path = self.local / "demo/context"
        name = runpy.run_path(str(APP))["session_name"](self.repo, "demo")
        self.cmd("tmux", "new-session", "-d", "-s", name, "-n", "dashboard",
                 "-e", f"HCOM_DIR={self.local / 'demo/bus'}", "sleep", "60")
        self.cmd(APP, "demo", "-l")
        self.assertFalse(self.path.exists())
        self.assertEqual(self.attach(self.repo)[0], name)
        self.wait_context(lambda: self.context_state().get("poll"))
        self.assertEqual(self.context_state()["config"]["mode"], "assist")
        self.assertFalse(self.monitor_free())
        self.stop_context()

    def test_context_saved_mode(self):
        self.start_tmux()
        self.cmd(APP, "demo", "--init", "--context", "observe", "--prepare-threshold", "71")
        session, _ = self.attach(self.repo)
        self.path = self.local / "demo/context"
        self.wait_context(lambda: self.context_state().get("poll"))
        self.assertEqual(self.context_state()["config"], dict(mode="observe", threshold=71, interval=30))
        self.cmd("tmux", "kill-session", "-t", session)
        self.wait_context(self.monitor_free)
        self.attach(self.repo)
        self.assertIn("Context: observe, prepare at 71%", self.cmd(APP, "demo", "-l"))
        self.assertFalse(self.monitor_free())
        self.stop_context()

    def test_context_live_threshold(self):
        self.context_team("--context", "auto", "--prepare-threshold", "90")
        self.sample_context(78)
        self.sample_context(79)
        self.assertFalse(self.messages.exists())
        self.cmd(APP, "demo", "--prepare-threshold", "70")
        self.wait_context(lambda: self.context_state()["config"]["threshold"] == 70)
        self.assertFalse(self.monitor_free())
        self.sample_context(80)
        self.assertFalse(self.messages.exists())
        self.sample_context(81)
        self.wait_context(self.messages.exists)
        sent = json.loads(self.messages.read_text())
        self.assertIn("--no-wake", sent)
        self.assertIn("@lead-bird", sent)
        token = self.agent_state()["request"]
        self.assertEqual(sent[sent.index("--thread") + 1], "context-" + token)
        self.assertIn(token, sent[-1])
        report = self.cmd(APP, "demo", "-l")
        for part in ("assist only", "prepare at 70%", "lead-bird", "81.0%", "Workers: 0/3"):
            self.assertIn(part, report)
        self.assertEqual(len(self.team_calls(3)), 3)
        self.assertEqual(self.attach(self.repo)[0], self.session)
        self.assertEqual(len(self.team_calls(3)), 3)

    def test_context_defer_background_analysis(self):
        self.context_team("--context", "assist")
        self.sample_context(75)
        self.sample_context(76)
        self.wait_context(self.messages.exists)
        self.env.update(HCOM_DIR=str(self.local / "demo/bus"), HCOM_PROCESS_ID="process")
        request = self.agent_state()["request"]
        def reply(action, job, fail=False, token=request):
            data = dict(request=token, jobs={"test": job}, note="Investigating test output", settled=True)
            self.cmd(APP, "demo", "--context-agent", action, stdin=json.dumps(data), fail=fail)
        reply("defer", "running")
        self.sample_context(89)
        self.assertEqual(len(self.messages.read_text().splitlines()), 1)
        for phase in ("running", "finished", "analyzed"):
            reply("ready", phase, fail=True)
        reply("ready", "recorded", fail=True, token="wrong")
        self.cmd(APP, "demo", "--context-agent", "ready",
                 stdin=json.dumps(dict(request=request, jobs={}, note="done", settled=True)), fail=True)
        reply("ready", "recorded")
        self.agent["status"] = "listening"
        self.members.write_text(json.dumps([self.agent]))
        self.wait_context(lambda: self.agent_state().get("phase") == "idle")
        self.agent["status"] = "active"
        self.members.write_text(json.dumps([self.agent]))
        self.wait_context(lambda: self.agent_state().get("phase") == "hold")
        reply("ready", "recorded", fail=True)
        self.assertIn("Investigating test output", self.cmd(APP, "demo", "--context-agent", "show"))
        self.env["HCOM_PROCESS_ID"] = "other"
        self.cmd(APP, "demo", "--context-agent", "show", fail=True)

    def test_context_observe_exit(self):
        self.context_team("--context", "observe")
        self.sample_context(90)
        self.sample_context(91)
        self.assertFalse(self.messages.exists())
        self.assertIn("observing", self.cmd(APP, "demo", "-l"))
        self.cmd("tmux", "kill-session", "-t", self.session)
        self.wait_context(self.monitor_free)
        self.assertFalse(self.messages.exists())

    def test_context_native_recovery(self):
        self.context_team("--context", "off")
        self.assertFalse((self.path / "monitor.lock").exists())
        self.cmd(APP, "demo", "--context", "assist")
        self.sample_context(80)
        self.sample_context(81)
        self.wait_context(self.messages.exists)
        self.env.update(HCOM_DIR=str(self.local / "demo/bus"), HCOM_PROCESS_ID="process")
        old = dict(request=self.agent_state()["request"], note="Test report saved", jobs={}, settled=True)
        self.cmd(APP, "demo", "--context-agent", "checkpoint", stdin=json.dumps(old))
        with self.transcript.open("a") as file:
            print(json.dumps(dict(type="system", subtype="compact_boundary", sessionId="lead",
                                  timestamp="boundary")), file=file)
        self.wait_context(lambda: len(self.messages.read_text().splitlines()) == 2)
        self.assertIn("Native compaction", self.messages.read_text())
        self.assertEqual(self.agent_state()["phase"], "recover")
        self.cmd(APP, "demo", "--context-agent", "ready", stdin=json.dumps(old), fail=True)
        (self.local / "demo/PLAN.md").write_text("new plan")
        shown = self.cmd(APP, "demo", "--context-agent", "show")
        self.assertIn('"outdated": true', shown)
        self.assertIn("Test report saved", shown)
        self.cmd(APP, "demo", "--context-agent", "recovered",
                 stdin=json.dumps(dict(note="New plan requires review", jobs={}, settled=True,
                                      recovery=self.agent_state()["recovery"])))
        self.sample_context(12)
        self.assertEqual(len(self.messages.read_text().splitlines()), 2)
        self.cmd(APP, "demo", "--context", "off")
        self.wait_context(self.monitor_free)
        self.assertIn("Context: off", self.cmd(APP, "demo", "-l"))
        self.assertEqual(len(self.team_calls(3)), 3)

    def test_context_team_restart(self):
        self.context_team("--context", "assist", "--prepare-threshold", "63")
        self.sample_context(70)
        old = self.context_state()["team"]
        self.cmd("tmux", "kill-session", "-t", self.session)
        self.members.write_text("[]")
        self.session, _ = self.attach(self.repo)
        self.wait_context(lambda: self.context_state().get("team", old) != old)
        self.assertEqual(self.context_state()["agents"], {})
        self.assertFalse(self.messages.exists())
        self.assertIn("prepare at 63%", self.cmd(APP, "demo", "-l"))
        launches = [args for args in self.team_calls(6) if args]
        self.assertEqual(len(launches), 4)
        for args in launches:
            self.assertIn("--context-agent show", " ".join(args))

    def test_coordination_adoption(self):
        tree, = self.prepare_workers(1)
        self.cmd(APP, "--install", self.repo)
        old = self.local / "demo"
        old.mkdir()
        (old / "PLAN.md").write_text("Retain existing work")
        (self.local / "PROTOCOL.md").write_text("Custom")
        session, _ = self.attach(self.repo, "--context", "off")
        self.cmd("tmux", "set-environment", "-u", "-t", session, "HCO_COORDINATION")
        self.cmd(APP, "demo", "--coordination", "managed", fail=True)
        self.assertIn("Coordination: legacy", self.cmd(APP, "demo", "-l"))
        self.approved_plan()
        self.assertFalse((old / "coordination").exists())
        self.cmd(APP, "demo", "--worker", "A", tree)
        self.assertFalse(any("--inbox" in " ".join(a) for a in self.team_calls(4)))
        self.cmd("tmux", "kill-session", "-t", session)
        session, _ = self.attach(self.repo, "--coordination", "managed", "--yolo")
        self.assertIn("Coordination: managed", self.cmd(APP, "demo", "-l"))
        self.assertEqual(json.loads(self.cmd(APP, "demo", "--inbox", "list"))["pending"], [])
        self.cmd(APP, "demo", "--coordination", "legacy", fail=True)
        self.assertEqual((old / "PLAN.md").read_text(), "Retain existing work")
        self.assertEqual((self.local / "PROTOCOL.md").read_text(), "Custom")
        self.cmd("tmux", "kill-session", "-t", session)
        session, _ = self.attach(self.repo)
        self.assertIn("Coordination: managed", self.cmd(APP, "demo", "-l"))
        self.cmd("tmux", "kill-session", "-t", session)
        self.attach(self.repo, "--coordination", "legacy")
        self.assertIn("Coordination: legacy", self.cmd(APP, "demo", "-l"))

    def test_coordination_worker_assignment(self):
        tree, = self.prepare_workers(1)
        session, _ = self.attach(self.repo, "--context", "off")
        self.approved_plan()
        self.assertIn("Coordination: managed", self.cmd(APP, "demo", "-l"))
        self.cmd(APP, "demo", "--worker", "A", tree)
        for args in self.team_calls(4):
            if args:
                self.assertIn("--inbox", " ".join(args))
        pending = json.loads(self.cmd(APP, "demo", "--inbox", "list"))["pending"]
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["recipient"], "work-A")
        self.assertEqual(pending[0]["transport"], "launch")
        msg = json.loads(self.cmd(APP, "demo", "--inbox", "show", pending[0]["id"]))
        self.assertEqual(msg["original"]["tree"], str(tree))
        self.cmd("tmux", "kill-window", "-t", session + ":work-A")
        self.cmd(APP, "demo", "--worker", "A", tree, fail=True)

    def test_coordination_cli(self):
        self.context_team("--context", "assist")
        self.wait_context(lambda: self.context_state().get("poll"))
        self.cmd(APP, "demo", "--context", "off")
        self.wait_context(self.monitor_free)
        review = dict(self.agent, name="review-owl", tag="review", session_id="review", tool="codex",
                      launch_context=dict(process_id="review", pane_id=self.cmd(
                          "tmux", "display-message", "-p", "-t", self.session + ":review", "#{pane_id}").strip()))
        self.members.write_text(json.dumps([self.agent, review]))
        self.env.update(HCOM_DIR=str(self.local / "demo/bus"), HCOM_PROCESS_ID="process")
        self.cmd(APP, "other", "--inbox", "list", fail=True)
        # No simulated send receipt. An unknown outcome must never be sent again.
        send = (APP, "demo", "--inbox", "send")
        for _ in range(2):
            self.cmd(*send, stdin=json.dumps(dict(id="report", to=["review"], text="full text")), fail=True)
        self.assertEqual(len(self.messages.read_text().splitlines()), 1)
        self.env.update(HCOM_PROCESS_ID="review")
        items = json.loads(self.cmd(APP, "demo", "--inbox", "list"))["pending"]
        self.assertEqual(items[0]["transport"], "uncertain")
        self.cmd(APP, "demo", "--inbox", "claim", "report", fail=True)

    def test_coordination_two_yolo(self):
        tree, = self.prepare_workers(1)
        first, _ = self.attach(self.repo, "--yolo", "--context", "off")
        other = self.base / "other"
        self.cmd("git", "init", "-q", other)
        second, _ = self.attach(other, "--yolo", "--context", "off")
        self.assertNotEqual(first, second)
        self.approved_plan()
        for repo in (self.repo, other):
            listing = self.cmd(APP, "demo", "-l", cwd=repo)
            self.assertIn("Team permissions: YOLO", listing)
            self.assertIn("Coordination: managed", listing)
        self.cmd(APP, "demo", "--worker", "A", tree)
        self.wait_for_worker(tree)
        mid = json.loads(self.cmd(APP, "demo", "--inbox", "list"))["pending"][0]["id"]
        self.assertEqual(json.loads(self.cmd(APP, "demo", "--inbox", "list", cwd=other))["pending"], [])
        self.cmd(APP, "demo", "--inbox", "show", mid, cwd=other, fail=True)

    def test_coordination_legacy_recovery(self):
        self.context_team("--coordination", "legacy")
        self.sample_context(74)
        self.sample_context(75)
        self.wait_context(self.messages.exists)
        self.env.update(HCOM_DIR=str(self.local / "demo/bus"), HCOM_PROCESS_ID="process")
        with self.transcript.open("a") as file:
            print(json.dumps(dict(type="system", subtype="compact_boundary", sessionId="lead",
                                  timestamp="boundary")), file=file)
        self.wait_context(lambda: self.agent_state().get("phase") == "recover")
        self.cmd(APP, "demo", "--context-agent", "recovered",
                 stdin=json.dumps(dict(note="Legacy reply without an ID", jobs={}, settled=True)))
        self.assertEqual(self.agent_state()["status"], "recovery acknowledged")
