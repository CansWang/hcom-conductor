"""Private, per-feature coordination. Only managed teams use this protocol."""
from contextlib import contextmanager, closing
from graphlib import CycleError, TopologicalSorter
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess as sp
import time
import sys

import hco_context as context
import hco_phase as phases

VERSION = "managed-v1"
PANEL_VERSION = "managed-panel-v1"
LIMIT = 1048576
OPEN = "state NOT IN ('PROCESSED','CANCELLED','SUPERSEDED','FAILED')"
NOTICES = """CREATE TABLE IF NOT EXISTS notices_v1 (
    token TEXT PRIMARY KEY, attempt TEXT NOT NULL, attempts INTEGER NOT NULL,
    stamp REAL NOT NULL, outcome TEXT NOT NULL)"""
SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS messages (
    seq INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL, sender TEXT NOT NULL,
    author TEXT NOT NULL, body TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS deliveries (
    id TEXT NOT NULL REFERENCES messages(id), recipient TEXT NOT NULL,
    owner TEXT NOT NULL, state TEXT NOT NULL, transport TEXT NOT NULL,
    generation TEXT, event INTEGER, reason TEXT, result TEXT,
    PRIMARY KEY(id,recipient));
CREATE TABLE IF NOT EXISTS journal (
    id TEXT, recipient TEXT, stamp REAL, action TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS checkpoints (
    owner TEXT, stamp REAL, checkpoint TEXT, PRIMARY KEY(owner,stamp));
"""
JOIN = " FROM deliveries JOIN messages USING(id) "
ROLE = r"(?:lead|review(?:-(?:agy|claude|codex)(?:[2-9]|[1-9][0-9]+)?)?|work-[A-Za-z0-9][\w-]{0,62})"


def live(target):
    """Old teams have no marker. Never infer their version from the new default."""
    result = sp.run(["tmux", "show-environment", "-t", target, "HCO_COORDINATION"],
                    capture_output=True, text=True, timeout=5)
    marker = result.stdout.strip().partition("=")[2] or "legacy"
    if marker not in ("legacy", VERSION, PANEL_VERSION):
        raise ValueError("Unsupported team coordination version")
    return marker in (VERSION, PANEL_VERSION)


def private(folder):
    path = folder / "coordination"
    context.private_dir(folder)
    root = folder.parent.parent
    if (path.is_symlink() or (path.exists() and (not path.is_dir() or path.stat().st_mode & 0o077))
            or sp.run(["git", "-C", root, "check-ignore", "-q", path]).returncode
            or context.run("git", "-C", root, "ls-files", "--", path)):
        raise ValueError("Coordination storage must be private and Git-ignored")
    for suffix in ("", "-wal", "-shm", "-journal"):
        context.check_file(path / ("inbox.sqlite3" + suffix))
    return path


@contextmanager
def database(folder, *, create=False, readonly=False):
    path = private(folder)
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
        os.close(os.open(path / "inbox.sqlite3", os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600))
    mode = "ro" if readonly else "rw"
    uri = (path / "inbox.sqlite3").as_uri() + "?mode=" + mode
    with closing(sqlite3.connect(uri, timeout=3, uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        if create:
            db.executescript(SCHEMA)
            db.execute(NOTICES)
        with db:
            db.execute("BEGIN" if readonly else "BEGIN IMMEDIATE")
            yield db


def get(db, key, default=None):
    row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def put(db, key, value):
    db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, value))


def log(db, mid, role, action, detail=""):
    db.execute("INSERT INTO journal VALUES (?,?,?,?,?)", (mid, role, time.time(), action, detail))


def configure(folder, requested, new=False):
    """Called with the feature locked, only at creation or a stopped upgrade."""
    path = folder / "coordination"
    exists = path.exists() or path.is_symlink()
    if not exists and not new and requested != "managed":
        return False
    with database(folder, create=not exists, readonly=exists and not requested) as db:
        old = get(db, "mode", "legacy" if not exists else None)
        if old not in ("legacy", VERSION):
            raise ValueError("Unknown inbox version")
        mode = requested or ("managed" if new else old)
        if mode == "managed":
            mode = VERSION
        if requested or not exists:
            if mode == "legacy" and get(db, "panel/current") not in (None, "null"):
                raise ValueError("Resolve the active panel before switching to legacy")
            if mode == "legacy" and (db.execute("SELECT 1 FROM deliveries WHERE " + OPEN).fetchone()
                                     or get(db, "gap")):
                raise ValueError("Reconcile outstanding inbox work before switching to legacy")
            if mode == VERSION and old == "legacy":
                import_events(folder, db, {}, historical=True)
            if mode == VERSION:
                db.execute(NOTICES)
            put(db, "mode", mode)
    return mode == VERSION


def roster(session, *, starting=False):
    result = {}
    for key, agent in context.members(session, starting=starting).items():
        if agent["role"] in result:
            raise ValueError("Ambiguous agent role")
        result[agent["role"]] = (key, agent)
    return result


def actor(agents):
    process = os.environ.get("HCOM_PROCESS_ID")
    matches = [r for r, (_, a) in agents.items() if process and a["launch_context"]["process_id"] == process]
    if len(matches) != 1:
        raise ValueError("Run inside the assigned HCOM agent with a verified session")
    return matches[0]


def short_name(name):
    return name.split("-", 1)[-1]


def import_events(folder, db, agents, historical=False):
    """Commit the source position together with direct traffic and send receipts."""
    source = folder / "bus/hcom.db"
    if source.is_symlink():
        raise ValueError("Unsafe HCOM database")
    if not source.exists():
        if get(db, "generation"):
            put(db, "gap", "HCOM database unavailable")
        return
    info = source.stat()
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=2)) as bus:
        bus.execute("BEGIN")
        first = bus.execute("SELECT id,type,data FROM events ORDER BY id LIMIT 1").fetchone()
        if not first and not get(db, "generation"):
            return
        identity = hashlib.sha256(repr((info.st_dev, info.st_ino, first)).encode()).hexdigest()
        pos = int(get(db, "cursor", 0))
        anchor = bus.execute("SELECT type,data FROM events WHERE id=?", (pos,)).fetchone()
        if get(db, "generation") and (identity != get(db, "identity")
                                      or (pos and fingerprint(anchor) != get(db, "anchor"))):
            put(db, "gap", "HCOM history changed. Reconcile missing events and review IDs")
            pos = 0
            historical = True
        if not pos:
            put(db, "generation", secrets.token_hex(12))
            put(db, "identity", identity)
        generation = get(db, "generation")
        names = {short_name(a["name"]): (role, key) for role, (key, a) in agents.items()}
        for num, kind, raw in bus.execute("SELECT id,type,data FROM events WHERE id>? ORDER BY id", (pos,)):
            if pos and num != pos + 1:
                put(db, "gap", "Gap in HCOM history")
                historical = True
            pos, anchor = num, (kind, raw)
            if kind != "message":
                continue
            msg = json.loads(raw)
            sender = msg.get("from")
            if sender in ("hco-context", "hco-inbox", "hco-panel") and msg.get("sender_kind") == "external":
                continue
            targets = msg.get("delivered_to")
            if not sender or not isinstance(targets, list) or not isinstance(msg.get("text"), str):
                put(db, "gap", "Unknown HCOM message routing")
                continue
            direct = f"event-{generation}-{num}"
            thread = msg.get("thread") or ""
            for target in set(targets):
                role, owner = names.get(target, ("unbound-" + target, ""))
                # Only a matching, in-flight envelope can resolve an uncertain send.
                if thread.startswith("hco-") and msg.get("sender_kind") == "instance":
                    mid = thread[4:]
                    row = db.execute("SELECT *" + JOIN + "WHERE id=? AND recipient=?",
                                     (mid, role)).fetchone()
                    if (row and row["transport"] in ("sending", "uncertain")
                            and row["owner"] == owner and row["sender"] == sender
                            and row["author"] == names.get(sender, ("", ""))[1]
                            and row["generation"] in (None, generation)
                            and json.loads(row["body"])["text"] == msg["text"]
                            and json.loads(row["body"]).get("reply_to") == msg.get("reply_to_local")):
                        db.execute("""UPDATE deliveries SET transport='routed',event=?,generation=?,reason=NULL
                                      WHERE id=? AND recipient=?""", (num, generation, mid, role))
                        log(db, mid, role, "routed", str(num))
                        continue
                db.execute("INSERT OR IGNORE INTO messages(id,sender,author,body,created) VALUES (?,?,?,?,?)",
                           (direct, sender, "", raw, time.time()))
                reason = "Verify direct message and any prior outcome before processing"
                db.execute("INSERT INTO deliveries VALUES (?,?,?,'SAVED','direct',?,?,?,NULL)",
                           (direct, role, "" if historical else owner, generation, num, reason))
        if not os.path.samestat(info, source.stat()):
            raise ValueError("HCOM database changed during import")
        put(db, "cursor", str(pos))
        put(db, "anchor", fingerprint(anchor))


def fingerprint(value):
    return hashlib.sha256(repr(value).encode()).hexdigest()


def notice_key(db, team, key, token):
    return fingerprint((team, get(db, "generation"), key, token))


def notice_state(db, token):
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='notices_v1'").fetchone():
        return db.execute("SELECT * FROM notices_v1 WHERE token=?", (token,)).fetchone()
    return None


def reserve_notice(db, token, policy):
    """Serialize advisory sends across monitor, panel and operator. Commit before sending."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='notices_v1'").fetchone():
        return "legacy"  # No live schema changes on older teams.
    now = time.time()
    previous = notice_state(db, token)
    attempts = 0
    if previous:
        attempts = previous["attempts"]
        delay = policy.get("reminder_seconds", context.WATCH["reminder_seconds"])
        if previous["outcome"] == "reserved":
            delay = max(delay, 10)  # Longer than the send timeout.
        if attempts >= policy.get("max_reminders", context.WATCH["max_reminders"]) or now - previous["stamp"] < delay:
            return None
    attempt = secrets.token_hex(12)
    db.execute("INSERT OR REPLACE INTO notices_v1 VALUES (?,?,?,?,?)",
               (token, attempt, attempts + 1, now, "reserved"))
    return attempt


def finish_notice(db, token, attempt, outcome):
    if attempt == "legacy":
        return True
    return bool(db.execute("UPDATE notices_v1 SET outcome=? WHERE token=? AND attempt=? AND outcome='reserved'",
                           (outcome, token, attempt)).rowcount)


def message_token(row):
    # The transport handoff from queued to reminded is not agent progress.
    return fingerprint((row["id"], row["recipient"], row["state"], row["event"]))


def submit(db, data, sender, key, owners):
    mid = data.get("id")
    if not isinstance(mid, str) or mid == "history" or mid.startswith("event-") or not re.fullmatch(r"[a-zA-Z0-9_][\w-]{0,47}", mid, re.ASCII):
        raise ValueError("Supply a stable id of 1–48 letters, digits, underscores or hyphens")
    if not isinstance(data.get("text"), str) or not data["text"].strip():
        raise ValueError("Supply the complete nonempty text")
    body = json.dumps(data, sort_keys=True, ensure_ascii=False)
    old = db.execute("SELECT author,body FROM messages WHERE id=?", (mid,)).fetchone()
    if old:
        if tuple(old) != (key, body):
            raise ValueError("Conflicting message id or sender")
        return False
    db.execute("INSERT INTO messages(id,sender,author,body,created) VALUES (?,?,?,?,?)",
               (mid, sender, key, body, time.time()))
    large = len(data["text"].encode()) > LIMIT
    for role, owner in owners.items():
        db.execute("INSERT INTO deliveries VALUES (?,?,?,'SAVED',?,?,NULL,?,NULL)",
                   (mid, role, owner, "blocked" if large else "queued", get(db, "generation"),
                    "Exceeds HCOM byte limit" if large else (None if owner else "Unbound. Verify recipient before transfer")))
        log(db, mid, role, "SAVED")
    return True


def chair_change(db, team):
    """An unfinished operator handoff belongs only to the original live team."""
    record = json.loads(get(db, "review/failover", "null"))
    return record if record and record["team"] == team else None


def held(folder, team):
    path = folder / "context"
    if not path.exists() or context.settings(path, team)["mode"] not in ("assist", "auto"):
        return {}
    state = context.read(path / "state.json")
    if state.get("team") != team:
        return {}
    return {key: a["phase"] for key, a in {**state.get("absent", {}), **state["agents"]}.items()
            if a.get("phase") in ("pending", "deferred", "recover")}


@contextmanager
def gate(folder, team):
    """Use the monitor's state lock for the brief claim/dispatch decision."""
    path = context.private_dir(folder)
    path.mkdir(mode=0o700, exist_ok=True)
    with context.locked(path):
        yield held(folder, team) if team is not None else {}


def pending(db, owner=None):
    query = ("SELECT id,recipient,state,transport,event,reason,created,owner,seq" + JOIN
             + "WHERE " + OPEN)
    args = ()
    if owner:
        query += " AND owner=?"
        args = (owner,)
    return [dict(r) for r in db.execute(query + " ORDER BY seq,recipient", args)]


DRAINING = ("pending", "deferred")


def continuation(db, row, body):
    """Prove the reverse route of a previously accepted task, never trust a label alone."""
    if row["transport"] == "direct" or not row["author"] or not row["owner"]:
        return False
    if body.get("reply_to"):
        if not row["generation"] or row["generation"] != get(db, "generation"):
            return False
        parent = db.execute("SELECT body" + JOIN + """
            WHERE generation=? AND event=? AND owner=? AND author=? AND transport='routed'
            AND state IN ('PROCESSING','PROCESSED')""",
            (row["generation"], body["reply_to"], row["author"], row["owner"])).fetchone()
        if not parent:
            return False
        request = json.loads(parent["body"])
        return (not request.get("reply_to") and request.get("revision") == body.get("revision")
                and request.get("stage") == body.get("stage")
                and (request.get("kind") == "review") == (body.get("kind") == "review"))
    if row["recipient"] == "lead" and body.get("report") and body.get("stage") == "plan":
        # The launcher binds the assignment to a specific worker pane and lead.
        for assigned in db.execute("SELECT body,recipient" + JOIN + """
                WHERE owner=? AND transport='launch' AND state IN ('PROCESSING','PROCESSED')""",
                (row["author"],)):
            task = json.loads(assigned["body"])
            if (task.get("lead") == row["owner"] and task["revision"] == body.get("revision")
                    and body["report"]["path"] == "reports/" + assigned["recipient"][5:] + ".md"):
                return True
    return False


def paused_for(db, row, body, hold):
    return bool(hold) and not (hold in DRAINING and continuation(db, row, body))


def outstanding(db, owner, paused):
    """Suggest eligible work without re-claiming interrupted effects."""
    items = pending(db, owner)
    resume = []
    ready = []
    for item in items:
        if item["state"] == "PROCESSING":
            resume.append(item["id"])
            continue
        if item["transport"] in ("uncertain", "sending", "blocked", "direct"):
            continue
        row = db.execute("SELECT *" + JOIN + "WHERE id=? AND recipient=?",
                         (item["id"], item["recipient"])).fetchone()
        body = json.loads(row["body"])
        if paused_for(db, row, body, paused):
            continue
        if (body.get("kind") == "review" and not item["event"]) or dependencies_pending(db, body):
            continue
        ready.append(item["id"])
    return dict(pending=items, reconcile_processing=resume,
                next_candidate=ready[0] if ready and not (get(db, "gap") or resume) else None)


def dependencies_pending(db, body):
    for dep in body.get("after", []):
        states = db.execute("SELECT state FROM deliveries WHERE id=?", (dep,)).fetchall()
        if not states or any(s[0] != "PROCESSED" for s in states):
            return True
    return False


def status(folder, session):
    with database(folder, readonly=True) as db:
        entries = pending(db)
        if session is None and not entries and not get(db, "gap"):
            return
        age = int(time.time() - entries[0]["created"]) if entries else 0
        print(f"Coordination: managed, {len(entries)} unfinished, oldest {age}s")
        if get(db, "gap"):
            print("  Blocked:", get(db, "gap"))
        for r in entries[:8]:
            print(" ", r["recipient"], r["id"], r["state"], r["transport"],
                  r["reason"] or ("verify owner" if not r["owner"] else ""))
        if entries:
            print(f"  Inspect with hco {folder.name} --inbox list")


def read_input():
    data = json.load(sys.stdin)
    if not isinstance(data, dict):
        raise ValueError("Expected JSON object on stdin")
    return data


def check_revision(body, revision):
    if body.get("revision") and body["revision"] != revision(body.get("stage", "plan")):
        raise ValueError("Superseded revision. Reconcile before proceeding")


def work_held(phase, body, target):
    if not phase:
        return False
    # Only inbound results can be processed while finishing a handoff.
    return not (phase == phases.CLOSING and target == "lead" and (
        body.get("kind") == "evidence" or body.get("report") or
        body.get("kind") == "review" and body.get("reply_to")))


def transition(db, mid, role, key, action, evidence, holds, revision, phase=None):
    row = db.execute("SELECT *" + JOIN + "WHERE id=? AND recipient=?", (mid, role)).fetchone()
    if not row or key != row["owner"] or not key:
        raise ValueError("Missing message or changed owner. Reconcile before proceeding")
    body = json.loads(row["body"])
    state = row["state"]
    if action == "claim" and phase and (row["transport"] == "direct" or work_held(phase, body, role)):
        raise ValueError(f"Phase {phase}. Reconcile this message without starting work")
    if action in ("ack", "claim"):
        if state not in ("SAVED", "DELIVERED", "ACKNOWLEDGED"):
            raise ValueError("Already claimed or closed. Reconcile evidence before retry")
        if row["transport"] in ("blocked", "uncertain", "sending"):
            raise ValueError("Resolve transport uncertainty first")
        if body.get("kind") == "review" and not row["event"]:
            raise ValueError("Await original review exchange via HCOM")
        if state == "SAVED":
            log(db, mid, role, "DELIVERED")
        if state != "ACKNOWLEDGED":
            log(db, mid, role, "ACKNOWLEDGED")
        new = "ACKNOWLEDGED"
        if action == "claim":
            if paused_for(db, row, body, holds.get(key)) or get(db, "gap"):
                raise ValueError("Dispatch paused. Finish checkpoint or reconcile history")
            if row["transport"] != "direct":
                check_revision(body, revision)
                if dependencies_pending(db, body):
                    raise ValueError("Dependency still pending")
            new = "PROCESSING"
            log(db, mid, role, new)
    elif action == "complete":
        if state != "PROCESSING" or not isinstance(evidence, str) or not evidence.strip():
            raise ValueError("Completion requires claimed work and a nonempty result reference")
        new = "PROCESSED"
        log(db, mid, role, new, evidence)
    else:
        raise ValueError("Unknown action")
    db.execute("UPDATE deliveries SET state=?,result=? WHERE id=? AND recipient=?",
               (new, evidence, mid, role))
    return dict(id=mid, state=new, event=row["event"], original=body)


def reconcile(db, mid, data, agents):
    """Explicit operator resolution. Never guess an outcome after an interrupted effect."""
    reason = data.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("Supply evidence or a reason")
    if mid == "history":
        if not get(db, "gap"):
            raise ValueError("No history gap")
        db.execute("DELETE FROM meta WHERE key='gap'")
        log(db, mid, "", "history reconciled", reason)
        return
    role, choice = data["recipient"], data["action"]
    row = db.execute("SELECT * FROM deliveries WHERE id=? AND recipient=? AND " + OPEN,
                     (mid, role)).fetchone()
    if not row:
        raise ValueError("Unknown or already closed delivery")
    if choice == "transfer":
        dest = data.get("to", role)
        if dest not in agents or (role != dest and not role.startswith("unbound-")):
            raise ValueError("Verify replacement role and assignment")
        if row["transport"] in ("uncertain", "sending", "blocked"):
            raise ValueError("Reconcile the original send before transfer")
        db.execute("""UPDATE deliveries SET owner=?, recipient=?, state='SAVED',reason=?
                      WHERE id=? AND recipient=?""", (agents[dest][0], dest, reason, mid, role))
    elif choice in ("CANCELLED", "SUPERSEDED", "FAILED", "PROCESSED"):
        db.execute("UPDATE deliveries SET state=?,result=? WHERE id=? AND recipient=?",
                   (choice, reason, mid, role))
    else:
        raise ValueError("Expected transfer, CANCELLED, SUPERSEDED, FAILED or PROCESSED")
    log(db, mid, role, choice, json.dumps(data))


def dispatch(folder, session, team, agents, role, mid, revision):
    """Reserve each route once. No SQLite or coordination lock spans a send."""
    key, author = agents[role]
    sends = []
    with gate(folder, team) as holds, database(folder) as db:
        register(db, team, agents)
        import_events(folder, db, agents)
        rows = db.execute("SELECT *" + JOIN + "WHERE id=? AND author=?", (mid, key)).fetchall()
        if not rows:
            raise ValueError("Only the originating session may send this original")
        for row in rows:
            target = row["recipient"]
            if row["transport"] not in ("queued", "reminded") or row["state"] != "SAVED":
                continue
            if get(db, "gap") or target not in agents:
                continue
            owner, peer = agents[target]
            if not owner or owner != row["owner"]:
                continue
            body = json.loads(row["body"])
            if paused_for(db, row, body, holds.get(owner)):
                continue
            if work_held(phases.paused(folder), body, target):
                db.execute("UPDATE deliveries SET reason=? WHERE id=? AND recipient=?",
                           ("Phase paused. Inspect and reconcile", mid, target))
                continue
            try:
                check_revision(body, revision)
            except ValueError as error:
                db.execute("UPDATE deliveries SET transport='blocked', reason=? WHERE id=? AND recipient=?",
                           (str(error), mid, target))
                continue
            if body.get("kind") == "review" and body.get("reply_to") and get(db, "panel/enabled") == "yes":
                import hco_panel as panel
                attempt = panel.current(db)
                if not attempt or not attempt.get("sent") or body != panel.envelope(attempt):
                    raise ValueError("Panel reply is no longer current")
                panel.check_target(attempt, agents, team, revision,
                                   context.run("git", "-C", folder.parent.parent, "rev-parse", "HEAD"))
                panel.publish(folder, attempt)
            args = ["hcom", "send", "@" + peer["name"], "--json", "--stdin",
                    "--thread", "hco-" + mid, "--intent", "request"]
            if body.get("reply_to"):
                if row["generation"] != get(db, "generation"):
                    raise ValueError("Reply belongs to another HCOM generation")
                if body.get("kind") == "review":
                    parent = db.execute("SELECT body,author" + JOIN + """
                        WHERE generation=? AND event=? AND recipient=? AND owner=? AND transport='routed'""",
                        (row["generation"], body["reply_to"], role, key)).fetchone()
                    request = json.loads(parent["body"]) if parent else {}
                    if (request.get("kind") != "review" or parent["author"] != owner
                            or request.get("revision") != body["revision"] or request.get("stage") != body["stage"]):
                        raise ValueError("No matching managed review request for this verdict")
                args.extend(["--reply-to", str(body["reply_to"])])
            db.execute("UPDATE deliveries SET transport='sending',generation=? WHERE id=? AND recipient=?",
                       (get(db, "generation"), mid, target))
            sends.append((target, args, body["text"]))
    for target, args, text in sends:
        result = None
        try:
            if context.session_key(folder, session) != team:
                raise ValueError("Team changed")
            current = roster(session)
            if any(current[r][0] != agents[r][0] for r in (role, target)):
                raise ValueError("Agent changed")
            # Explicit target, exact UTF-8 bytes, never a shell command or an argument-sized body.
            result = json.loads(sp.check_output(args, input=text.encode(), timeout=8))
        except context.ERRORS:
            pass
        with database(folder) as db:
            import_events(folder, db, agents)
            row = db.execute("SELECT event FROM deliveries WHERE id=? AND recipient=?", (mid, target)).fetchone()
            if not row["event"] or (result and (result.get("event_id") != row["event"] or
                    result.get("delivered_to") != [short_name(agents[target][1]["name"])])):
                db.execute("""UPDATE deliveries SET transport='uncertain',reason='Verify HCOM event before retry'
                              WHERE id=? AND recipient=?""", (mid, target))
    with database(folder, readonly=True) as db:
        return [dict(r) for r in db.execute("SELECT recipient,state,transport,event,reason FROM deliveries WHERE id=?", (mid,))]


def prerequisite_view(db, rows, waits, issues):
    """Edges are between messages. One owner may have several unrelated tasks."""
    graph = TopologicalSorter()
    blocked = set()
    for row in rows:
        if row["transport"] == "direct":
            continue
        mid = row["id"]
        for dep in json.loads(row["body"]).get("after", ()):
            prior = db.execute("SELECT recipient,state FROM deliveries WHERE id=?", (dep,)).fetchall()
            if not prior:
                blocked.add(mid)
                issues.append(f"{mid} needs missing prerequisite {dep}. Inspect --inbox show {mid}.")
            for owner, state in prior:
                if state == "PROCESSED":
                    continue
                blocked.add(mid)
                if state in ("FAILED", "CANCELLED", "SUPERSEDED"):
                    issues.append(f"{mid} needs {dep} from {owner} ({state}). Reconcile before continuing.")
                    continue
                graph.add(mid, dep)
                waits.append(f"{row['recipient']} ({mid}) -> {owner} ({dep}, {state})")
    try:
        graph.prepare()
    except CycleError as error:
        issues.append("Circular inbox wait: " + " -> ".join(error.args[1]))
    return blocked


def watch_targets(db, team, agents, entries, policy, waits_view, tracked):
    """Build advisory notices from recorded obligations. Never retry original effects."""
    import hco_panel as panel
    targets = {}
    queued = set()
    issues = []
    attempt = panel.current(db)
    if attempt:
        if attempt["team"] != team or any(agents.get(role, (None,))[0] != key
                                          for role, key in attempt["owners"].items()):
            return {}, ["Panel identities changed or missing. Inspect --panel-action status."]
        request = attempt["request"]
        waits = attempt["waits"]
        if attempt.get("sent"):
            delivery = db.execute("SELECT state FROM deliveries WHERE id=? AND recipient='lead'",
                                  (f"panel-{request}",)).fetchone()
            if not delivery or delivery["state"] in ("FAILED", "CANCELLED", "SUPERSEDED", "PROCESSED"):
                issues.append(f"Panel #{request} sealed without an open delivery. Verify receipt and archive.")
        steps = panel.obligations(attempt)
        for role, step in sorted(steps.items()):
            chain = "lead -> review" + (" -> " + role if role != "review" else "")
            waits_view.append(f"{chain} (panel #{request} {step})")
        for role, wait in waits.items():
            owner = wait["owner"]
            event = json.dumps(wait.get("event", "evidence"), ensure_ascii=True)[:100]
            waits_view.append(f"{role} -> {owner} (signal {event})")
            if owner not in agents:
                issues.append(f"Missing panel dependency owner for {role}. Inspect --panel-action status.")
            path = [role]
            while path[-1] in waits:
                owner = waits[path[-1]]["owner"]
                if owner in path:
                    issues.append("Circular panel wait: " + " -> ".join(path + [owner]))
                    break
                path.append(owner)
            if issues:
                break
        for role, step in steps.items():
            key = attempt["owners"][role]
            entry = entries.get(key, {})
            held = entry.get("phase") in DRAINING
            blocked = role in waits or (held and not panel.continuing(attempt, role, entry))
            label = f"panel #{request} {step}"
            if role in waits:
                label += " waiting for " + waits[role]["owner"]
            elif blocked:
                queued.add(role)
                continue
            elif held:
                label += " during preparation"
            # A changed report needs a new confirmation. Another seat confirming
            # the same report does not restart this seat's timer.
            token = panel.notice_token(attempt, role, step, entry)
            targets[role] = dict(token=token, label=label, command=None if blocked else "--panel-action status",
                                 delay=0 if role in attempt["notify"] else policy["reminder_seconds"],
                                 base=attempt["base"], stage=attempt["stage"], revision=attempt["revision"])
    rows = db.execute("SELECT *" + JOIN + "WHERE " + OPEN + " ORDER BY seq").fetchall()
    blocked_messages = prerequisite_view(db, rows, waits_view, issues)
    for row in rows:
        role = row["recipient"]
        if agents.get(role, (None,))[0] != row["owner"] or not row["owner"]:
            issues.append(f"{row['id']} for {role}: verify missing or changed owner before transfer")
            continue
        if row["transport"] in ("sending", "uncertain", "blocked"):
            issues.append(f"{row['id']} for {role}: {row['transport']}. Reconcile the HCOM event before retry.")
            continue
        body = json.loads(row["body"])
        if row["id"] in blocked_messages:
            continue
        if row["transport"] == "direct":
            label = f"{role} -> reconcile direct event #{row['event']} ({row['state']})"
            waits_view.append(label)
            tracked.append((role, message_token(row), label))
            continue
        if row["transport"] not in ("routed", "reminded", "queued", "launch"):
            continue
        if attempt and row["event"] == attempt["request"]:
            continue  # The panel owns this exchange until its verified reply.
        if row["transport"] == "launch":
            waits_view.append(f"lead -> {role} (worker report for {row['id']}, {row['state']})")
        if body.get("report"):
            waits_view.append(f"lead -> inspect worker report {row['id']} ({row['state']})")
        hold = entries.get(row["owner"], {}).get("phase")
        if hold == "recover":
            waits_view.append(f"{row['id']} -> {role} checkpoint recovery")
            continue
        if hold in DRAINING and row["state"] != "PROCESSING" and not continuation(db, row, body):
            waits_view.append(f"{row['id']} -> {role} checkpoint preparation")
            queued.add(role)
            continue
        if row["transport"] == "launch" or (row["state"] == "PROCESSING" and body.get("kind") != "review"):
            # A claimed operation or worker launch is never retried. Track it separately.
            label = f"{role} -> record result for {row['id']} ({row['state']})"
            waits_view.append(label)
            tracked.append((role, message_token(row), label))
            continue
        command = "--inbox list"
        if body.get("kind") == "review" and not row["event"]:
            # A review requires an original HCOM receipt from its author.
            role = next((r for r, (k, _) in agents.items() if k == row["author"]), None)
            if not role:
                issues.append(f"{row['id']}: original author missing. Check the review receipt.")
                continue
            source_hold = entries.get(row["author"], {}).get("phase")
            if source_hold in DRAINING and not continuation(db, row, body):
                continue
            waits_view.append(f"{row['recipient']} -> {role} (original review receipt for {row['id']})")
            command = "--inbox retry " + row["id"]
        if attempt and role in attempt["waits"]:
            continue
        targets.setdefault(role, dict(token=message_token(row),
                                      label=f"inbox {row['id']} ({row['state']})", command=command,
                                      delay=0 if row["transport"] == "queued" else policy["reminder_seconds"],
                                      stage=body.get("stage"), base=body.get("base"),
                                      revision=body.get("revision")))
    # A later request may arrive after a reviewer finished its previous turn
    # without acknowledging preparation. Ask about that checkpoint only.
    for role in sorted(queued - targets.keys()):
        entry = entries[agents[role][0]]
        if attempt and role in attempt["waits"]:
            continue
        if entry.get("request"):
            targets[role] = dict(token=entry["request"], label="new work waiting for checkpoint",
                                 command="--context-agent show", preparation=True,
                                 delay=policy["reminder_seconds"])
    return targets, issues


def sweep(folder, session, team, agents):
    """Refresh receipts first. All automatic reminders use the same dependency and safety checks."""
    with gate(folder, team), database(folder) as db:
        register(db, team, agents)
        import_events(folder, db, agents)
    context.watchdog(folder, session, team, agents, managed=True)


def command(folder, session, argv, revision, *, payload=None):
    action, *ids = argv
    if action not in ("list", "show", "send", "retry", "ack", "claim", "complete", "resolve"):
        raise ValueError("Expected list, show, send, retry, ack, claim, complete or resolve")
    if len(ids) != (0 if action in ("list", "send") else 1):
        raise ValueError("Supply exactly one ID except for list and send")
    mid = ids[0] if ids else None
    data = payload if payload is not None else read_input() if action in ("send", "complete", "resolve") else {}
    inside = bool(os.environ.get("HCOM_PROCESS_ID"))
    if not inside and action in ("list", "show"):
        with database(folder, readonly=True) as db:
            if action == "list":
                print(json.dumps(dict(gap=get(db, "gap"), pending=pending(db)), indent=2))
            else:
                print(json.dumps(details(db, mid), indent=2))
        return
    if action == "resolve" and inside:
        raise ValueError("Operator reconciliation must run outside an agent")
    team = context.session_key(folder, session)
    if not live("=" + session):
        raise ValueError("This team uses legacy coordination")
    if action == "resolve":
        private(folder)
        os.environ["HCOM_DIR"] = str(folder / "bus")
    agents = roster(session)
    role = actor(agents) if action != "resolve" else None
    key = agents[role][0] if role else None
    starting = {}
    if action == "send":
        if "report" in data:
            raise ValueError("Use include_report to attach your task report")
        if data.get("include_report"):
            if not role.startswith("work-"):
                raise ValueError("Only a worker can attach its task report")
            report = folder / "reports" / (role[5:] + ".md")
            if (report.parent.is_symlink() or report.is_symlink() or not report.is_file()
                    or report.stat().st_nlink != 1):
                raise ValueError("Missing or unsafe task report")
            raw = report.read_bytes()
            data["report"] = dict(path=str(report.relative_to(folder)), text=raw.decode(),
                                  sha256=hashlib.sha256(raw).hexdigest())
        targets = data.get("to")
        if (not isinstance(targets, list) or not targets or any(
                not isinstance(r, str) or not re.fullmatch(ROLE, r) or r == role for r in targets)
                or len(set(targets)) != len(targets)):
            raise ValueError("Supply distinct recipient roles in to")
        stage = data.setdefault("stage", "plan")
        if stage not in ("plan", "final") or data.get("kind", "work") not in ("review", "work", "evidence"):
            raise ValueError("Expected stage plan/final and kind work/review/evidence")
        if data.get("kind") == "evidence" and targets != ["lead"]:
            raise ValueError("Evidence must go to the lead")
        if "reply_to" in data and (type(data["reply_to"]) is not int or data["reply_to"] <= 0):
            raise ValueError("Expected a positive HCOM reply_to event")
        if data.get("kind") == "review" and not (
                role == "lead" and targets == ["review"] and not data.get("reply_to") or
                role == "review" and targets == ["lead"] and data.get("reply_to")):
            raise ValueError("Review exchange requires lead and reviewer, with a linked verdict")
        if not isinstance(data.get("after", []), list) or any(
                not isinstance(dep, str) or dep == data.get("id") for dep in data.get("after", [])):
            raise ValueError("Supply predecessor message IDs in after")
        if "revision" not in data:
            data["revision"] = revision(stage)
        if not isinstance(data["revision"], str) or not data["revision"]:
            raise ValueError("Supply a nonempty revision")
        mid = data.get("id")
        if any(r not in agents for r in targets):
            for agent in context.members(session, starting=True).values():
                dest = agent["role"]
                if dest in targets and dest not in agents and not agent.get("session_id"):
                    if dest in starting:
                        raise ValueError("Ambiguous starting role")
                    starting[dest] = agent
    with gate(folder, team) as holds, database(folder) as db:
        register(db, team, agents)
        import_events(folder, db, agents)
        phase = phases.paused(folder)
        if action == "resolve":
            reconcile(db, mid, data, agents)
            result = dict(reconciled=mid)
        elif action == "send":
            if get(db, "panel/enabled") == "yes":
                if payload is not None:
                    import hco_panel
                    attempt = hco_panel.current(db)
                    if not attempt or not attempt.get("sent") or payload != hco_panel.envelope(attempt):
                        raise ValueError("Attempt changed before delivery")
                if role.startswith("review") and payload is None:
                    raise ValueError("Use --panel-action for panel traffic and the single verified verdict")
                if any(r.startswith("review") for r in targets):
                    if data.get("kind") != "review" or not data.get("base"):
                        raise ValueError("Send a managed review request with base HEAD to the chair")
                    if get(db, "panel/current") not in (None, "null"):
                        raise ValueError("Resolve the active panel request first")
            owners = {r: agents[r][0] if r in agents else "" for r in targets}
            if submit(db, data, short_name(agents[role][1]["name"]), key, owners):
                for dest, agent in starting.items():
                    put(db, f"start/{mid}/{dest}", launch_key(team, agent))
            else:
                starting.clear()
        elif action == "list":
            result = dict(hold=holds.get(key), gap=get(db, "gap"), phase=phase,
                          **outstanding(db, key, phase or holds.get(key)))
        elif action == "show":
            result = details(db, mid, key)
        elif action != "retry":
            result = transition(db, mid, role, key, action, data.get("result"), holds, revision, phase)
    if action in ("send", "retry"):
        for agent in (() if phases.paused(folder) else starting.values()):
            # A first authorized assignment can arrive before the tool exposes a
            # session ID. Wake the exact launch without disclosing the original.
            context.run("hcom", "send", "--from", "hco-inbox", "@" + agent["name"],
                        "--intent", "request", "--", f"An assignment awaits session registration. "
                        f"Run hco {folder.name} --inbox list. Wait for a verified assignment before work.")
        routes = dispatch(folder, session, team, agents, role, mid, revision)
        result = dict(id=mid, stored=True, routes=routes)
        print(json.dumps(result, indent=2))
        if phase and any(r["transport"] in ("queued", "reminded") and work_held(phase, data, r["recipient"]) for r in routes):
            raise ValueError(f"Stored during {phase}. Reconcile the saved message before release.")
        if any(r["transport"] in ("uncertain", "blocked", "sending") or r["reason"] and not r["event"] for r in routes):
            raise ValueError("Stored. Transport blocked or uncertain. Reconcile before release.")
    else:
        print(json.dumps(result, indent=2))


def details(db, mid, key=None):
    row = db.execute("SELECT * FROM messages WHERE id=?", (mid,)).fetchone()
    deliveries = [dict(r) for r in db.execute("SELECT * FROM deliveries WHERE id=?", (mid,))]
    if not row or (key and key != row["author"] and not any(key == r["owner"] for r in deliveries)):
        raise ValueError("No matching message for this session")
    return dict(id=mid, sender=row["sender"], original=json.loads(row["body"]), deliveries=deliveries)


def guidance(command):
    cli = command + " --inbox"
    return (f"Managed coordination v1. After assignment, at each milestone and after recovery run {cli} list. "
            "During preparation finish existing obligations only. Use next_candidate for verified replies "
            "and reports. Queue new work. During recovery reconcile first. "
            f"Use {cli} send with JSON stdin for all assignments, feedback, worker reports and review traffic. "
            'Use {"id":"unique-stable-id","to":["lead"],"text":"full message","task":"task",'
            '"kind":"work","stage":"plan"} with exact roles lead, review or work-TASK. '
            "Workers include include_report=true with the delivery to preserve reports/TASK.md. "
            "Supply after as predecessor message IDs where needed. "
            "For review exchanges use kind review, stage plan or final, revision and actual integer reply_to "
            "for the verdict. For answers to existing questions include the original reply_to event "
            "and matching stage and revision. Use returned HCOM event numbers for --record-review. "
            "Keep originals until stored. Storage is not completion. Only the author can retry ID. "
            "If review transport is queued, wait for the retry notice or retry at the next milestone. "
            "Check for an actual event before recording. Never substitute a notification or repeat an uncertain send. "
            f"Use {cli} show ID, then claim ID before processing eligible work, dependencies first, oldest first. "
            "Verify scope, evidence, approvals and revision. Reconcile earlier PROCESSING items before retry. "
            f'Use {cli} complete ID with JSON {{"result":"evidence reference"}} after recording the outcome. '
            "After ready or recovered recheck list and resume authorized work at next_candidate. "
            "Check each original against the live revision first. Report blocked or unbound work. ")


def assignment(folder, session, role, tree, revision, prompt):
    """Record launch intent before tmux creation. A crash leaves inspectable work."""
    team = context.session_key(folder, session)
    with gate(folder, team) as holds, database(folder) as db:
        phases.guard(folder)
        state = context.read(folder / "context/state.json")
        leads = [k for k, a in state.get("agents", {}).items() if a["role"] == "lead"]
        lead = leads[0] if state.get("team") == team and len(leads) == 1 else None
        if any(k in holds for k in leads):
            raise ValueError("Lead draining. Leave worker pending until recovery")
        if get(db, "gap"):
            raise ValueError("Reconcile HCOM history before launching workers")
        if db.execute("SELECT 1 FROM deliveries WHERE recipient=? AND transport='launch' AND " + OPEN,
                      (role,)).fetchone():
            raise ValueError("Outstanding assignment. Reconcile its evidence before relaunch")
        mid = "task-" + secrets.token_hex(12)
        submit(db, dict(id=mid, text=prompt, task=role[5:], revision=revision, tree=str(tree),
                        team=team, stage="plan", lead=lead), "launcher", "launcher", {role: ""})
        db.execute("UPDATE deliveries SET transport='launch' WHERE id=?", (mid,))
        return mid


def bind_worker(folder, mid, pane):
    with database(folder) as db:
        put(db, "pane/" + mid, pane)


def launch_key(team, agent):
    ctx = agent["launch_context"]
    return fingerprint((team, agent["name"], agent["role"], agent.get("created_at"),
                        ctx["process_id"], ctx["pane_id"]))


def register(db, team, agents):
    for row in db.execute("SELECT * FROM deliveries WHERE transport='queued' AND owner='' AND state='SAVED'"):
        role, mid = row["recipient"], row["id"]
        if role in agents and get(db, f"start/{mid}/{role}") == launch_key(team, agents[role][1]):
            db.execute("UPDATE deliveries SET owner=?,reason=NULL WHERE id=? AND recipient=?",
                       (agents[role][0], mid, role))
            log(db, mid, role, "registered", agents[role][0])
    for row in db.execute("SELECT *" + JOIN + "WHERE transport='launch' AND owner='' AND state='SAVED'"):
        role, mid = row["recipient"], row["id"]
        if (role in agents and json.loads(row["body"])["team"] == team
                and get(db, "pane/" + mid) == agents[role][1]["launch_context"]["pane_id"]):
            db.execute("UPDATE deliveries SET owner=? WHERE id=?", (agents[role][0], mid))
