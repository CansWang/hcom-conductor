"""Private tmux teams with synthetic HCOM clients and model catalogs."""
import json
import unittest
from unittest.mock import patch

import hco_panel as panel
import test_launcher
import test_models
import test_panel
import test_quota
import test_replacement

APP = test_launcher.APP
CARD = """
[lead]
provider = "codex"
model = "gpt-astra"
version = "latest"
effort = "high"
[workers]
provider = "codex"
max = 2
[review]
chair = "second"
[[review.seats]]
id = "first"
provider = "codex"
model = "gpt-astra"
version = "6.2"
effort = "high"
[[review.seats]]
id = "second"
provider = "agy"
[review.fallback.second]
remaining_below = 30
provider = "codex"
model = "gpt-astra"
version = "6.3"
effort = "high"
"""


class Roles(unittest.TestCase):
    setUp = test_launcher.Launcher.setUp
    cmd = test_launcher.Launcher.cmd
    attach = test_launcher.Launcher.attach
    start_tmux = test_launcher.Launcher.start_tmux
    team_calls = test_launcher.Launcher.team_calls
    prepare_workers = test_launcher.Launcher.prepare_workers
    approved_plan = test_launcher.Launcher.approved_plan
    record_review = test_launcher.Launcher.record_review
    prepare = test_panel.Panel.prepare
    profile = test_panel.Panel.profile
    launch = test_panel.Panel.launch
    failure = test_models.Models.failure
    act = test_panel.Panel.act
    request = test_replacement.Replacement.request

    def test_two_provider_fallback(self):
        self.prepare()
        test_models.catalogs(self)
        (self.base / "bin/claude").unlink()
        path = self.profile("team.toml", CARD)
        (self.base / "quota").write_text(json.dumps(test_quota.usage(.25)))
        calls = self.launch(count=4)
        by_tag = {a[3]: a for a in calls if a}
        self.assertEqual([a[0] for a in by_tag.values()], ["codex"] * 3)
        self.assertIn("gpt-6.3-astra", by_tag["review"])
        self.assertIn("gpt-6.2-astra", by_tag["rcodex"])
        self.assertIn("--hcom-system-prompt", by_tag["lead"])
        self.assertIn("Workers: 0/2", self.cmd(APP, "demo", "-l"))
        self.assertEqual(path.read_text(), "version = 1\n" + CARD)
        self.cmd(APP, "demo", "--stop")

    def test_duplicate_clients_independent_votes(self):
        self.prepare()
        test_models.catalogs(self)
        self.profile("team.toml", CARD)
        def launch_four(*args, **kwargs):
            kwargs["count"] = 6
            return test_panel.Panel.launch(self, *args, "--reviewers", "codex,codex,codex,codex",
                                           "--role-model", "R3", "gpt-astra", "6.2", "high", **kwargs)

        with patch.object(self, "prepare"), patch.object(self, "launch", side_effect=launch_four):
            test_replacement.Replacement.start(self)
        self.assertEqual(set(self.roles), {"lead", "review", "review-codex", "review-codex2", "review-codex3"})
        self.assertFalse((self.base / "agy-calls").exists())
        self.assertIn("gpt-6.2-astra", next(a for a in self.team_calls(6) if "rcodex2" in a))
        test_replacement.Replacement.propose(self)
        with panel.inbox.database(self.folder, readonly=True) as db:
            state = panel.current(db)
        self.assertEqual(panel.verified(state), "APPROVED")
        del state["confirmations"]["review-codex2"]
        with self.assertRaisesRegex(ValueError, "Incomplete panel"):
            panel.verified(state)
        self.act("review", "deliver")
        self.env["HCOM_PROCESS_ID"] = "lead"
        self.cmd(APP, "demo", "--inbox", "claim", f"panel-{self.event}")
        row = dict(request=self.event, reply=self.event + 1, stage="plan", lead="APPROVED",
                   revision=state["revision"], assessment="Checked", response="Agreed", resolution="Clear")
        self.cmd(APP, "demo", "--record-review", stdin=json.dumps(row))
        report = self.folder / "reviews/planning/round-01.md"
        self.assertIn("Codex lead", report.read_text())
        self.assertIn("APPROVED", self.cmd(APP, "demo", "--check-reviews", "plan"))

    def test_task_override_frozen(self):
        trees = self.prepare_workers(2)
        test_models.catalogs(self)
        self.cmd(APP, "demo", "--init")
        card = self.profile("team.toml", '[workers]\nprovider="codex"\n[workers.tasks.A]\nprovider="claude"\n')
        self.attach(self.repo, "--context", "off", "--task-worker", "B", "codex",
                    "--role-model", "worker_B", "gpt-astra", "latest", "high", "--yolo")
        self.approved_plan()
        card.unlink()
        test_models.catalogs(self, upgrade=True)
        for task, tree in zip("AB", trees):
            self.cmd(APP, "demo", "--worker", task, tree)
        calls = [a for a in self.team_calls(5) if "work" in a]
        self.assertIn("--dangerously-skip-permissions", next(a for a in calls if a[0] == "claude"))
        worker = next(a for a in calls if a[0] == "codex")
        self.assertIn("gpt-6.3-astra", worker)
        self.assertIn("--dangerously-bypass-approvals-and-sandbox", worker)
        self.assertIn("--hcom-prompt", worker)

    def test_agy_lead_and_cli_precedence(self):
        self.prepare()
        test_models.catalogs(self)
        self.profile("other.toml", CARD)
        self.folder.rename(self.local / "previous")  # Initial goals require a fresh feature.
        calls = self.launch("--lead", "agy", "--config", "other.toml", "--workers", "claude",
                            "--reviewers", "codex", "Build it", count=3)
        lead = next(a for a in calls if "lead" in a)
        self.assertEqual(lead[0], "agy")
        self.assertIn(panel.NEON, lead)
        self.assertIn("Build it", lead[-1])
        self.assertIn("lead", (self.base / "notes").read_text())
        self.cmd(APP, "demo", "--stop")

    def test_invalid_seat_ids(self):
        self.prepare()
        self.profile("team.toml", CARD.replace('id = "first"', 'id = "second"'))
        self.assertIn("Duplicate", self.failure())
        self.assertFalse((self.base / "calls").exists())

    def test_agy_worker_rechecks_version(self):
        self.prepare()
        self.default.unlink()
        self.launch("--workers", "agy", count=3)
        self.approved_plan()
        tree = self.base / "worker"
        self.cmd("git", "worktree", "add", "-q", "--detach", tree)
        (self.base / "downgrade").touch()
        self.assertIn("SSD wear", self.failure("--worker", "A", tree))
        self.assertEqual(json.loads(self.cmd(APP, "demo", "--inbox", "list"))["pending"], [])
        (self.base / "downgrade").unlink()
        self.cmd(APP, "demo", "--worker", "A", tree)
        worker = next(a for a in self.team_calls(4) if "work" in a)
        self.assertEqual(worker[0], "agy")
        self.assertIn("Claim launch assignment", worker[worker.index("--hcom-prompt") + 1])

    def test_named_pin_and_fallback_override(self):
        self.prepare()
        test_models.catalogs(self)
        self.profile("team.toml", CARD)
        (self.base / "quota").write_text(json.dumps(test_quota.usage(.25)))
        calls = self.launch("--seat-fallback", "second", "25", "codex", "gpt-astra", "6.2", "high",
                            "--role-model", "first", "gpt-astra", "6.3", "high", count=4)
        self.assertEqual(next(a for a in calls if "review" in a)[0], "agy")
        self.assertIn("gpt-6.3-astra", next(a for a in calls if "rcodex" in a))
        self.cmd(APP, "demo", "--stop")
