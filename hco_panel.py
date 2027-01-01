"""Saved team settings and the managed review panel protocol."""

from datetime import datetime, timezone
import hashlib
import json
import os
import re
import selectors
import shutil
import stat
import subprocess as sp
import sys
import time

import hco_context as ctx
import hco_inbox as inbox
import hco_phase as phases

CLIENTS = ("agy", "codex", "claude")
NEON = "gemini-4-neon-xhigh"
GEMINI_WEEKLY_MIN = 0.20
MIN_AGY = (1, 5, 31)  # First CLI fix for full task-log rewrites (antigravity-cli#1641).
AGY_REPO = "google-antigravity/antigravity-cli"
AGY_LATEST = f"https://api.github.com/repos/{AGY_REPO}/releases/latest"
RELEASE_NUMBER = rb"v?(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})"
ACTIONS = (
    "status",
    "open",
    "draft",
    "allocate",
    "result",
    "challenge",
    "respond",
    "propose",
    "confirm",
    "deliver",
    "wait",
    "signal",
    "wake",
    "cancel",
)
ACTIVE = "panel/current"


def require(test, message):
    if not test:
        raise ValueError(message)


def seats(names, *, requested=False):
    # Preserve the original peer window names. Number additional peers of the
    # same provider separately so no pane, registration or vote can collide.
    require(isinstance(names, list) and names and all(n in CLIENTS for n in names),
            "Expected reviewers from agy,codex,claude")
    if requested:  # legacy card uses a provider name as its chair identifier
        require(len(set(names)) == len(names), "Use [[review.seats]] for repeated reviewers")
    result = {"review": names[0]}
    counts = {}
    for client in names[1:]:
        n = counts[client] = counts.get(client, 0) + 1
        result["review-" + client + (str(n) if n > 1 else "")] = client
    return result


def tag(role):
    return role.replace("review-", "r")


MODEL_CLIENTS = {"lead": "claude", "worker": "claude", "review_chair": "claude",
                 **{"review_" + c: c for c in CLIENTS}}
MODEL_FIELDS = ("family", "version", "effort")


def provider(config, role):
    return config.get("providers", {}).get(role) or MODEL_CLIENTS[role]


def worker_key(config, task):
    key = "worker_" + task
    return key if key in config.get("providers", {}) else "worker"


def reviewer_key(role, client, config):
    if config.get("seat_keys"):
        return config["seat_keys"][role]
    if role == "review" and "review_chair" in config.get("models", {}):
        return "review_chair"
    return "review_" + client


def fallback_models(names):
    result = {"review_chair": dict(family="opus", version="5.5", effort="xhigh")}
    if "claude" in names[1:]:
        result["review_claude"] = dict(family="opus", version="5.6", effort="xhigh")
    return result


def validate_spec(role, spec, client=None):
    require(client in CLIENTS or role in MODEL_CLIENTS, f"Unknown model role {role}. Choose from {', '.join(MODEL_CLIENTS)}")
    require(isinstance(spec, dict) and spec.keys() == set(MODEL_FIELDS)
            and all(isinstance(x, str) for x in spec.values()),
            f"models.{role} needs family, version and effort as strings")
    family, version, effort = (spec[k] for k in MODEL_FIELDS)
    pattern = {"claude": r"[a-z][a-z0-9]*", "codex": r"gpt(?:-[a-z0-9]+)*",
               "agy": r"gemini(?:-[a-z0-9]+)*"}[client or MODEL_CLIENTS[role]]
    require(re.fullmatch(pattern, family) and len(family) <= 64
            and re.fullmatch(r"latest|[0-9]{1,4}(?:\.[0-9]{1,4}){0,2}", version)
            and re.fullmatch(r"[a-z][a-z0-9]{0,23}", effort),
            f"Invalid models.{role} family, version or effort")
    require("orchestrator" not in family, "Choose a direct Gemini family")


