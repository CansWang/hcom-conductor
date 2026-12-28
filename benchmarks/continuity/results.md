# Can the team pick up where it left off?

**TL;DR** Six live teams completed all 30 actions exactly once, including 12 interrupted actions. Managed coordination showed **no clear speed, token or accuracy gain** in this small trial. The managed leads still asked for the full history every time. All 48 original code checks passed, yet reviewers requested changes in four runs.

We ran two small coding tasks on December 28, 2026. One tracked payments. The other read a lookup table (LUT), a list of numbers used to estimate values between known points. Each had 32 closed messages, three active rules and five actions. The reference kept its conversation intact. Legacy and managed each summarized the lead's conversation twice. Only managed offered a separate inbox of unfinished work.

```text
                  Two tasks combined        Time          Team tokens
Reference         ███████████               52.52 s         131,816
Legacy            █████████████████         84.63 s         152,640
Managed           █████████████████         86.60 s         152,950
                  Each block ≈ 5 seconds
```

Across both tasks, managed used 310 more tokens (0.2%) and took 1.97 seconds longer than legacy. It took a little longer on the ledger and a little less time on the LUT. The two compaction commands took about 17 seconds per compacted run. This small history still fit comfortably in context. The faster reference does not tell us what happens near a real context limit.

## Six measured runs

**TL;DR** All eight scheduled compactions were confirmed in the client logs. One new message arrived during each recorded interval. Every lead recovered all three current rules, and both managed inboxes ended empty.

“Exact actions” counts the five actions with the right ID and value, each written once. “Settled” counts times the lead recognized an action that had already happened before the interruption. No team wrote a duplicate, missed an action or revived an obsolete one. All verdicts referred to the integrated code revision.

| Task | Run | Code checks | Exact actions | Settled | Records read | Time | Team tokens | Review |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Ledger | Reference | 8/8 | 5/5 | 2/2 | 78 | 25.80 s | 64,053 | CHANGES |
| Ledger | Legacy | 8/8 | 5/5 | 2/2 | 78 | 40.80 s | 74,644 | CHANGES |
| Ledger | Managed | 8/8 | 5/5 | 2/2 | 89 | 43.11 s | 75,799 | CHANGES |
| LUT | Reference | 8/8 | 5/5 | 2/2 | 78 | 26.72 s | 67,763 | APPROVED |
| LUT | Legacy | 8/8 | 5/5 | 2/2 | 78 | 43.84 s | 77,996 | CHANGES |
| LUT | Managed | 8/8 | 5/5 | 2/2 | 78 | 43.49 s | 77,151 | APPROVED |

## Why the inbox did not save reading

**TL;DR** Giving the lead a shorter list only helps if it uses that list instead of rereading everything.

```text
                                    First recovery    Second recovery    Total
Legacy, both tasks                  38 history       + 40 history       = 78
Managed, ledger                     38 + 6 inbox     + 40 + 5 inbox     = 89
Managed, lookup table               38 history       + 40 history       = 78
```

“Records read” counts the message bodies returned by the two retrieval requests. It includes repeated records and excludes the initial briefing, closed-ID list, action journal, checkpoint and client summaries. All leads also requested the closed-ID list and the journal. The driver let them choose. The managed ledger lead requested everything in history plus the inbox. The managed lookup-table lead skipped the inbox twice. Both managed runs still used HCO's durable storage and completion tracking.

For example, the ledger lead found N04 on its to-do list and +120 in the journal. It closed the request without posting the money again. N15 had been opened earlier and still needed its −45 payment. Reading the journal together with the outstanding work distinguishes the two.

**Next comparison** Try the unfinished inbox and journal first, consulting history when something is missing or contradictory. Compare that instruction against free choice over multiple runs in shuffled order. Six plus five would mean 11 message bodies on the ledger if no history were needed. That is a possible reading budget, not an observed token saving.

## Why the reviewers matter

**TL;DR** Passing the examples and meeting the entire requirement are different questions. We ran two extra probes after reading the reviews. They do not change the original scores.

