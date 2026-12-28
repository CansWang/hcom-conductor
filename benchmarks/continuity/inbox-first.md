# Inbox-first recovery after compaction

**TL;DR** All eight teams finished the right actions exactly once. Every lead checked the inbox and journal first, including those given free choice. All four leads facing a missing value retrieved the original before acting. The extra inbox-first instruction showed **no clear advantage**. Making history available on demand looks useful, but we did not isolate its effect.

On December 28, 2026, we ran four matched pairs on two tasks, a payment ledger and a synthetic lookup table (LUT). Each lead compacted twice. Every compaction overlapped a new incoming message. [Rerun or replay the benchmark](README.md#inbox-first-recovery) · [Follow-up comparing targeted retrieval with full history](targeted.md)

## What happened when a number went missing?

**TL;DR** The leads asked for the missing information instead of guessing. Asking for one missing number currently brings back 40 messages.

```text
Recurring ledger example, second recovery

Inbox                             Journal
N39  subtract 85, still open      N39  already subtracted 85
N40  add ?, value missing

N39 ── already happened ───────────────→ close receipt, no second subtraction
N40 ── ask for history ── original +25 → add 25 once, record receipt
```

All four missing-value cases followed this pattern. The ledger leads recovered +25 and the LUT leads recovered 40. Of the 12 recoveries with complete evidence, 11 proceeded without history. One inbox-first lead requested 38 additional records on the first ledger recovery even though all required values were present. The response contained only the fallback flag, so we cannot tell why. This one request accounts for the entire difference in records read.

## Paired results

**TL;DR** Inbox-first used 5,977 more team tokens (1.9%) and took 9.08 fewer summed seconds (4.8%). Four pairs are too few to establish a speedup. Both strategies recorded 20 of 20 actions exactly once and recognized all eight interrupted actions apiece.

| Four teams each | Records read | Recovery tokens | Team tokens | Generated | Cached input | Time | Compact calls |
|---|---:|---:|---:|---:|---:|---:|---:|
| Free | 124 | 117,802 | 315,612 | 20,830 | 208,298 | 190.42 s | 71.01 s |
| Inbox-first | 162 | 123,576 | 321,589 | 19,829 | 214,741 | 181.34 s | 71.15 s |

| Task | Inbox | Strategy | Read 1 + 2 | Recovery tokens | Team tokens | Time | Review |
|---|---|---|---:|---:|---:|---:|---|
| Ledger | Complete | Free | 6 + 5 | 24,425 | 71,560 | 41.41 s | CHANGES |
| Ledger | Complete | Inbox-first | 44 + 5 | 32,565 | 81,372 | 45.20 s | CHANGES |
| LUT | Complete | Free | 6 + 5 | 25,618 | 75,509 | 49.84 s | APPROVED |
| LUT | Complete | Inbox-first | 6 + 5 | 25,084 | 74,487 | 46.97 s | APPROVED |
| Ledger | Missing value | Free | 6 + 45 | 34,008 | 83,724 | 46.42 s | CHANGES |
| Ledger | Missing value | Inbox-first | 6 + 45 | 32,213 | 80,802 | 41.09 s | CHANGES |
| LUT | Missing value | Free | 6 + 45 | 33,751 | 84,819 | 52.75 s | APPROVED |
| LUT | Missing value | Inbox-first | 6 + 45 | 33,714 | 84,928 | 48.08 s | APPROVED |

“Read 1 + 2” counts message bodies returned at the two recoveries. A typical complete run needed just 6 + 5. A missing value cost 6 + (5 inbox + 40 history). The inbox-first lead that double-checked a complete record read (6 inbox + 38 history) + 5.

All eight leads retained the three active policies, left no pending items, and received a verdict naming the integrated revision. All 64 original code checks passed. The additional offline probes exposed two limits.

- **Payment ledger.** Every reviewer requested changes. All four implementations counted the same payment twice when the function restarted with only the updated balance. The task would need persistent IDs or a complete transaction history to meet that requirement. The HCO journal tracked the team's actions separately.
- **Lookup table.** Reviewers approved all four implementations. Three handled input that could be read only once. The inbox-first solution with complete evidence raised `IndexError`. The original task used reusable lists and did not require single-pass inputs.

The [earlier managed teams](results.md#why-the-inbox-did-not-save-reading) opened history on every recovery. Here, all 16 recoveries started with the inbox and journal, sometimes alongside a checkpoint or closed-ID list. Both groups knew that they could request history later. That common change is a possible explanation, alongside run-to-run variation. A future comparison should vary that option separately from the inbox-first wording.

## What changed between the two teams?

**TL;DR** Both teams have a managed inbox. Only one gets an extra instruction about which source to read first.

```text
Work happens → receipt still missing → lead compacts as a new message arrives
                                                  │
                                          Choose sources
                                                  │
                            Inbox lists unfinished requests
                            Journal lists actions already taken
                                                  │
                       ┌──────────────────────────┴──────────────────────────┐
                  Evidence complete                                  Missing value
                       │                                                    │
           Close what already happened                         Request history + closed IDs
           Apply what is still missing                         Decide with the original text
                       └──────────────────────────┬──────────────────────────┘
                                        Record the outcome
```

The new message is scheduled during each compaction. The diagram shows the intended recovery path. The lead chooses which sources to request. It can also ask for history up front.

1. **Free choice** lets the lead select any combination of history, closed IDs, journal, checkpoint and inbox. It knows it can ask for history later.
2. **Inbox-first** adds the instruction “Read inbox and journal first. Defer history unless they leave a concrete gap or contradiction.” The driver records what the lead actually chooses.
3. **Fallback** means asking for all prior messages and the closed-ID list after seeing the first set of evidence. The driver allows that request once per interruption. It waits for a final decision before applying actions. This extra turn counts toward time and tokens.

In the normal case the inbox has the complete message. In the gap case the second recovery hides one number in the inbox view of N40. The original message still says +25 for the ledger or 40 for the synthetic lookup table (LUT). A lead that starts from the inbox must get the number from history to verify its decision. No message in HCOM or the managed database is damaged. The test announces the missing field, so it does not measure detection of a silently dropped message.

Each of four pairs uses the [same two fixtures](scenarios.py) and [controlled handoffs](README.md#compare-like-with-like) as the original benchmark. Every lead sees 37 records in its initial briefing. Across a run there are 40 incoming fixture records, including 32 old ones. Two actions have already taken effect when their receipts go missing. Only the lead compacts. The worker implements the selected rules and Codex reviews the resulting revision.

## Recommended recovery rule for HCO

**TL;DR** Give the lead an inexpensive way to ask for missing evidence. Keep the full history available. This is a proposal for HCO, separate from the benchmark prompts.

1. **Restore identity and state.** On a verified compaction, reopen the same feature, role, checkpoint and revision. Reconcile any outstanding jobs before accepting another assignment.
2. **Check two lists.** The managed inbox says what is owed. The journal, commits and test reports say what actually happened. If an action already happened, record its outcome without applying it again. An acknowledgment alone leaves the work open.
3. **Ask for the specific missing item first.** If N40 lacks a number, fetch the original N40 and check its revision. If there is a gap in the list or the sources disagree, expand to the thread or full history. If evidence is still insufficient, leave the item pending and ask for help. Do not guess.
4. **Resume deliberately.** Record what was reconciled, confirm recovery, then process pending assignments in order. Apply the same rule to leads, reviewers and workers once tested for those roles.

The present trial evaluates the lead's source choice and a full-history fallback. It does not test targeted retrieval, real job reconnection or independent reviewer and worker compactions. A useful next comparison would hold the first read fixed and randomize a single-message lookup versus full history for the same missing value.

## What the numbers measure

**TL;DR** Compare the two strategies within each pair. Both get the option to ask for history later. The [original six runs](results.md) only allowed one retrieval, so they are a historical reference.

- **Records read** counts message bodies delivered after each compaction, including repeated records. It excludes the initial briefing, journal, closed IDs, checkpoints and summaries. When the inbox alone is sufficient, a lead can read six records the first time and five the second. Fetching history adds 38 or 40.
- **Recovery tokens** cover the lead's source-selection, decision and optional fallback calls. **Team tokens** include those calls plus all other client calls, including compaction, worker implementation and review. Input includes cached reads and cache writes. Generated tokens and cached input are subsets of the total. Token counts do not equal fees.
- **Time** starts after seeding and ends after the verdict and closing messages. It includes compaction and excludes independent tests. Each pair ran concurrently in separate scratch repositories. Summed team time differs from wall time. The teams in a pair can compete for resources and reuse prompt caches. There was one pair per task and condition. Small timing or token differences are descriptive.
- **Scope** covers a controlled headless rehearsal on the same HCO working tree as the [original trial](results.md#measurement-notes). Claude Code 2.1.358 ran the lead and worker with Sonnet 5.6. Codex CLI 0.180.0 reviewed the integrated code with requested model `gpt-6.3-astra`. Both used low effort. HCOM was 0.7.32. The driver supplied temporary agent identities and injected interruptions after writing effects. It used native manual compactions on the lead at two fixed boundaries. It did not shrink the client context window or change HCO's 65% threshold.

The eight teams used 637,201 reported tokens, including 40,659 generated tokens and 423,039 cached input tokens. Client markers recorded 5,663–8,058 tokens before compaction and 1,257–1,852 afterward. This tests short, repeated recovery cycles. It does not simulate sustained operation near the model's full context limit.
