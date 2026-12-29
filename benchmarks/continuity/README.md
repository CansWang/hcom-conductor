# Continuity benchmark

**TL;DR** Can a lead finish a job exactly once when its conversation gets summarized twice? See the [original six runs](results.md), [eight inbox-first runs](inbox-first.md) and [six targeted retrieval runs](targeted.md). Tables and diagrams live in Markdown. Raw measurements, generated solutions and reviewer responses stay private.

Think of a cashier who puts $120 in the drawer, then gets interrupted before ticking the box on the to-do list. Looking only at unchecked boxes risks adding the money twice. The cashier needs the receipt book too.

```text
40 messages over the run
├── 32 old requests, obsolete suggestions and stale review notices
├──  3 current rules for the worker
└──  5 actions, including one already opened but unfinished

37 messages → write action N04 → pause before closing it → N29 arrives
                                                        ↓
             read selected evidence ← resume after first boundary
                       ↓
     write N39 → pause before closing it → N40 arrives
                                              ↓
                    resume after second boundary → reconcile
                                                       ↓
             worker writes code → lead integrates → reviewer checks revision
```

## Compare like with like

**TL;DR** Compare legacy with managed to isolate the inbox choice under repeated compaction. Use the reference to see what compaction itself costs.

| Run | Lead conversation | Available recovery sources |
|---|---|---|
| Reference | No requested compactions | History, closed IDs, action journal, checkpoint |
| Legacy | Two native manual compactions | Same four sources |
| Managed | Two native manual compactions | Same four plus HCO's unfinished inbox |

1. [The fixtures](scenarios.py) create a tiny ledger and a synthetic lookup table (LUT). The latter interpolates between numbers, rejects out-of-range requests and checks labels. It uses no production data. Each task starts from the same Git commit across all three runs.
2. [The driver](run.py) seeds 37 messages, marks N15 acknowledged and leaves N04 claimed after writing its effect. N29 arrives at the first interruption. N39 follows the first recovery and gets the same treatment as N04. N40 arrives at the second interruption. The reference receives both arrivals synchronously. Compacted runs send each during the lead's native `/compact` command and check timestamps against the client's recorded interval.
3. The live Claude lead chooses sources once per recovery and decides what to close, what to apply and which policies to forward. The driver executes those choices and records attempts, including duplicate writes. It includes the exact text of the selected policy IDs in the assignment. The Claude worker writes code, the lead integrates it and Codex reviews that specific revision. All four handoff messages pass through HCOM. A review requesting changes ends the trial so retries cannot hide failures.
4. Score five exact actions, two interrupted actions recognized, three final rule IDs, eight withheld examples and a verdict naming the final revision. Check for extra actions, duplicates, omissions, and managed backlog separately. The driver checks the 44 HCOM message threads and verdict link. A saved outcome records that the request was handled. Code correctness and reviewer agreement have their own scores.

[The adapter](adapter.py) supplies three temporary HCOM identities in place of tmux discovery and uses the HCO inbox and checkpoint code. The driver forwards verified compaction markers to the recovery logic. It scripts interruptions, identity, message routing and completion calls. These are real model responses with controlled choices. The experiment does not test automatic threshold detection, job survival, interactive delivery holds, agent compliance without a driver, or a machine crash.

## Reproduce

**TL;DR** A fresh checkout can run the offline recovery tests without raw results or model calls. Live comparisons use signed-in accounts and can incur charges. Each suite creates its own private data for audit and replay.

Run from the HCO repository root on Linux with Python 3.11+. Pick a writable directory on your intended mounted scratch disk outside HCO. Check the mount and free space first.

```bash
scratch=/path/to/mounted/scratch
findmnt -T "$scratch"
df -h "$scratch"
TMPDIR="$scratch" python3 -B benchmarks/continuity/test_recovery.py -v
```

Replay and live runs require Bubblewrap (`bwrap`), working user and network namespaces and a merged `/usr` system with `/usr/bin/python3`. [The sandbox](isolate.py) evaluates generated Python without network, credentials or repository access.

**Live prerequisite** The reported experiments used a working tree with HCO’s managed inbox. Check for `hco_inbox.py` alongside the matching `hcom-project` and `hco_context.py` before starting a live suite. The benchmark files alone cannot supply that dependency. For a single run with a separate managed-inbox checkout, add `--source /path/to/that/checkout` to the `run.py` command below. The offline tests work without it.

Live runs also need Git, Bash, GNU coreutils, Node, HCOM, Claude Code and Codex. The tested installation uses a standalone Claude binary, an npm Codex installation and file credentials at `~/.claude/.credentials.json` and `~/.codex/auth.json`. The corresponding client sees its credentials read-only and needs network access. The controller mounts the HCO sources read-only. Each team's disposable home, repository, HCOM bus and caches live within its own scratch directory. Avoid running on a shared untrusted machine. No terminal keystrokes or changes to live teams are needed.

```bash
bash benchmarks/continuity/suite.sh --live "$scratch"
```

The suite creates a unique private directory, runs ledger then LUT sequentially and prints the summary. It samples a 1,536 MiB aggregate disk budget and sets a ten-minute timeout per run. Before starting each model call it stops if the team has already generated 7,500 tokens. This is a soft output limit. Input, cached tokens and the last call can still add cost. Defaults are `BENCH_CLAUDE_MODEL=sonnet` and `BENCH_CODEX_MODEL=gpt-6.3-astra`, both at low effort. Model aliases can change. Record any overrides when comparing results.

