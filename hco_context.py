"""Feature-local context observation and cooperative checkpoint requests."""
from contextlib import contextmanager, ExitStack
from datetime import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess as sp
import sys
import tempfile
import time

DEFAULTS = {"mode": "assist", "threshold": 65, "interval": 30}
MODES = ("off", "observe", "assist", "auto")
ACTIONS = ("show", "checkpoint", "defer", "ready", "recovered")
# HCOM 0.7.32 does not own an atomic check-and-compact operation for either
# interactive client. No terminal command injection is a supported fallback.
LIMITATION = "assist only: no guarded compaction trigger"
READY_TTL = 60
MONITOR_VERSION = 1
REPLACE = 75
BACKOFF = (1, 2, 4)
RESTART_WINDOW = 600
REPLACE_TIMEOUT = 20
WATCH = dict(recovery_seconds=60, reminder_seconds=180, alert_seconds=600, max_reminders=3)
TAIL_BYTES = 1024 * 1024


def run(*args, timeout=5):
    return sp.check_output(args, text=True, stderr=sp.DEVNULL, timeout=timeout).strip()


def private_dir(folder):
    path = folder / "context"
    if any(p.is_symlink() for p in (folder.parent, folder, folder / "bus", folder / "PLAN.md", path)):
        raise ValueError("Unsafe context path")
    if not (folder / "bus").is_dir() or not (folder / "PLAN.md").is_file():
        raise ValueError("Missing feature for context monitoring")
    root = folder.parent.parent
    if (sp.run(["git", "-C", root, "check-ignore", "-q", path], timeout=5).returncode
            or run("git", "-C", root, "ls-files", "--", path)):
        raise ValueError("Context storage must be private and Git-ignored")
    return path


def check_file(path):
    if path.is_symlink() or (path.exists() and (
            not path.is_file() or path.stat().st_nlink != 1 or path.stat().st_mode & 0o077)):
        raise ValueError(f"Unsafe context file: {path}")


def read(path):
    check_file(path)
    if not path.exists():
        return {}
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError(f"Invalid context data: {path}")
    return value


def write(path, data):
    check_file(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as tmp:
        json.dump(data, tmp)
        tmp.write("\n")
    os.replace(tmp.name, path)


@contextmanager
def locked(path, *, timeout=None):
    """Short state transactions. The monitor's lifetime lock is separate."""
    if path.is_symlink() or not path.is_dir() or path.stat().st_mode & 0o077:
        raise ValueError("Context directory must be private")
    fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        if timeout is None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        else:
            deadline = time.monotonic() + timeout
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise ValueError("Monitor state busy. Inspect -l before retrying.") from None
                    time.sleep(.05)
        yield
    finally:
        os.close(fd)


def launch(folder, team):
    """Only the matching live tmux session may use these temporary settings."""
    data = read(folder / "launch.json")
    return data if team and data.get("team") == team else {}


def settings(path, team=None):
    data = launch(path.parent, team) if team else {}
    config = data.get("context") or read(path / "settings.json") or DEFAULTS.copy()
    if (config.get("mode") not in MODES or type(config.get("threshold")) is not int
            or not 1 <= config["threshold"] <= 100 or type(config.get("interval")) is not int
            or not 1 <= config["interval"] <= 3600):
        raise ValueError("Invalid context settings")
    validate_watch(config)
    return config


def validate_watch(config):
    for key, default in WATCH.items():
        high = 10 if key == "max_reminders" else 86400
        value = config.get(key, default)
        if type(value) is not int or not 1 <= value <= high:
            raise ValueError(f"context.{key} needs an integer from 1 to {high}")


def context_values(config, mode=None, threshold=None, interval=None):
    updated = config.copy()
    for key, value in (("mode", mode), ("threshold", threshold), ("interval", interval)):
        if value is not None:
            updated[key] = value
    return updated


def configure(folder, mode, threshold, interval, team=None):
    path = private_dir(folder)
    path.mkdir(mode=0o700, exist_ok=True)
    with locked(path):
        config = context_values(settings(path), mode, threshold, interval)
        write(path / "settings.json", config)
        # The caller holds the feature lock. Persist only the deliberate change
        # to the baseline and keep unrelated profile choices for the live run.
        if team:
            snapshot = launch(folder, team)
            if snapshot:
                config = context_values(snapshot["context"], mode, threshold, interval)
                snapshot["context"] = config
                write(folder / "launch.json", snapshot)
    print(description(config), flush=True)


def description(config):
    mode = config["mode"]
    if mode == "auto":
        mode += f" ({LIMITATION})"
    return f"Context: {mode}, prepare at {config['threshold']}%, sample every {config['interval']}s"


def session_key(folder, session):
    target = "=" + session
    if run("tmux", "show-environment", "-t", target, "HCOM_DIR") != f"HCOM_DIR={folder / 'bus'}":
        raise ValueError("Different feature bus")
    return run("tmux", "list-panes", "-s", "-t", target, "-F",
               "#{pid}:#{session_id}:#{session_created}").splitlines()[0]


def monitor_lock(path, name="monitor.lock"):
    lock = path / name
    check_file(lock)
    fd = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    return fd


def running(path, name="monitor.lock"):
    if not (path / name).exists():
        return False
    fd = monitor_lock(path, name)
    if fd is None:
        return True
    os.close(fd)
    return False


def owner(path, name, pid, fd):
    """Require the exact private lock file, live descriptor and kernel lock."""
    if type(pid) is not int or type(fd) is not int or pid <= 0 or fd < 0:
        return False
    try:
        return (os.path.samefile(path / name, f"/proc/{pid}/fd/{fd}") and running(path, name))
    except OSError:
        return False


def supervised(path, team, record):
    return (record.get("team") == team and record.get("version") == MONITOR_VERSION
            and owner(path, "supervisor.lock", record.get("parent"), record.get("parent_fd")))


def active_child(path, team, record, pulse):
    return (supervised(path, team, record) and record.get("status") == "running"
            and pulse.get("version") == MONITOR_VERSION and pulse.get("team") == team
            and record["parent"] == pulse.get("parent")
            and record.get("instance") and record["instance"] == pulse.get("instance")
            and record["child"] == pulse.get("pid") and record["child_fd"] == pulse.get("fd")
            and owner(path, "monitor.lock", record["child"], record["child_fd"])
            and (path / "monitor.lock").read_text() == team)


def recent_restarts(record, now):
    return [t for t in record.get("restarts", []) if now - t < RESTART_WINDOW]


def spawn_supervisor(folder, session, key):
    """Reserve both locks before detaching so simultaneous reattaches cannot start two senders."""
    with ExitStack() as cleanup:
        locks = []
        for name in ("supervisor.lock", "monitor.lock"):
            fd = monitor_lock(folder / "context", name)
            if fd is None:
                return False
            cleanup.callback(os.close, fd)
            locks.append(fd)
        parent, child = locks
        for fd in locks:
            os.ftruncate(fd, 0)
            os.write(fd, key.encode())
        env = {k: v for k, v in os.environ.items() if not k.startswith("HCOM_")}
        env["HCOM_DIR"] = str(folder / "bus")
        sp.Popen([sys.executable, "-I", "-B", str(Path(__file__).resolve()), str(folder),
                  session, key, str(child), "supervise", str(parent)], cwd=folder.parent.parent,
                 env=env, pass_fds=locks, stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL,
                 start_new_session=True)
        return True


def start(folder, session):
    path = folder / "context"
    if not path.exists() and not path.is_symlink():
        return
    private_dir(folder)
    key = session_key(folder, session)
    deadline = time.monotonic() + 7
    while True:
        with locked(path):
            if settings(path, key)["mode"] == "off":
                return
            if running(path, "supervisor.lock"):
                if (path / "supervisor.lock").read_text() == key:
                    return
            elif running(path):
                if (path / "monitor.lock").read_text() == key:
                    print("WARNING: monitor has no supervisor. Leave it running until a fresh team start.",
                          file=sys.stderr)
                    return
            else:
                record = read(path / "supervisor.json")
                if record.get("team") == key and len(recent_restarts(record, time.time())) >= len(BACKOFF):
                    print("WARNING: monitor restart limit reached. Inspect -l before reopening.", file=sys.stderr)
                    return
                if spawn_supervisor(folder, session, key):
                    return
        if time.monotonic() >= deadline:
            raise ValueError("Previous context monitor is still exiting. Reopen the feature.")
        time.sleep(.1)


@contextmanager
def lifecycle(folder, *, blocking=True):
    """Share the launcher feature lock with other readers. Shutdown has exclusive ownership."""
    fd = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | (0 if blocking else fcntl.LOCK_NB))
        except BlockingIOError:
            raise ValueError("Feature busy or stopping. Monitor replacement refused.") from None
        yield
    finally:
        os.close(fd)


