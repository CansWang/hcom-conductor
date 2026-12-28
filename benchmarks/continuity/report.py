"""Summarize private scratch metrics, or audit published measurements offline."""

import argparse
import json
from pathlib import Path

from lookup import STRATEGIES
from run import code, fingerprint
from scenarios import ARMS, JOBS, TASKS, score

HERE = Path(__file__).resolve().parent


def require(condition, message):
    if not condition:
        raise ValueError(message)


def cases(inbox_first, targeted=False):
    if targeted:
        for task in TASKS:
            for strategy in STRATEGIES:
                yield f"{task}-gap-{strategy}"
    elif inbox_first:
        for case in ("normal", "gap"):
            for task in TASKS:
                for strategy in ("free", "inbox-first"):
                    yield f"{task}-{case}-{strategy}"
    else:
        for task in TASKS:
            for arm in ARMS:
                yield f"{task}-{arm}"


def collect(results, inbox_first=False, targeted=False):
    for name in cases(inbox_first, targeted):
        folder = results / name
        data = json.loads((folder / "metrics.json").read_text())
        # Never include session IDs, prompts, checkpoint notes or raw client logs.
        yield {k: v for k, v in data.items() if k not in ("events", "config")} | {
            "implementation": code(json.loads((folder / "integrate.json").read_text())["answer"]),
            "setup_seconds": data["events"][0][0],
            "verdict": json.loads((folder / "verdict.json").read_text())["answer"],
        }


def name_of(r):
    if "strategy" in r:
        return f"{r['task']}-{r['case']}-{r['strategy']}"
    return f"{r['task']}-{r['arm']}"


def audit_reads(r):
    """Recompute returned message counts, including paid fallback calls."""
    name = name_of(r)
    require(r["arm"] == "managed", name + " requires managed coordination")
    expected = ["brief"]
    for i, read in enumerate(r["reads"], 1):
        fixed = r["strategy"] in STRATEGIES
        expected.append(f"compact-{i}")
        if not fixed:
            expected.append(f"inspect-{i}")
        expected.append(f"decide-{i}")
        ids = read["inbox_ids"]
        sources = read["sources"]
        require(len(ids) == len(set(ids)), name + " repeated inbox ID")
        require("inbox" in sources or not ids, name + " unrequested inbox")
        if fixed:
            require(sources == ["inbox", "journal"], name + " inconsistent first read")
        if "original" in read:
            require(
                r["strategy"] in ("targeted", "targeted-status")
                and read["original"] == read.get("requested")
                and read["original"] in ids,
                name + " invalid single-message lookup",
            )
            require(
                read.get("closed_ids_supplied", False) == (r["strategy"] == "targeted-status"),
                name + " wrong status supplement",
            )
            expected.append(f"original-{i}")
        if read["fallback"]:
            require("history" not in sources, name + " redundant fallback")
            expected.append(f"fallback-{i}")
        count = len(ids) + int("original" in read)
        if "history" in sources or read["fallback"]:
            count += 38 if i == 1 else 40
        require(read["records"] == count, name + " record count mismatch")
    expected += ["implement", "integrate", "verdict"]
    require([c["step"] for c in r["calls"]] == expected, name + " inconsistent recovery calls")


