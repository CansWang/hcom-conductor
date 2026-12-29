"""Offline coordination drill. Exercise the same schedules against a trusted HCO checkout."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from unittest.mock import patch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--scratch", required=True, type=Path)
    args = parser.parse_args()
    source = args.source.resolve()
    if not all((source / name).is_file() for name in ("hco_context.py", "hco_inbox.py", "hco_panel.py", "hco_phase.py")):
        parser.error("Supply a trusted checkout containing all four HCO modules")
    sys.path.insert(0, str(source))
    import hco_context as ctx
    import hco_inbox as inbox
    import hco_panel as panel

    # Synthetic sessions and bus only. Fail any unanticipated HCOM invocation.
    agents = {role: (role, dict(name=role + "-test", role=role, status="listening",
                                held_count=0, unread_count=0))
              for role in ("lead", "review", "review-claude")}
    peer = "review-claude"
    calls = []
    clock = [100]
    original = ctx.run
    real_run = subprocess.run

    def run(*cmd, **kwargs):
        if cmd[:2] == ("hcom", "term"):
            return json.dumps(dict(ready=True, prompt_empty=True, input_text=""))
        if cmd[:2] == ("hcom", "send"):
            calls.append(next(x for x in cmd if x.startswith("@")))
            return "sent"
        return original(*cmd, **kwargs)

    def simulate(argv, **kwargs):
        if argv[0] == "hcom":
            if argv[1] != "send":
                raise RuntimeError("Unexpected HCOM invocation")
            raise subprocess.TimeoutExpired("simulated wake", 8)
        return real_run(argv, **kwargs)

    with tempfile.TemporaryDirectory(dir=args.scratch) as directory, ExitStack() as stack:
        root = Path(directory).resolve()
        stack.enter_context(patch.dict(os.environ, dict(HOME=str(root), PATH=os.defpath,
                                                       GIT_CONFIG_NOSYSTEM="1", LANG="C.UTF-8"), clear=True))
        subprocess.run(["git", "init", "-q", root], check=True)
        (root / ".gitignore").write_text("/.hcom-local/\n")
        subprocess.run(["git", "-C", root, "-c", "user.name=Drill", "-c", "user.email=test@example.org",
                        "commit", "--allow-empty", "-qm", "base"], check=True)
        folder = root / ".hcom-local/demo"
        (folder / "bus").mkdir(parents=True)
        (folder / "PLAN.md").write_text("Synthetic handoff")
        (folder / "context").mkdir(mode=0o700)
        with sqlite3.connect(folder / "bus/hcom.db") as bus:
            bus.execute("CREATE TABLE events(id INTEGER PRIMARY KEY, type TEXT, data TEXT)")
            bus.execute("INSERT INTO events VALUES(1,'life','{}')")
        inbox.configure(folder, None, new=True)
        stack.enter_context(patch.object(ctx, "session_key", return_value="team"))
        stack.enter_context(patch.object(ctx, "members", return_value={k: a for k, a in agents.values()}))
        stack.enter_context(patch.object(ctx, "run", side_effect=run))
        stack.enter_context(patch.object(subprocess, "run", side_effect=simulate))
        stack.enter_context(patch.object(ctx.time, "time", side_effect=lambda: clock[0]))
        revision = ctx.plan_id(folder)
        path = folder / "context/state.json"
        ctx.write(path, dict(team="team", agents={role: dict(role=role, status="watching") for role in agents}))
        state = dict(team="team", owners={r: r for r in agents}, request=663, stage="plan",
                     revision=revision, base=ctx.run("git", "-C", root, "rev-parse", "HEAD"),
                     seats={"review":"agy", peer:"claude"}, drafts={"review":"saved"},
                     tasks={}, notify={peer:peer}, waits={})
        with inbox.database(folder) as db:
            inbox.import_events(folder, db, agents)
            inbox.put(db, panel.ACTIVE, json.dumps(state))
        panel.wake(folder, "session", "team", agents)
        with inbox.database(folder, readonly=True) as db:
            retained = peer in panel.current(db)["notify"]

        def poll(stamp):
            clock[0] = stamp
            inbox.sweep(folder, "session", "team", agents)
            return ctx.read(path)["watchdog"]

        agents[peer][1]["status"] = "active"
        initial = poll(101)
        quiet = not calls and initial["health"] == "WAITING"
        overdue = poll(702)
        quiet = quiet and not calls
        agents[peer][1]["status"] = "listening"
        poll(884)
        poll(885)
        one = calls == ["@review-claude-test"]
        calls.clear()
        with inbox.database(folder) as db:
            inbox.put(db, panel.ACTIVE, "null")
            inbox.submit(db, dict(id="report", text="check me", revision=revision, stage="plan"),
                         "test", peer, {"lead":"lead"})
        note = folder / "context/lead.json"
        ctx.write(note, dict(jobs={"test":"finished"}))
        poll(900)
        protected = not calls
        ctx.write(note, dict(jobs={"test":"recorded"}))
        poll(901)
        released = calls == ["@lead-test"]
        with inbox.database(folder) as db:
            inbox.transition(db, "report", "lead", "lead", "claim", None, {}, lambda stage: revision)
            inbox.transition(db, "report", "lead", "lead", "complete", "reviewed", {}, lambda stage: revision)
            for mid, dep in (("A", "B"), ("B", "A")):
                inbox.submit(db, dict(id=mid, text="blocked", after=[dep]), "test", peer, {"lead":"lead"})
        calls.clear()
        cycle = poll(902)
        checks = {
            "failed panel notice retained": retained,
            "healthy wait stayed quiet": quiet,
            "active without progress flagged": any("no recorded progress" in issue for issue in overdue["issues"]),
            "one reminder to the idle owner": one,
            "wait for test analysis then notify once": protected and released,
            "circular prerequisites reported without sends":
                not calls and any("Circular inbox wait" in item for item in cycle["issues"]),
        }
        for label, ok in checks.items():
            print("PASS" if ok else "FAIL", label)
        return int(not all(checks.values()))


if __name__ == "__main__":
    sys.exit(main())
