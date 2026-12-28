"""Scratch headless adapter. HCO's tmux discovery and implicit identity are replaced by three HCOM adhoc identities."""

import contextlib
import io
import json
import os
import sqlite3
import subprocess as sp
import sys
import time
from pathlib import Path

sys.path.insert(0, "/opt/hco")
import hco_context as c
import hco_inbox as b

f = Path.cwd() / ".hcom-local/demo"
bus = f / "bus"
os.environ["HCOM_DIR"] = str(bus)
cfg = Path("../roster.json")
req = json.load(sys.stdin)
mode = req["mode"]
op = req["op"]
team = "isolated-" + Path.cwd().parent.name
if op == "init":
    if mode != "managed":
        f.mkdir(parents=True)
        (f / "PLAN.md").write_text(req["goal"])
    sp.check_output(
        [
            "/opt/hco/hcom-project",
            "demo",
            *([req["goal"]] if mode == "managed" else []),
            "--init",
            "--context",
            "assist",
            "--prepare-threshold",
            "65",
        ]
    )
    (f / "PLAN.md").write_text(req["goal"])
    assert (f / "coordination").exists() == (mode == "managed")
    agents = {}
    for r in ("lead", "work-A", "review"):
        sp.run(["hcom", "start"], check=True, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
        names = {a["name"] for a in json.loads(sp.check_output(["hcom", "list", "--json"]))}
        (n,) = names - {a[1]["name"] for a in agents.values()}
        agents[r] = [
            r + "-owner",
            {"name": n, "role": r, "launch_context": {"process_id": r, "pane_id": r}},
        ]
    cfg.write_text(json.dumps(agents))
    c.write(
        f / "context/state.json",
        {
            "team": team,
            "agents": {
                k: {"name": a["name"], "role": r, "last": time.time()}
                for r, (k, a) in agents.items()
            },
        },
    )
    print(json.dumps(c.settings(f / "context")))
    sys.exit()
agents = json.loads(cfg.read_text())
role = req.get("actor", "lead")
os.environ["HCOM_PROCESS_ID"] = role
c.session_key = lambda *x: team
c.members = lambda *x, **kwargs: {k: a for k, a in agents.values()}
b.live = lambda *x: mode == "managed"
orig = sp.check_output


def checks(args, **kw):
    if args[:2] == ["hcom", "send"]:
        args = args[:2] + ["--name", agents[role][1]["name"]] + args[2:]
    return orig(args, **kw)


sp.check_output = checks


def command(action, mid=None, data=None):
    sink = io.StringIO()
    with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sys.stderr):
        b.read_input = lambda: data
        b.command(f, "session", [action] + ([mid] if mid else []), lambda stage: c.plan_id(f))
    return json.loads(sink.getvalue())


def events():
    with sqlite3.connect((bus / "hcom.db").as_uri() + "?mode=ro", uri=True) as d:
        return [
            (n, json.loads(s))
            for n, s in d.execute("select id,data from events where type='message' order by id")
        ]


if op == "send":
    to = req["to"]
    mid = req["id"]
    msg = req["text"]
    if mode == "managed":
        args = {"id": mid, "to": [to], "text": msg, "kind": req.get("kind", "work")}
        if "reply" in req:
            args["reply_to"] = req["reply"]
        route = command("send", data=args)["routes"][0]
        result = {"event": route["event"], "route": route["transport"]}
    else:
        args = [
            "hcom",
            "send",
            "@" + agents[to][1]["name"],
            "--json",
            "--stdin",
            "--thread",
            "hco-" + mid,
            "--intent",
            "request",
        ]
        if "reply" in req:
            args += ["--reply-to", str(req["reply"])]
        result = {
            "event": json.loads(checks(args, input=msg.encode()))["event_id"],
            "route": "routed",
        }
elif op == "recovering":
    p = f / "context/state.json"
    state = c.read(p)
    ent = state["agents"]["lead-owner"]
    token = c.observe(
        state, ent, c.settings(f / "context"), (None, None, req["marker"]), time.time(), True
    )
    assert token and ent["phase"] == "recover"
    c.write(p, state)
    result = {"recovery": token}
elif op in ("checkpoint", "recovered"):
    data = {"note": req["note"], "jobs": {}, "settled": True}
    if mode == "managed" and op == "recovered":
        data["recovery"] = req["recovery"]
    sys.stdin = io.StringIO(json.dumps(data))
    with contextlib.redirect_stdout(io.StringIO()):
        c.agent_action(f, "session", op)
    result = c.read(f / "context/lead-owner.json")
elif op == "read":
    if mode == "managed":
        item = command(req.get("action", "claim"), req["id"])
        result = {"text": item["original"]["text"], "event": item["event"]}
    else:
        n, m = next(
            (n, m)
            for n, m in events()
            if m.get("thread") == "hco-" + req["id"]
            and agents[role][1]["name"] in m["delivered_to"]
        )
        result = {"text": m["text"], "event": n}
elif op == "complete":
    result = command("complete", req["id"], {"result": req["ref"]}) if mode == "managed" else {}
elif op == "original":
    # Recheck pending membership, then fetch this recipient's original without claiming it.
    mid = req["id"]
    pending = command("list")["pending"]
    result = None
    if any(row["id"] == mid for row in pending):
        try:
            item = command("show", mid)
        except ValueError as err:
            if str(err) != "No matching message for this session":
                raise
        else:
            result = {"id": item["id"], "text": item["original"]["text"]}
elif op == "history":
    result = [
        {"id": m["thread"][4:], "text": m["text"]}
        for n, m in events()
        if m.get("thread", "").startswith("hco-N") and agents[role][1]["name"] in m["delivered_to"]
    ]
elif op == "audit":
    result = [[n, m.get("thread"), m.get("reply_to_local")] for n, m in events()]
elif op == "inbox":
    if mode == "managed":
        rows = command("list")["pending"]
        result = [
            {
                "id": r["id"],
                "state": r["state"],
                "text": command("show", r["id"])["original"]["text"],
            }
            for r in rows
        ]
    else:
        result = [
            {"id": m["thread"][4:], "text": m["text"]}
            for n, m in events()
            if agents[role][1]["name"] in m["delivered_to"]
        ]
print(json.dumps(result))