def stale(record, pulse, config):
    return time.time() - (pulse.get("success") or record["started"]) > 2 * config["interval"] + 15


def monitor_health(path, team, config):
    record = read(path / "supervisor.json")
    pulse = read(path / "heartbeat.json")
    if not supervised(path, team, record):
        if running(path):
            return "ATTENTION: monitor has no verified supervisor. Inspect before a fresh team start."
        if record.get("team") == team and record.get("status") == "exhausted":
            return "ATTENTION: monitor restart limit reached. Inspect failures and reopen after cooldown."
        return "Monitor stopped. Reopen the feature to restart."
    if record.get("status") == "backoff":
        return f"Supervisor waiting {record['delay']}s after monitor exit {record['exit']}."
    if not active_child(path, team, record, pulse):
        return "Supervisor waiting for a verified monitor heartbeat."
    age = int(time.time() - (pulse.get("success") or record["started"]))
    info = (f"Supervisor active · monitor v{MONITOR_VERSION} · "
            f"{len(recent_restarts(record, time.time()))} automatic restarts in 10 min")
    if stale(record, pulse, config):
        return f"ATTENTION: no successful sweep for {age}s. Inspect the live monitor. " + info
    if pulse.get("error"):
        return f"ATTENTION: monitor sweep failed ({pulse['error']}). " + info
    if not pulse.get("success"):
        return info + " · waiting for first successful sweep"
    return info + f" · last successful sweep {max(0, age)}s ago"


def restart_monitor(folder, session):
    """Ask a verified child to exit between sweeps. Never signal a PID or touch agent panes."""
    path = private_dir(folder)
    with lifecycle(folder, blocking=False):
        team = session_key(folder, session)
        config = settings(path, team)
        if not path.exists() or config["mode"] == "off":
            raise ValueError("Monitoring is disabled. No replacement requested.")
        with locked(path, timeout=2):
            record = read(path / "supervisor.json")
            pulse = read(path / "heartbeat.json")
            if not active_child(path, team, record, pulse):
                raise ValueError("No compatible supervised monitor. Check -l before a fresh team start.")
            if stale(record, pulse, config):
                raise ValueError("Stale heartbeat with a live lock. Inspect before replacement.")
            if pulse.get("managed") != bool(managed_inbox(folder, session)):
                raise ValueError("Coordination mode changed. Inspect the team before replacement.")
            state = read(path / "state.json")
            if state.get("team") != team or state.get("watchdog_version") != 1:
                raise ValueError("Incompatible or unsampled monitoring state. Inspect -l.")
            old = record["instance"]
            previous = read(path / "restart.json")
            if previous.get("team") == team and previous["expires"] > time.time() and (
                    previous["instance"] == old or not pulse.get("success")):
                raise ValueError("Monitor replacement already pending.")
            ticket = secrets.token_hex(16)
            write(path / "restart.json", dict(team=team, instance=old, ticket=ticket,
                                              expires=time.time() + REPLACE_TIMEOUT))
        print("Requested monitor exit at the next poll boundary.", flush=True)
        deadline = time.monotonic() + REPLACE_TIMEOUT
        while time.monotonic() < deadline:
            record = read(path / "supervisor.json")
            if not supervised(path, team, record) or record.get("parent") != pulse["parent"]:
                raise ValueError("Supervisor changed during replacement. Inspect -l.")
            if record.get("instance") != old:
                if record.get("replacement") != ticket:
                    raise ValueError("Unexpected monitor change. Inspect -l.")
                current = read(path / "heartbeat.json")
                if active_child(path, team, record, current):
                    if current.get("error"):
                        raise ValueError(f"Replacement sweep failed ({current['error']}). Inspect -l.")
                    if current.get("success") and session_key(folder, session) == team:
                        print("Monitor replaced. Verified a successful sweep on the same team.")
                        return
            time.sleep(.1)
        raise ValueError("Monitor replacement unverified before timeout. Inspect -l. No process was killed.")


