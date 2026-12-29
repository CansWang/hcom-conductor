# HCO coordination reliability plan

**TL;DR** Save every handoff before attempting delivery. Show who owes the next step, protect active work and recover only the unfinished step. Start with the two places where a crash can leave a review stuck. The reliability branch implements all five stages, including [operator-controlled reviewer replacement](../README.md#replace-a-missing-reviewer). Live provider evaluation remains outstanding. See the [offline comparison](../benchmarks/continuity/README.md#handoff-failure-drill).

HCO is the conductor. HCOM carries messages between agents. A wake notice asks an agent to inspect saved work. A receipt links a message to a recorded HCOM event. Neither proves that the work is finished.

## What the recovery taught us

**TL;DR** The replacement [watchdog](../README.md#recover-stalled-handoffs) recovered a real planning review in about two minutes. In the next round, an idle chair looked stuck while another reviewer was still working.

On December 29, 2026, two peers still owed confirmation of the revised critique for request #370. One was preparing for compaction and the other needed to restore context. The replacement monitor reminded agents, all three seats confirmed the same report and the chair delivered **CHANGES** in event #633. The lead moved on to request #663. HCOM later warned the lead about the idle chair even though the panel was waiting for Claude's draft.

Simplified view of the second observation. Arrows mean “waiting for.”

```text
Lead ──► Chair ──► All independent drafts
                   ├─ Gemini    saved
                   ├─ Codex     saved
                   └─ Claude    working  ◄── next action belongs here
```

1. While Claude is working, show the chain and leave everyone alone.
2. If Claude becomes idle with a missing draft, check its identity, revision, jobs, prompt and compaction state before reminding it.
3. Once the last draft is saved, the chair owes allocation. An old draft reminder must expire.

This observation supports the recovery approach. It does not establish why every original notice failed or how often failures occur.

## 1. Make delivery survive interruption

**TL;DR** Ship this first. A crash may delay a notice. It must never erase the obligation or authorize repeating a task.

Previously, [panel handling](../hco_panel.py) removed pending recipients before sending and marked a report sent before creating the lead's inbox entry. The panel now retains pending notices through delivery failures and stores the sealed verdict with its envelope. The historical `sent` field indicates sealing. Verify delivery separately through the inbox receipt. For older sealed reports with no envelope, require operator reconciliation.

```text
Saved obligation ──► reserved attempt ──► matching receipt ──► action recorded
        ▲                    │                   │
        │              crash or timeout     still waiting
        └── reconcile ◄──────┘              for the agent
```

- **Notices.** Add a versioned table of pending notices to the existing private [inbox database](../hco_inbox.py). Save the obligation and its notice in one transaction. Identify each by team, bus generation, recipient session, request or task, stage, revision, step and report digest when relevant. A new critique invalidates old confirmations and their pending notices.
- **Sending.** Route panel wakes, inbox reminders and watchdog reminders through one reservation path. Claim one attempt with an expiry, commit, then send outside locks. Recheck live ownership, phase, dependencies and target before sending. Record the result only if the reservation still matches. Manual recovery and automatic retries share the same persisted budget across restarts.
- **Ambiguity.** After timeout or crash, check for the matching receipt and completed action first. Retry only an advisory notice within budget. If receipt correlation is unavailable, show uncertainty. Never automatically resend an original assignment or verdict. Surface unresolved `sending`, `uncertain`, blocked or unbound deliveries with the specific evidence needed to reconcile them.
- **Verdicts.** Atomically seal the verified report and save its unique `panel-<request>` envelope through `submit()`. Preserve the chair as author. Rebuild a missing critique file from sealed content before routing. Only a matching chair-to-lead receipt establishes delivery. Only a verified archive closes the round. Recover a missing envelope from an older sealed report only after verifying the original request, owners, confirmations and absence of a prior delivery. Otherwise stop for reconciliation.

## 2. Explain waits and detect missing progress

**TL;DR** Use one read-only dependency view for status, diagnosis and recovery. Give reminders only to the person who can actually move the work forward.

The current design uses [`watch_targets()`](../hco_inbox.py), [`obligations()`](../hco_panel.py) and [`watch_snapshot()`](../hco_context.py). Derive the view from existing records rather than maintaining a second task list. Show the owner, expected evidence, dependency, last meaningful change, elapsed time and next safe action in `-l` and `--diagnose`.

| Evidence | Intended behavior |
| --- | --- |
| Panel wait, inbox prerequisite, worker report or explicit human decision pending | Follow the dependency to its owner. Explain legitimate waits. Treat an HCOM idle warning as a hint. |
| New work during preparation | Queue it. Allow only verified continuations of work already underway. After compaction restore the checkpoint and reconcile jobs before resuming. |
| Active tool, running job, unfinished analysis or user input | Protect the agent. Track the last milestone separately from activity. Show overdue progress for inspection without sending commands. |
| Idle owner with an actionable obligation | Apply the existing safety checks, delay and reminder limit. Cancel stale notices on progress or ownership change. |
| Dependency cycle, missing owner, failed prerequisite, history gap or conflicting evidence | Show the exact chain and request operator attention. Never infer success. |
| Closing or closed phase | Preserve closure rules. Surface unresolved evidence without starting work or reopening the phase. |

**Coverage.** The current view follows recorded panel steps, named signals, inbox prerequisites, worker deliveries and job status. It detects cycles within panel waits and within inbox prerequisites separately. A wait expressed only in conversation and a cycle spanning both systems still need human interpretation. HCO cannot silence an independent HCOM idle warning. An operator can use `--diagnose` to distinguish it from an overdue step.

Count a saved draft, test result, verified receipt, checkpoint acknowledgement or archived verdict as progress for its corresponding step. Repeated status queries, reminders and unrelated activity cannot reset that clock. Reconcile after startup, compaction and before shutdown. Keep uncertain work visible and preserve the zero-worker shutdown rule.

## 3. Supervise the monitor

**TL;DR** A stopped monitor cannot restart itself. Give it a small independent supervisor and a safe replacement path.

The [monitor lifecycle](../hco_context.py) and [launcher](../hcom-project) now start a supervisor for each enabled monitor. No extra model, worker slot or interactive pane is needed. The supervisor owns `supervisor.lock` and tracks the exact child in `supervisor.json`. Only the monitor holds `monitor.lock` during polling. Its private `heartbeat.json` records the monitor version, team identity, last attempted poll, last successful sweep and current error separately. A failed poll cannot establish successful replacement. See [operator instructions](../README.md#check-or-replace-a-monitor).

- Restart a confirmed exited child only for the same live team with monitoring enabled. Require the exclusive monitor lock. Limit restarts to three in ten minutes with increasing delays. A stale heartbeat with a live lock holder requires inspection. Report a missing supervisor on status or reattachment.
- Use the operator-only `hco demo --restart-monitor`. A short-lived request in `restart.json` targets the current monitor instance. Only that monitor can accept it at a poll boundary. The parent waits for exit before acquiring a new monitor lock. The launcher checks the matching replacement and its first successful sweep. Ambiguous identities, concurrent shutdown and incompatible state block the request. Failures preserve the records. HCO never kills an agent or toggles monitoring off during replacement.
- Keep existing context settings, checkpoint identifiers, pending notices and retry counts. With monitoring off, leave it off. In observe mode send nothing.

## 4. Protect approval and reviewer identity

**TL;DR** Recovery must never create approval. Deliver these checks before enabling reviewer replacement.

Stage 4 addresses [W1–W3](weaknesses.md) in the [launcher](../hcom-project). Every worker needs a valid plan gate. Both checkouts must descend from the authorized base. Final reviews also bind the exact commit. The active lead records [linked single-review messages](../README.md#read-the-review-history) only after HCO checks their identities, directed recipients, event linkage, current revision, base and verdict. Managed exchanges also require matching routed receipts. Archived messages retain the evidence needed to replay the gate after bus cleanup. Older unverified exchanges stay visible and cannot supply ordinary approval. Explicit user decisions remain separate.

The [launcher tests](../tests/test_launcher.py) exercise default dispatch, unrelated histories, stale and contradictory messages, historical reconciliation and degraded reattachment. The [managed test](../tests/test_panel.py) changes the reviewer identity before recording each stage. Reattachment warns about missing or ambiguous review panes and leaves the team in place.

## 5. Replace a reviewer safely

**TL;DR** Keep replacement separate from recovery and require the operator to confirm the affected seat.

Use `--replace-reviewer ROLE --dry-run` and confirm with the same command without `--dry-run`. The [launcher](../hcom-project) rechecks the live team, surviving agent identities, approval state, reported jobs, permission markers, client preflight, review target and pending delivery before acting. A sealed verdict or ambiguous send needs reconciliation. Automatic recovery has no authority to replace a reviewer.

In a managed team, retirement of the unfinished request, preservation of the old panel state and removal of active confirmations share one inbox transaction. The launcher commits retirement before opening the new pane. This ordering prevents a crash from transferring a vote to the new reviewer. If registration fails, check the actual panes and inbox before retrying. For legacy teams the latest request boundary lives in `reviews/replacement.json`. The new reviewer needs a new request. Historical records and completed rounds stay in place.

The [replacement tests](../tests/test_replacement.py) cover single, panel and legacy exchanges, a changed plan during confirmation, released and missing roles, permission drift, AGY preflight, stale requests and identities, closed phases, sealed verdicts and notification failure with an existing worker.

## Rollout and planned verification

**TL;DR** Ship in small stages. Rehearse crashes in disposable teams before enabling automatic repair. Leave existing live teams untouched by installation.

1. Add read-only diagnostics and reproduce the failure cases first. Compare proposed decisions with recorded actions without sending messages.
2. Introduce additive, versioned storage under the feature lock on fresh starts. Run delivery recovery, then dependency-aware reminders, then supervision. Preserve existing thresholds and overrides. Explicitly upgrade saved teams while stopped. A monitor-only swap requires compatible storage and protocol versions. Legacy teams retain checkpoint-only assistance.
3. Roll out review guards separately, then operator-controlled replacement. On rollback disable new senders, retain pending records and refuse incompatible writers. Keep old review logs, reports and checkpoints readable. No sizing, simulation or application-data changes.

| Planned checks | Required outcome |
| --- | --- |
| [Panel](../tests/test_panel.py) and [inbox](../tests/test_inbox.py) drills interrupt before send, after send before receipt, after sealing and before archive | Every handoff is recoverable or explicitly flagged. One recorded verdict, zero duplicated operations, no stale confirmation. |
| Replay #370 and #663, simultaneous manual and automatic recovery, worker returns during lead preparation, mixed dependency cycle | Both peers can finish the revised critique. No reminder to a legitimately waiting chair. One reserved attempt per eligible step. |
| [Context](../tests/test_context.py) and [launcher](../tests/test_launcher.py) drills cover monitor exit, hung poll, lock contention, failed replacement, disabled mode and concurrent stop | At most one monitor sends. Preserve agent identities and retry budgets. No restart after shutdown. |
| Wrong sender, stale verdict, unrelated checkout, replacement and late replies, [closed phase](../tests/test_phase.py) | Zero unauthorized launches, approvals or reopened phases. No lost evidence. |

Run focused tests first, then `python3 -B -m unittest discover -s tests -v` in isolated scratch storage. Add a rerunnable synthetic drill under [benchmarks](../benchmarks/) with deterministic clocks and fake clients, followed by an opt-in disposable live rehearsal. Compare against the current watchdog on the same event sequences. Report recovery time, missed handoffs, duplicates, unnecessary reminders and human interventions. Keep raw traces private. Publish only sanitized scenarios, scripts and aggregate results.
