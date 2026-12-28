# What the LUT2SV team taught us about HCO

**TL;DR** Teach HCO (HCOM Conductor) to track what each agent is waiting for. In this run, a reviewer who needed replacement and a reviewer correctly waiting for test results both looked idle. The conductor should help the first and leave the second alone.

This retrospective covers Apragma's December 27–28, 2026 LUT2SV team. HCOM carries agent messages. The team used legacy coordination with context assistance. The [managed inbox](../README.md#managed-coordination) needs a separate replay before drawing conclusions about its recovery behavior. All changes and checks proposed here are future work.

## Outcome and evidence

**TL;DR** Independent review caught real risks to user files. Keep the separate reviews and the distinction between user acceptance and reviewer approval.

- The user accepted plan revision 4 after three rounds requesting changes. That decision left the three verdicts intact.
- Both reviewers requested changes in final rounds 1–4. The user granted two one-round extensions. Both approved commit `6893eab` in round 5.
- One failed check on design 108804 remained visible. The user accepted the missing noise limit because the two simulators agreed. Four items, F4-02 through F4-05, went to the backlog.
- The audit compared all eight recorded Codex verdicts with the original HCOM messages. Each reply linked to the right request, went back to the lead, and matched the saved comments, revision and verdict.

The evidence comes from the saved feature's `STATUS.md`, `reviews/rounds.jsonl`, `reviews/decisions.jsonl`, `bus/hcom.db` and `context/`. Event numbers below refer to that private archive. Raw messages, checkpoints and experiment data stay outside this repository.

## Two quiet reviewers, two different decisions

**TL;DR** Record the dependency, who can resolve it and what event should wake the agent. Elapsed time alone cannot tell the conductor which action to take.

```text
Round 4   #1676 request -> #1681 reviewer cannot proceed
                                    |
                          resolve instruction conflict
                          and hand off the same revision
                                    |
                          #1708 replacement request -> #1746 verdict

Round 5   #1838 request -> #1854 reviewer waiting for lead's tests
                                    |
                          #1856 idle alert while waiting
                                    |
                          #1877 results ready -> #1883 verdict
```

1. **Round 4 needed help.** At 05:00 the reviewer verified the extension but still had a three-round instruction. A new reviewer received the replacement request at 12:01. The gap was about seven hours. The record cannot establish how much time the conductor could have saved. The refusal consumed no round.
2. **Round 5 needed patience.** At 13:02 the reviewer recorded its probes and waited for the lead's results. An idle alert followed. The lead sent the evidence at 13:39 and the reviewer replied that same minute. Reassigning the review during that wait could have duplicated work.

## Follow-up backlog

**TL;DR** Protect review integrity first. Then make waits, recovery and worker retirement explicit. P0 marks review correctness or progress risks. P1 marks improvements to coordination and repeatability.

| ID | Evidence and proposed change | Planned check |
| --- | --- | --- |
| P0-1 | **Detect incompatible review instructions.** Events #309 and #1681 were refusals. Today's launcher asks agents to check live limits. Have both roles confirm the effective limit before dispatch. Surface conflicts and offer a controlled [reviewer replacement](weaknesses.md#w4-missing-reviewer) after resolution. | Replay a valid extension with an older reviewer. Keep the refusal out of the count, preserve the revision and prior evidence, and count only the replacement's linked verdict. |
| P0-2 | **Verify verdicts automatically.** All eight matched here. The [existing verdict integrity finding](weaknesses.md#w2-incorrect-reviewer-verdict) explains why copying message text alone cannot guarantee this. Validate the sender, recipient, request link, stage, revision and verdict before recording approval. | Accept the eight valid pairs. Reject a wrong reviewer, unrelated reply, stale revision or contradictory verdict without spending a round. |
| P1-1 | **Represent intentional waits.** For #1838, store the pending evidence, responsible lead, revision and expected completion event. Show the dependency in team status. | Replay #1854–#1883. Suppress the idle alarm while the dependency is valid, wake once on matching evidence and flag a missing owner or overdue update. |
| P1-2 | **Reconcile recovery at shutdown.** Both saved agent states still showed recovery pending after approval. The lead's checkpoint still described round 4. Compare checkpoints with later verdicts, outstanding messages and recorded jobs. | Restart from the older note. Show round 5 as completed without replaying it. Keep any unrelated pending work or uncertain recovery visible. |
| P1-3 | **Retire workers gracefully.** All ten dispatched workers A–J ended with HCOM's `killed` status. No lost report was established. Ask each worker to exit after the lead accepts its report and verifies that no work remains. | Hold a worker for a requested correction, then confirm clean exit and slot release. Warn on timeout. Keep team shutdown blocked until zero workers remain. |
| P1-4 | **Generalize repeated findings.** Rounds 2–4 exposed related file-loss risks. When the same risk recurs, have the lead state the rule that must always hold and assign tests across the entire failure category. | For this example, check that user files retain their contents and expected location after success, refusal or interruption. Include copied records, changed paths and an intentionally faulty implementation. |

**Suggested first rehearsal** Replay the two timelines above in a disposable feature using synthetic messages. Compare legacy and managed coordination on unnecessary alerts, time to identify a blocked reviewer, duplicate requests and incorrect approvals. Keep the [context safety rules](context-compaction-plan.md) in force. A waiting agent may still own a running job.
