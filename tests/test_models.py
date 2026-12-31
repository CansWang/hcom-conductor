"""Use the real launcher with private tmux and deterministic model catalogs."""
import json
import os
import pty
import subprocess as sp
import unittest
from unittest.mock import patch

import hco_panel as panel
import test_launcher
import test_panel
import test_replacement

APP = test_launcher.APP
CARD = """
[models.lead]
family="opus"
version="5.6"
effort="xhigh"
[models.worker]
family="sonnet"
version="latest"
effort="medium"
[models.review_claude]
family="opus"
version="5.6"
effort="high"
[models.review_codex]
family="gpt-astra"
version="latest"
effort="high"
[models.review_agy]
family="gemini-neon"
version="4"
effort="xhigh"
"""


def catalogs(case, *, upgrade=False, retired=False, opus55=None):
    for name in ("claude", "codex"):
        tool = case.base / "bin" / name
        tool.unlink()
        if name == "claude":
            ids = ["claude-opus-5-6"] + ([] if retired else ["claude-sonnet-5-6"])
            if upgrade:
                ids.append("claude-sonnet-5-7")
            models = [dict(resolvedModel=model, supportedEffortLevels=["medium", "high", "xhigh"])
                      for model in ids]
            if opus55 is not None:
                models.append(dict(resolvedModel="claude-opus-5-5", supportedEffortLevels=opus55))
            reply = dict(type="control_response", response=dict(request_id="hco", response=dict(models=models)))
            query = 'assert json.loads(input())["request"]["subtype"] == "initialize"'
        else:
            ids = ["gpt-6.2-astra"] + ([] if retired else ["gpt-6.3-astra"])
            if upgrade:
                ids.append("gpt-6.4-astra")
            models = [dict(model=m, supportedReasoningEfforts=[dict(reasoningEffort="high")]) for m in ids]
            reply = dict(id=2, result=dict(data=models))
            query = '''assert [json.loads(input())["method"] for _ in range(3)] == ["initialize", "initialized", "model/list"]
print('{"id":1,"result":{}}')'''
        tool.write_text(f'#!/usr/bin/env python3\nimport json\n{query}\nprint({json.dumps(reply)!r})\n')
        tool.chmod(0o700)


