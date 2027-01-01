"""Real launcher, isolated tmux, local git and synthetic agents. No provider credentials."""

import json
import re
import sqlite3
import unittest
from unittest.mock import patch

import hco_context as ctx
import hco_panel as panel
import test_launcher

APP = test_launcher.APP

FAKE = r"""#!/usr/bin/env python3
import json, os, sys, tty, sqlite3
from pathlib import Path
home = Path(os.environ['HOME'])
bus = Path(os.getenv("HCOM_DIR","."))
args = sys.argv[1:]
if args == ["agy", "--help"]:
    print("agy --hcom-system-prompt")
elif args == ["list", "--json"]:
    assert bus.name == "bus" and bus.parent.name == "demo"
    print((home/"members").read_text())
elif args[:1] == ["term"]:
    print(json.dumps(dict(ready=True, prompt_empty=True, input_text="")))
elif args[:1] == ["send"]:
    if "--from" in args:
        if (home/"fail-notice").exists():
            sys.exit(2)
        with (home/"notice").open("a") as f:
            print(args[args.index("--from")+2], file=f)
        sys.exit()
    target = args[1].split("-")[-1]
    body = {"from": os.environ["HCOM_PROCESS_ID"], "delivered_to":[target],
            "sender_kind":"instance", "text":sys.stdin.read(), "thread":args[args.index("--thread")+1]}
    if "--reply-to" in args:
        body["reply_to_local"] = int(args[args.index("--reply-to")+1])
    with sqlite3.connect(bus/"hcom.db") as db:
        event = db.execute("INSERT INTO events(type,data) VALUES ('message',?)", (json.dumps(body),)).lastrowid
    print(json.dumps(dict(event_id=event,delivered_to=[target])))
else:
    if args and args[0]=="agy":
        (home/"notes").write_text(os.environ["HCOM_NOTES"])
    tty.setraw(0)
    with (home/"calls").open("a") as stream:
        print(json.dumps([os.getcwd(),str(bus),args]),file=stream)
    for _ in range(1 if not args or args[0]=="agy" else 2):
        assert os.read(0,1)==bytes([4])
    with (home/"exits").open("a") as stream:
        print(args[args.index("--tag")+1] if args else "dashboard",file=stream)
"""


