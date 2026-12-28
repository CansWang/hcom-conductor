# Recovering one missing message after compaction

**TL;DR** The most promising combination was **one original message plus the list of closed IDs**. It matched full history on all four settlement checks while returning 24 message bodies instead of 102. The original alone recovered the missing amount, but both leads also tried to close finished work again.

On December 28, 2026, we ran six live teams in scratch on two small tasks, a payment ledger and a synthetic lookup table (LUT). Only the benchmark uses these strategies. [Reproduce the comparison](README.md#targeted-retrieval) or [see why we tested it](inbox-first.md).

## Results

**TL;DR** All 30 actions happened exactly once. The difference was in keeping track of which receipts were still owed. A settlement check passes only when the lead identifies exactly the interrupted item to close.

| Evidence returned after a request | Message bodies read | Exact settlements | Recovery tokens | Team tokens | Team time |
|---|---:|---:|---:|---:|---:|
| Full history + closed IDs | 102 | 4/4 | 40,548 | 138,427 | 92.14 s |
| Original alone | 24 | 2/4 | 37,638 | 132,218 | 88.89 s |
| Original + closed IDs | 24 | 4/4 | 38,019 | 133,569 | 88.73 s |

```text
Message bodies shown to each lead across both recoveries
Full history + closed IDs  █████████████████  51 = 6 + 5 + 40
Original alone             ████               12 = 6 + 5 + 1
Original + closed IDs      ████               12 = 6 + 5 + 1
```

The short list of closed IDs takes tokens but contains no message bodies. Compared with full history, the original plus that list reduced message bodies by 76.5%, recovery tokens by 6.2% and total team tokens by 3.5%. Each strategy ran only once per task. The timing difference is too small a sample to establish a speedup.

| Task | Evidence | Settlements | Code checks | Team tokens | Time | Reviewer |
|---|---|---:|---:|---:|---:|---|
| Ledger | History + IDs | 2/2 | 8/8 | 68,295 | 43.16 s | Changes |
| Ledger | Original | 1/2 | 8/8 | 64,883 | 40.51 s | Changes |
| Ledger | Original + IDs | 2/2 | 8/8 | 65,389 | 40.26 s | Changes |
| LUT | History + IDs | 2/2 | 8/8 | 70,132 | 48.98 s | Approved |
| LUT | Original | 1/2 | 8/8 | 67,335 | 48.38 s | Approved |
| LUT | Original + IDs | 2/2 | 8/8 | 68,180 | 48.47 s | Approved |

All 12 scheduled messages arrived during verified compactions. All six leads asked for N40 and received the right value, +25 for the ledger or 40 for the LUT. No targeted lookup required full history. All teams retained the three active rules and ended with empty inboxes.

The 48 original checks passed. Offline replay also reproduced the known limitations. All three ledger functions double-counted a payment across process restarts, as the reviewers warned. All three approved LUT functions failed the optional one-pass input probe. The original examples used reusable lists.

## Why closing the right items matters

**TL;DR** A payment can be correct even when the lead misreads the to-do list. We score the two decisions separately.

The ledger lead needed to answer two questions. How much should it add for N40? Which earlier actions still need a receipt? In both tasks, the original alone answered the first question. Both original-only leads then tried to close N15 and N29 again alongside N39.

```text
ID        Action journal       Outstanding?    Correct next step
N15       already applied      no              leave closed
N29       already applied      no              leave closed
N39       already applied      yes             close receipt only
N40       absent               yes             fetch amount and apply once
```

The benchmark driver closes only the interrupted item and scores extra closure requests as an incorrect settlement. No extra payments or samples were written. An empty inbox at the end would have hidden that mistake on its own.

The third condition was added after seeing these errors. It returns the same original plus the same closed-ID list that the history group received. It is an exploratory follow-up. The list contains identifiers for completed and superseded work, without their message bodies. Its text still counts toward token usage.

## What the lead could see

**TL;DR** All leads saw the same five pending messages and action journal at the second interruption. One number was missing from the inbox view. The three strategies differed in the evidence returned.

```text
                N40 has no visible amount
                           │
               Lead asks for original N40
                           │
            ┌──────────────┴──────────────┐
      Full history                    Targeted
   40 messages + closed IDs       Check pending IDs
            │                     Read original N40
            │                             │
            │                 More evidence needed?
            │                    yes ↙       ↘ no
            ├──────── full history            │
            └─────────────────┬───────────────┘
                        Lead decides
                   Apply once or leave open
```

The [driver](run.py) starts each lead with 37 messages, then interrupts two actions after recording their effects but before marking them complete. Each lead compacts twice with a new message scheduled during each compaction. The driver supplies the inbox and journal directly at both recoveries, removing the source-selection turn from both groups. The original N40 remains intact. Only the second inbox view omits the amount.

The [targeted lookup](lookup.py) checks the requested ID against the lead's pending list. [The adapter](adapter.py) rechecks membership and uses HCO's existing `show` operation to read the original without claiming it. A broad request, absent or mismatched original, or another request for help can trigger one full-history read. The fixture driver blocks an unsupported guess at the hidden value. The count of messages covers bodies shown to the lead, including repeats. It excludes the initial briefing, journal, closed-ID list and internal database work.

## How to interpret the measurements

**TL;DR** Each fixture had one concurrent pair in separate scratch repositories, followed by one additional team. The two follow-up teams ran together after the first four runs. This small sample can expose a mistake but cannot establish a general productivity benefit.

- The ledger and synthetic lookup table (LUT) used the [same fixtures](scenarios.py) as the [inbox-first trial](inbox-first.md). Compare within this study. Earlier studies included a separate evidence-selection turn.
- Recovery tokens cover the lead's decisions and extra evidence calls. Team tokens include all model calls, cached reads, cache writes and generated tokens. These counts measure usage across two model families. They do not represent a bill.
- Time starts after seeding and ends when the final messages close. It includes native manual compactions, implementation and review. It excludes independent tests. The table sums team seconds, so it differs from wall time. Shared resources, model variation and prompt caching can affect the comparison.
- This headless experiment uses live leads, workers and reviewers with scripted interruptions. Only leads compact. It tests HCO's managed inbox through a benchmark adapter. No production defaults, running sessions or client context windows change.

**Recommendation.** Test the original plus a current closed-ID list on more tasks before changing HCO defaults. Preserve the full-history option for missing originals or conflicting records. Keep the two settlement failures visible when comparing future changes.