def display(folder, session):
    path = folder / "context"
    if not path.exists() and not path.is_symlink():
        return
    private_dir(folder)
    team = session_key(folder, session)
    # Atomic files keep -l available even if a frozen monitor holds the state lock.
    config = settings(path, team)
    print(description(config))
    if config["mode"] == "off":
        return
    print(" ", monitor_health(path, team, config))
    if not running(path):
        return
    state = read(path / "state.json")
    if (state.get("team") != team
            or time.time() - state.get("poll", 0) > 2 * config["interval"] + 15):
        print("  Waiting for monitor data. Reopen the feature to restart a stopped monitor.")
        return
    if state.get("error"):
        print("  Monitor waiting:", state["error"])
    for agent in state.get("agents", {}).values():
        pct = agent.get("percent")
        age = max(0, int(time.time() - agent["sample"])) if agent.get("sample") else None
        value = "unknown" if pct is None else f"{pct:.1f}% ({age}s ago)"
        warning = " high" if pct is not None and pct >= 85 else ""
        print(f"  {agent['role']} {agent['name']}  {value}{warning}  {agent['status']}")
    if state.get("watchdog") and config["mode"] in ("assist", "auto"):
        show_health(state["watchdog"])


def members(session, *, starting=False):
    """Match process-bound local agents to this team's live tmux panes."""
    panes = {}
    fmt = "#{pane_id}|#{pane_dead}|#{window_name}|#{@hco_task}"
    for line in run("tmux", "list-panes", "-s", "-t", "=" + session, "-F", fmt).splitlines():
        pane, dead, name, task = line.split("|", 3)
        if dead == "0":
            panes[pane] = "work-" + task if task else name
    import hco_panel as panel
    config = panel.live(session)
    roles = panel.seats(config["names"])
    result = {}
    for a in json.loads(run("hcom", "list", "--json")):
        ctx = a.get("launch_context") or {}
        role = panes.get(ctx.get("pane_id"))
        name = a.get("name", "")
        tag = a.get("tag")
        if not role:
            continue
        if role.startswith("work-") and re.fullmatch(r"work-[\w-]+", role):
            expected_tag, client = "work", panel.provider(config, panel.worker_key(config, role[5:]))
        elif role == "lead":
            expected_tag, client = "lead", panel.provider(config, "lead")
        elif role in roles:
            client = roles[role]
            expected_tag = panel.tag(role)
        else:
            continue
        expected = (expected_tag, "antigravity" if client == "agy" else client)
        if ((tag, a.get("tool")) != expected
                or not re.fullmatch(re.escape(tag) + r"-[a-zA-Z0-9_]+", name)
                or not a.get("process_bound") or not ctx.get("process_id")
                or (not a.get("session_id") and not starting) or a.get("parent_name") or a.get("headless")):
            continue
        identity = [name, a.get("session_id"), ctx["process_id"], ctx["pane_id"], role, a.get("created_at")]
        key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        result[key] = dict(a, role=role)
    return result


def fraction(usage):
    ratio = usage.get("context_usage_ratio")
    used, window = usage.get("context_tokens"), usage.get("context_window")
    if ratio is not None and (type(ratio) not in (int, float) or not 0 <= ratio <= 1):
        return None
    if used is not None and window is not None:
        if type(used) is not int or type(window) is not int or window <= 0 or not 0 <= used <= window:
            return None
        if ratio is not None and abs(used / window - ratio) > .01:
            return None
        return used / window
    return ratio