class Models(unittest.TestCase):
    setUp = test_launcher.Launcher.setUp
    cmd = test_launcher.Launcher.cmd
    start_tmux = test_launcher.Launcher.start_tmux
    team_calls = test_launcher.Launcher.team_calls
    attach = test_launcher.Launcher.attach
    operator = test_launcher.Launcher.operator
    launch = test_panel.Panel.launch
    prepare = test_panel.Panel.prepare
    profile = test_panel.Panel.profile
    approved_plan = test_launcher.Launcher.approved_plan
    record_review = test_launcher.Launcher.record_review
    prepare_workers = test_launcher.Launcher.prepare_workers
    drop = test_replacement.Replacement.drop

    def test_five_roles(self):
        self.prepare()
        catalogs(self)
        self.default.write_text(self.default.read_text() + CARD)
        self.profile("demo/team.toml", '[models.lead]\nfamily="opus"\nversion="5.6"\neffort="medium"\n')
        calls = self.launch("--no-yolo")
        args = {a[a.index("--tag")+1]: a for a in calls if a}
        for tag, model in [("lead","claude-opus-5-6"), ("rclaude","claude-opus-5-6"),
                           ("rcodex","gpt-6.3-astra"), ("review","gemini-4-neon-xhigh")]:
            self.assertEqual(args[tag][args[tag].index("--model")+1], model)
        for tag, effort in [("lead", "medium"), ("rclaude", "high")]:
            self.assertEqual(args[tag][args[tag].index("--effort")+1], effort)
        self.assertIn('model_reasoning_effort="high"', args["rcodex"])
        self.assertNotIn("--effort", args["review"])
        self.default.write_text("invalid after launch")
        self.attach(self.repo)
        status = self.cmd(APP, "demo", "-l")
        self.assertIn("worker: sonnet latest -> claude-sonnet-5-6 (effort medium", status)
        self.assertEqual(status.count("pinned at launch"), 5)
        self.cmd(APP, "demo", "--role-model", "lead", "opus", "5.6", "high", fail=True)

    def test_missing_live_pins(self):
        self.prepare()
        catalogs(self)
        self.profile("team.toml", CARD)
        self.launch(count=3)
        target = self.cmd("tmux", "list-sessions", "-F", "#{session_name}").strip()
        line = self.cmd("tmux", "show-environment", "-t", target, "HCO_PANEL")
        config = json.loads(line.partition("=")[2])
        config["models"]["worker"]["effort"] = "high"
        self.cmd("tmux", "set-environment", "-t", target, "HCO_PANEL", json.dumps(config))
        self.assertIn("changed or missing", self.failure("-l"))
        self.cmd("tmux", "set-environment", "-u", "-t", target, "HCO_PANEL")
        self.assertIn("changed or missing", self.failure("--replace-reviewer", "review", "--dry-run"))

    def test_override_order(self):
        self.prepare()
        catalogs(self)
        path = self.profile("other.toml", CARD)
        original = path.read_bytes()
        flags = ("--role-model", "review_codex", "gpt-astra", "6.2", "high")
        for options in (flags + ("--config","other.toml"), ("--config","other.toml") + flags):
            calls = self.launch(*options, count=3)
            self.assertIn("gpt-6.2-astra", next(a for a in calls if a and a[0]=="codex"))
            self.assertEqual(path.read_bytes(), original)
            self.cmd(APP, "demo", "--stop")
            (self.base / "calls").unlink()

    def test_frozen_worker(self):
        tree, = self.prepare_workers(1)
        catalogs(self)
        self.cmd(APP, "demo", "--init")
        path = self.profile("team.toml", CARD)
        self.attach(self.repo, "--context", "off")
        self.approved_plan()
        path.unlink()
        catalogs(self, upgrade=True, retired=True)
        self.cmd(APP, "demo", "--worker", "A", tree, fail=True)
        self.assertEqual(json.loads(self.cmd(APP,"demo","--inbox","list"))["pending"], [])
        catalogs(self, upgrade=True)
        self.cmd(APP, "demo", "--worker", "A", tree)
        worker = next(a for a in self.team_calls(4) if "work" in a)
        self.assertEqual(worker[worker.index("--model")+1], "claude-sonnet-5-6")
        self.assertEqual(worker[worker.index("--effort")+1], "medium")

    def test_frozen_replacement(self):
        self.prepare()
        catalogs(self)
        self.default.write_text(self.default.read_text() + CARD)
        # Reuse the replacement fixture without repeating its initial setup.
        with patch.object(self, "prepare"):
            test_replacement.Replacement.start(self)
        self.drop("review-codex")
        self.default.unlink()
        catalogs(self, upgrade=True, retired=True)
        self.assertIn("unavailable", self.failure(*self.replace, "--dry-run"))
        catalogs(self, upgrade=True)
        self.assertIn("Verified fresh", self.operator(*self.replace))
        call = self.team_calls(6)[-1]
        self.assertIn("gpt-6.3-astra", call)
        self.assertIn('model_reasoning_effort="high"', call)

    def failure(self, *args):
        master, slave = pty.openpty()
        try:
            p = sp.run([APP, "demo", *args], cwd=self.repo, env=self.env,
                               stdin=slave, capture_output=True, text=True, timeout=8)
            self.assertNotEqual(p.returncode, 0)
            return p.stderr
        finally:
            os.close(master)
            os.close(slave)

    def test_fail_closed(self):
        self.prepare()
        catalogs(self)
        self.default.write_text(self.default.read_text() + CARD)
        for args, error in [
            (("worker","sonnet","5.7","medium"),"unavailable"),
            (("review_codex","gpt-astra","latest","max"),"does not support"),
            (("review_agy","gemini-neon","4","low"),"unavailable"),
            (("review_agy","gemini-neon","4","xhigh","--agy-model",panel.NEON),"Choose"),
            (("unknown","opus","5.6","high"),"Unknown model role"),
        ]:
            with self.subTest(args=args):
                self.assertIn(error, self.failure("--no-yolo", "--role-model", *args))
        self.assertFalse((self.base / "calls").exists())

    def test_strict_profile_and_catalog(self):
        self.prepare()
        for bad in ('version=5.6', 'version="5.6"\nextra=1', 'version="default"', 'version="5.6"\neffort="high"'):
            path = self.profile("team.toml", '[models.lead]\nfamily="opus"\neffort="xhigh"\n'+bad)
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                panel.settings(path)
        with patch.object(panel,"catalog_reply",return_value=None), self.assertRaisesRegex(ValueError, "cannot verify"):
            panel.catalog("claude")
        spec = dict(family="gemini-neon", version="latest", effort="xhigh")
        choices = {"gemini-9-neon-xhigh": [], "gemini-10-neon-xhigh": [], "gemini-11-pro-xhigh": []}
        self.assertEqual(panel.resolve_model("review_agy", spec, choices), "gemini-10-neon-xhigh")
