"""Deterministic checks for context telemetry and cooperative handoffs."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import hco_context as ctx


class Context(unittest.TestCase):
    def test_usage_sources(self):
        self.assertEqual(ctx.fraction({"context_usage_ratio": .78}), .78)
        self.assertIsNone(ctx.fraction({"total_tokens": 90, "context_window": 100}))
        for used, window, ratio in ((20, 0, None), (-1, 100, None), (90, 100, .5), (1, 10, 80)):
            self.assertIsNone(ctx.fraction(dict(context_tokens=used, context_window=window,
                                                context_usage_ratio=ratio)))
        with tempfile.TemporaryDirectory() as tmp, patch.object(ctx, "run") as run:
            file = Path(tmp) / "rollout-id.jsonl"
            agent = dict(name="review-test", tool="codex", session_id="id", transcript_path=str(file))
            record = dict(timestamp="1970-01-01T00:00:08Z", type="event_msg", payload=dict(
                type="token_count", info=dict(last_token_usage=dict(total_tokens=82))))
            file.write_text('{"type":"compacted","timestamp":"before"}\n' + json.dumps(record) + '\n{')
            run.return_value = '{"context_tokens":82,"context_window":100}'
            self.assertEqual(ctx.measure(agent), (8, 82, "before"))
            agent["session_id"] = "other"
            self.assertEqual(ctx.measure(agent), (None, None, None))
            agent.update(tool="claude", name="lead-test", session_id="id")
            usage = dict(input_tokens=50, cache_read_input_tokens=30, cache_creation_input_tokens=2)
            record.update(sessionId="id", type="assistant", message=dict(usage=usage))
            file.write_text(json.dumps(record) + '\n' + json.dumps(
                dict(type="system", sessionId="other", subtype="compact_boundary", timestamp="later")))
            self.assertEqual(ctx.measure(agent), (8, 82, None))
            run.return_value = '{"context_tokens":85,"context_window":100}'
            self.assertEqual(ctx.measure(agent), (None, None, None))

    def test_worker_churn(self):
        def agent(tag, pane, tool="claude"):
            return dict(tag=tag, name=tag + "-name", session_id="id", tool=tool, process_bound=True,
                        launch_context=dict(process_id=tag, pane_id=pane))
        team = [agent("lead", "%1"), agent("review", "%2", "codex"), agent("work", "%3"),
                agent("work", "%4"), agent("review", "%1", "codex"), agent("work", "%5")]
        panes = "%1|0|lead|\n%2|0|review|\n%3|0|renamed|A\n%4|1|work-B|B"
        def keys():
            with patch.object(ctx, "run", side_effect=[panes, json.dumps(team)]):
                return {v["role"]: k for k, v in ctx.members("session").items()}
        original = keys()
        self.assertEqual(set(original), {"lead", "review", "work-A"})
        self.assertEqual(len(set(original.values())), 3)
        team[2]["launch_context"]["process_id"] = "replacement"
        new = keys()
        self.assertNotEqual(new["work-A"], original["work-A"])
        self.assertEqual(new["review"], original["review"])

    def test_default_threshold(self):
        state, entry = {}, {"name": "lead"}
        config = dict(ctx.DEFAULTS, mode="assist")
        def sample(t, percent):
            return ctx.observe(state, entry, config, (t, percent, None), 200, True)
        for t in (180, 181):
            self.assertIsNone(sample(t, 64.99))
        self.assertIsNone(sample(182, 65))
        self.assertIsNone(sample(182, 65))
        self.assertIsNotNone(sample(183, 65))
        for t, p in ((184, 52), (185, 52), (186, 70), (187, 70)):
            self.assertIsNone(sample(t, p))
        for t, p in ((188, 51), (189, 51), (190, 65)):
            self.assertIsNone(sample(t, p))
        self.assertIsNotNone(sample(191, 65))

    def test_stale_samples(self):
        state, entry = {}, {"name": "review"}
        def sample(t, p=80, active=True, mode="assist"):
            return ctx.observe(state, entry, dict(ctx.DEFAULTS, mode=mode, threshold=75),
                               (t, p, None), 200, active)
        for t in (10, 186, 186, 186, 80, None, 201, 187):
            self.assertIsNone(sample(t))
        self.assertIsNone(sample(188, active=False))
        self.assertIsNone(sample(188))
        self.assertIsNotNone(sample(189))
        for t in range(190, 195):
            self.assertIsNone(sample(t))
        for t, p in ((195, 59), (196, 56), (197, 77)):
            self.assertIsNone(sample(t, p))
        self.assertIsNotNone(sample(198))
        self.assertIsNone(sample(199, mode="observe"))
        self.assertNotIn("request", entry)

    def test_readiness_fences(self):
        agent = dict(name="lead", status="listening", unread_count=0)
        with patch.object(ctx, "run") as run:
            run.return_value = '{"ready":true,"prompt_empty":false,"input_text":"typing"}'
            self.assertIsNone(ctx.idle_cursor(agent))
            self.assertIsNone(ctx.idle_cursor(dict(agent, unread_count=1)))
            self.assertIsNone(ctx.idle_cursor(dict(agent, status="active")))
            self.assertEqual(run.call_count, 1)
        for now, active, sample in ((60, False, 59), (59, True, 59), (59, False, None)):
            entry = dict(name="lead", request="old", phase="idle", until=60)
            ctx.observe({}, entry, dict(ctx.DEFAULTS, mode="auto"), (sample, 78, None), now, active)
            self.assertEqual(entry["phase"], "hold")
            self.assertNotEqual(entry["request"], "old")

    def test_uncertain_delivery(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / "context"
            path.mkdir(mode=0o700)
            config = dict(ctx.DEFAULTS, mode="auto")
            ctx.write(path / "settings.json", config)
            agents = {"key": dict(name="lead", role="lead", status="active")}
            with (patch.object(ctx, "private_dir", return_value=path),
                  patch.object(ctx, "members", return_value=agents) as roster,
                  patch.object(ctx, "session_key", return_value="team"),
                  patch.object(ctx, "plan_id", return_value="plan"),
                  patch.object(ctx, "measure", side_effect=[(t, 85, None) for t in range(90, 94)]),
                  patch.object(ctx.time, "time", return_value=100),
                  patch.object(ctx, "notify", side_effect=OSError) as send):
                for _ in range(2):
                    ctx.poll(folder, "session", "team", config)
                roster.return_value = {}
                ctx.poll(folder, "session", "team", config)
                roster.return_value = agents
                for _ in range(2):
                    ctx.poll(folder, "session", "team", config)
                send.assert_called_once()
                state = ctx.read(path / "state.json")
                self.assertTrue(any("uncertain" in event[-1] for event in state["events"]))
                self.assertIn("uncertain", state["agents"]["key"]["status"])

    def test_successive_compactions(self):
        state = {}
        entry = dict(name="review", request="prepare")
        first = ctx.observe(state, entry, ctx.DEFAULTS, (None, None, "A"), 100, True)
        second = ctx.observe(state, entry, ctx.DEFAULTS, (None, None, "B"), 101, True)
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.assertNotEqual(first, second)
        self.assertEqual(entry["recovery"], second)
        self.assertIsNone(ctx.observe(state, entry, ctx.DEFAULTS, (None, None, "B"), 102, True))

    def test_closed_recovery(self):
        from contextlib import redirect_stdout
        from io import StringIO
        import hco_phase
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder/"context"
            path.mkdir(mode=0o700)
            ctx.write(path/"state.json", dict(team="team", agents={"key": dict(
                name="lead", phase="recover", recovery="boundary")}))
            ctx.write(path/"key.json", dict(note="start next task", plan="old", jobs={}))
            agents = {"key": dict(role="lead", launch_context=dict(process_id="pid"))}
            data = dict(settled=True, note="handoff restored", jobs={})
            with (patch.dict("os.environ", HCOM_PROCESS_ID="pid", HCOM_DIR=str(folder/"bus")),
                  patch.object(ctx, "private_dir", return_value=path),
                  patch.object(ctx, "members", return_value=agents),
                  patch.object(ctx, "session_key", return_value="team"),
                  patch.object(ctx, "plan_id", return_value="new"),
                  patch.object(hco_phase, "paused", return_value="CLOSED"),
                  patch("sys.stdin", StringIO(json.dumps(data))), redirect_stdout(StringIO()) as out):
                ctx.agent_action(folder, "session", "show")
                ctx.agent_action(folder, "session", "recovered")
                self.assertIn('"outdated": true', out.getvalue())
                self.assertIn("CLOSED. Do not resume", out.getvalue())
                self.assertNotIn("next_candidate", out.getvalue())

    def test_idle_boundary_without_usage_sample(self):
        state = {}
        entry = dict(name="lead")
        ctx.observe(state, entry, ctx.DEFAULTS, (None, None, "historical"), 100, False)
        self.assertNotIn("phase", entry)
        ctx.observe(state, entry, ctx.DEFAULTS, (None, None, "new"), 101, False)
        self.assertEqual(entry["phase"], "recover")