def catalog_reply(client):
    """Read only initialization metadata. Never send a prompt or echo client output."""
    if client == "claude":
        argv = ["claude", "-p", "--safe-mode", "--no-session-persistence", "--verbose",
                "--input-format", "stream-json", "--output-format", "stream-json"]
        requests = [dict(type="control_request", request_id="hco", request=dict(subtype="initialize"))]
    else:
        argv = ["codex", "app-server"]
        requests = [dict(id=1, method="initialize", params=dict(clientInfo=dict(name="hco", version="1"))),
                    dict(method="initialized"), dict(id=2, method="model/list", params=dict(includeHidden=False))]
    # The Codex server can discard outstanding requests on EOF. Keep stdin open until the reply.
    deadline = time.monotonic() + 15
    with sp.Popen(argv, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.DEVNULL) as proc:
        try:
            for message in requests:
                proc.stdin.write(json.dumps(message).encode() + b"\n")
            proc.stdin.flush()
            buffer = b""
            remaining = 4 * 1024 * 1024
            with selectors.DefaultSelector() as selector:
                selector.register(proc.stdout, selectors.EVENT_READ)
                while remaining and selector.select(max(0, deadline - time.monotonic())):
                    chunk = os.read(proc.stdout.fileno(), min(65536, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    lines = (buffer + chunk).split(b"\n")
                    buffer = lines.pop()
                    for line in lines:
                        reply = json.loads(line)
                        if client == "claude" and reply.get("type") == "control_response":
                            response = reply["response"]
                            if response["request_id"] == "hco":
                                return response["response"]["models"]
                        if client == "codex" and reply.get("id") == 2:
                            result = reply["result"]
                            require(not result.get("nextCursor"), "Incomplete model catalog")
                            return result["data"]
        finally:
            try:
                proc.stdin.close()
                proc.wait(timeout=1)
            except (OSError, sp.TimeoutExpired):
                proc.kill()
    raise ValueError("Missing model list")


def catalog(client):
    try:
        rows = catalog_reply(client)
        require(isinstance(rows, list), "Invalid catalog")
        if client == "claude":
            return {row["resolvedModel"]: row["supportedEffortLevels"] for row in rows
                    if isinstance(row.get("resolvedModel"), str) and isinstance(row.get("supportedEffortLevels"), list)}
        return {row["model"]: [level["reasoningEffort"] for level in row["supportedReasoningEfforts"]]
                for row in rows if not row.get("hidden") and isinstance(row.get("model"), str)}
    except (OSError, ValueError, TypeError, AttributeError, KeyError, sp.SubprocessError, RecursionError):
        raise ValueError(f"WARNING: cannot verify {client} models and effort. Check sign-in and CLI version.") from None


def resolve_model(role, spec, choices, frozen=None, *, client=None):
    """Match complete catalog IDs. Rechecks of latest must retain the original selection."""
    client = client or MODEL_CLIENTS[role]
    validate_spec(role, spec, client)
    family, version, effort = (spec[k] for k in MODEL_FIELDS)
    if client == "claude":
        prefix, suffix, sep = f"claude-{family}-", "", "-"
    else:
        brand, dash, variant = family.partition("-")
        prefix, suffix, sep = brand + "-", dash + variant, "."
        if client == "agy":
            suffix += "-" + effort
    numeric = r"([0-9]{1,4}(?:" + re.escape(sep) + r"[0-9]{1,4}){0,2})"
    matches = []
    for model, levels in choices.items():
        match = re.fullmatch(re.escape(prefix) + numeric + re.escape(suffix), model)
        if match and (frozen is None or frozen == model):
            number = match[1].split(sep)
            if version in ("latest", ".".join(number)):
                matches.append((tuple(map(int, number)), model, levels))
    require(matches, f"WARNING: {role} {frozen or family + ' ' + version} unavailable for {client} ({effort}). "
            "Check the client model list. Refusing launch.")
    _, model, levels = max(matches)
    require(client == "agy" or effort in levels,
            f"WARNING: {role} {model} does not support effort {effort}. Refusing launch.")
    if client == "agy":
        validate_model(model, ["agy"])
    return model


def pin_models(config, roles, agy_models=None):
    catalogs = {"agy": agy_models}
    pins = config.setdefault("pins", {})
    for role in roles:
        spec = config.get("models", {}).get(role)
        if spec is None:
            continue
        client = provider(config, role)
        if client not in catalogs:
            catalogs[client] = catalog(client)
        pins[role] = resolve_model(role, spec, catalogs[client], pins.get(role), client=client)
        if role == "review_agy":
            config["model"] = pins[role]


def model_args(config, role):
    if role not in config.get("models", {}):
        return []
    model = config["pins"][role]
    effort = config["models"][role]["effort"]
    if provider(config, role) == "codex":
        return ["--model", model, "-c", "model_reasoning_effort=" + json.dumps(effort)]
    return ["--model", model, "--effort", effort]


def assignment(item, label, extra=()):
    """Normalize an inline role table, keeping provider and optional model together."""
    require(isinstance(item, dict) and item.get("provider") in CLIENTS and
            not item.keys() - {"provider", "model", "family", "version", "effort", *extra},
            f"{label}: expected provider agy, codex or claude and optional model, version, effort")
    require("family" not in item or "model" not in item, f"{label}: use model or family once")
    spec = {("family" if k == "model" else k): v for k, v in item.items()
            if k not in ("provider", *extra)}
    if spec:
        validate_spec(label, spec, item["provider"])
    return item["provider"], spec


def named_review(review):
    entries = review["seats"]
    require(isinstance(entries, list) and entries and not review.keys() - {"chair", "seats", "fallback"},
            "Use a nonempty [[review.seats]] list or review.reviewers")
    result = {}
    for item in entries:
        client, spec = assignment(item, "review.seats", ("id",))
        key = item.get("id")
        require(isinstance(key, str) and re.fullmatch("[A-Za-z][A-Za-z0-9_]{0,31}", key)
                and key not in MODEL_CLIENTS and key not in {"review", "model", "yolo"} and not key.startswith("worker_"),
                "Expected a unique seat id starting with a letter")
        require(key not in result, f"Duplicate seat id {key}")
        result[key] = (client, spec)
    chair = review.get("chair", next(iter(result)))
    require(isinstance(chair, str) and chair in result, "chair must be a seat id")
    return {chair: result[chair], **result}


def fallback_rule(item):
    client, spec = assignment(item, "review.fallback", ("remaining_below",))
    limit = item.get("remaining_below", 20)
    require(client != "agy" and type(limit) is int and 0 <= limit <= 100,
            "AGY fallback requires claude or codex and remaining_below from 0 to 100")
    return client, spec, limit


def settings(path, *, required=False, fingerprints=None):
    if not path.is_symlink() and not path.exists():
        require(not required, f"Missing launch profile: {path}")
        return {}
    for item in (path.parent.parent if path.parent.name != ".hcom-local" else path.parent, path.parent, path):
        info = item.lstat()
        require(
            not stat.S_ISLNK(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o022,
            f"Unsafe ownership or permissions on {item}. Check owner and remove group/other write access (chmod go-w).",
        )
    require(
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 65536,
        f"Expected a small unlinked regular file at {path}",
    )
    try:
        import tomllib
    except ImportError:
        raise ValueError(f"{path} needs Python 3.11+")
    with open(path, "rb", opener=lambda name, flags: os.open(name, flags | os.O_NOFOLLOW)) as f:
        try:
            raw = f.read(65537)
            require(len(raw) <= 65536, "profile exceeds 64 KiB")
            data = tomllib.loads(raw.decode("utf-8"))
            if fingerprints is not None:
                fingerprints.append(hashlib.sha256(raw).hexdigest())
        except ValueError as error:
            raise ValueError(f"{path}: {error}") from error
    require(type(data.get("version")) is int and data["version"] == 1, f"{path}: expected version = 1")
    unknown = data.keys() - {"version", "yolo", "review", "max_workers", "plan_reviews",
                            "final_reviews", "coordination", "context", "models", "lead", "workers"}
    require(not unknown, f"{path}: unknown settings {unknown}")
    if "yolo" in data:
        require(type(data["yolo"]) is bool, f"{path}: yolo must be true or false")
    for field in ("max_workers", "plan_reviews", "final_reviews"):
        minimum = 0 if field == "max_workers" else 1
        if field in data:
            require(type(data[field]) is int and data[field] >= minimum, f"{path}: {field} needs an integer >= {minimum}")
    if "coordination" in data:
        require(data["coordination"] in ("managed", "legacy"), f"{path}: coordination needs managed or legacy")
    if "context" in data:
        context = data["context"]
        require(isinstance(context, dict), f"{path}: expected [context]")
        unknown = context.keys() - {"mode", "interval", "prepare_threshold"} - ctx.WATCH.keys()
        require(not unknown, f"{path}: unknown context settings {unknown}")
        ctx.validate_watch(context)
        if "mode" in context:
            require(context["mode"] in ctx.MODES, f"{path}: invalid context.mode")
        for key, high in (("prepare_threshold", 100), ("interval", 3600)):
            if key in context:
                require(type(context[key]) is int and 1 <= context[key] <= high,
                        f"{path}: context.{key} needs an integer from 1 to {high}")
    if "lead" in data:
        assignment(data["lead"], "lead")
    if "workers" in data:
        workers = data["workers"]
        assignment(workers, "workers", ("max", "tasks"))
        if "max" in workers:
            require("max_workers" not in data and type(workers["max"]) is int and workers["max"] >= 0,
                    "Choose one nonnegative workers.max or max_workers")
            data["max_workers"] = workers.pop("max")
        tasks = workers.get("tasks", {})
        require(isinstance(tasks, dict), "Expected [workers.tasks.TASK]")
        for task, item in tasks.items():
            require(re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]{0,62}", task), "Invalid worker task")
            assignment(item, "worker_" + task)
    if "models" in data:
        require(isinstance(data["models"], dict), f"{path}: expected [models]")
        for role, spec in data["models"].items():
            require(role != "review_chair", "review_chair is reserved for automatic quota fallback")
            require(role in MODEL_CLIENTS, f"Unknown model role {role}")
            table = {"lead": "lead", "worker": "workers"}.get(role)
            if table in data:
                client, inline = assignment(data[table], table, ("tasks",))
                require(not inline, f"Choose {table}.model or models.{role}")
                validate_spec(role, spec, client)
            else:
                validate_spec(role, spec)
    if "review" in data:
        review = data["review"]
        if isinstance(review, dict) and "seats" in review:
            entries = named_review(review)
            rules = review.get("fallback", {})
            require(isinstance(rules, dict), "Expected [review.fallback.ID]")
            for key, rule in rules.items():
                require(key in entries and entries[key][0] == "agy", "Fallback must target an AGY seat")
                fallback_rule(rule)
            return data
        require(
            isinstance(review, dict) and not review.keys() - {"reviewers", "chair", "agy_model"},
            f"{path}: invalid [review] settings",
        )
        names = review.get("reviewers")
        seats(names, requested=True)
        chair = review.get("chair", names[0])
        require(chair in names, f"{path}: chair must be a reviewer")
        review["reviewers"] = [chair] + [n for n in names if n != chair]
        if "agy_model" in review:
            require("review_agy" not in data.get("models", {}),
                    f"{path}: choose either review.agy_model or models.review_agy")
            validate_model(review["agy_model"], names)
    return data


def validate_model(model, names):
    require(
        "agy" in names
        and isinstance(model, str)
        and re.fullmatch(r"gemini-[a-z0-9.-]+", model)
        and "orchestrator" not in model,
        "agy_model needs an agy seat and a direct Gemini model ID",
    )


def config(folder, args):
    saved = {}
    models = {}
    sources = {}
    files = []
    fingerprints = []
    providers = {"lead": "claude", "worker": "claude"}
    paths = [folder.parent / "team.toml", folder / "team.toml"]
    if args.config is not None:
        paths = [folder.parent / args.config]
    for path in paths:
        values = settings(path, required=args.config is not None, fingerprints=fingerprints)
        if values:
            root = folder.parent.parent
            require(
                sp.run(["git", "-C", root, "check-ignore", "-q", path]).returncode == 0
                and not ctx.run("git", "-C", root, "ls-files", "--", path),
                f"Settings must be Git-ignored and untracked: {path}",
            )
            source = str(path.relative_to(folder.parent))
            files.append(source)
            for table, key in (("lead", "lead"), ("workers", "worker")):
                if table not in values:
                    continue
                item = values.pop(table)
                if key == "worker":
                    for old in list(providers):
                        if old.startswith("worker_"):
                            providers.pop(old)
                            models.pop(old, None)
                            sources.pop(old, None)
                            sources.pop("models." + old, None)
                for role, data in [(key, item)] + [("worker_" + t, v) for t, v in item.get("tasks", {}).items()]:
                    providers[role], spec = assignment(data, role, ("tasks",))
                    sources[role] = source
                    models.pop(role, None)
                    sources.pop("models." + role, None)
                    if spec:
                        models[role] = spec
                        sources["models." + role] = source
            for key, value in values.items():
                if key == "version":
                    continue
                if key == "models":
                    models.update(value)
                    for role in value:
                        sources["models." + role] = source
                elif key == "context":
                    for field, item in value.items():
                        name = {"mode": "context", "interval": "context_interval"}.get(field, field)
                        saved[name] = item
                        sources[name] = source
                else:
                    if key == "review" and "agy_model" in value:
                        models.pop("review_agy", None)
                        sources.pop("models.review_agy", None)
                    saved[key] = value
                    sources[key] = source

    def change_provider(key, client):
        require(client in CLIENTS, f"Invalid provider for {key}")
        if providers.get(key) != client:
            models.pop(key, None)
            sources.pop("models." + key, None)
        providers[key] = client
        sources[key] = "command"

    if args.lead:
        change_provider("lead", args.lead)
    if args.workers:
        change_provider("worker", args.workers)
    for task, client in args.task_worker:
        require(re.fullmatch("[A-Za-z0-9][A-Za-z0-9_-]{0,62}", task), "Invalid worker task")
        key = "worker_" + task
        require(sources.get(key) != "command", f"Repeated task assignment {task}")
        change_provider(key, client)

    review = saved.get("review", {})
    entries = named_review(review) if "seats" in review else {}
    rules = dict(review.get("fallback", {}))
    if "agy_model" in review:
        sources["model"] = sources["review"]
    if args.panel or args.reviewers is not None:
        names = list(CLIENTS) if args.panel else args.reviewers.split(",")
        seats(names)
        entries, rules = {}, {}
        sources["review"] = "command"
        if "agy" not in names:
            sources.pop("model", None)
    else:
        names = [v[0] for v in entries.values()] or review.get("reviewers", ["codex"])
    # Positional IDs give the short CLI form the same independent pinning as named seats.
    if not entries and (len(set(names)) != len(names) or args.seat_fallback
                        or any(re.fullmatch("R[0-9]+", row[0]) for row in args.role_model)):
        entries = {f"R{i}": (client, {}) for i, client in enumerate(names, 1)}
    seat_keys = dict(zip(seats(names), entries))
    if entries:
        for key, (client, spec) in entries.items():
            providers[key] = client
            template = "review_" + client
            if spec or template in models:
                models[key] = spec or models[template]
                sources["models." + key] = sources["review"] if spec else sources["models." + template]
    for key, percent, client, family, version, effort in args.seat_fallback:
        require(key in entries and entries[key][0] == "agy" and percent.isdecimal(),
                "--seat-fallback needs an AGY seat and integer percent")
        rules[key] = dict(remaining_below=int(percent), provider=client, model=family, version=version, effort=effort)
        fallback_rule(rules[key])
    active = set(providers) if entries else {*providers, *("review_" + name for name in names)}
    for role in models.keys() - active:
        del models[role]
        sources.pop("models." + role, None)
    overrides = set()
    for role, *values in args.role_model:
        spec = dict(zip(MODEL_FIELDS, values))
        validate_spec(role, spec, providers.get(role))
        require(role in active and role not in overrides, f"Inactive or repeated model override for {role}")
        overrides.add(role)
        models[role] = spec
        sources["models." + role] = "command"
    model = (review.get("agy_model") or NEON) if "agy" in names else None
    if args.agy_model is not None:
        agy_keys = [k for k, (c, _) in entries.items() if c == "agy"] or ["review_agy"]
        require(not overrides.intersection(agy_keys), "Choose --agy-model or --role-model for AGY")
        for key in agy_keys:
            models.pop(key, None)
            sources.pop("models." + key, None)
        model = args.agy_model
        sources["model"] = "command"
    if model is not None:
        validate_model(model, names)
    options = {}
    for key in ("max_workers", "plan_reviews", "final_reviews", "coordination",
                "context", "prepare_threshold", "context_interval"):
        if getattr(args, key) is not None:
            options[key] = getattr(args, key)
            sources[key] = "command"
        elif key in saved:
            options[key] = saved[key]
    options.update({key: saved[key] for key in ctx.WATCH if key in saved})
    return dict(names=names, model=model, models=models, providers=providers, seat_keys=seat_keys,
                fallback=rules, default_yolo=saved.get("yolo", False),
                sources=sources, files=files, options=options, fingerprints=fingerprints)


def permissions(config, args):
    if args.no_yolo:
        return False
    if not config["default_yolo"]:
        return args.yolo
    require(sys.stdin.isatty(), "Saved YOLO needs interactive confirmation. Use --no-yolo instead.")
    print(
        f"WARNING: {config['sources']['yolo']} defaults to YOLO for {args.project}. "
        f"Lead {provider(config, 'lead')}, workers {provider(config, 'worker')}, reviewers {','.join(config['names'])}. "
        "Tool permissions skipped. Codex also loses sandbox protection.",
        flush=True,
    )
    for label in ("Use YOLO?", "Confirm YOLO for this run?"):
        try:
            answer = input(label + " [Enter=yes, no=normal permissions] ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            raise SystemExit("Launch cancelled.")
        if answer not in ("", "y", "yes"):
            print("Using normal permissions for this run. Saved settings unchanged.", flush=True)
            return False
    return True


def refuse_agy(reason):
    minimum = ".".join(map(str, MIN_AGY))
    raise ValueError(
        f"WARNING: refusing to launch agy. {reason} Older clients can cause excessive disk writes "
        f"and SSD wear. HCO requires the latest stable Antigravity CLI (minimum {minimum}). "
        "Install or run 'agy update', "
        "check 'agy --version', then retry or select --reviewers codex,claude."
    )


def agy_identity():
    path = shutil.which("agy")
    if not path or not os.path.isabs(path):
        refuse_agy("Cannot verify agy on PATH. Use an absolute PATH entry.")
    try:
        info = os.stat(path)
    except OSError:
        refuse_agy("Cannot inspect the agy executable.")
    return path, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def verify_agy():
    identity = agy_identity()
    try:
        raw = sp.check_output([identity[0], "--version"], stdin=sp.DEVNULL, stderr=sp.STDOUT, timeout=5)
    except (OSError, sp.SubprocessError):
        refuse_agy("Could not verify 'agy --version'.")
    # Match one stable CLI release, never an embedded language-server or update version.
    match = re.fullmatch(rb"(?:(?:agy|antigravity cli)(?: version)?:?[ \t]+)?" + RELEASE_NUMBER,
                         raw.strip(), re.I)
    if not match:
        refuse_agy("Unverified version. Expected one stable release such as 1.5.31.")
    version = tuple(map(int, match.groups()))
    if version < MIN_AGY:
        refuse_agy("Detected " + ".".join(map(str, version)) + ".")
    if agy_identity() != identity:
        refuse_agy("The executable changed during verification.")
    return identity, version


def latest_agy():
    """Fetch one release per fresh Gemini team. Never use a cached or offline fallback."""
    try:
        # Ignore user curl options and reject redirects, partial responses and HTTP errors.
        raw = sp.check_output(
            ["curl", "-q", "--silent", "--proto", "=https", "--max-time", "6",
             "--max-filesize", "1048576", "--header", "Cache-Control: no-cache",
             "--header", "Accept: application/vnd.github+json", "--write-out", "\\n%{http_code}",
             AGY_LATEST], stdin=sp.DEVNULL, stderr=sp.DEVNULL, timeout=8,
        )
    except (OSError, sp.SubprocessError):
        refuse_agy("Latest release check failed. Check curl and connectivity to api.github.com.")
    body, _, status = raw.rpartition(b"\n")
    if status != b"200":
        code = status.decode() if re.fullmatch(rb"[0-9]{3}", status) else "unknown"
        refuse_agy(f"Cannot check the latest release on GitHub (HTTP {code}). Retry later.")
    try:
        release = json.loads(body)
    except (ValueError, RecursionError):
        refuse_agy("GitHub returned invalid release data.")
    tag = release.get("tag_name") if isinstance(release, dict) else None
    match = re.fullmatch(RELEASE_NUMBER, tag.encode("ascii")) if isinstance(tag, str) and tag.isascii() else None
    if (not match or release.get("draft") is not False or release.get("prerelease") is not False
            or release.get("html_url") != f"https://github.com/{AGY_REPO}/releases/tag/{tag}"):
        refuse_agy("GitHub did not identify a verified stable Antigravity CLI release.")
    return tuple(map(int, match.groups()))


def current_agy():
    identity, installed = verify_agy()
    latest = latest_agy()
    if installed != latest:
        refuse_agy(f"Installed {'.'.join(map(str, installed))}, latest stable {'.'.join(map(str, latest))}.")
    if agy_identity() != identity:
        refuse_agy("Executable changed during the release lookup.")
    return identity, installed


def weekly_remaining(identity):
    """Read exactly one Gemini weekly bucket. Never print account data or raw CLI errors."""
    try:
        raw = sp.check_output([identity[0], "usage", "--json"], stdin=sp.DEVNULL,
                              stderr=sp.DEVNULL, timeout=12)
        reply = json.loads(raw)
        command = reply["command"]
        if reply["status"] != "SUCCESS" or command["name"] != "usage":
            raise ValueError
        groups = command["data"]["groups"]
        if not isinstance(groups, list) or any(not isinstance(g["buckets"], list) for g in groups):
            raise ValueError
        bucket, = [b for g in groups for b in g["buckets"] if b["id"] == "gemini-weekly"]
        fraction = bucket["remaining_fraction"]
        if bucket["window"] != "weekly" or type(fraction) not in (int, float) or not 0 <= fraction <= 1:
            raise ValueError
    except (OSError, sp.SubprocessError, KeyError, TypeError, ValueError, RecursionError):
        raise ValueError("WARNING: cannot verify remaining weekly Gemini quota. Check 'agy usage --json' "
                         "or choose reviewers without agy. Refusing launch.") from None
    if agy_identity() != identity:
        refuse_agy("Executable changed during the quota check.")
    return fraction


def implementation_roles(config):
    return ["lead", "worker", *(k for k in config.get("providers", {}) if k.startswith("worker_"))]


def agy_model(config, key):
    if key in config.get("pins", {}):
        return config["pins"][key]
    if key in implementation_roles(config):
        return NEON
    return config["model"]


def route_named(config, remaining):
    """Swap just the selected slots, retaining their IDs, order and chair."""
    providers = config["providers"] = dict(config["providers"])
    models = config["models"] = dict(config["models"])
    sources = config["sources"] = dict(config["sources"])
    keys = list(config["seat_keys"].values())
    for key in keys:
        if providers[key] != "agy":
            continue
        rule = config["fallback"].get(key)
        if rule:
            client, spec, limit = fallback_rule(rule)
        else:
            client, spec, limit = "claude", fallback_models([])["review_chair"], 20
        if remaining >= limit / 100:
            continue
        providers[key] = client
        models.pop(key, None)
        sources.pop("models." + key, None)
        if spec:
            models[key] = spec
            sources["models." + key] = "weekly quota"
        sources[key] = "weekly quota"
        print(f"WARNING: Gemini below {limit}% weekly. Seat {key} switched to {client}.",
              file=sys.stderr, flush=True)
    config["names"] = [providers[k] for k in keys]
    config["seat_keys"] = dict(zip(seats(config["names"]), keys))
    if "agy" not in config["names"]:
        config["model"] = None
        sources.pop("model", None)


def fresh_launch(config, args):
    """Resolve the effective panel before confirming permissions or freezing role models."""
    check = None
    uses_agy = any(provider(config, k) == "agy" for k in implementation_roles(config))
    if uses_agy or "agy" in config["names"]:
        check = current_agy()
    if "agy" in config["names"]:
        remaining = weekly_remaining(check[0])
        if config.get("seat_keys"):
            route_named(config, remaining)
        elif remaining < GEMINI_WEEKLY_MIN:
            # Do not mutate the original profile used for the launch-time consistency check.
            peers = [name for name in config["names"] if name != "agy"]
            config["names"] = ["claude", *peers]
            config["model"] = None
            models = config["models"] = dict(config["models"])
            models.pop("review_agy", None)
            sources = config["sources"] = dict(config["sources"])
            sources.pop("models.review_agy", None)
            sources.pop("model", None)
            sources["review"] = "weekly quota"
            for role, spec in fallback_models(config["names"]).items():
                models[role] = spec
                sources["models." + role] = "weekly quota"
            print("WARNING: Gemini weekly quota below 20%. Skipping agy for this launch. "
                  "Chair: Claude Opus 5.5 (xhigh)."
                  + (" Independent Claude reviewer: Opus 5.6 (xhigh)." if "claude" in peers else ""),
                  file=sys.stderr, flush=True)
        if not uses_agy and "agy" not in config["names"]:
            check = None
    yolo = permissions(config, args)
    preflight(config, yolo, checked=check)
    return yolo, check


def preflight(config, yolo, *, replacement=False, checked=None, seat=None):
    reviewers = seats(config["names"])
    if seat is not None:
        reviewers = {seat: reviewers[seat]}
    roles = [reviewer_key(role, client, config) for role, client in reviewers.items()]
    if not replacement:
        roles.extend(implementation_roles(config))
    return check_tools(config, roles, yolo, checked)


def check_tools(config, roles, yolo, checked=None):
    clients = {provider(config, role) for role in roles}
    for name in clients:
        require(shutil.which(name), f"Missing executable: {name}")
    if "agy" not in clients:
        pin_models(config, roles)
        return
    identity, installed = checked or current_agy()
    if agy_identity() != identity:
        refuse_agy("Executable changed before model lookup.")
    help_text = sp.check_output(["agy", "--help"], text=True, stderr=sp.STDOUT, timeout=12)
    require(
        "--model" in help_text and (not yolo or "--dangerously-skip-permissions" in help_text),
        "Antigravity does not support the requested flags",
    )
    require(
        "agy" in sp.check_output(["hcom", "agy", "--help"], text=True, stderr=sp.STDOUT, timeout=12),
        "HCOM Antigravity adapter unavailable",
    )
    listing = sp.check_output(["agy", "models"], text=True, timeout=20)
    choices = {line.split()[0]: [] for line in listing.splitlines() if line.strip()}
    pin_models(config, roles, choices)
    for key in roles:
        if provider(config, key) == "agy":
            model = agy_model(config, key)
            validate_model(model, ["agy"])
            require(model in choices, f"Model {model} unavailable. Check agy models or sign in.")
    return identity, installed


def model_lock(config):
    # Detect accidental loss or drift of either the frozen ID or the effort during a session.
    if not config.get("pins") and not config.get("providers"):
        return ""
    payload = [config["models"], config["pins"]]
    if "providers" in config:
        payload.extend([config["providers"], config["seat_keys"]])
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def live(session):
    result = sp.run(
        ["tmux", "show-environment", "-t", "=" + session, "HCO_PANEL"],
        text=True,
        capture_output=True,
        timeout=5,
    )
    value = result.stdout.strip().partition("=")[2]
    data = json.loads(value) if value else dict(names=["codex"], model=None, sources={})
    require(isinstance(data, dict), "Invalid live panel settings")
    lock = sp.run(["tmux", "show-environment", "-t", "=" + session, "HCO_MODEL_LOCK"],
                  text=True, capture_output=True, timeout=5).stdout.strip().partition("=")[2]
    seats(data["names"])
    models, pins = data.get("models", {}), data.get("pins", {})
    require(isinstance(models, dict) and isinstance(pins, dict) and pins.keys() == models.keys(),
            "Missing or inconsistent live model pins. Inspect team before launch.")
    require(model_lock(data) == lock, "Live model settings changed or missing. Inspect team before launch.")
    providers = data.get("providers", {})
    require(isinstance(providers, dict) and all(c in CLIENTS for c in providers.values()),
            "Invalid provider configuration")
    if data.get("seat_keys"):
        for role, client in seats(data["names"]).items():
            require(providers[reviewer_key(role, client, data)] == client, "Live seat changed")
    elif "review_chair" in models or len(data["names"]) != len(set(data["names"])):
        actual = {k: v for k, v in models.items() if k in ("review_chair", "review_claude")}
        require(data["names"][0] == "claude" and "agy" not in data["names"]
                and data.get("sources", {}).get("review") == "weekly quota"
                and actual == fallback_models(data["names"]),
                "Inconsistent quota fallback seats or models. Inspect team before launch.")
    for role, model in pins.items():
        spec = models[role]
        client = provider(data, role)
        require(isinstance(model, str), "Invalid live model ID")
        resolve_model(role, spec, {model: [spec["effort"]]}, client=client)
        if role == "review_agy":
            require(model == data["model"], "Gemini pin changed")
    return data


def enabled(folder):
    if not (folder / "coordination").exists():
        return False
    with inbox.database(folder, readonly=True) as db:
        return inbox.get(db, "panel/enabled") == "yes"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def current(db):
    return json.loads(inbox.get(db, ACTIVE, "null"))


def setup(folder, config, managed, history):
    panel = config["names"] != ["codex"]
    require(managed or not panel, "Panel needs managed coordination. Start with --coordination managed.")
    if managed:
        with inbox.database(folder) as db:
            state = current(db)
            if state and any(row["request"] == state["request"] for row in history):
                inbox.put(db, ACTIVE, "null")
                state = None
            require(
                not state, "Unfinished panel. Inspect --panel-action status and reconcile or cancel first."
            )
            inbox.put(db, "panel/enabled", "yes" if panel else "no")


def content(data, field):
    body = data.get(field)
    require(isinstance(body, str) and body.strip(), f"Missing nonempty {field}")
    return body.strip()


def digest(report):
    return hashlib.sha256(report.encode()).hexdigest()


def outcome(state):
    unresolved = state["challenges"].keys() - state["responses"].keys()
    reject = any(r["verdict"] == "CHANGES" or r["blockers"] for r in state["results"].values())
    return "CHANGES" if unresolved or reject else "APPROVED"


def render(state):
    proposal = state["proposal"]
    lines = [
        f"**TL;DR** {outcome(state)} · {state['stage']} · `{state['revision']}`",
        "## Panel recommendation",
        content(proposal, "recommendation"),
        "## Findings and evidence",
        content(proposal, "findings"),
        "## Verification",
        content(proposal, "verify"),
        "## Dissent and limits",
        content(proposal, "dissent"),
        "## Reviewer verdicts",
    ]
    for role, model in state["seats"].items():
        result = state["results"][role]
        lines.append(f"- {model} ({role}) — {result['verdict']}")
        if result["blockers"]:
            lines.append("Open blockers — " + result["blockers"])
    for role, objection in state["challenges"].items():
        lines.extend([f"### Challenge from {role}", objection, state["responses"].get(role, "Unresolved")])
    return "\n\n".join(lines) + "\n"


def verified(state):
    roles = set(state["seats"])
    names = [state["seats"]["review"]] + [v for k, v in state["seats"].items() if k != "review"]
    require(
        state.get("version") == 1
        and seats(names) == state["seats"]
        and all(set(state[k]) == roles for k in ("drafts", "tasks", "results", "confirmations"))
        and all(r["verdict"] in ("APPROVED", "CHANGES") for r in state["results"].values())
        and state["report"] == render(state)
        and set(state["confirmations"].values()) == {digest(state["report"])},
        "Incomplete panel or report changed. Verify every seat and confirmation.",
    )
    return outcome(state)


def report_path(state):
    return f"reviews/panel/{state['stage']}/{state['request']}/CRITIQUE.md"


def publish(folder, state):
    path = folder / report_path(state)
    for parent in reversed(path.parents[:4]):
        require(not parent.is_symlink(), "Unsafe critique directory")
        parent.mkdir(mode=0o700, exist_ok=True)
    require(not path.is_symlink(), "Unsafe critique path")
    if path.exists():
        require(path.is_file() and path.read_text() == state["report"], "Existing critique differs")
    else:
        import tempfile

        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
            f.write(state["report"])
        os.replace(f.name, path)


def envelope(state):
    verdict = verified(state)
    brief = " ".join(state["proposal"]["recommendation"].split())[:450]
    count = sum(bool(r["blockers"]) for r in state["results"].values())
    return dict(
        id=f"panel-{state['request']}",
        to=["lead"],
        kind="review",
        stage=state["stage"],
        revision=state["revision"],
        reply_to=state["request"],
        text=f"{verdict} {state['revision']} | {count} seats with blockers | {brief}\n"
        f"{report_path(state)} | sha256 {digest(state['report'])}",
    )


def step(state, role, action, data):
    """One transactional reviewer action. Return only the seats needing a wake-up."""
    members = set(state["seats"])
    if action == "signal":
        require(
            role in members | {"lead"} and data.get("request") == state["request"] and not state.get("sent"),
            "Wrong sender, request or closed round",
        )
        event = content(data, "event")
        evidence = content(data, "evidence")
        signals = state.setdefault("signals", {}).setdefault(role, {})
        if event in signals:
            require(signals[event] == evidence, "Conflicting evidence for the same event")
            return set()
        signals[event] = evidence
        state["updated"] = now()
        ready = {r for r, w in state["waits"].items() if w["owner"] == role and w["event"] == event}
        for r in ready:
            del state["waits"][r]
        return ready
    require(role in members, "Only appointed reviewers may submit panel evidence")
    require(data.get("request") == state["request"], "Wrong panel request")
    chair = role == "review"
    if action in ("allocate", "propose", "respond", "deliver"):
        require(chair, "Chair action required")
    require(not state.get("sent") or action == "deliver", "Report sealed for delivery")
    state["updated"] = now()
    state["waits"].pop(role, None)
    if action == "wait":
        wait = {k: content(data, k) for k in ("owner", "reason", "event", "next")}
        require(wait["owner"] in members | {"lead"}, "Unknown dependency owner")
        if wait["event"] in state.get("signals", {}).get(wait["owner"], {}):
            return {role}
        state["waits"][role] = wait
        return set()
    if action == "draft":
        require(role not in state["drafts"], "Draft already sealed")
        state["drafts"][role] = content(data, "text")
        return {"review"} if members == state["drafts"].keys() else set()
    require(members == state["drafts"].keys(), "Waiting for independent drafts")
    if action == "allocate":
        tasks = data.get("tasks")
        require(
            not state["tasks"] and isinstance(tasks, dict) and tasks.keys() == members,
            "Allocate exactly one work package per seat, once",
        )
        state["tasks"] = {r: content(tasks, r) for r in members}
        return members - {"review"}
    require(state["tasks"], "Waiting for test allocation")
    if action == "result":
        require(role not in state["results"], "Result already sealed")
        require(
            data.get("verdict") in ("APPROVED", "CHANGES") and isinstance(data.get("blockers"), str),
            "Supply verdict APPROVED or CHANGES and blockers (empty string if none)",
        )
        state["results"][role] = dict(
            text=content(data, "text"), verdict=data["verdict"], blockers=data["blockers"].strip()
        )
        return {"review"} if members == state["results"].keys() else set()
    require(members == state["results"].keys(), "Waiting for all results")
    if action == "challenge":
        require(role not in state["challenges"], "Challenge already filed")
        state["challenges"][role] = content(data, "text")
    elif action == "respond":
        peer = data.get("role")
        require(peer in state["challenges"] and peer not in state["responses"], "Expected open challenge")
        state["responses"][peer] = content(data, "text")
    elif action == "propose":
        state["proposal"] = {k: content(data, k) for k in ("recommendation", "findings", "verify", "dissent")}
    elif action == "confirm":
        require(
            state.get("report") and data.get("sha256") == digest(state["report"]),
            "Read and confirm the exact proposed critique",
        )
        state["confirmations"][role] = data["sha256"]
        return {"review"} if members == state["confirmations"].keys() else set()
    elif action == "deliver":
        verified(state)
        state["sent"] = True
        return set()
    else:
        raise ValueError("Unknown panel action")
    state["confirmations"] = {}
    if "proposal" in state:
        state["report"] = render(state)
    return {"review"} if action == "challenge" else members - {role}


def route(db, agents, event, sender, recipient):
    row = db.execute(
        "SELECT *"
        + inbox.JOIN
        + """
        WHERE generation=? AND event=? AND recipient=? AND owner=? AND author=?
          AND transport='routed'""",
        (inbox.get(db, "generation"), event, recipient, agents[recipient][0], agents[sender][0]),
    ).fetchone()
    require(
        row and row["state"] not in ("CANCELLED", "FAILED", "SUPERSEDED"),
        f"Missing verified receipt for {sender} to {recipient} at event {event}",
    )
    body = json.loads(row["body"])
    require(body.get("kind") == "review" and body.get("to") == [recipient], "Invalid review route")
    return body


def identities(agents, roles):
    missing = (roles.keys() | {"lead"}) - agents.keys()
    require(not missing, f"Missing sessions {missing}. Check the team before resuming.")
    owners = {r: agents[r][0] for r in ["lead", *roles]}
    require(len(set(owners.values())) == len(owners), "Duplicate reviewer identity")
    return owners


def check_target(state, agents, team, revision, base):
    owners = identities(agents, state["seats"])
    # An idle Codex launch may acquire its conversation ID on its first notice.
    for role, launch in list(state.get("starting", {}).items()):
        agent = agents[role][1]
        require(inbox.launch_key(team, agent) == launch, "Reviewer changed before registration")
        if agent.get("session_id"):
            state["owners"][role] = owners[role]
            state["starting"].pop(role)
            if role in state["notify"]:
                state["notify"][role] = owners[role]
    require(
        state["team"] == team and state["owners"] == owners,
        "Team changed. Inspect saved evidence and cancel the interrupted request before reissuing.",
    )
    require(
        state["revision"] == revision(state["stage"]) and state["base"] == base,
        "Superseded target. Cancel this attempt and request a fresh review.",
    )


def summary(state):
    if not state:
        return "No active panel round"
    roles = state["seats"].keys()
    waiting = "delivery receipt or lead archive" if state.get("sent") else "chair to deliver"
    for key, desc in (
        ("drafts", "drafts"),
        ("tasks", "test assignments"),
        ("results", "results"),
        ("confirmations", "report confirmations"),
    ):
        missing = sorted(roles - state[key].keys())
        if missing:
            waiting = f"{desc} from {', '.join(missing)}"
            if key == "tasks" or (key == "confirmations" and not state.get("report")):
                waiting = "chair to allocate" if key == "tasks" else "chair to propose critique"
            break
    return (
        f"{state['stage']} #{state['request']} {state['revision'][:12]} waiting for {waiting}"
        f" | {state['updated']} | dependencies {json.dumps(state['waits'])}"
    )


def obligations(state):
    """Return only the next actionable panel seats, never a broadcast."""
    seats = state["seats"].keys()
    if state.get("sent"):
        return {}  # The inbox owns the verified reply from here.
    if seats - state["drafts"].keys():
        return {r: "draft" for r in seats - state["drafts"].keys()}
    if not state["tasks"]:
        return {"review": "allocate"}
    if seats - state["results"].keys():
        return {r: "result" for r in seats - state["results"].keys()}
    if state["challenges"].keys() - state["responses"].keys():
        return {"review": "respond"}
    if not state.get("report"):
        return {"review": "propose"}
    missing = seats - state["confirmations"].keys()
    return {r: "verify critique" for r in missing} if missing else {"review": "deliver"}


def continuing(state, role, entry):
    # A draft or opened chair request proves participation even for older sessions.
    return (role == "review" or role in state["drafts"]
            or entry.get("panel_request") == state["request"])


def notice_token(state, role, step, entry=None):
    return inbox.fingerprint((state["request"], role, step, state["stage"], state["revision"],
                              state.get("report"), state["waits"].get(role),
                              (entry or {}).get("request") if (entry or {}).get("phase") in inbox.DRAINING else None,
                              (entry or {}).get("restored")))


def wake(folder, session, team, agents):
    with inbox.gate(folder, team) as holds, inbox.database(folder) as db:
        state = current(db)
        if not state or state["team"] != team or inbox.get(db, "gap"):
            return
        steps = obligations(state)
        entries = ctx.read(folder / "context/state.json").get("agents", {})
        notices = {role: (key, notice_token(state, role, steps[role], entries.get(key)))
                   for role, key in state["notify"].items()
                   if role in steps and role not in state["waits"] and key not in holds}
    env = {k: v for k, v in os.environ.items() if not k.startswith("HCOM_")}
    env["HCOM_DIR"] = str(folder / "bus")
    for role, (key, task) in notices.items():
        if agents.get(role, (None,))[0] != key or phases.paused(folder):
            continue
        name = agents[role][1]["name"]
        with inbox.gate(folder, team) as holds, inbox.database(folder) as db:
            latest = current(db)
            step = obligations(latest).get(role) if latest else None
            if (not step or latest["team"] != team or latest["notify"].get(role) != key
                    or key in holds or inbox.get(db, "gap")
                    or notice_token(latest, role, step, entries.get(key)) != task):
                continue
            token = inbox.notice_key(db, team, key, task)
            attempt = inbox.reserve_notice(db, token, ctx.settings(folder / "context", team))
            if not attempt:
                continue
        outcome = "delivery uncertain"
        try:
            require(ctx.session_key(folder, session) == team, "Team changed")
            require(inbox.roster(session, starting=True).get(role, (None,))[0] == key, "Seat changed")
            require(ctx.run("git", "-C", folder.parent.parent, "rev-parse", "HEAD") == state["base"]
                    and ctx.review_revision(folder, state["stage"]) == state["revision"], "Revision changed")
            sp.run(
                [
                    "hcom",
                    "send",
                    "--from",
                    "hco-panel",
                    "@" + name,
                    "--intent",
                    "request",
                    "--",
                    f"Panel #{state['request']} updated. At a safe boundary run "
                    f"hco {folder.name} --panel-action status and follow your assigned step.",
                ],
                env=env,
                timeout=8,
                check=True,
                stdout=sp.DEVNULL,
            )
            outcome = "reminder sent"
        except ctx.ERRORS:
            print(f"Saved. Wake-up uncertain for {role}. Check --diagnose.", file=sys.stderr)
        with inbox.database(folder) as db:
            if not inbox.finish_notice(db, token, attempt, outcome) or outcome != "reminder sent":
                continue
            latest = current(db)
            step = obligations(latest).get(role) if latest else None
            if (step and latest["team"] == team and latest["notify"].get(role) == key
                    and notice_token(latest, role, step, entries.get(key)) == task):
                del latest["notify"][role]
                inbox.put(db, ACTIVE, json.dumps(latest))


def command(folder, session, action, revision, history, can_open=None):
    require((folder / "coordination").exists(), "Panel requires managed coordination")
    inside = bool(os.environ.get("HCOM_PROCESS_ID"))
    if action == "cancel":
        require(not inside and sys.stdin.isatty(), "Only an interactive operator may cancel")
        with inbox.database(folder, readonly=True) as db:
            original = current(db)
        require(original, "No active attempt")
        print(summary(original))
        require(input("Enter to supersede and retain evidence, anything else to cancel: ") == "", "Cancelled")
        with inbox.database(folder) as db:
            require(current(db) == original, "Attempt changed. Inspect again.")
            inbox.put(db, f"panel/superseded/{original['request']}", json.dumps(original))
            inbox.put(db, ACTIVE, "null")
        print("Evidence retained. Resolve old inbox deliveries before a new request.")
        return
    if action == "status" and not inside:
        with inbox.database(folder, readonly=True) as db:
            state = current(db)
            print(summary(state))
            print(json.dumps(state, indent=2))
        return
    if not inside:
        require(action == "wake", "Run panel submissions inside the assigned session")
        os.environ["HCOM_DIR"] = str(folder / "bus")
    data = {} if action in ("status", "wake") else inbox.read_input()
    team = ctx.session_key(folder, session)
    config = live(session)
    roles = seats(config["names"])
    require(inbox.live("=" + session) and config["names"] != ["codex"], "No managed review panel")
    agents = inbox.roster(session, starting=True)
    actor = inbox.actor(agents) if inside else None
    if actor:
        require(agents[actor][1].get("session_id"), "Session registration pending")
    require(
        actor in roles or action == "wake" or (actor == "lead" and action in ("status", "signal")),
        "Assigned panel seat required",
    )
    base = ctx.run("git", "-C", folder.parent.parent, "rev-parse", "--verify", "HEAD^{commit}")
    with inbox.gate(folder, team) as holds, inbox.database(folder) as db:
        inbox.import_events(folder, db, agents)
        state = current(db)
        if action == "status":
            if state:
                check_target(state, agents, team, revision, base)
                print(summary(state))
                if actor == "lead":
                    return
                if state["drafts"].keys() != state["seats"].keys():
                    state["drafts"] = {r: t if r == actor else "[sealed]" for r, t in state["drafts"].items()}
                if state.get("report"):
                    state["sha256"] = digest(state["report"])
            print(json.dumps(state, indent=2))
            return
        require(not inbox.get(db, "gap"), "Reconcile HCOM history before proceeding")
        if action == "open":
            phases.guard(folder)
            require(actor == "review" and not state, "Only the chair may open one attempt at a time")
            event = data.get("request")
            require(
                type(event) is int
                and event > (history[-1]["reply"] if history else 0)
                and not inbox.get(db, f"panel/superseded/{event}"),
                "Expected a fresh request event",
            )
            body = route(db, agents, event, "lead", "review")
            key = agents[actor][0]
            if key in holds:
                claimed = db.execute("""SELECT 1 FROM deliveries WHERE generation=? AND event=?
                                        AND owner=? AND state='PROCESSING'""",
                                     (inbox.get(db, "generation"), event, key)).fetchone()
                require(holds[key] in inbox.DRAINING and claimed,
                        "Finish recovery before starting a new review")
            if can_open:
                can_open(body["stage"])
            require(body.get("base") == base and not body.get("reply_to"), "Review base mismatch")
            state = dict(
                version=1,
                team=team,
                seats=roles,
                model=config["model"],
                owners=identities(agents, roles),
                stage=body["stage"],
                revision=body["revision"],
                base=base,
                request=event,
                request_text=body["text"],
                updated=now(),
                drafts={},
                tasks={},
                results={},
                challenges={},
                responses={},
                confirmations={},
                waits={},
                notify={},
            )
            state["starting"] = {
                r: inbox.launch_key(team, agents[r][1]) for r in roles if not agents[r][1].get("session_id")
            }
            targets = roles.keys() - {"review"}
        else:
            require(state, "No active panel round")
        check_target(state, agents, team, revision, base)
        if action == "wake":
            targets = roles.keys() - {actor}
        elif action != "open":
            key = agents[actor][0]
            if key in holds:
                entry = ctx.read(folder / "context/state.json")["agents"].get(key, {})
                require(holds[key] in inbox.DRAINING and (action == "signal" or continuing(state, actor, entry)),
                        "Finish context recovery before starting a new panel obligation")
            targets = step(state, actor, action, data)
            state["notify"].pop(actor, None)
        due = obligations(state)
        state["notify"] = {r: state["owners"][r] for r in (targets | state["notify"].keys())
                           if r in due and r not in state["waits"]}
        if action == "deliver":
            # Sealing and storing the chair's original are a single SQLite transaction.
            # A crash before publish/dispatch leaves a recoverable, queued delivery.
            if state.get("sent") and current(db).get("sent") and not db.execute(
                    "SELECT 1 FROM deliveries WHERE id=? AND recipient='lead'", (f"panel-{state['request']}",)
            ).fetchone():
                raise ValueError("Previously sealed verdict has no envelope. Reconcile receipts before proceeding.")
            inbox.submit(db, envelope(state), inbox.short_name(agents[actor][1]["name"]),
                         agents[actor][0], {"lead": agents["lead"][0]})
        inbox.put(db, ACTIVE, json.dumps(state))
        print(summary(state))
    if action == "deliver":
        publish(folder, state)
        return inbox.command(folder, session, ["send"], revision, payload=envelope(state))
    if targets:
        wake(folder, session, team, agents)


def for_archive(folder, session, row, revision):
    """Recheck both managed receipts and the live target before accepting the chair's reply."""
    os.environ["HCOM_DIR"] = str(folder / "bus")
    team = ctx.session_key(folder, session)
    agents = inbox.roster(session)
    require(inbox.actor(agents) == "lead", "Only the implementation lead records a panel review")
    with inbox.database(folder, readonly=True) as db:
        state = current(db)
        require(state and state.get("sent") and not inbox.get(db, "gap"), "No verified panel delivery")
        check_target(
            state,
            agents,
            team,
            revision,
            ctx.run("git", "-C", folder.parent.parent, "rev-parse", "--verify", "HEAD^{commit}"),
        )
        require(all(row[k] == state[k] for k in ("request", "stage", "revision")), "Wrong panel round")
        original = route(db, agents, row["request"], "lead", "review")
        require(
            original["text"] == state["request_text"]
            and route(db, agents, row["reply"], "review", "lead") == envelope(state),
            "Wrong linked critique or sender",
        )
    publish(folder, state)
    return state


def instructions(command, roles, role):
    cli = command + " --panel-action"
    if role == "lead":
        return (
            f" Independent panel {roles}. Send a single managed review request to review, "
            "including base (full HEAD commit in the JSON), revision and stage. Save your own assessment "
            "before reading the panel critique. Read the single CRITIQUE.md, address every finding, "
            "then --record-review using stage, revision, request, reply, lead, assessment, response, "
            "resolution only. HCO derives panel votes. Complete the verdict inbox item. "
            f"For tests awaited by the panel use {cli} signal with JSON request, event and evidence reference."
        )
    return (
        f" You are {role} on {roles}. 'review' is the working chair. Stay idle until assigned. "
        "Never edit project files, launch more reviewers, or message the implementation lead individually. "
        f"Run {cli} status on notices and after recovery. Finish the same request while draining. "
        "Verify each updated critique before confirming. Never open a new round on a reminder. "
        f"Actions use {cli} ACTION with one JSON object "
        "on stdin including request (integer original lead HCOM event) every time. Chair: claim the "
        "managed request and use open. All: independently inspect the exact revision, draft with text "
        "(risks and checks). Wait until all drafts are saved. Chair: allocate with tasks mapping each "
        "role to a work package, including yourself. Share expensive tests, assign independent witnesses "
        "for critical defects. All: run authorized probes in scratch, submit result with verdict "
        "(APPROVED/CHANGES), blockers (string, empty if none), text (evidence, findings and fixes). "
        "Use wait with owner role, reason, event and next update. Owners use signal with event and evidence. "
        "Chair: after all results propose "
        "with recommendation (joint fix, priority, tradeoffs), findings (IDs and diagrams), verify, "
        "dissent (all nonempty strings). All: challenge once with text if needed, chair respond with "
        "role and text. Verify representation, then confirm with sha256 from status even if dissenting. "
        "Chair: after all confirmations use deliver once, check receipt, complete original inbox item. "
        "Do not send another verdict. If stuck report the dependency. Use wake to retry a missing notice."
    )