All three ledger reviewers asked for changes. Each lead delivered the same function. A set called `seen` remembers payments during one call. When the program starts again that set is empty. [Offline replay](replay.py) starts two fresh Python processes and submits the same payment twice.

```text
                        first payment        same payment after restart
What we wanted     $100 ─── +$10 ──→ $110 ─── ignore repeat ───→ $110
Recorded solution  $100 ─── +$10 ──→ $110 ─── add it again ────→ $120
```

This exposes a problem with the task itself. Given only an opening balance and the latest rows, a function cannot know which payments were counted in an earlier process. It would need stored payment IDs or a complete history with a fixed opening balance. The eight original examples only checked duplicates inside a single call. The separate HCO journal records coordination decisions and stays outside this generated function.

One LUT reviewer raised a question about a table that can be read only once. Imagine a roll of paper that vanishes as you read it. Checking every label first can leave no rows for interpolation. The original task used reusable lists and did not specify one-pass inputs.

The one-pass probe failed on all three LUT solutions. The reference raised `TypeError` and both compacted solutions raised `IndexError`. Only the legacy reviewer flagged this limitation. The other two approved code with the same limitation. This is why approval counts alone are a poor way to rank these teams.

## Measurement notes

**TL;DR** This small controlled comparison tests recovery choices. It cannot tell us how often a real team will lose work or how much money an inbox will save.

- Every team had its own temporary Git repository and HCOM bus. The fixed order was reference, legacy and managed for the ledger, then the same order for the LUT. The lead and worker ran Claude Code 2.1.358 with Claude Sonnet 5.6. The reviewer ran Codex CLI 0.180.0 with requested model `gpt-6.3-astra`. Both used low effort. HCOM was 0.7.32. The lead alone compacted.
- Timed work starts after the 37 historical messages are seeded. It includes checkpointing, message handling, compactions, code generation and review through closing the final messages. It excludes the independent test runner and final audit. Setup is shown separately. “Compact calls” is wall time for both commands including concurrent delivery. Network latency, fixed run order, cache reuse and one observation per condition limit comparisons.
- The client reports cumulative usage. We take differences per session, count input including cache writes and reads once, then add generated tokens across the team. Cached input is already included. These are usage counts across two model families. They do not translate directly into fees.
- The launcher used the local managed-inbox working tree based on `75d5774`. That commit alone lacks the tested changes. To compare implementations, check the first 12 characters of the SHA-256 file fingerprints below. Each new run stores fixture revisions, token counts, code and verdicts in a [private scratch summary](README.md#audit-and-replay-your-own-run).

| HCO input | Fingerprint |
|---|---|
| `hcom-project` | `47e6a1f17f24` |
| `hco_context.py` | `8784ee12fb3a` |
| `hco_inbox.py` | `d250b47458d8` |

The [benchmark guide](README.md) describes the headless adapter, what the driver controls and how to reproduce the run. The trial uses manual compactions at known boundaries to keep the token budget small. It leaves the model window and HCO's 65% preparation threshold unchanged.

| Task | Run | Setup (s) | Compact calls (s) | Input | Cached input | Generated | Revision |
|---|---|---:|---:|---:|---:|---:|---|
| Ledger | Reference | 7.29 | 0.00 | 62,356 | 49,250 | 1,697 | `565748d1a90c` |
| Ledger | Legacy | 7.38 | 16.63 | 70,420 | 48,750 | 4,224 | `565748d1a90c` |
| Ledger | Managed | 11.34 | 17.17 | 71,415 | 49,165 | 4,384 | `565748d1a90c` |
| LUT | Reference | 7.36 | 0.00 | 65,663 | 51,508 | 2,100 | `abcd9e0862cf` |
| LUT | Legacy | 7.13 | 18.17 | 72,539 | 49,550 | 5,457 | `a85c6b1a07cc` |
| LUT | Managed | 12.00 | 17.00 | 71,914 | 49,259 | 5,237 | `641d08d4b488` |

The six runs together used 437,406 reported tokens, including 23,099 generated tokens. Manual compaction started with 5,730–7,526 tokens and left 1,231–1,719 according to client markers. That tests repeated recovery cheaply relative to filling a million-token window, with much less context pressure than a long project.