class Panel(unittest.TestCase):
    setUp = test_launcher.Launcher.setUp
    cmd = test_launcher.Launcher.cmd
    attach = test_launcher.Launcher.attach
    start_tmux = test_launcher.Launcher.start_tmux
    team_calls = test_launcher.Launcher.team_calls

    def prepare(self):
        self.start_tmux()
        tools = self.base / "bin"
        (tools / "hcom").write_text(FAKE)
        (tools / "agy").write_text(
            '#!/bin/sh\necho "$1" >> "$HOME/agy-calls"\n'
            'if [ "$1" = --version ]; then\n'
            '  if [ -f "$HOME/downgrade" ]; then echo 1.5.30; else echo "${AGY_TEST_VERSION-1.5.31}"; fi\n'
            '  exit 0\nfi\n'
            'if [ "$1" = usage ]; then [ "$2" = --json ] || exit 2; cat "$HOME/quota"; exit $?; fi\n'
            'echo "--model --dangerously-skip-permissions"\necho "gemini-4-neon-xhigh Neon"\n'
        )
        (self.base / "quota").write_text(json.dumps({
            "status": "SUCCESS", "command": {"name": "usage", "data": {"groups": [
                {"buckets": [{"id": "gemini-weekly", "window": "weekly", "remaining_fraction": 1}]}
            ]}}}))
        (tools / "agy").chmod(0o700)
        (tools / "curl").write_text('''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
assert sys.argv[-1] == "https://api.github.com/repos/google-antigravity/antigravity-cli/releases/latest"
with (Path(os.environ["HOME"]) / "release-checks").open("a") as log:
    print("lookup", file=log)
tag = os.environ.get("TEST_RELEASE", "1.5.31")
if tag == "offline":
    sys.exit(6)
print(json.dumps(dict(tag_name=tag, draft=False, prerelease=False,
                      html_url="https://github.com/google-antigravity/antigravity-cli/releases/tag/" + tag)))
sys.stdout.write("200")
''')
        (tools / "curl").chmod(0o700)
        self.cmd(
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "commit",
            "--allow-empty",
            "-qm",
            "base",
        )
        self.cmd(APP, "demo", "--init")
        self.folder = self.local / "demo"
        self.default = self.local / "team.toml"
        self.default.write_text(
            'version = 1\nyolo = true\n[review]\nreviewers=["codex","agy","claude"]\nchair="agy"\n'
        )
        self.default.chmod(0o600)
        (self.base / "members").write_text("[]")

    def launch(self, *args, answers=b"", count=5):
        session, _ = self.attach(self.repo, "--context", "off", *args, answers=answers)
        calls = self.team_calls(count)
        self.roles = {}
        for argv in calls:
            if not argv:
                continue
            tag = argv[argv.index("--tag") + 1]
            role = {"rcodex": "review-codex", "rclaude": "review-claude", "ragy": "review-agy"}.get(tag, tag)
            pane = self.cmd("tmux", "display-message", "-p", "-t", session + ":" + role, "#{pane_id}").strip()
            self.roles[role] = dict(
                name=tag + "-" + tag,
                tag=tag,
                tool="antigravity" if argv[0] == "agy" else argv[0],
                session_id=tag,
                launch_context=dict(process_id=tag, pane_id=pane),
                process_bound=True,
                status="listening",
                unread_count=0,
                held_count=0,
            )
        (self.base / "members").write_text(json.dumps(list(self.roles.values())))
        return calls

    def test_saved_yolo_double_confirmation(self):
        self.prepare()
        original = self.default.read_bytes()
        for answer, expected in ((b"no\n", False), (b"\nNO\n", False), (b"\n\n", True)):
            with self.subTest(answer=answer):
                calls = self.launch(answers=answer)
                self.assertEqual(len(self.roles), 4)
                self.assertIn("working chair", (self.base / "notes").read_text())
                for args in filter(bool, calls):
                    flag = (
                        "--dangerously-bypass-approvals-and-sandbox"
                        if args[0] == "codex"
                        else "--dangerously-skip-permissions"
                    )
                    self.assertEqual(flag in args, expected)
                    if args[0] == "agy":
                        self.assertIn(panel.NEON, args)
                status = self.cmd(APP, "demo", "-l")
                self.assertIn("Team permissions: " + ("YOLO" if expected else "default"), status)
                self.assertIn("agy, codex, claude", status)
                self.assertIn("review (agy): listening", status)
                self.attach(self.repo)
                self.cmd(APP, "demo", "--stop")
                self.assertEqual(
                    (self.base / "exits").read_text().splitlines()[-5:],
                    ["rclaude", "rcodex", "review", "lead", "dashboard"],
                )
                (self.base / "calls").unlink()
                self.assertEqual(self.default.read_bytes(), original)

    def test_settings_precedence(self):
        self.prepare()
        self.cmd(APP, "demo", fail=True)
        self.cmd(APP, "demo", "--no-yolo", "--reviewers", "agy", "--agy-model", "gemini-missing", fail=True)
        self.cmd(APP, "demo", "--panel", "--reviewers", "agy", fail=True)
        path = self.folder / "team.toml"
        path.write_text("version = 1\nyolo = false\n")
        path.chmod(0o600)
        calls = self.launch("--reviewers", "agy,codex", count=4)
        self.assertFalse(any(flag.startswith("--dangerously-") for args in calls for flag in args))
        self.assertIn("review-codex", self.roles)
        path.write_text("bad")
        self.cmd(APP, "demo", "-l")
        self.cmd(APP, "demo", "--stop")
        (self.base / "calls").unlink()
        path.unlink()
        self.launch("--no-yolo", "--reviewers", "agy", count=3)
        self.assertEqual(set(self.roles), {"lead", "review"})

    def test_config_rejections(self):
        self.prepare()
        for text in (
            'yolo="yes"',
            "oops=1",
            '[review]\nreviewers=["agy","agy"]',
            '[review]\nreviewers=["claude","claude"]',
            '[review]\nreviewers=["agy"]\nchair="claude"',
        ):
            self.default.write_text("version = 1\n" + text)
            with self.assertRaises(ValueError):
                panel.settings(self.default)
        self.default.unlink()
        self.default.symlink_to(self.folder / "PLAN.md")
        with self.assertRaises(ValueError):
            panel.settings(self.default)

    def profile(self, name, body):
        path = self.local / name
        path.write_text("version = 1\n" + body)
        path.chmod(0o600)
        return path

    def test_profile_flag_order(self):
        self.prepare()
        self.default.write_text("bad automatic file")
        path = self.profile("heavy.toml", 'yolo=true\nmax_workers=6\nplan_reviews=3\nfinal_reviews=3\n'
                            'coordination="legacy"\n[context]\nmode="assist"\nprepare_threshold=65\ninterval=30\n'
                            '[review]\nreviewers=["codex"]\n')
        original = path.read_bytes()
        select = ("--config", "heavy.toml")
        flags = ("--no-yolo", "-j", "0", "-p", "2", "-f", "4", "--coordination", "managed",
                 "--context", "off", "--prepare-threshold", "55", "--context-interval", "9",
                 "--reviewers", "agy,codex", "--agy-model", panel.NEON)
        for arguments in (select + flags, flags + select):
            with self.subTest(arguments=arguments):
                calls = self.launch(*arguments, count=4)
                self.assertFalse(any(a.startswith("--dangerously-") for args in calls for a in args))
                self.assertIn("initial feature limit is 0", str(calls))
                self.assertIn("planning 2, final 4", str(calls))
                snapshot = ctx.read(self.folder / "launch.json")
                self.assertEqual(snapshot["context"], dict(mode="off", threshold=55, interval=9))
                status = self.cmd(APP, "demo", "-l")
                for part in ("Launch profile: heavy.toml", "Workers: 0/0", "agy, codex", "plan 0/2, final 0/4"):
                    self.assertIn(part, status)
                self.cmd(APP, "demo", "--config", "heavy.toml", fail=True)
                self.cmd(APP, "demo", "--stop")
                (self.base / "calls").unlink()
                self.assertEqual(path.read_bytes(), original)

    def test_profile_switch(self):
        self.prepare()
        self.cmd(APP, "demo", "--init", "-j", "4", "-p", "2", "--prepare-threshold", "78")
        paths = [self.folder / name for name in ("max-workers", "reviews/required.json", "context/settings.json")]
        initial = [p.read_bytes() for p in paths]
        heavy = self.profile("heavy.toml", 'yolo=true\nmax_workers=6\nplan_reviews=3\n[context]\nprepare_threshold=51\n')
        self.profile("light.toml", 'final_reviews=2\n')
        self.profile("team.toml", 'max_workers=7\n[context]\ninterval=17\n')
        self.profile("demo/team.toml", '[context]\nprepare_threshold=61\n')
        for args, limit, plan, final, threshold, interval in (
            (("--config", "heavy.toml", "--yolo", "-j", "2"), 2, 3, 1, 51, 30),
            (("--config", "light.toml"), 4, 2, 2, 78, 30),
            ((), 7, 2, 1, 61, 17),
        ):
            calls = self.launch(*args, answers=b"\nno\n" if "--yolo" in args else b"", count=3)
            self.assertFalse(any(a.startswith("--dangerously-") for argv in calls for a in argv))
            heavy.write_text("invalid after launch")
            self.attach(self.repo)
            status = self.cmd(APP, "demo", "-l")
            self.assertIn(f"Workers: 0/{limit}", status)
            self.assertIn(f"plan 0/{plan}, final 0/{final}", status)
            self.assertIn(f"prepare at {threshold}%, sample every {interval}s", status)
            self.cmd(APP, "demo", "--stop")
            (self.base / "calls").unlink()
            self.assertEqual([p.read_bytes() for p in paths], initial)
            check = self.cmd(APP, "demo", "--check-reviews", "plan", fail=True)
            self.assertIn(f"0/{plan}", check)

    def test_profile_roster(self):
        self.prepare()
        with (self.base / "bin/agy").open("a") as script:
            script.write('echo "gemini-custom Custom"\n')
        self.profile("custom.toml", '[review]\nreviewers=["codex","agy"]\nagy_model="gemini-custom"\n')
        for options, count, expected in (
            (("--panel", "--config", "custom.toml"), 5, "gemini-custom"),
            (("--config", "custom.toml", "--agy-model", panel.NEON), 4, panel.NEON),
            (("--reviewers", "codex", "--config", "custom.toml"), 3, None),
        ):
            with self.subTest(options=options):
                calls = self.launch(*options, count=count)
                models = [a[a.index("--model") + 1] for a in calls if a and a[0] == "agy"]
                self.assertEqual(models, [expected] if expected else [])
                self.cmd(APP, "demo", "--stop")
                (self.base / "calls").unlink()

    def test_profile_rejections(self):
        self.prepare()
        for value in ('max_workers=true', 'plan_reviews=0', 'final_reviews=0.5', 'coordination="mixed"',
                      '[context]\nmode="run"', '[context]\ninterval=0', '[context]\nprepare_threshold=101',
                      '[context]\nunknown=1', 'goal="work"', 'stop=true', '[context]\nmax_reminders=0',
                      '[context]\nrecovery_seconds=false', '[context]\nreminder_seconds=0',
                      '[context]\nalert_seconds=86401'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                panel.settings(self.profile("bad.toml", value))
        for args in (("--config", "../x.toml"), ("--config", "/x.toml"), ("--config", "demo/x.toml"),
                     ("--config", "x.toml", "--config", "y.toml"), ("--config", "x.toml", "--init"),
                     ("--config", "x.toml", "--stop"), ("--config", "x.toml", "-l")):
            self.cmd(APP, "demo", *args, fail=True)
        with self.assertRaisesRegex(AssertionError, "Missing launch profile"):
            self.attach(self.repo, "--config", "missing.toml")
        self.profile("legacy.toml", 'coordination="legacy"')
        with self.assertRaisesRegex(AssertionError, "conflicts with saved coordination"):
            self.attach(self.repo, "--config", "legacy.toml")
        (self.local / ".review-limit").write_text("2")
        self.profile("large.toml", "final_reviews=3")
        with self.assertRaisesRegex(AssertionError, "exceed the repository limit"):
            self.attach(self.repo, "--config", "large.toml")
        self.assertFalse((self.folder / "launch.json").exists())
        self.assertFalse((self.base / "calls").exists())

    def test_agy_version_boundary(self):
        with patch.object(panel, "agy_identity", return_value=("/fake/agy",)) as identity:
            for version in (b"1.5.31\n", b"1.6.4", b"v1.10.0", b"agy version 2.0.0"):
                with self.subTest(version=version), patch.object(panel.sp, "check_output", return_value=version):
                    executable, parsed = panel.verify_agy()
                    self.assertEqual(executable, identity.return_value)
                    self.assertGreaterEqual(parsed, panel.MIN_AGY)
            for version in (b"1.5.9", b"1.5.30", b"0.99.99", b"1.4.999", b"", b"unknown", b"1.6",
                            b"1.5.31-rc1", b"1.6.4\n1.5.30", b"language_server 2.40.0", b"\xff"):
                with self.subTest(version=version), patch.object(panel.sp, "check_output", return_value=version):
                    with self.assertRaisesRegex(ValueError, "WARNING:.*SSD wear.*1.5.31"):
                        panel.verify_agy()
            for error in (OSError(), panel.sp.TimeoutExpired("agy", 5), panel.sp.CalledProcessError(1, "agy")):
                with self.subTest(error=type(error)), patch.object(panel.sp, "check_output", side_effect=error):
                    with self.assertRaisesRegex(ValueError, "WARNING:.*agy update"):
                        panel.verify_agy()
            identity.side_effect = [("/first/agy",), ("/replacement/agy",)]
            with patch.object(panel.sp, "check_output", return_value=b"1.6.4"):
                with self.assertRaisesRegex(ValueError, "changed during verification"):
                    panel.verify_agy()

    def test_agy_launch_refusal(self):
        self.prepare()
        calls = self.base / "agy-calls"
        for version, options, answer in (
            ("1.5.30", ("--panel", "--no-yolo"), b""),
            ("1.5.11", ("--yolo",), b"\n\n"),
            ("unknown", ("--reviewers", "codex,agy", "--no-yolo"), b""),
        ):
            with self.subTest(version=version):
                self.env["AGY_TEST_VERSION"] = version
                with self.assertRaisesRegex(AssertionError, "WARNING: refusing to launch agy.*SSD wear"):
                    self.attach(self.repo, *options, answers=answer)
                self.assertEqual(calls.read_text().splitlines(), ["--version"])
                calls.unlink()
                self.assertFalse((self.base / "calls").exists())
        self.launch("--no-yolo", "--reviewers", "codex,claude", count=4)
        self.assertFalse(calls.exists())
        self.assertFalse((self.base / "release-checks").exists())
        self.cmd(APP, "demo", "--stop")

    def test_agy_release_metadata(self):
        data = dict(tag_name="v1.10.0", draft=False, prerelease=False,
                    html_url="https://github.com/google-antigravity/antigravity-cli/releases/tag/v1.10.0")
        def response(**changes):
            return json.dumps(dict(data, **changes)).encode() + b"\n200"
        with patch.object(panel.sp, "check_output", return_value=response()) as fetch:
            self.assertEqual(panel.latest_agy(), (1, 10, 0))
            self.assertIn("--max-time", fetch.call_args.args[0])
            self.assertIn("Cache-Control: no-cache", fetch.call_args.args[0])
        for raw in (response(draft=True), response(prerelease=True), response(draft=0),
                    response(tag_name="1.6.4-rc1"), response(html_url="https://example.org/release"),
                    b"{}\n200", b"null\n200", b"bad\n200", b"[]\n200", b"", b"{}\n403",
                    b"{}\n429", b"{}\n503", response()[:-3] + b"302"):
            with self.subTest(raw=raw), patch.object(panel.sp, "check_output", return_value=raw):
                with self.assertRaisesRegex(ValueError, "WARNING: refusing to launch agy"):
                    panel.latest_agy()
        for error in (FileNotFoundError(), panel.sp.TimeoutExpired("curl", 8), panel.sp.CalledProcessError(6, "curl")):
            with self.subTest(error=type(error)), patch.object(panel.sp, "check_output", side_effect=error):
                with self.assertRaisesRegex(ValueError, "api.github.com"):
                    panel.latest_agy()

    def test_agy_latest_required(self):
        self.prepare()
        self.env["TEST_RELEASE"] = "1.6.4"
        self.profile("gemini.toml", '[review]\nreviewers=["agy"]\n')
        for version, options, answer in (
            ("1.5.31", ("--panel", "--no-yolo"), b""),
            ("1.6.3", ("--yolo",), b"\n\n"),
            ("1.6.5", ("--config", "gemini.toml"), b""),
        ):
            with self.subTest(version=version):
                self.env["AGY_TEST_VERSION"] = version
                with self.assertRaisesRegex(AssertionError, f"Installed {version}, latest stable 1.6.4"):
                    self.attach(self.repo, *options, answers=answer)
                self.assertFalse((self.base / "calls").exists())
        self.env["AGY_TEST_VERSION"] = "1.6.4"
        self.env["TEST_RELEASE"] = "offline"
        with self.assertRaisesRegex(AssertionError, "Latest release check failed"):
            self.attach(self.repo, "--no-yolo")
        self.assertEqual((self.base / "agy-calls").read_text().splitlines(), ["--version"] * 4)
        self.assertFalse((self.base / "calls").exists())
        self.env["TEST_RELEASE"] = "1.6.4"
        self.launch("--no-yolo")
        self.env["TEST_RELEASE"] = "offline"
        self.attach(self.repo)
        self.cmd(APP, "demo", "-l")
        self.cmd(APP, "demo", "--stop")
        self.assertEqual((self.base / "release-checks").read_text().splitlines(), ["lookup"] * 5)
        with self.assertRaisesRegex(AssertionError, "Latest release check failed"):
            self.attach(self.repo, "--no-yolo")

    def test_agy_launch_recheck(self):
        self.prepare()
        with (self.base / "bin/agy").open("a") as script:
            script.write('if [ "$1" = models ]; then touch "$HOME/downgrade"; fi\n')
        with self.assertRaisesRegex(AssertionError, "WARNING: refusing to launch agy.*1.5.30"):
            self.attach(self.repo, "--no-yolo")
        self.assertEqual((self.base / "agy-calls").read_text().splitlines(),
                         ["--version", "usage", "--help", "models", "--version"])
        self.assertFalse((self.base / "calls").exists())
        self.assertFalse((self.folder / "launch.json").exists())

    def test_agy_version_changes_after_lookup(self):
        self.prepare()
        binary = self.base / "bin/agy"
        binary.write_text(binary.read_text().replace("echo 1.5.30", "echo 1.6.3") +
                          'if [ "$1" = models ]; then touch "$HOME/downgrade"; fi\n')
        self.env.update(AGY_TEST_VERSION="1.6.4", TEST_RELEASE="1.6.4")
        with self.assertRaisesRegex(AssertionError, "version changed after the latest release check"):
            self.attach(self.repo, "--no-yolo")
        self.assertFalse((self.base / "calls").exists())

    def test_agy_usage(self):
        path = self.base / "sample.jsonl"
        path.write_text(
            json.dumps(dict(type="CHECKPOINT", created_at="previous"))
            + "\n"
            + json.dumps(
                dict(
                    type="PLANNER_RESPONSE",
                    created_at="1970-01-01T00:00:15Z",
                    input_tokens=40,
                    cache_read_tokens=25,
                    output_tokens=12,
                )
            )
        )
        agent = dict(
            name="review-foo", tool="antigravity", transcript_path=str(path), session_id=self.base.name
        )
        with patch.object(ctx, "run", return_value='{"context_tokens":65,"context_window":100}'):
            self.assertEqual(ctx.measure(agent), (15, 65, "previous"))
            agent["session_id"] = "other"
            self.assertEqual(ctx.measure(agent), (None, None, None))

    def act(self, seat, action, fail=False, **data):
        self.env["HCOM_PROCESS_ID"] = self.roles[seat]["tag"]
        return self.cmd(
            APP,
            "demo",
            "--panel-action",
            action,
            stdin=json.dumps(dict(request=self.event, **data)),
            fail=fail,
        )

    def test_full_panel(self):
        self.prepare()
        self.launch("--no-yolo")
        self.env["HCOM_DIR"] = str(self.folder / "bus")
        with sqlite3.connect(self.folder / "bus/hcom.db") as db:
            db.execute("CREATE TABLE events(id INTEGER PRIMARY KEY, type TEXT, data TEXT)")
            db.execute("INSERT INTO events(type,data) VALUES('life','{}')")
        chair = "review"
        peer = "review-codex"
        roles = list(self.roles.keys() - {"lead"})
        for stage in ("plan", "final"):
            with self.subTest(stage=stage):
                self.env["HCOM_PROCESS_ID"] = "lead"
                request = dict(
                    id=stage,
                    to=[chair],
                    kind="review",
                    text="Review this snapshot",
                    stage=stage,
                    base=self.cmd("git", "rev-parse", "HEAD").strip(),
                )
                msg = json.loads(self.cmd(APP, "demo", "--inbox", "send", stdin=json.dumps(request)))
                self.event = msg["routes"][0]["event"]
                self.env["HCOM_PROCESS_ID"] = "review"
                self.cmd(APP, "demo", "--inbox", "claim", stage)
                self.act(chair, "open")
                self.act(peer, "draft", text="Secret draft")
                self.assertNotIn("Secret draft", self.act(chair, "status"))
                self.act(chair, "allocate", fail=True, tasks={})
                for role in set(roles) - {peer}:
                    self.act(role, "draft", text=role)
                self.act(chair, "allocate", tasks={r: "Inspect " + r for r in roles})
                self.act(peer, "wait", owner="lead", reason="tests", event="results", next="later")
                self.assertIn("results", self.act("lead", "status"))
                self.assertNotIn("Secret draft", self.act("lead", "status"))
                self.act(chair, "signal", event="results", evidence="other job")
                self.assertIn("results", self.act("lead", "status"))
                self.act("lead", "signal", event="results", evidence="tests.log")
                self.assertIn("tests.log", self.act(peer, "status"))
                self.assertIn("dependencies {}", self.act("lead", "status"))
                self.act("lead", "signal", fail=True, event="results", evidence="other")
                for role in roles:
                    self.act(role, "result", verdict="APPROVED", text="verified", blockers="")
                proposal = dict(
                    recommendation="Proceed after tests",
                    findings="Evidence: passed",
                    verify="Repeat the tests",
                    dissent="None",
                )
                self.act(chair, "propose", fail=True, **dict(proposal, recommendation=" "))
                self.act(chair, "propose", **proposal)

                def sha():
                    return re.search(r'"sha256": "(\w+)"', self.act(peer, "status"))[1]

                old = sha()
                self.act(peer, "confirm", sha256=old)
                self.act(chair, "deliver", fail=True)
                self.act(peer, "challenge", text="What about Windows?")
                self.act(chair, "respond", role=peer, text="Linux only")
                self.act(peer, "confirm", fail=True, sha256=old)
                new = sha()
                for role in roles:
                    self.act(role, "confirm", sha256=new)
                if stage == "plan":
                    # Fail after sealing but before HCOM dispatch, then recover via retry.
                    report = self.folder / f"reviews/panel/plan/{self.event}/CRITIQUE.md"
                    report.parent.mkdir(parents=True)
                    report.write_text("conflicting file")
                    self.act(chair, "deliver", fail=True)
                    with panel.inbox.database(self.folder, readonly=True) as db:
                        self.assertTrue(panel.current(db)["sent"])
                        saved = panel.inbox.details(db, f"panel-{self.event}")
                        self.assertEqual(saved["deliveries"][0]["transport"], "queued")
                        self.assertEqual(saved["original"]["reply_to"], self.event)
                    self.assertEqual(report.read_text(), "conflicting file")
                    report.unlink()
                    self.cmd(APP, "demo", "--inbox", "retry", f"panel-{self.event}")
                    self.assertEqual(panel.digest(report.read_text()), new)
                self.act(chair, "deliver")
                self.act(chair, "deliver")
                self.cmd(APP, "demo", "--inbox", "complete", stage, stdin='{"result":"verdict delivered"}')
                self.env["HCOM_PROCESS_ID"] = "lead"
                reply = f"panel-{self.event}"
                self.cmd(APP, "demo", "--inbox", "claim", reply)
                entry = dict(
                    request=self.event,
                    reply=self.event + 1,
                    stage=stage,
                    lead="APPROVED",
                    revision=self.revision(stage),
                    assessment="ok",
                    response="ok",
                    resolution="ok",
                )
                for bad in [dict(entry, codex="APPROVED"), dict(entry, reply=99)]:
                    self.cmd(APP, "demo", "--record-review", stdin=json.dumps(bad), fail=True)
                self.cmd(APP, "demo", "--record-review", stdin=json.dumps(entry))
                self.assertIn("APPROVED", self.cmd(APP, "demo", "--check-reviews", stage))
                report = self.folder / f"reviews/panel/{stage}/{self.event}/CRITIQUE.md"
                self.assertIn("Panel recommendation", report.read_text())
                report.unlink()
                self.cmd(APP, "demo", "--reviews")
                self.assertEqual(panel.digest(report.read_text()), new)
                if stage == "final":
                    record = ctx.read(self.folder/"phase.json")
                    self.assertEqual(record["state"], "CLOSING")
                    handoff = json.dumps(dict(version=record["version"], revision=entry["revision"],
                        summary="passed", evidence="CI log", risks="none", verify="run CI", settled=True,
                        checks=[dict(name="CI", status="PASS")]))
                    self.cmd(APP, "demo", "--close-phase", stdin=handoff, fail=True)
                self.cmd(APP, "demo", "--inbox", "complete", reply, stdin='{"result":"archived"}')
        self.cmd(APP, "demo", "--close-phase", stdin=handoff)
        self.assertEqual(ctx.read(self.folder/"phase.json")["state"], "CLOSED")
        self.act(chair, "open", fail=True)
        self.assertEqual(len((self.folder / "reviews/rounds.jsonl").read_text().splitlines()), 2)

    def revision(self, stage):
        import runpy

        return runpy.run_path(str(APP))["review_revision"](self.folder, stage)

    def test_single_managed_receipts(self):
        self.prepare()
        self.default.unlink()
        calls = self.launch(count=3)
        for args in filter(bool, calls):
            self.assertIn("HCO-VERDICT", args[-1])
        self.env.update(HCOM_DIR=str(self.folder / "bus"), HCOM_PROCESS_ID="lead")
        with sqlite3.connect(self.folder / "bus/hcom.db") as db:
            db.execute("""CREATE TABLE events(id INTEGER PRIMARY KEY, type TEXT, data TEXT,
                        instance TEXT GENERATED ALWAYS AS (json_extract(data, '$.from')),
                        timestamp TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%f+00:00')))""")
            db.execute("INSERT INTO events(type,data) VALUES('life','{}')")
        db.close()
        base = self.cmd("git", "rev-parse", "HEAD").strip()
        for stage in ("plan", "final"):
            revision = self.revision(stage)
            target = f"{stage} {revision} {base}"
            request = dict(id=stage, to=["review"], kind="review", stage=stage, revision=revision,
                           text=f"Check the evidence\nHCO-REVIEW {target}", base=base)
            def send(body):
                out = self.cmd(APP, "demo", "--inbox", "send", stdin=json.dumps(body))
                return json.loads(out)["routes"][0]["event"]
            event = send(request)
            self.env["HCOM_PROCESS_ID"] = "review"
            self.cmd(APP, "demo", "--inbox", "claim", stage)
            reply = dict(request, to=["lead"], id=stage+"-reply", reply_to=event,
                         text=f"TL;DR Checked\nEvidence test\nHCO-VERDICT {target} APPROVED")
            answer = send(reply)
            self.cmd(APP, "demo", "--inbox", "complete", stage, stdin='{"result":"sent verdict"}')
            self.env["HCOM_PROCESS_ID"] = "lead"
            self.cmd(APP, "demo", "--inbox", "claim", reply["id"])
            row = dict(stage=stage, revision=revision, request=event, reply=answer,
                       lead="APPROVED", codex="APPROVED", assessment="checked", response="ok", resolution="done")
            original = self.roles["review"]["session_id"]
            self.roles["review"]["session_id"] = "different"
            (self.base / "members").write_text(json.dumps(list(self.roles.values())))
            self.cmd(APP, "demo", "--record-review", stdin=json.dumps(row), fail=True)
            self.roles["review"]["session_id"] = original
            (self.base / "members").write_text(json.dumps(list(self.roles.values())))
            self.cmd(APP, "demo", "--record-review", stdin=json.dumps(row))
            self.assertIn(stage.title()+" APPROVED", self.cmd(APP, "demo", "--check-reviews", stage))
            self.cmd(APP, "demo", "--inbox", "complete", reply["id"], stdin='{"result":"archived"}')

    def test_failed_wake_keeps_pending_seats(self):
        self.prepare()
        self.launch("--no-yolo")
        self.env.update(HCOM_DIR=str(self.folder / "bus"), HCOM_PROCESS_ID="lead")
        with sqlite3.connect(self.folder / "bus/hcom.db") as db:
            db.execute("CREATE TABLE events(id INTEGER PRIMARY KEY, type TEXT, data TEXT)")
            db.execute("INSERT INTO events(type,data) VALUES('life','{}')")
        request = dict(id="start", to=["review"], kind="review", text="Check",
                       stage="plan", base=self.cmd("git", "rev-parse", "HEAD").strip())
        self.event = json.loads(self.cmd(APP, "demo", "--inbox", "send",
                                        stdin=json.dumps(request)))["routes"][0]["event"]
        fault = self.base / "fail-notice"
        fault.touch()
        self.act("review", "open")
        fault.unlink()
        self.act("review", "wake")
        self.assertFalse((self.base / "notice").exists())
        with panel.inbox.database(self.folder) as db:
            self.assertEqual(set(panel.current(db)["notify"]), {"review-claude", "review-codex"})
            db.execute("UPDATE notices_v1 SET stamp=0")
        self.act("review-codex", "draft", text="Already done")
        self.act("review", "wake")
        self.assertEqual((self.base / "notice").read_text().splitlines(), ["@rclaude-rclaude"])
        with panel.inbox.database(self.folder, readonly=True) as db:
            self.assertEqual(panel.current(db)["notify"], {})

    def test_registration_and_stale_revision(self):
        self.prepare()
        self.launch("--no-yolo")
        self.env.update(HCOM_DIR=str(self.folder / "bus"), HCOM_PROCESS_ID="lead")
        with sqlite3.connect(self.folder / "bus/hcom.db") as db:
            db.execute("CREATE TABLE events(id INTEGER PRIMARY KEY, type TEXT, data TEXT)")
            db.execute("INSERT INTO events(type,data) VALUES('life','{}')")
        self.roles["review-codex"]["session_id"] = None
        members = self.base / "members"
        members.write_text(json.dumps(list(self.roles.values())))
        request = dict(
            id="start",
            to=["review"],
            kind="review",
            text="Check plan",
            stage="plan",
            base=self.cmd("git", "rev-parse", "HEAD").strip(),
        )
        msg = json.loads(self.cmd(APP, "demo", "--inbox", "send", stdin=json.dumps(request)))
        self.event = msg["routes"][0]["event"]
        self.act("review", "open")
        self.assertIn("@rcodex-rcodex", (self.base / "notice").read_text())
        peer = self.roles["review-codex"]
        peer["session_id"] = "first-turn"
        members.write_text(json.dumps(list(self.roles.values())))
        self.act("review-codex", "draft", text="First turn")
        peer["session_id"] = "replacement"
        members.write_text(json.dumps(list(self.roles.values())))
        self.act("review", "draft", fail=True, text="must reject replacement")
        peer["session_id"] = "first-turn"
        members.write_text(json.dumps(list(self.roles.values())))
        (self.folder / "PLAN.md").write_text("changed")
        self.act("review", "draft", fail=True, text="must reject stale revision")
        self.assertFalse((self.folder / "reviews/rounds.jsonl").exists())

    def test_minority_blocker(self):
        roles = panel.seats(list(panel.CLIENTS))
        state = dict(
            version=1,
            request=1,
            seats=roles,
            revision="a" * 40,
            stage="plan",
            drafts={},
            results={},
            tasks={},
            confirmations={},
            waits={},
            challenges={},
            responses={},
        )

        def submit(role, action, **data):
            panel.step(state, role, action, dict(request=1, **data))

        for role in roles:
            submit(role, "draft", text="Independent")
        submit("review", "allocate", tasks={r: "own" for r in roles})
        for role in roles:
            submit(
                role,
                "result",
                text="evidence",
                verdict="APPROVED",
                blockers="B1 data loss" if role == "review-codex" else "",
            )
        submit(
            "review",
            "propose",
            recommendation="Verify",
            findings="Observation",
            verify="reproduce",
            dissent="Codex objects",
        )
        for role in roles:
            submit(role, "confirm", sha256=panel.digest(state["report"]))
        self.assertEqual(panel.verified(state), "CHANGES")
        self.assertIn("B1 data loss", state["report"])
        state["report"] += "tampered"
        with self.assertRaises(ValueError):
            panel.verified(state)

    def test_compaction_stall_recovery(self):
        """Round 370: the updated report needs a deferred seat and a compacted seat."""
        import time
        self.prepare()
        with self.default.open("a") as out:
            out.write("[context]\nrecovery_seconds=1\nreminder_seconds=60\nmax_reminders=2\n")
        self.launch("--no-yolo")
        self.env.update(HCOM_DIR=str(self.folder / "bus"), HCOM_PROCESS_ID="lead")
        with sqlite3.connect(self.folder / "bus/hcom.db") as db:
            db.execute("CREATE TABLE events(id INTEGER PRIMARY KEY, type TEXT, data TEXT)")
            db.execute("INSERT INTO events VALUES(369,'life','{}')")
        request = dict(id="round2", to=["review"], kind="review", text="Review plan", stage="plan",
                       base=self.cmd("git", "rev-parse", "HEAD").strip())
        msg = json.loads(self.cmd(APP, "demo", "--inbox", "send", stdin=json.dumps(request)))
        self.event = msg["routes"][0]["event"]
        self.assertEqual(self.event, 370)
        self.env["HCOM_PROCESS_ID"] = "review"
        self.cmd(APP, "demo", "--inbox", "claim", "round2")
        self.act("review", "open")
        seats = self.roles.keys() - {"lead"}
        for role in seats:
            self.act(role, "draft", text=role)
        self.act("review", "allocate", tasks={r:"inspect" for r in seats})
        for role in seats:
            self.act(role, "result", verdict="CHANGES", blockers="order", text="evidence")
        proposal = dict(recommendation="reorder", findings="order", verify="test", dissent="none")
        self.act("review", "propose", **proposal)
        def state():
            with panel.inbox.database(self.folder, readonly=True) as db:
                return panel.current(db)
        old = panel.digest(state()["report"])
        self.act("review-claude", "confirm", sha256=old)
        self.act("review-codex", "challenge", text="wrong order")
        self.act("review", "respond", role="review-codex", text="fixed")
        self.act("review", "propose", **dict(proposal, recommendation="new order"))
        sha = panel.digest(state()["report"])
        self.assertNotEqual(sha, old)
        self.act("review", "confirm", sha256=sha)
        saved = state()
        keys = saved["owners"]
        entries = {key:dict(role=r, name=self.roles[r]["name"], status="waiting") for r,key in keys.items()}
        entries[keys["review-codex"]].update(phase="deferred", request="prep", plan=saved["revision"])
        entries[keys["review-claude"]].update(phase="recover", recovery="boundary")
        entries[keys["lead"]].update(phase="deferred", request="leadprep", plan=saved["revision"])
        path = self.folder/"context/state.json"
        ctx.write(path, dict(team=saved["team"], agents=entries))
        launch = ctx.read(self.folder/"launch.json")
        self.assertEqual(launch["context"]["max_reminders"], 2)
        launch["context"]["mode"] = "assist"
        ctx.write(self.folder/"launch.json", launch)
        self.act("review", "wake")
        self.assertEqual(set(state()["notify"]), {"review-codex", "review-claude"})
        notice = self.base/"notice"
        notice.write_text("")
        self.env.pop("HCOM_PROCESS_ID")
        before = path.read_bytes()
        diagnosis = self.cmd(APP, "demo", "--diagnose")
        self.assertIn("panel #370 verify critique during preparation", diagnosis)
        self.assertIn("restore checkpoint", diagnosis)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(notice.read_text())
        self.cmd(APP, "demo", "--context-interval", "1")
        self.addCleanup(self.cmd, APP, "demo", "--context", "off")
        def wait_for(count):
            for _ in range(150):
                if len(notice.read_text().splitlines()) >= count:
                    return
                time.sleep(.05)
            self.fail(str(ctx.read(path)))
        wait_for(2)
        self.assertCountEqual(notice.read_text().splitlines(), ["@rcodex-rcodex", "@rclaude-rclaude"])
        self.cmd(APP, "demo", "--recover")
        self.assertEqual(len(notice.read_text().splitlines()), 2)
        self.assertIn("Coordination health", self.cmd(APP, "demo", "-l"))
        self.act("review-codex", "confirm", sha256=old, fail=True)
        self.act("review-codex", "confirm", sha256=sha)
        self.act("review-claude", "confirm", sha256=sha, fail=True)
        self.cmd(APP, "demo", "--context-agent", "recovered", stdin=json.dumps(
            dict(note="verified", settled=True, jobs={}, recovery="boundary")))
        wait_for(3)
        self.assertEqual(notice.read_text().splitlines()[-1], "@rclaude-rclaude")
        self.act("review-claude", "confirm", sha256=sha)
        self.act("review", "deliver")
        self.env["HCOM_PROCESS_ID"] = "lead"
        receipt = json.loads(self.cmd(APP, "demo", "--inbox", "claim", "panel-370"))
        self.assertEqual(receipt["original"]["reply_to"], 370)
        self.assertIn("CHANGES", receipt["original"]["text"])