For a single paid run, use a new private directory under scratch and monitor disk use yourself.

```bash
run=$(mktemp -d "$scratch/one-team-XXXXXXXX")
timeout 600 python3 -B benchmarks/continuity/run.py --live --scratch "$run" --task ledger --arm managed
```

Each run refuses to overwrite existing results. Keep the scratch logs and generated JSON private. Git ignores local measurement snapshots. Timings, source choices, cache hits and generated solutions will vary.

## Audit and replay your own run

**TL;DR** Set `run` to the directory printed by a completed suite. The audit checks internal consistency. Replay executes that run's saved code in isolation. Neither command needs model calls.

```bash
run=/path/printed/by/the/launcher
python3 -B benchmarks/continuity/report.py --data "$run/results/summary.json"
python3 -B benchmarks/continuity/replay.py --data "$run/results/summary.json" --scratch "$scratch"
```

For the audit, add `--inbox-first` or `--targeted` for those respective suites. Replay detects the suite. To reconstruct an audit from per-team metrics, replace `--data "$run/results/summary.json"` with `--results "$run/results"`. The published tables cannot recreate raw model replies.

## Inbox-first recovery

**TL;DR** [See the paired follow-up](inbox-first.md) for eight additional runs. The new test asks the lead to start with unfinished work and the action journal. It can ask for history before acting. The original six-team suite remains available.

**Live comparison** This command uses the same credentials and models as the original suite. It starts four pairs in sequence, with the two teams in each pair running concurrently. Allow enough provider capacity for two teams. The aggregate disk budget is 1,536 MiB. Each team has the same ten-minute timeout and soft generated-token limit as before.

```bash
bash benchmarks/continuity/inbox-first.sh --live "$scratch"
```

The launcher prints a private run directory. Review `results/summary.json` before sharing. To audit a new run, pass the printed directory as `$run` in `python3 -B benchmarks/continuity/report.py --inbox-first --results "$run/results"`. For a single paid trial, add `--strategy inbox-first --case gap` to the single managed run command above. Alternatives are `--strategy free` and `--case normal`.

The driver changes only what the lead sees. In the gap case, the last inbox entry says its value is missing. History still contains the original. Both strategies get at most one extra retrieval per interruption. The lead can request it before returning a decision. It is never given a corrected answer automatically. This is a benchmark instruction, with no changes to HCO's default recovery protocol.

## Targeted retrieval

**TL;DR** [Compare one-message lookup with full history](targeted.md) after a partial inbox read. All three strategies start from the same inbox and action journal. The full-history strategy returns all messages and closed IDs on a missing-value request. The targeted strategy checks the ID is still pending and calls HCO's read-only `show` for that ID.

```bash
bash benchmarks/continuity/inbox-first.sh --targeted --live "$scratch"
```

The launcher compares full history and a single original for each task. It then runs both tasks with the original plus closed IDs. Six live teams run two at a time, with the same limits as the inbox-first suite. To run one team, add `--case gap` with `--strategy history`, `--strategy targeted` or `--strategy targeted-status` to the single managed run above.

[The lookup logic](lookup.py) permits one original per recovery. A missing, mismatched or blank original, a broad gap or a further request causes one full-history read. The driver discards proposed actions while requesting evidence. If the final reply still requests help, or no evidence was fetched for the hidden N40 value, it records an error and withholds that round's actions. The fixture tests recovery, without changing live agent instructions.

## Handoff failure drill

**TL;DR** The original watchdog passed two of six checks. Durable handoffs raised that to three. Adding dependency-aware reminders passed all six. These are deterministic checks of specific failure cases. They do not estimate uptime or productivity.

The [offline drill](handoffs.py) runs the actual monitor sweep and panel wake code in a temporary Git repository with synthetic agents and a local SQLite message bus. It simulates a send timeout, a slow draft, unfinished test analysis and a circular dependency. No live models, accounts or running sessions are needed. All three versions faced the same sequence on December 29, 2026.

| Required behavior | Initial watchdog | Stage 1 | Stage 2 |
| --- | --- | --- | --- |
| Keep a pending notice after a send timeout | Fail | Pass | Pass |
| Leave a working reviewer and waiting chair alone | Pass | Pass | Pass |
| Flag overdue work even if the agent still looks active | Fail | Fail | Pass |
| Send one reminder when that reviewer becomes idle | Pass | Pass | Pass |
| Wait for test analysis to be recorded, then notify once | Fail | Fail | Pass |
| Report circular prerequisites without sending | Fail | Fail | Pass |

The earlier watchdog could rediscover an unfinished draft even after losing its wake notice. That explains why it passed the fourth check while failing the first. Stage 1 retained that notice. Stage 2 also routed the release of queued work through the watchdog, so the monitor waited until the test results were recorded.

From the HCO root, supply a verified, writable scratch directory. This drill uses Python 3.9+ and Git. An intentional wake-up warning is expected. The command exits with a nonzero status if any check fails.

```bash
python3 -IB benchmarks/continuity/handoffs.py --scratch "$scratch"
```

To compare another trusted version with the same drill, add `--source /path/to/checkout`. The original watchdog and stage 1 correspond to the commits titled “Capture tested handoff watchdog and coordination reliability plan” and “Persist handoff attempts and seal the panel reply atomically with its inbox entry”. The clock is synthetic. Separate [panel tests](../../tests/test_panel.py) cover sealed verdict recovery and the compaction sequence using real tmux and simulated clients.
