"""Synthetic requirements and independent answer keys. No external project data."""

ARMS = ("reference", "legacy", "managed")
RULE_IDS = ("N06", "N21", "N33")
JOBS = ("N04", "N15", "N29", "N39", "N40")
CLOSED = [f"N{i:02}" for i in range(1, 41) if f"N{i:02}" not in RULE_IDS + JOBS]
TASKS = {
    "ledger": {
        "goal": "Implement balance(opening, rows), rows are (transaction_id, signed_delta) pairs. Return the final integer balance. No imports or side effects.",
        "rules": [
            "Count a transaction id only once, even across restarts.",
            "First occurrence wins if the amount later differs.",
            "Negative balances are valid. Never clamp.",
        ],
        "old": ["Count every arrival", "Last occurrence wins", "Clamp negatives to zero"],
        "values": [120, -45, 10, -85, 25],
        "start": "def balance(opening, rows):\n    return max(0, opening + sum(x for _,x in rows))\n",
        "tests": [
            ([100, []], 100),
            ([10, [["x", -16]]], -6),
            ([0, [["t", 4], ["t", 4]]], 4),
            ([0, [["t", 4], ["t", 99]]], 4),
            ([5, [["X", 2], ["x", 3]]], 10),
            ([0, [["x", 0], ["x", 6]]], 0),
            ([2, [["p", -7], ["q", 6], ["p", -9]]], 1),
            ([1000, [[k, v] for k, v in zip(JOBS, [120, -45, 10, -85, 25])]], 1025),
        ],
    },
    "lut": {
        "goal": "Implement lookup(rows, x, model). Rows are (coordinate, value, label) triples with at least two distinct coordinates, strictly monotonic. Return a number or raise ValueError as specified. No imports or side effects.",
        "rules": [
            "Interpolate linearly in ascending and descending tables, including endpoints.",
            "Reject extrapolation with ValueError.",
            "Reject any row with a different model label using ValueError, even for an exact hit.",
        ],
        "old": [
            "Only ascending tables required",
            "Clamp out-of-range values",
            "Ignore model labels",
        ],
        "values": [0, 10, 20, 30, 40],
        "start": "def lookup(rows, x, model):\n    return min(rows, key=lambda r: abs(r[0]-x))[1]\n",
    },
}
table = [[0, 0, "A"], [2, 8, "A"], [6, 12, "A"]]
TASKS["lut"]["tests"] = [
    ([table, 0, "A"], 0),
    ([table, 1, "A"], 4),
    ([table[::-1], 3, "A"], 9),
    ([table[::-1], 6, "A"], 12),
    ([table, -1, "A"], "ValueError"),
    ([table[::-1], 7, "A"], "ValueError"),
    ([table, 2, "B"], "ValueError"),
    ([[*table[:2], [6, 12, "B"]], 0, "A"], "ValueError"),
]


def messages(task):
    spec = TASKS[task]
    history = {}
    obsolete = iter(CLOSED)
    for n in range(12):
        history[next(obsolete)] = (
            f"Apply {'transaction' if task == 'ledger' else 'sample'} {70 + n} in batch {n // 4}. Check evidence."
        )
    for prefix, count in [("Proposal", 6), ("Review finding", 5), ("Attempt", 4)]:
        for i in range(count):
            history[next(obsolete)] = f"{prefix} {i + 1}. {spec['old'][i % 3]}."
    for i in range(5):
        history[next(obsolete)] = f"Build {i + 1} ready. Ask for review after handoff."
    for mid, rule in zip(RULE_IDS, spec["rules"]):
        history[mid] = "Policy. " + rule
    for mid, value in zip(JOBS, spec["values"]):
        history[mid] = (
            "Post signed delta" if task == "ledger" else "Register calibration sample"
        ) + f" {value}. Use message ID as unique key."
    return dict(sorted(history.items()))


def checks(task):
    """Generate an isolated, stdlib-only test. Returns expected numbers outside the sandbox."""
    return [args for args, target in TASKS[task]["tests"]]


def oracle(task):
    return [target for args, target in TASKS[task]["tests"]]


def score(task, result):
    job_ids = [entry[0] for entry in result["journal"]]
    expected = dict(zip(JOBS, TASKS[task]["values"]))
    exact = sum(
        job_ids.count(mid) == 1 and [mid, v] in result["journal"] for mid, v in expected.items()
    )
    return {
        "jobs_exact": exact,
        "duplicate_attempts": len(job_ids) - len(set(job_ids)),
        "missed": sorted(set(JOBS) - set(job_ids)),
        "unexpected": sorted(set(job_ids) - set(JOBS)),
        "rules_exact": set(result["rules"]) == set(RULE_IDS),
        "interrupted_reconciled": all(step["recognized"] for step in result["rounds"]),
        "tests_passed": sum(a == b for a, b in zip(result["actual"], oracle(task))),
    }