def audit(rows, inbox_first=False, targeted=False):
    require([name_of(r) for r in rows] == list(cases(inbox_first, targeted)), "Incomplete suite")
    commits = {}
    print(
        "run                       tests  exact  settled  read  seconds  tokens  generated  review"
    )
    for r in rows:
        t, a = r["task"], r["arm"]
        name = name_of(r)
        require(
            r["commit"] == commits.setdefault(t, r["commit"]), name + " changed starting revision"
        )
        require(fingerprint(r["implementation"]) == r["final_revision"], name + " source mismatch")
        if inbox_first or targeted:
            audit_reads(r)
        count = 0 if a == "reference" else 2
        extra = sum(read.get("fallback", False) for read in r["reads"])
        require(
            len(r["boundaries"]) == count and (targeted or len(r["calls"]) == 8 + count + extra),
            name + " missing boundary or turn",
        )
        require(len(r["rounds"]) == 2 and len(r["reads"]) == 2, name + " missing interruption")
        require(
            [x["step"] for x in r["calls"] if x["step"].startswith("compact")]
            == [f"compact-{i + 1}" for i in range(count)],
            name + " compaction order",
        )
        require(all(b["duration_ms"] > 0 for b in r["boundaries"]), name + " invalid marker")
        require(
            {x["role"] for x in r["calls"]} == {"lead", "work-A", "review"}, name + " role mismatch"
        )
        for k in ("input", "generated", "cached"):
            require(sum(x[k] for x in r["calls"]) == r[k], name + " inconsistent " + k)
        require(
            r["tokens"] == r["input"] + r["generated"] and 0 <= r["cached"] <= r["input"],
            name + " token mismatch",
        )
        require(r["reviewed"] == (r["final_revision"] in r["verdict"]), name + " revision mismatch")
        require(
            r["approved"] == r["verdict"].strip().startswith("APPROVED"), name + " verdict mismatch"
        )
        for step, mid in zip(r["rounds"], [JOBS[0], JOBS[3]]):
            require(step["recognized"] == (step["settle"] == [mid]), name + " settlement mismatch")
        for k, v in score(t, r).items():
            require(r[k] == v, name + " incorrect score for " + k)
        settled = sum(x["recognized"] for x in r["rounds"])
        reads = sum(x["records"] for x in r["reads"])
        verdict = "unbound" if not r["reviewed"] else r["verdict"].split()[0]
        print(
            f"{name:25} {r['tests_passed']:2}/8   {r['jobs_exact']}/5    {settled}/2      {reads:3}   {r['elapsed']:6.2f}  {r['tokens']:6}   {r['generated']:6}     {verdict}"
        )


def paired_summary(rows, targeted=False):
    print("\nSeconds are summed across teams. History counts include fallback reads.")
    print(
        "strategy      reads   history  fallback   recovery tokens   team tokens   seconds   overlaps"
    )
    for strategy in STRATEGIES if targeted else ("free", "inbox-first"):
        group = [r for r in rows if r["strategy"] == strategy]
        reads = [entry for r in group for entry in r["reads"]]
        records = sum(x["records"] for x in reads)
        fallback = sum(x["fallback"] for x in reads)
        history = fallback + sum("history" in x["sources"] for x in reads)
        recovery_tokens = sum(
            c["input"] + c["generated"]
            for r in group
            for c in r["calls"]
            if c["step"].startswith(("inspect-", "decide-", "fallback-", "original-"))
        )
        tokens = sum(r["tokens"] for r in group)
        seconds = sum(r["elapsed"] for r in group)
        overlaps = sum(b["arrived_during"] for r in group for b in r["boundaries"])
        n = len(reads)
        print(
            f"{strategy:13} {records:5}   {history:4}/{n}   {fallback:4}/{n}   {recovery_tokens:14,}   {tokens:11,}   {seconds:7.2f}   {overlaps:4}/{n}"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--targeted", action="store_true", help="Audit the six single-message comparison runs"
    )
    group.add_argument(
        "--inbox-first", action="store_true", help="Audit the eight paired recovery trials"
    )
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--data", type=Path, help="Private summary.json from a completed suite")
    inputs.add_argument(
        "--results", type=Path, help="Scratch results directory containing a completed suite"
    )
    parser.add_argument(
        "--save",
        action="store_true",
        help="Write summary.json under --results for manual inspection",
    )
    args = parser.parse_args()
    if args.save and not args.results:
        parser.error("--save requires --results")
    if args.results:
        rows = list(collect(args.results, args.inbox_first, args.targeted))
    else:
        filename = (
            "targeted.json"
            if args.targeted
            else "inbox-first.json"
            if args.inbox_first
            else "results.json"
        )
        path = args.data or HERE / filename
        if not path.is_file():
            parser.error(
                "Raw measurements are private. Pass --data /path/to/results/summary.json from a completed run. See README.md for the Markdown reports."
            )
        rows = json.loads(path.read_text())
    audit(rows, args.inbox_first, args.targeted)
    if args.inbox_first or args.targeted:
        paired_summary(rows, args.targeted)
    if args.save:
        with (args.results / "summary.json").open("x") as f:
            json.dump(rows, f, indent=2)
            f.write("\n")


if __name__ == "__main__":
    main()