def latest(agent):
    """Identify an actual usage record, never infer freshness from a file touch."""
    filename = Path(agent.get("transcript_path") or "")
    if not filename.is_absolute() or filename.is_symlink() or not filename.is_file():
        return None
    if agent["tool"] == "codex" and not filename.name.endswith(agent["session_id"] + ".jsonl"):
        return None
    with filename.open("rb") as f:
        start = max(0, os.fstat(f.fileno()).st_size - TAIL_BYTES)
        f.seek(start)
        if start:
            f.readline(TAIL_BYTES)
        lines = f.read(TAIL_BYTES).splitlines()
    if agent["tool"] == "antigravity" and agent["session_id"] not in filename.parts:
        return None
    sample = compact = None
    for line in reversed(lines):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if not isinstance(r, dict):
            continue
        if agent["tool"] == "claude" and (r.get("sessionId") != agent["session_id"] or r.get("isSidechain")):
            continue
        if agent["tool"] == "antigravity":
            stamp = r.get("created_at") or r.get("timestamp")
            if r.get("type") == "CHECKPOINT":
                compact = stamp
                break
            if (sample or r.get("type") != "PLANNER_RESPONSE" or not stamp
                    or "output_tokens" not in r):
                continue
            tokens = r.get("input_tokens", 0) + r.get("cache_read_tokens", 0)
            when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            if tokens > 0 and when.tzinfo is not None:
                sample = (when.timestamp(), tokens)
            continue
        payload = r.get("payload") or {}
        kind = payload.get("type") if isinstance(payload, dict) else None
        if (r.get("type") == "compacted" or kind == "context_compacted"
                or (r.get("type") == "system" and r.get("subtype") == "compact_boundary")):
            compact = r.get("timestamp")
            break
        if sample or not r.get("timestamp"):
            continue
        if agent["tool"] == "claude":
            raw = (r.get("message") or {}).get("usage") if r.get("type") == "assistant" else None
            if not raw:
                continue
            tokens = sum(raw.get(k, 0) for k in
                         ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
            if not tokens and not raw.get("context_usage_ratio"):
                continue
        elif kind == "token_count" and payload.get("info"):
            tokens = payload["info"].get("last_token_usage", {}).get("total_tokens")
            if tokens is None:
                continue
        else:
            continue
        when = datetime.fromisoformat(r["timestamp"].replace("Z", "+00:00"))
        if when.tzinfo is None:
            return None
        sample = (when.timestamp(), tokens)
    return sample, compact


def measure(agent):
    record = latest(agent)
    if not record or not record[0]:
        return None, None, record[1] if record else None
    (stamp, tokens), compact = record
    usage = json.loads(run("hcom", "list", agent["name"], "usage"))
    ratio = fraction(usage)
    if ratio is None or (tokens and usage.get("context_tokens") != tokens):
        return None, None, compact
    return stamp, 100 * ratio, compact


def mark(state, entry, status, now):
    if entry.get("status") != status:
        entry["status"] = status
        history = state.setdefault("events", [])
        history.append([int(now), entry["name"], status])
        del history[:-64]


def clear_request(entry):
    for key in ("request", "phase", "until", "cursor", "plan", "high", "low", "recovery", "delivery", "needs_notice", "panel_request"):
        entry.pop(key, None)


def expire(state, entry, reason, now):
    entry.update(phase="hold", request=secrets.token_hex(12))
    mark(state, entry, reason, now)


def observe(state, entry, config, sample, now, active):
    """One preparation per pressure episode, even after a lost send receipt."""
    stamp, percent, compact = sample
    entry.update(sample=stamp, percent=percent)
    if config["mode"] == "observe" and entry.get("phase"):
        clear_request(entry)
        mark(state, entry, "observing", now)
    if compact and entry.get("compact") != compact:
        known_session = entry.get("status") or entry.get("last") or entry.get("request") or entry.get("phase")
        entry["compact"] = compact
        if config["mode"] != "observe" and known_session:
            clear_request(entry)
            entry["phase"] = "recover"
    if entry.get("phase") == "recover":
        mark(state, entry, "native compaction: verify checkpoint and resume", now)
        if active and not entry.get("recovery"):
            entry["recovery"] = secrets.token_hex(12)
            return entry["recovery"]
        return
    fresh = stamp is not None and percent is not None and 0 <= now - stamp <= max(90, 3 * config["interval"])
    if entry.get("phase") in ("ready", "idle"):
        if not fresh or now >= entry["until"] or active and entry["phase"] == "idle":
            expire(state, entry, "readiness expired, checkpoint retained", now)
        return
    if not fresh:
        entry["high"] = entry["low"] = 0
        mark(state, entry, "unknown or stale sample" if not entry.get("request")
             else "stale sample; request on hold", now)
        return
    if entry.get("last", 0) >= stamp:
        return
    entry["last"] = stamp
    threshold = config["threshold"]
    entry["low"] = entry.get("low", 0) + 1 if percent < min(60, threshold * .8) else 0
    if entry["low"] >= 2:
        clear_request(entry)
    if entry.get("request"):
        if entry["phase"] != "hold":
            mark(state, entry, entry.get("delivery", entry["phase"]), now)
        return
    if config["mode"] == "observe":
        mark(state, entry, "observing", now)
        return
    entry["high"] = entry.get("high", 0) + 1 if percent >= threshold else 0
    if entry["high"] < 2 or not active:
        mark(state, entry, "watching" if active else "waiting for active turn", now)
        return
    entry["phase"] = "pending"
    entry["request"] = secrets.token_hex(12)
    mark(state, entry, "pending", now)
    return entry["request"]


def plan_id(folder):
    return run("git", "-C", folder.parent.parent, "hash-object", folder / "PLAN.md")


def review_revision(folder, stage):
    # Bind planning to the plan, and final reviews to the integrated contents
    # including staged, unstaged and untracked files outside ignored local state.
    root = folder.parent.parent
    plan = plan_id(folder)
    if stage == "plan":
        return plan
    digest = hashlib.sha256(plan.encode())
    def files(*args):
        return sp.check_output(["git", "-C", root, "ls-files", "-z", *args])
    digest.update(files("--stage"))
    changed = files("--modified", "--others", "--exclude-standard").split(b"\0")
    for name in sorted(set(changed) - {b""}):
        path = root / os.fsdecode(name)
        digest.update(name + b"\0")
        if path.is_symlink():
            digest.update(b"link:" + os.readlink(os.fsencode(path)))
        elif path.is_file():
            digest.update(str(path.stat().st_mode).encode())
            digest.update(run("git", "-C", root, "hash-object", "--no-filters", "--", path).encode())
        else:
            digest.update(b"absent-or-submodule")
    return digest.hexdigest()


def guidance(command):
    return (f"Context assistance: after assignment, use {command} --context-agent show for your own "
            "request, jobs and recovery note. Only when assist is enabled, save short checkpoints "
            "at milestones. Account for background tests and subagents through completion, analysis "
            "and recorded evidence. Defer while busy. Never compact on a preparation message. "
            "After native compaction restore instructions, compare PLAN.md, STATUS.md, jobs, reviews "
            "and unread messages with the note. Resume only authorized work. ")


def managed_inbox(folder, session):
    if not (folder / "coordination").exists():
        return None
    import hco_inbox
    return hco_inbox if hco_inbox.live("=" + session) else None


def agent_action(folder, session, action):
    """A scoped local control channel. HCOM external senders have no agent inbox."""
    process = os.environ.get("HCOM_PROCESS_ID")
    if not process or os.environ.get("HCOM_DIR") != str(folder / "bus"):
        raise ValueError("Run inside the assigned HCOM agent")
    path = private_dir(folder)
    data = {}
    if action != "show":
        raw = sys.stdin.read(8193)
        if len(raw) > 8192:
            raise ValueError("Keep the checkpoint under 8192 characters")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object on stdin")
    team = session_key(folder, session)
    import hco_phase
    inbox = managed_inbox(folder, session)
    agents = members(session)
    matches = [k for k, a in agents.items() if a["launch_context"]["process_id"] == process]
    if len(matches) != 1:
        raise ValueError("No unique session for this agent")
    key = matches[0]
    revision = plan_id(folder)
    with locked(path):
        config = settings(path, team)
        if config["mode"] not in ("assist", "auto"):
            raise ValueError("Context assistance disabled")
        state = read(path / "state.json")
        entry = state.get("agents", {}).get(key)
        if state.get("team") != team or not entry:
            raise ValueError("Wait for this session to be sampled")
        file = path / (key + ".json")
        note = read(file)
        extra = {}
        if inbox:
            with inbox.database(folder) as db:
                roster = {a["role"]: (k, a) for k, a in agents.items()}
                inbox.register(db, team, roster)
                inbox.import_events(folder, db, roster)
                extra = dict(recovery=entry.get("recovery"), pending=inbox.pending(db, key),
                             history_gap=inbox.get(db, "gap"))
                if action in ("ready", "recovered") and extra["history_gap"]:
                    raise ValueError("Reconcile HCOM history before handoff")
        work_phase = hco_phase.paused(folder)
        if action == "show":
            print(json.dumps(dict(**extra, work_phase=work_phase, request=entry.get("request"), phase=entry.get("phase"),
                                  checkpoint=note, current_plan=revision,
                                  outdated=bool(note and note.get("plan") != revision)), indent=2))
            print('Use --context-agent checkpoint|defer|ready|recovered with JSON on stdin. '
                  'Include "note" (goal, progress, authority, evidence and next step), '
                  '"jobs" mapping each owned job to running, finished, analyzed or recorded, '
                  'and "request" for defer/ready. Ready/recovered also require "settled":true '
                  'after verifying analysis, reviews, jobs, user input and pending messages.')
            if inbox:
                print('Echo "recovery" on recovered. Check --inbox list before new work. '
                      'Record command, cwd, output, exit and interpretation in the note for each job.')
            return
        if action in ("defer", "ready") and (
                not entry.get("request") or data.get("request") != entry["request"]
                or entry.get("plan") != revision or entry.get("phase") not in ("pending", "deferred", "hold")):
            raise ValueError("Missing, stale or already acknowledged request")
        if action == "recovered" and entry.get("phase") != "recover":
            raise ValueError("No recovery pending")
        if inbox and action == "recovered" and (
                not entry.get("recovery") or data.get("recovery") != entry["recovery"]):
            raise ValueError("Missing or stale recovery ID. Run --context-agent show")
        jobs = data.get("jobs")
        if (not isinstance(jobs, dict) or any(not k or v not in ("running", "finished", "analyzed", "recorded")
                                              for k, v in jobs.items())
                or not isinstance(data.get("note"), str) or not data["note"].strip()):
            raise ValueError("Supply a nonempty note and explicit jobs object")
        for name, previous in note.get("jobs", {}).items():
            if previous != "recorded" and name not in jobs:
                raise ValueError("Account for every previously outstanding job")
        if action in ("ready", "recovered") and (
                data.get("settled") is not True or any(v != "recorded" for v in jobs.values())):
            raise ValueError("Wait for every job, analysis and evidence before acknowledging")
        now = time.time()
        checkpoint = dict(plan=revision, time=now, jobs=jobs, note=data["note"])
        if inbox:
            checkpoint.update(team=team, role=agents[key]["role"], session=key,
                              request=entry.get("request"), recovery=entry.get("recovery"))
            with inbox.database(folder) as db:
                checkpoint["position"] = db.execute("SELECT max(seq) FROM messages").fetchone()[0]
                db.execute("INSERT INTO checkpoints VALUES (?,?,?)", (key, now, json.dumps(checkpoint)))
        write(file, checkpoint)
        if action == "defer":
            entry.pop("delivery", None)
            entry["phase"] = "deferred"
            mark(state, entry, "deferred", now)
        elif action == "ready":
            entry.pop("delivery", None)
            entry.update(phase="ready", until=now + READY_TTL)
            mark(state, entry, "checkpoint saved; waiting for turn end", now)
        elif action == "recovered":
            entry["restored"] = entry.get("recovery")
            clear_request(entry)
            mark(state, entry, "recovery acknowledged", now)
        elif entry.get("phase") in ("ready", "idle"):
            expire(state, entry, "new checkpoint, readiness expired", now)
        write(path / "state.json", state)
        print("Context checkpoint saved. No compaction command issued.")
        if work_phase and action in ("ready", "recovered"):
            print(f"Phase {work_phase}. Do not resume assignments. Read --phase-status.")
        elif inbox and action in ("ready", "recovered"):
            with inbox.database(folder, readonly=True) as db:
                resume = inbox.outstanding(db, key, False)
            print("Assist only. Verify and resume eligible work via --inbox list.", json.dumps(resume))


def idle_cursor(agent):
    """A conservative activity fence for assisted handoffs, never permission to type."""
    if agent.get("status") != "listening" or agent.get("unread_count") != 0:
        return None
    screen = json.loads(run("hcom", "term", agent["name"], "--json"))
    if (screen.get("ready") is not True or screen.get("prompt_empty") is not True
            or screen.get("input_text") != ""):
        return None
    # Any intervening bus event invalidates the idle observation, even if a
    # short task started and ended between polls. Never persist screen contents.
    event = json.loads(run("hcom", "events", "--last", "1", "--full"))
    return [event["id"], event["ts"]]


def notify(folder, agent, request, recovery):
    command = f"hco {folder.name} --context-agent"
    text = (f"Context preparation {request}. This is not a work assignment or a command to compact. "
            f"At the next safe milestone use {command} show for instructions. "
            f"Use {command} defer while work remains, then ready with this request ID only after "
            "all background jobs, tests, analysis and review handoffs are recorded. "
            "Do not interrupt work or type /compact. Only built-in or human compaction is available.")
    if recovery:
        text = (f"Native compaction detected. At a safe boundary use {command} show. "
                "Restore role instructions, verify phase status, plan, approvals, reviews, jobs and messages. Never start work during closure. "
                f"Use {command} recovered after reconciliation. Never replay completed work or infer approval.")
    run("hcom", "send", "--from", "hco-context", "@" + agent["name"], "--intent", "request",
        "--thread", "context-" + request, "--no-wake", "--", text)


ERRORS = (OSError, sqlite3.Error, sp.SubprocessError, ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError)


def poll(folder, session, team, config, inbox=None):
    path = private_dir(folder)
    agents = members(session)
    if inbox:
        roster = {a["role"]: (k, a) for k, a in agents.items()}
        if len(roster) != len(agents):
            raise ValueError("Ambiguous role")
        with inbox.database(folder) as db:
            inbox.register(db, team, roster)
            inbox.import_events(folder, db, roster)
    revision = plan_id(folder)
    previous = read(path / "state.json")
    measured = {}
    for key, agent in agents.items():
        if settings(path, team) != config:
            return
        sample, cursor = (None, None, None), None
        try:
            sample = measure(agent)
            if (config["mode"] != "observe"
                    and previous.get("agents", {}).get(key, {}).get("phase") in ("ready", "idle")):
                cursor = idle_cursor(agent)
        except ERRORS:
            pass  # Missing telemetry can never trigger a request or readiness.
        measured[key] = sample, cursor

    if session_key(folder, session) != team:
        return
    sends = []
    with locked(path):
        if settings(path, team) != config:
            return
        state = read(path / "state.json")
        if state.get("team") != team:
            state = {"team": team, "agents": {}}
        now = time.time()
        active = {}
        # A transiently incomplete roster must not cause a duplicate request.
        # Keep only recent absent identities, never surface them as live agents.
        absent = state.get("absent", {})
        for key, old in state["agents"].items():
            if key not in agents and old.get("phase"):
                if old["phase"] in ("ready", "idle"):
                    expire(state, old, "agent disappeared, readiness expired", now)
                absent[key] = old
        for key, agent in agents.items():
            entry = state["agents"].get(key) or absent.pop(key, None) or dict(name=agent["name"], role=agent["role"])
            active[key] = entry
            if state.get("config") != config:
                entry["high"] = entry["low"] = 0
            if entry.get("request") and entry.get("plan") != revision:
                clear_request(entry)
                mark(state, entry, "plan changed, waiting for fresh samples", now)
            sample, cursor = measured[key]
            request = observe(state, entry, config, sample, now, agent.get("status") == "active")
            if request and inbox and entry.get("phase") == "pending":
                import hco_panel
                with inbox.database(folder, readonly=True) as db:
                    attempt = hco_panel.current(db)
                    if (attempt and attempt["team"] == team and not attempt.get("sent")
                            and attempt["owners"].get(agent["role"]) == key):
                        entry["panel_request"] = attempt["request"]
            if entry.get("phase") == "recover" and not entry.get("recovery"):
                entry["recovery"] = secrets.token_hex(12)
                entry["needs_notice"] = True
            if entry.pop("needs_notice", False) and not request and entry.get("phase") == "recover":
                if agent.get("status") == "active":
                    request = entry["recovery"]
                else:
                    entry["needs_notice"] = True
            if request:
                entry["plan"] = revision
                sends.append((key, request, entry.get("phase") == "recover"))
            if entry.get("phase") in ("ready", "idle"):
                if entry["phase"] == "idle" and (not cursor or cursor != entry["cursor"]):
                    expire(state, entry, "activity or unknown input, readiness expired", now)
                elif cursor:
                    entry.update(phase="idle", cursor=cursor)
                    mark(state, entry, "checkpoint saved; manual or native compaction only", now)
        if config["mode"] == "observe":
            state.pop("watchdog", None)
        state.update(watchdog_version=1, agents=active, absent=dict(list(absent.items())[-64:]), poll=now, config=config, error=None)
        # Save intent first. A crash or lost send receipt must not cause a retry.
        write(path / "state.json", state)
    for key, request, recovery in sends:
        dispatched = False
        try:
            if (session_key(folder, session) != team or settings(path, team) != config
                    or plan_id(folder) != revision or members(session).get(key, {}).get("status") != "active"):
                raise ValueError("Agent changed before notification")
            dispatched = True
            notify(folder, agents[key], request, recovery)
        except ERRORS:
            with locked(path):
                state = read(path / "state.json")
                entry = state["agents"].get(key)
                if not entry or entry.get("recovery" if recovery else "request") != request:
                    continue
                if not dispatched:
                    if recovery:
                        entry.pop("recovery")
                    else:
                        clear_request(entry)
                    mark(state, entry, "agent changed, notification cancelled", time.time())
                else:
                    entry["delivery"] = "delivery uncertain, check agent status"
                    mark(state, entry, entry["delivery"], time.time())
                write(path / "state.json", state)
    if inbox:
        inbox.sweep(folder, session, team, roster)
    elif config["mode"] in ("assist", "auto"):
        roster = {a["role"]: (k, a) for k, a in agents.items()}
        if len(roster) == len(agents):
            watchdog(folder, session, team, roster, managed=False)
    return True


def completed_workers(folder, team, agents, key, note, jobs):
    """Prove every stale worker marker from its original assignment and immutable report copy."""
    import hco_inbox as inbox
    revision, position = note.get("plan"), note.get("position")
    if (not revision or type(position) is not int or note.get("team") != team
            or note.get("role") != "lead" or note.get("session") != key):
        return ()
    verified = []
    with inbox.database(folder, readonly=True) as db:
        generation = inbox.get(db, "generation")
        if not generation or inbox.get(db, "gap") or inbox.chair_change(db, team):
            return ()
        for name, status in sorted(jobs.items()):
            if status != "running" or not re.fullmatch(r"worker-[A-Za-z0-9][\w-]{0,62}", name):
                return ()
            task = name[len("worker-"):]
            role = "work-" + task
            # A reused task name must never inherit an earlier worker's evidence.
            launch = db.execute("SELECT *" + inbox.JOIN + """
                WHERE recipient=? AND transport='launch' ORDER BY seq DESC LIMIT 1""", (role,)).fetchone()
            if (not launch or launch["seq"] > position or launch["state"] != "PROCESSED"
                    or launch["author"] != "launcher" or launch["generation"] != generation
                    or not launch["owner"] or not launch["result"]):
                return ()
            origin = json.loads(launch["body"])
            if (origin.get("team") != team or origin.get("lead") != key or origin.get("task") != task
                    or origin.get("revision") != revision or origin.get("stage") != "plan"):
                return ()
            worker = launch["owner"]
            if not re.fullmatch(r"[A-Za-z0-9_-]+", worker):
                return ()
            if role in agents and (agents[role][0] != worker or agents[role][1].get("status") != "listening"):
                return ()
            worker_note = read(folder / "context" / (worker + ".json"))
            if any(v != "recorded" for v in worker_note.get("jobs", {}).values()):
                return ()
            row = db.execute("SELECT *" + inbox.JOIN + """
                WHERE author=? AND recipient='lead' AND seq>? AND json_type(body,'$.report')='object'
                ORDER BY seq DESC LIMIT 1""", (worker, launch["seq"])).fetchone()
            if (not row or row["owner"] != key or row["generation"] != generation
                    or row["transport"] not in ("queued", "reminded", "routed")
                    or row["state"] not in ("SAVED", "DELIVERED", "ACKNOWLEDGED", "PROCESSING", "PROCESSED")):
                return ()
            body = json.loads(row["body"])
            report = body["report"]
            text = report.get("text")
            if (body.get("revision") != revision or body.get("stage") != "plan"
                    or body.get("task", task) != task or report.get("path") != f"reports/{task}.md"
                    or not isinstance(text, str) or not text.strip()):
                return ()
            raw = text.encode()
            if hashlib.sha256(raw).hexdigest() != report.get("sha256"):
                return ()
            path = folder / "reports" / (task + ".md")
            try:
                if (path.parent.is_symlink() or path.is_symlink() or not path.is_file()
                        or path.stat().st_nlink != 1 or path.stat().st_size != len(raw)
                        or path.read_bytes() != raw):
                    return ()
            except OSError:
                return ()
            verified.append(task)
    return tuple(verified)


def watch_snapshot(folder, team, agents, managed, state, policy, waits=None, tracking=None):
    """Read durable obligations under the context lock, never infer them from prose."""
    import hco_phase
    import hco_inbox
    if state.get("team") != team:
        return {}, ["Waiting for samples from this team."]
    if waits is None:
        waits = []
    tracked = []
    if tracking is None:
        tracking = {}
    phase = hco_phase.paused(folder)
    if phase:
        waits.append(f"Phase {phase}. Coordination paused. Inspect --phase-status.")
        return {}, []
    entries = state["agents"]
    tasks, issues = {}, []
    pending = set()
    if managed:
        with hco_inbox.database(folder, readonly=True) as db:
            if hco_inbox.get(db, "gap"):
                return {}, ["HCOM history gap. Reconcile before recovery."]
            tasks, issues = hco_inbox.watch_targets(db, team, agents, entries, policy, waits, tracked)
            pending = {row["owner"] for row in hco_inbox.pending(db)}
    for role, (key, agent) in agents.items():
        entry = entries.get(key)
        if not entry:
            if role in tasks:
                issues.append(f"{role} has no current sample. Verify the monitor and live session.")
            tasks.pop(role, None)
            continue
        if entry.get("phase") == "recover":
            # No panel or inbox work until recovery of this exact boundary.
            tasks.pop(role, None)
            if entry.get("recovery"):
                tasks[role] = dict(token=entry["recovery"], label="restore checkpoint after compaction",
                                   command="--context-agent show",
                                   delay=0 if key in pending else policy["recovery_seconds"])
        note = read(folder / "context" / (key + ".json"))
        jobs = {name: status for name, status in note.get("jobs", {}).items() if status != "recorded"}
        for name, status in sorted(jobs.items()):
            waits.append(f"{role} -> job {json.dumps(name)[:80]} ({status})")
        milestone = [entry.get("restored"), sorted([k, v] for k, v in jobs.items())]
        for owner, token, label in tracked:
            if owner == role:
                tracking[hco_inbox.fingerprint((key, token, milestone))] = label
        if role not in tasks:
            continue
        task = tasks[role]
        task["key"] = key
        task["milestone"] = milestone
        # Only an advisory recovery reminder may pass a stale lead checkpoint.
        # Never edit the job list or unlock the inbox on the lead's behalf.
        workers = ()
        if jobs and managed and role == "lead" and entry.get("phase") == "recover":
            workers = completed_workers(folder, team, agents, key, note, jobs)
            if workers:
                task.update(workers=workers, stage="plan", revision=note["plan"],
                            label="verify completed worker reports against checkpoint (" + ", ".join(workers) + ")",
                            delay=0)
        if jobs and not workers:
            task["protected"] = "job or analysis outstanding"
        elif agent.get("status") != "listening":
            task["protected"] = "agent not idle"
        elif agent.get("unread_count") or agent.get("held_count"):
            task["protected"] = "messages already waiting"
    if managed and tasks:
        with hco_inbox.database(folder, readonly=True) as db:
            for task in tasks.values():
                token = hco_inbox.notice_key(db, team, task["key"], task["token"])
                task["notice"] = token
                notice = hco_inbox.notice_state(db, token)
                if notice:
                    task["attempt"] = dict(notice)
    return tasks, issues


def show_health(report):
    print("Coordination health:", report["health"])
    for line in report["issues"]:
        print(" ", line)
    for wait in report.get("waits", []):
        print("  ", wait)
    for role, row in report["rows"].items():
        print(f"  {role}: {row['label']} · {row['status']} · attempts {row['attempts']}"
              f" · unchanged {row.get('age', 0)}s")


def safe_notice(folder, session, team, agent, task):
    """One advisory wake only. No terminal input, original messages or approvals."""
    if session_key(folder, session) != team:
        return False
    fresh = members(session).get(task["key"])
    if (not fresh or fresh["name"] != agent["name"] or fresh.get("status") != "listening"
            or fresh.get("unread_count") or fresh.get("held_count")):
        return False
    screen = json.loads(run("hcom", "term", agent["name"], "--json"))
    if (screen.get("ready") is not True or screen.get("prompt_empty") is not True
            or screen.get("input_text") != ""):
        return False
    if task.get("base") and run("git", "-C", folder.parent.parent, "rev-parse", "HEAD") != task["base"]:
        return False
    if task.get("stage") in ("plan", "final") and task.get("revision") != review_revision(folder, task["stage"]):
        return False
    return True


def watchdog(folder, session, team, agents, *, managed, mode="automatic"):
    """Reserve bounded, idempotent reminders. The manual path shares the automatic budget."""
    path = private_dir(folder)
    report = dict(health="WAITING", issues=[], rows={})
    if not path.exists():
        report["issues"].append("Waiting for context monitoring.")
        return report
    due = {}
    with locked(path, timeout=2 if mode != "automatic" else None):
        config = settings(path, team)
        if config["mode"] not in ("assist", "auto"):
            report["health"] = "DISABLED"
            return report
        policy = {k: config.get(k, v) for k, v in WATCH.items()}
        state = read(path / "state.json")
        waits, tracking = [], {}
        tasks, issues = watch_snapshot(folder, team, agents, managed, state, policy, waits, tracking)
        report["waits"] = list(dict.fromkeys(waits))
        report["issues"] = issues
        previous = state.get("watchdog", {}).get("rows", {})
        now = time.time()
        # Track evidence separately from activity and delivery timers. A reminder
        # or repeated query cannot count as progress on the underlying work.
        prior = state.get("watchdog", {}).get("obligations", {})
        obligations = report["obligations"] = {}
        for token, label in tracking.items():
            obligations[token] = prior.get(token, now)
            if now - obligations[token] >= policy["alert_seconds"]:
                issues.append(f"{label} overdue. Inspect evidence without repeating work.")
        for role, task in tasks.items():
            row = previous.get(role, {}).copy()
            if row.get("token") != task["token"] or row.get("key") != task["key"]:
                row = dict(key=task["key"], token=task["token"], since=now, attempts=0)
            report["rows"][role] = row
            row["label"] = task["label"]
            if row.get("milestone") != task["milestone"]:
                row.update(milestone=task["milestone"], progress=now)
            row["age"] = max(0, int(now - row["progress"]))
            if task.get("attempt"):
                saved = task["attempt"]
                row.update(last=saved["stamp"], attempts=saved["attempts"], delivery=saved["outcome"])
            if task.get("protected"):
                row["status"] = task["protected"]
                if row["age"] >= policy["alert_seconds"]:
                    issues.append(f"{role} has no recorded progress for {row['age']}s. "
                                  f"Inspect {row['status']} without interrupting work.")
                row["since"] = now
                continue
            elapsed = max(0, int(now - row["since"]))
            row["status"] = f"waiting {elapsed}s"
            exhausted = row["attempts"] >= policy["max_reminders"]
            if exhausted or row["age"] >= policy["alert_seconds"]:
                issues.append(f"{role} needs operator attention. Inspect --diagnose and saved evidence.")
            if not task["command"] or exhausted:
                continue
            if row["attempts"] and now - row["last"] < policy["reminder_seconds"]:
                row["status"] = row.get("delivery", "reminder reserved")
                continue
            if elapsed >= task["delay"] or mode == "recover":
                row["status"] = "reminder due"
                due[role] = task
        if mode == "diagnose" and state.get("watchdog_version") != 1:
            issues.append("No background watchdog sample yet. Older monitors need a restart.")
        report["health"] = "ATTENTION" if issues else "WAITING" if tasks or waits else "CLEAR"
        if mode == "diagnose" or state.get("team") != team:
            return report
        if state.get("watchdog") != report:
            state["watchdog"] = report
            write(path / "state.json", state)

    for role, task in due.items():
        agent = agents[role][1]
        try:
            eligible = safe_notice(folder, session, team, agent, task)
        except ERRORS:
            eligible = False
        with locked(path):
            state = read(path / "state.json")
            if settings(path, team) != config or state.get("team") != team:
                break
            current, _ = watch_snapshot(folder, team, agents, managed, state, policy)
            row = state.get("watchdog", {}).get("rows", {}).get(role)
            if current.get(role) != task or not row or row != report["rows"][role]:
                continue
            if not eligible:
                row["status"] = "waiting for verified session, revision and empty prompt"
            else:
                if managed:
                    import hco_inbox
                    with hco_inbox.database(folder) as db:
                        attempt = hco_inbox.reserve_notice(db, task["notice"], policy)
                        if not attempt:
                            continue
                row.update(last=time.time(), attempts=row["attempts"] + 1, status="reminder reserved")
                if task["command"] == "--context-agent show":
                    state["agents"][task["key"]].pop("needs_notice", None)
            report["rows"][role] = row
            write(path / "state.json", state)
        if not eligible:
            continue
        command = task["command"]
        if task.get("preparation"):
            instruction = ("Keep new assignments queued. Verify existing obligations and background jobs. "
                           "Only when settled, save the checkpoint with --context-agent ready. Do not compact.")
        elif task.get("workers"):
            instruction = (f"Keep any operator hold in force. Inspect hco {folder.name} --inbox list and the saved "
                           "reports. Independently verify actual jobs, results and unfinished analysis. Only if "
                           "settled, record the job outcomes, acknowledge --context-agent recovered with the current "
                           "recovery ID and reconcile the existing reports. No dispatch, integration or new review.")
        elif command == "--context-agent show":
            instruction = ("Restore your checkpoint, reconcile jobs and messages, then acknowledge with "
                           "--context-agent recovered using the current recovery ID if required. Recheck pending work.")
        else:
            instruction = ("Check the current revision, instructions and evidence. Finish only the outstanding step. "
                           "Verify a revised critique independently before confirming or challenging it.")
        try:
            run("hcom", "send", "--from", "hco-context", "@" + agent["name"], "--intent", "request",
                "--", f"Coordination check: {task['label']}. At a safe boundary run hco {folder.name} {command}. "
                f"{instruction} Never repeat completed work or assume approval. No new assignment.")
            delivery = "reminder sent"
        except ERRORS:
            delivery = "delivery uncertain"
        if managed:
            with hco_inbox.database(folder) as db:
                hco_inbox.finish_notice(db, task["notice"], attempt, delivery)
        with locked(path):
            state = read(path / "state.json")
            saved = state.get("watchdog", {}).get("rows", {}).get(role)
            if state.get("team") == team and saved == row:
                saved.update(status=delivery, delivery=delivery)
                report["rows"][role] = saved
                write(path / "state.json", state)
    return report


def supervise(folder, session, team, fd, parent):
    """Only a reaped child can be replaced. The parent never owns a sending loop."""
    path = private_dir(folder)
    original = path.stat()
    status = path / "supervisor.json"
    old = read(status)
    history = old.get("restarts", []) if old.get("team") == team else []
    record = dict(version=MONITOR_VERSION, team=team, parent=os.getpid(), parent_fd=parent,
                  restarts=history, replacement=None)
    while True:
        with lifecycle(folder):
            if (path.is_symlink() or not os.path.samestat(original, path.stat())
                    or not os.path.samestat(os.fstat(parent), (path / "supervisor.lock").stat())
                    or settings(path, team)["mode"] == "off" or session_key(folder, session) != team):
                return
            if fd is None:
                fd = monitor_lock(path)
                if fd is None:
                    raise ValueError("Another sender holds the monitor lock")
            try:
                if (not os.path.samestat(os.fstat(fd), (path / "monitor.lock").stat())
                        or (path / "monitor.lock").read_text() != team):
                    raise ValueError("Monitor lock changed")
                instance = secrets.token_hex(16)
                child = sp.Popen([sys.executable, "-I", "-B", str(Path(__file__).resolve()),
                                  str(folder), session, team, str(fd), "monitor", instance],
                                 pass_fds=(fd,))
            finally:
                os.close(fd)
            record.update(instance=instance, child=child.pid, child_fd=fd, started=time.time(),
                          status="running")
            write(status, record)
            fd = None
        code = child.wait()
        if not path.exists() or path.is_symlink() or not os.path.samestat(original, path.stat()):
            return
        if settings(path, team)["mode"] == "off" or session_key(folder, session) != team:
            return
        record.update(exit=code, replacement=None)
        if code == REPLACE:
            pulse = read(path / "heartbeat.json")
            if pulse.get("instance") == instance and pulse.get("accepted"):
                record["replacement"] = pulse["accepted"]
                continue
        now = time.time()
        history = recent_restarts(record, now)
        if len(history) >= len(BACKOFF):
            record.update(status="exhausted", restarts=history)
            write(status, record)
            return
        delay = BACKOFF[len(history)]
        record.update(status="backoff", restarts=history + [now], delay=delay)
        write(status, record)
        time.sleep(delay)


def monitor(folder, session, team, fd, instance):
    os.umask(0o077)
    path = private_dir(folder)
    original = path.stat()
    pulse = dict(version=MONITOR_VERSION, team=team, parent=os.getppid(), instance=instance,
                 pid=os.getpid(), fd=fd, attempt=None, success=None, error=None)
    heartbeat = path / "heartbeat.json"
    inbox = managed_inbox(folder, session)
    pulse["managed"] = bool(inbox)
    last_config, due = None, 0
    while path.exists() and not path.is_symlink() and os.path.samestat(original, path.stat()):
        try:
            config = settings(path, team)
            if config["mode"] == "off" or session_key(folder, session) != team:
                return
        except ERRORS:
            return
        if not os.path.samestat(os.fstat(fd), (path / "monitor.lock").stat()):
            return
        request = read(path / "restart.json")
        if (request.get("team") == team and request.get("instance") == instance
                and request.get("expires", 0) > time.time()
                and active_child(path, team, read(path / "supervisor.json"), pulse)):
            pulse["accepted"] = request["ticket"]
            write(heartbeat, pulse)
            return REPLACE
        if config != last_config or time.monotonic() >= due:
            pulse["attempt"] = time.time()
            write(heartbeat, pulse)
            try:
                if not poll(folder, session, team, config, inbox):
                    last_config = None
                    continue
                pulse.update(success=time.time(), error=None)
            except ERRORS as error:
                pulse.update(error=type(error).__name__)
                with locked(path):
                    state = read(path / "state.json")
                    state.update(error=pulse["error"])
                    write(path / "state.json", state)
            write(heartbeat, pulse)
            last_config = config
            due = time.monotonic() + config["interval"]
        time.sleep(1)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    args = (Path(sys.argv[1]), sys.argv[2], sys.argv[3], int(sys.argv[4]))
    if sys.argv[5] == "supervise":
        supervise(*args, int(sys.argv[6]))
    elif sys.argv[5] == "monitor":
        sys.exit(monitor(*args, sys.argv[6]))
