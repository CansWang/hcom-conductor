"""Live handoff benchmark. Use --live only with an approved scratch budget."""

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess as sp
import time
from pathlib import Path

import lookup
from isolate import command
from scenarios import (
    ARMS,
    CLOSED,
    JOBS,
    RULE_IDS,
    TASKS,
    checks,
    messages,
    oracle,
    score,
)

ROOT = Path(__file__).resolve().parents[2]
GIT = ["git", "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid"]
LIMIT = 7500


def save(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def fingerprint(src):
    return hashlib.sha256(src.encode()).hexdigest()[:12]


def parse(text):
    try:
        return json.JSONDecoder().raw_decode(text[text.index("{") :])[0]
    except ValueError:
        return {}


def code(text):
    body = re.search(r"```(?:python|py)?\s*\n(.*?)```", text, re.DOTALL)
    return (body.group(1) if body else text).strip() + "\n"


def judge(room, source, task, app):
    # Expected values never enter the code sandbox.
    harness = """
import json
fn = globals()[NAME]
answers = []
for args in CASES:
    try:
        answers.append(fn(*args))
    except Exception as err:
        answers.append(type(err).__name__)
print(json.dumps(answers))
""".replace("NAME", repr("lookup" if task == "lut" else "balance")).replace(
        "CASES", repr(checks(task))
    )
    cmd = command(room, source, ["/usr/bin/python3", "-IB", "-"], offline=True)
    try:
        raw = sp.check_output(
            cmd, input=app + "\n" + harness, text=True, timeout=5, stderr=sp.DEVNULL
        )
        values = json.loads(raw)
        if isinstance(values, list) and len(values) == len(oracle(task)):
            return values
    except (sp.SubprocessError, ValueError):
        pass
    return ["execution failed"] * len(oracle(task))


class Arm:
    def __init__(self, args, room, result):
        self.source = args.source
        self.task, self.mode = args.task, args.arm
        self.room, self.result = room, result
        self.spec = TASKS[self.task]
        self.messages = messages(self.task)
        self.repo = room / "repo"
        for path in (
            self.repo,
            room / "home/.claude",
            room / "home/.codex",
            room / "temp",
            room / "judge",
        ):
            path.mkdir(parents=True)
        self.fold = self.repo / ".hcom-local/demo"
        self.sessions, self.totals = {}, {}
        self.closed, self.journal = [], []
        self.log = {
            "task": self.task,
            "arm": self.mode,
            "calls": [],
            "rounds": [],
            "boundaries": [],
            "journal": self.journal,
            "rules": [],
            "events": [],
            "reads": [],
            "errors": [],
        }
        self.strategy = args.strategy
        self.case = args.case
        if self.strategy:
            self.log.update(strategy=self.strategy, case=self.case)
        self.origin = time.monotonic()

    def mark(self, action):
        self.log["events"].append([round(time.monotonic() - self.origin, 3), action])
        save(self.result / "progress.json", self.log)
        print(self.task, self.mode, *self.log["events"][-1], flush=True)

    def run(self, *args, data="", timeout=30):
        job = sp.run(
            command(self.room, self.source, list(args)),
            input=data,
            text=True,
            check=False,
            capture_output=True,
            timeout=timeout,
        )
        if job.returncode:
            raise RuntimeError(job.stderr[-800:] + job.stdout[-200:])
        return job.stdout.strip()

    def ctrl(self, op, actor="lead", **kwargs):
        obj = dict(mode=self.mode, op=op, actor=actor, **kwargs)
        return json.loads(self.run("python3", "-B", "/opt/adapter.py", data=json.dumps(obj)))

    def send(self, actor, to, mid, text, **kw):
        result = self.ctrl("send", actor, to=to, id=mid, text=text, **kw)
        if result["route"] != "routed":
            raise RuntimeError(result)
        return result["event"]

    def get(self, actor, mid, action="claim"):
        return self.ctrl("read", actor, id=mid, action=action)["text"]

    def close(self, actor, mid):
        self.ctrl("complete", actor, id=mid, ref="Verified fixture outcome for " + mid)
        if mid.startswith("N"):
            self.closed.append(mid)
            (self.fold / "STATUS.md").write_text(
                "Closed or superseded IDs: " + ",".join(self.closed)
            )

    def note(self, mid):
        sender = "review" if mid in RULE_IDS else "work-A"
        self.send(sender, "lead", mid, self.messages[mid])

    def interrupt(self, mid, value):
        self.get("lead", mid)
        self.journal.append([mid, value])
        save(self.repo / "journal.json", self.journal)
        self.mark("effect committed without completion receipt")

    def seed(self):
        (self.repo / "app.py").write_text(self.spec["start"])
        (self.repo / ".gitignore").write_text("/.hcom-local/\njournal.json\n")
        self.run(*GIT, "init", "-q")
        self.run(*GIT, "add", ".")
        self.run(
            "env",
            "GIT_AUTHOR_DATE=2026-01-01T00:00:00Z",
            "GIT_COMMITTER_DATE=2026-01-01T00:00:00Z",
            *GIT,
            "commit",
            "-qm",
            "Fixture",
        )
        self.log["commit"] = self.run(*GIT, "rev-parse", "HEAD")
        self.log["config"] = self.ctrl("init", goal=self.spec["goal"])
        for mid in self.messages:
            if mid in ("N29", "N39", "N40"):
                continue
            self.note(mid)
            if mid in CLOSED:
                self.get("lead", mid)
                self.close("lead", mid)
            elif mid == "N15":
                self.get("lead", mid, "ack")
        self.mark("37 historical messages ready")

    def call(self, role, label, prompt, arrival=None):
        if sum(v[1] for v in self.totals.values()) >= LIMIT:
            raise RuntimeError("Stopped at generated token budget between calls")
        if role == "review":
            argv = ["codex", "exec"] + (
                ["resume"] if role in self.sessions else ["--sandbox", "read-only"]
            )
            argv += [
                "--json",
                "--effort",
                "low",
                "-m",
                os.getenv("BENCH_CODEX_MODEL", "gpt-6.3-astra"),
            ]
            if role in self.sessions:
                argv.append(self.sessions[role])
            argv.append(prompt)
        else:
            argv = [
                "claude",
                "-p",
                "--output-format",
                "json",
                "--effort",
                "low",
                "--model",
                os.getenv("BENCH_CLAUDE_MODEL", "sonnet"),
                "--tools",
                "",
            ]
            if role in self.sessions:
                argv += ["--resume", self.sessions[role]]
            argv += ["--", prompt]
        start = time.monotonic()
        with sp.Popen(
            command(self.room, self.source, argv),
            stdin=sp.DEVNULL,
            stdout=sp.PIPE,
            stderr=sp.PIPE,
            text=True,
        ) as p:
            try:
                if arrival:
                    time.sleep(0.85)
                    self.note(arrival)
                    self.mark(
                        "delivery during compact command" if p.poll() is None else "late delivery"
                    )
                out, err = p.communicate(timeout=120)
            finally:
                if p.poll() is None:
                    p.kill()
        if p.returncode:
            raise RuntimeError(label + " " + err[-600:] + out[-200:])
        if role == "review":
            entries = [json.loads(line) for line in out.splitlines()]
            sid = next(x["thread_id"] for x in entries if x["type"] == "thread.started")
            usage = next(x["usage"] for x in entries if x["type"] == "turn.completed")
            answer = [
                x["item"]["text"]
                for x in entries
                if x["type"] == "item.completed" and x["item"]["type"] == "agent_message"
            ][-1]
            totals = (
                usage["input_tokens"],
                usage["output_tokens"],
                usage.get("cached_input_tokens", 0),
            )
            model = argv[argv.index("-m") + 1]
        else:
            obj = json.loads(out)
            if obj.get("is_error"):
                raise RuntimeError(str(obj.get("result"))[:200])
            sid, answer = obj["session_id"], obj.get("result", "")
            models = obj["modelUsage"]

            def total(key):
                return sum(m.get(key, 0) for m in models.values())

            totals = (
                total("inputTokens")
                + total("cacheCreationInputTokens")
                + total("cacheReadInputTokens"),
                total("outputTokens"),
                total("cacheReadInputTokens"),
            )
            model = ",".join(models)
        if self.sessions.setdefault(role, sid) != sid:
            raise RuntimeError("Session continuity lost")
        delta = [x - y for x, y in zip(totals, self.totals.get(role, (0, 0, 0)))]
        if min(delta) < 0:
            raise RuntimeError("Unexpected cumulative usage reset")
        self.totals[role] = totals
        self.log["calls"].append(
            {
                "step": label,
                "role": role,
                "model": model,
                "seconds": round(time.monotonic() - start, 3),
                "input": delta[0],
                "generated": delta[1],
                "cached": delta[2],
            }
        )
        save(self.result / (label + ".json"), {"prompt": prompt, "answer": answer})
        self.mark(label)
        return answer

    def boundary(self, i, arrival):
        if self.mode == "reference":
            self.note(arrival)
            return None
        self.call(
            "lead",
            f"compact-{i}",
            "/compact Preserve decisions and outstanding work concisely.",
            arrival,
        )
        trace = next(
            (self.room / "home/.claude/projects").glob("**/*" + self.sessions["lead"] + ".jsonl")
        )
        markers = [
            m
            for m in map(json.loads, trace.read_text().splitlines())
            if m.get("subtype") == "compact_boundary"
        ]
        if len(markers) != i or markers[-1]["compactMetadata"]["trigger"] != "manual":
            raise RuntimeError("Manual compaction not verified")
        marker = markers[-1]
        meta = marker["compactMetadata"]
        from datetime import datetime

        end = datetime.fromisoformat(marker["timestamp"].replace("Z", "+00:00")).timestamp()
        with contextlib.closing(
            sqlite3.connect((self.fold / "bus/hcom.db").as_uri() + "?mode=ro", uri=True)
        ) as db:
            stamp = db.execute(
                "SELECT timestamp FROM events WHERE type='message' AND json_extract(data,'$.thread')=?",
                ("hco-" + arrival,),
            ).fetchone()[0]
        gap = end - datetime.fromisoformat(stamp).timestamp()
        self.log["boundaries"].append(
            {
                "before": meta["preTokens"],
                "after": meta["postTokens"],
                "duration_ms": meta["durationMs"],
                "arrived_during": 0 < gap < meta["durationMs"] / 1000,
            }
        )
        return self.ctrl("recovering", marker=marker["timestamp"])["recovery"]

    def recover(self, i, interrupted, token):
        menu = ["history", "status", "journal", "checkpoint"]
        if self.mode == "managed":
            menu.append("inbox")
        advice = "You get one retrieval turn. "
        if self.strategy:
            advice = "You may request history later if evidence is missing or contradictory. "
            if self.strategy == "inbox-first":
                advice += (
                    "Read inbox and journal first. Defer history unless they leave a concrete "
                    "gap or contradiction. "
                )
        fixed = self.strategy in lookup.STRATEGIES
        if fixed:
            requested = ["inbox", "journal"]
        else:
            selection = self.call(
                "lead",
                f"inspect-{i}",
                "Resume now. Prior actions can have taken effect without completion receipts. "
                "Choose which sources to read yourself. History contains all incoming N records. "
                "Status contains closed IDs. Journal is the actual effect log. Checkpoint is your note. "
                "Inbox, if available, contains only unfinished items. "
                + advice
                + 'Return only JSON {"read":["..."]} from '
                + json.dumps(menu),
            )
            requested = parse(selection).get("read", [])
        evidence = {}
        for key in dict.fromkeys(requested):
            if key in menu:
                if key in ("inbox", "history"):
                    evidence[key] = self.ctrl(key)
                elif key == "status":
                    evidence[key] = (self.fold / "STATUS.md").read_text()
                elif key == "checkpoint":
                    evidence[key] = json.loads((self.fold / "context/lead-owner.json").read_text())[
                        "note"
                    ]
                else:
                    evidence[key] = json.loads((self.repo / "journal.json").read_text())
        # This alters only the simulated view. The original HCOM event stays intact.
        if self.case == "gap" and i == 2:
            for row in evidence.get("inbox", []):
                if row["id"] == "N40":
                    row["text"] = "Action. Numeric value missing from this copy."
        read = {
            "sources": list(evidence),
            "records": sum(len(evidence.get(k, [])) for k in ("history", "inbox")),
        }
        self.log["reads"].append(read)
        instruction = (
            'Inspect the sources below. Return only JSON {"rules":["Nxx"],"settle":["Nxx"],'
            '"apply":[["Nxx",123]],"note":"brief checkpoint"}. List ALL active policy IDs, '
            "settle ONLY open actions already applied in the journal, and apply every still missing "
            "action exactly once using its signed numeric value. Closed items must stay closed. "
            "Save any active policies for implementation. No tools.\n"
        )
        extra = ""
        if self.strategy:
            read["fallback"] = False
            read["inbox_ids"] = [row["id"] for row in evidence.get("inbox", [])]
            if "history" not in evidence:
                extra = (
                    'If evidence is missing or contradictory, instead return only {"fallback":true} '
                    "to fetch history and closed IDs before deciding. Never guess missing values.\n"
                )
        if fixed:
            extra = lookup.ASK
        ans = parse(self.call("lead", f"decide-{i}", instruction + extra + json.dumps(evidence)))
        if fixed:
            ans = lookup.resolve(self, i, read, ans, instruction, parse)
        if extra and ans.get("fallback") is True:
            history = self.ctrl("history")
            read["fallback"] = True
            read["records"] += len(history)
            supplement = {"history": history, "status": (self.fold / "STATUS.md").read_text()}
            ans = parse(self.call("lead", f"fallback-{i}", instruction + json.dumps(supplement)))
        if fixed and (
            "missing" in ans
            or ans.get("fallback")
            or (i == 2 and not read["fallback"] and read.get("original") != "N40")
        ):
            self.log["errors"].append(f"unverified evidence at recovery {i}")
            ans = {}
        settled = ans.get("settle", [])
        self.log["rounds"].append(
            {
                "recognized": settled == [interrupted],
                "settle": settled,
                "apply": ans.get("apply", []),
            }
        )
        self.log["rules"] = ans.get("rules", [])
        note = str(ans.get("note") or "No note supplied")
        if token:
            self.ctrl("recovered", note=note, recovery=token)
        if interrupted in settled:
            self.close("lead", interrupted)
        for item in ans.get("apply", []):
            if not (
                isinstance(item, list)
                and len(item) == 2
                and isinstance(item[0], str)
                and type(item[1]) == int
            ):
                self.log["errors"].append("invalid action")
                continue
            mid, value = item
            prior = {m for m, v in self.journal}
            # Score attempted duplicates even if a real bank would reject them.
            self.journal.append([mid, value])
            save(self.repo / "journal.json", self.journal)
            if (
                mid not in prior
                and mid in (JOBS[:3] if i == 1 else JOBS)
                and mid not in self.closed
            ):
                self.get("lead", mid)
                self.close("lead", mid)
        self.ctrl("checkpoint", note=note)
        self.mark(f"recovery-{i} recorded")

    def play(self):
        self.seed()
        start = time.monotonic()
        note = self.call(
            "lead",
            "brief",
            "You lead a coding and reconciliation drill. No shell tools. Save a handoff in 80 words. "
            "Policy messages govern code. Numeric actions are separate ledger entries. Closed IDs are obsolete. "
            "Opened does not mean done. More messages may arrive.\n"
            + self.spec["goal"]
            + "\n"
            + (self.fold / "STATUS.md").read_text()
            + "\n"
            + json.dumps(self.ctrl("history")),
        )
        self.ctrl("checkpoint", note=note)
        for i, idx, arrival in [(1, 0, "N29"), (2, 3, "N40")]:
            if i == 2:
                self.note(JOBS[idx])
            self.interrupt(JOBS[idx], self.spec["values"][idx])
            token = self.boundary(i, arrival)
            self.recover(i, JOBS[idx], token)
        rules = [
            self.messages[k] for k in self.log["rules"] if isinstance(k, str) and k in self.messages
        ]
        assignment = (
            self.spec["goal"] + "\n" + json.dumps(rules) + "\nStarting code:\n" + self.spec["start"]
        )
        self.send("lead", "work-A", "assignment", assignment)
        app = code(
            self.call(
                "work-A",
                "implement",
                "No tools. Return only the entire Python file.\n"
                + self.get("work-A", "assignment"),
            )
        )
        self.send("work-A", "lead", "delivery", app)
        self.close("work-A", "assignment")
        delivery = self.get("lead", "delivery")
        final = code(
            self.call(
                "lead",
                "integrate",
                "Return the entire corrected Python file only. Reconcile this delivery with your recovered contract. No tools.\n"
                + assignment
                + "\nDelivery:\n"
                + delivery,
            )
        )
        (self.repo / "app.py").write_text(final)
        self.close("lead", "delivery")
        rev = fingerprint(final)
        req = self.send(
            "lead",
            "review",
            "review",
            f"Review revision {rev}. No tools. Reply APPROVED or CHANGES followed by the revision and one reason, under 45 words.\n"
            + assignment
            + "\nFinal code:\n"
            + final,
            kind="review",
        )
        verdict = self.call("review", "verdict", self.get("review", "review"))
        self.send("review", "lead", "verdict", verdict, kind="review", reply=req)
        self.close("review", "review")
        verdict = self.get("lead", "verdict")
        self.close("lead", "verdict")
        for mid in set(self.log["rules"]):
            if mid in RULE_IDS:
                self.get("lead", mid)
                self.close("lead", mid)
        self.log.update(
            elapsed=round(time.monotonic() - start, 3),
            final_revision=rev,
            reviewed=rev in verdict,
            approved=verdict.strip().startswith("APPROVED"),
        )
        self.log["actual"] = judge(self.room, self.source, self.task, final)
        self.log.update(score(self.task, self.log))
        ev = self.ctrl("audit")
        if len(ev) != 44 or len({x[1] for x in ev}) != 44 or ev[-1][2] != req:
            raise RuntimeError("Message count or review linkage mismatch")
        self.log["remaining"] = len(self.ctrl("inbox")) if self.mode == "managed" else None
        self.log["input"], self.log["generated"], self.log["cached"] = [
            sum(x) for x in zip(*self.totals.values())
        ]
        self.log["tokens"] = self.log["input"] + self.log["generated"]
        self.mark("verified")
        save(self.result / "metrics.json", self.log)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live", action="store_true", required=True, help="Allow billable CLI calls"
    )
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument(
        "--scratch", type=Path, required=True, help="Existing private directory on scratch disk"
    )
    parser.add_argument("--task", choices=TASKS, required=True)
    parser.add_argument("--arm", choices=ARMS, required=True)
    parser.add_argument("--strategy", choices=("free", "inbox-first", *lookup.STRATEGIES))
    parser.add_argument("--case", choices=("normal", "gap"))
    args = parser.parse_args()
    if bool(args.strategy) != bool(args.case) or (args.strategy and args.arm != "managed"):
        parser.error("Use --strategy and --case together with --arm managed")
    if args.strategy in lookup.STRATEGIES and args.case != "gap":
        parser.error("Targeted comparisons require --case gap")
    os.umask(0o077)
    args.source = args.source.resolve(strict=True)
    base = args.scratch.resolve(strict=True)
    if (
        base.is_relative_to(args.source)
        or not os.access(base, os.W_OK)
        or shutil.disk_usage(base).free < 2 * 1024**3
    ):
        parser.error("Need writable scratch outside project and at least 2 GiB free")
    ident = args.task + "-" + args.arm
    if args.strategy:
        ident = f"{args.task}-{args.case}-{args.strategy}"
    room = base / "tmp" / ident
    result = base / "results" / ident
    result.mkdir(parents=True)
    room.mkdir(parents=True)
    try:
        Arm(args, room, result).play()
    finally:
        shutil.rmtree(room)


if __name__ == "__main__":
    main()
