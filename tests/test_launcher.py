"""Use disposable Git repositories, a private tmux socket and simulated agents."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import pty
import shlex
import shutil
import subprocess as sp
import tempfile
import time
import unittest

APP = Path(__file__).resolve().parents[1] / "hcom-project"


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

    def cmd(self, *argv, cwd=None, fail=False):
        result = sp.run(argv, env=self.env, cwd=cwd or self.repo,
                        capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode == 0, not fail, (argv, result.stdout, result.stderr))
        return result.stdout

    def test_first_launch(self):
        self.cmd(APP, "demo", "Initial request", "--init")
        self.assertEqual(self.ignore.read_bytes(), b"/.hcom-local/\n")
        self.assertEqual(self.cmd("git", "status", "--porcelain"), "?? .gitignore\n")
        feature = self.local / "demo"
        self.assertEqual({p.name for p in feature.iterdir()},
                         {"PLAN.md", "STATUS.md", "bus", "reviews", "reports"})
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
with open(os.environ['HOME'] + '/calls', 'a') as stream:
    print(json.dumps([os.getcwd(), os.environ['HCOM_DIR'], sys.argv[1:]]), file=stream)
time.sleep(45)
""")
        fake.chmod(0o700)
        for name in ("codex", "claude"):
            (tools / name).symlink_to(fake)

    def attach(self, repo, *args):
        master, slave = pty.openpty()
        try:
            with sp.Popen([APP, "demo", *args], cwd=repo, env=self.env,
                          stdin=slave, stdout=slave, stderr=slave) as client:
                try:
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
                self.assertIn(str(Path(bus).parent / "PLAN.md"), args[-1])
