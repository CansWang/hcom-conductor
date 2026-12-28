"""Recheck generated code in a network-free sandbox. Requires Linux and Bubblewrap."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from isolate import command
from lookup import STRATEGIES
from report import HERE, audit, name_of, require
from run import ROOT, judge


def fresh_process(room, app, opening):
    # Follow-up probe only. Send the balance forward, never a list of prior IDs.
    expr = f"print(balance({opening}, [('x', 10)]))"
    runner = command(room, ROOT, ["/usr/bin/python3", "-IB", "-"], offline=True)
    return int(subprocess.check_output(runner, input=app + "\n" + expr, text=True, timeout=5))


def iterator_probe(room, app):
    # A reviewer raised this case. The original fixtures only promised tables.
    expr = """
try:
    print(lookup(iter([(0, 0, 'A'), (2, 8, 'A')]), 1, 'A'))
except Exception as exc:
    print(type(exc).__name__)
"""
    runner = command(room, ROOT, ["/usr/bin/python3", "-IB", "-"], offline=True)
    return subprocess.check_output(runner, input=app + "\n" + expr, text=True, timeout=5).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scratch", required=True, type=Path)
    parser.add_argument("--data", type=Path, default=HERE / "results.json")
    args = parser.parse_args()
    base = args.scratch.resolve(strict=True)
    if base.is_relative_to(ROOT):
        parser.error("Use scratch outside the HCO checkout")
    if not args.data.is_file():
        parser.error("Use --data /path/to/results/summary.json from a private benchmark run")
    rows = json.loads(args.data.read_text())
    targeted = any(r.get("strategy") in STRATEGIES for r in rows)
    audit(rows, inbox_first=not targeted and any("strategy" in r for r in rows), targeted=targeted)
    for r in rows:
        app = r["implementation"]
        with tempfile.TemporaryDirectory(dir=base) as work:
            room = Path(work)
            (room / "judge").mkdir()
            observed = judge(room, ROOT, r["task"], app)
            require(observed == r["actual"], name_of(r) + " replay differs")
            if r["task"] == "ledger":
                first = fresh_process(room, app, 100)
                second = fresh_process(room, app, first)
                print(
                    name_of(r), "restart probe, same payment twice:", 100, "->", first, "->", second
                )
            else:
                print(
                    name_of(r),
                    "one-pass table probe, expected 4 if supported:",
                    iterator_probe(room, app),
                )
    print(f"All {len(rows)} implementations reproduced their recorded test outputs.")


if __name__ == "__main__":
    main()
