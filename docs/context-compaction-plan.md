# Cooperative context compaction for HCO

**TL;DR** A small background process detects pressure. The agent decides when it has finished its work and saved the result. HCO initiates compaction only if the tool can protect the handoff from new input. Leave native automatic compaction enabled.

**Status** The [launcher](../hcom-project), [monitor](../hco_context.py) and [inbox](../hco_inbox.py) support observation, assistance, managed message custody and cooperative recovery. Protected execution remains planned. With HCOM 0.7.32, both interactive clients stay in assist mode even when you select `auto`. See [commands and live threshold changes](../README.md#manage-context-pressure) and the [agent protocol](../templates/PROTOCOL.md#save-and-restore-context).

HCO means HCOM Conductor. HCOM carries messages between agents. A context window is the amount of text the model can use at once. Compaction summarizes older conversation to free space. A checkpoint is a short, durable note about what to resume.

**December 28 design extension** — [Preserve messages and resume work](#preserve-messages-and-resume-work) describes the managed protocol for every role. New features use it automatically. A saved feature keeps its old workflow until [explicit adoption on a fresh launch](../README.md#managed-coordination). Legacy agents retain their original recovery format.

## Who decides when to compact?

**TL;DR** A quiet terminal cannot tell us whether a test is still running or its failure still needs investigation.

```text
Monitor                     Target agent                   Background test
sees high usage             starts a check --------------> running
   |                            |                              |
   +--- prepare once ---------> |                              |
   | <--- DEFERRED ------------ + waiting for results          |
   |                            | <----------------------------+ finished
   |     no more reminders      | interpret result
   |                            | save findings and next step
   | <--- READY --------------- + checkpoint saved, end turn
   |
   +--- recheck identity, usage, input, jobs and messages
           |
           +--- new work or uncertainty --> discard readiness, wait
           +--- no protected trigger ----> keep checkpoint, assist only
           +--- future protected start --> compact once --> verify --> restore
```

**Example (illustrative).** At 80% usage, a reviewer waits for a regression test. Its terminal is quiet for 20 minutes. The test fails. The reviewer investigates, sends the verdict and confirms that the lead recorded it. Only now may it declare readiness. If a user starts typing the next question, cancel the attempt. The failure stays in the review history.

1. Start one lightweight monitor and a [supervisor](../README.md#check-or-replace-a-monitor) for each enabled feature. Neither uses a model or worker slot. Observe lead, reviewer and newly launched workers independently. A lead already analyzing a worker's output must finish that analysis. Under managed coordination, a newly arriving report can wait. An independently running worker need not stall the lead.
2. Defaults are a 30-second interval, two fresh observations at or above 65% for one preparation request, and an 85% warning. Change the percentage at startup or live with `--prepare-threshold 70`. No threshold overrides a safety check. Native compaction may still occur mid-task.
3. Discover local agents through the feature's `HCOM_DIR` and `hcom list`. Match tool, role, launch identity, pane and session. Read each agent's `hcom list NAME usage`. Use the context fraction or current context tokens divided by a positive window. Never use cumulative tokens. Validate sample freshness against the source update. Two reads of the same old record count once. Unknown or inconsistent readings cannot trigger compaction.
4. Send one addressed HCOM request with `--no-wake` on a separate thread. An active agent may see it during work, so it asks only for a future checkpoint. The monitor has no agent inbox. Use the feature-local `--context-agent` command for acknowledgments. Neither messages nor acknowledgments count as reviews.
5. Keep a single pending request per pressure episode. DEFERRED records the reason. The agent volunteers READY later without repeated preparation prompts. Existing handoffs can receive separate coordination reminders. Readiness expires on detected new work or after 60 seconds. A timeout never counts as consent. Clear the episode after detected compaction or two fresh readings below the lower of 60% and 80% of the configured preparation threshold.

## Recovering a stalled review

**TL;DR** A preparation hold can coexist with a review obligation. A completed compaction requires recovery first. See [commands and timing](../README.md#recover-stalled-handoffs).

The monitor derives the next actionable seat from the saved drafts, allocations, results, challenges, report and confirmations. It uses the existing request, revision, role identity and report contents to distinguish a revised critique from another seat confirming the same one. Explicit waits remain visible. A circular wait requires operator attention.

The context file holds each current obligation's reminder count and timestamp. The monitor rechecks the team and obligation and reserves an attempt before sending an addressed HCOM notification. A lost receipt consumes the attempt. No lock spans the send. Panel and inbox commands still verify authorization when the agent acts.

The [round 370 regression](../tests/test_panel.py) uses stand-in clients on a private tmux server. One seat defers while another needs recovery. It checks that the chair can deliver a revised critique to a draining lead only after the correct confirmations. The [inbox tests](../tests/test_inbox.py) cover delayed recovery, uncertain delivery, bounded retries, stale ownership and verified continuations.

## When is work finished?

**TL;DR** For every owned job, require evidence of completion, analysis and recording. Process exit alone cannot satisfy the rule.

| Activity | Condition before READY |
| --- | --- |
| Editing, running tools or integrating work | The operation ended, its result was recorded and no partial operation or approval prompt remains. |
| Tests, simulations and session-dependent child agents | Track each owned job from launch through running, finished, analyzed and recorded. Include detached jobs, failures and cancellations. Record the outcome, interpretation and evidence location. |
| Lead coordinating reviews | Finish the active assessment and save completed exchanges. Account for pending replies and approvals. New deliveries may wait only after durable capture is verified. |
| Independent reviewer | Findings sent and receipt confirmed. No unsubmitted verdict or pending analysis. |
| Worker | Verified milestone saved and reported. A finished worker should deliver and exit normally. |

Assistance checks agent-reported job states and looks for a quiet handoff after READY. It cannot independently verify every job, approval or conclusion. Future automatic execution would also require verified job events. Never kill a job, dismiss a prompt or interrupt a turn. Record the checkpoint before READY and wait for the agent's turn to end.

## Preserve messages and resume work

**TL;DR** Managed rule for leads, reviewers and workers — finish work already in progress, save new requests outside the conversation, compact at a safe point, then pick up every unfinished obligation. A storage receipt means “HCO has your message.” Only a recorded outcome closes the work.

**Illustrative lead handoff.** The lead is investigating a failed test when preparation starts. Two workers deliver reports. A new review request arrives during compaction.

```text
Time       Lead                         HCO's private queue
  |        PREPARE -> finish analysis   stop starting routine assignments
  |        record failure and evidence  save A and B in full -> receipt to each worker
  |        save checkpoint -> READY     A and B still pending
  |        compact once if safe         save request C while the lead is unavailable
  |        restore and reconcile        find A, B and C, including earlier receipts
  v        inspect A, then eligible B   check C against the current revision before use
```

If A changes the implementation that C asked about, keep C and tell the sender which revision changed. A stale request cannot authorize a review of a different revision.

### Who keeps which memory?

**TL;DR** HCOM records communication. HCO keeps the work list and recoverable originals. Each agent explains the technical state of its own work.

| Owner | Responsibility | Evidence needed before handoff |
| --- | --- | --- |
| Sender | Submit full instructions, findings, responses or delivery reports through HCO. Keep the source until storage succeeds. | Stable request identifier and receipt for the intended recipients. A failed save stays with the sender. |
| HCOM | Carry notifications and preserve the actual exchange with sender, recipients, thread and reply links. | Original message event numbers for review evidence. |
| HCO | Store each original once per feature, track each recipient separately, hold routine dispatch during compaction and reconcile incomplete actions. | Committed message, recipient records, task and revision, linked evidence and current owner. |
| Lead | Maintain scope, approvals, assignments, integration state and review decisions in the plan, status and review archive. | Identify which deliveries are pending, being checked, integrated or blocked. |
| Reviewer | Preserve independent findings, exact reviewed revision, outstanding questions and submitted verdict. | Full reply saved and receipt confirmed. A receipt alone neither approves nor consumes a review round. |
| Worker | Preserve worktree, revision, changes, test outcomes, open issues and delivery reference in the task report. | May exit after durable delivery and normal completion checks. Keep its work and evidence until integration is verified. |
| Each agent | Save a short technical checkpoint with objective, decisions, authority, active step, job identifiers, evidence, pending message identifiers and next safe action. | A versioned note bound to that agent and assignment. Keep long messages outside the note. |

### Evidence and storage boundary

**TL;DR** HCOM already records full message text. Its delivery history alone cannot tell HCO which work is unfinished, and a reset can replace the database.

Verified against the local HCOM 0.7.32 source at `6e52927`. [send_message](https://github.com/aannoo/hcom/blob/v0.7.32/src/commands/send.rs#L429-L506) logs the message body and route. [Send feedback](https://github.com/aannoo/hcom/blob/v0.7.32/src/commands/send.rs#L1222-L1234) returns an event number and targets. [Delivery](https://github.com/aannoo/hcom/blob/v0.7.32/src/delivery.rs#L1879) can advance a read position before technical work ends. [Reset](https://github.com/aannoo/hcom/blob/v0.7.32/src/commands/reset.rs#L75-L92) archives and replaces the live database. HCO's [exchange and archive functions](../hcom-project#L639) already preserve cited texts once the lead records a round. They leave a gap before recording.

**Managed storage** — one private SQLite database (a local transactional file) at `.hcom-local/<feature>/coordination/inbox.sqlite3`. Keep it outside the HCOM database and the monitor's bounded event history. Use one logical inbox per role and assignment, independent of a temporary agent name or terminal pane.

1. **Save before sending.** Give the sender a stable request identifier before its first attempt. In one database transaction save the full original, sender, intended recipients, feature, task, revision, thread, parent request, sequence and one pending row per recipient. Commit before acknowledging custody or notifying anyone. Reusing an identifier with different content is a conflict. Never silently shorten a message. Preserve immutable evidence references and verify their contents before the sender releases the original.
2. **Notify after commit.** Record the outgoing notification in the same transaction. Link the actual HCOM event and database generation when known. Resolve an uncertain send by checking recorded events before retrying. A crash between the two systems must leave a discoverable pending action. Keep full review requests and replies in HCOM for [review recording](../hcom-project#L690). A short wake-up notice cannot substitute for the review itself.
3. **Track each recipient.** Record `SAVED -> DELIVERED -> ACKNOWLEDGED -> PROCESSING -> PROCESSED`. A queued message can remain saved while its recipient is unavailable. Distinguish HCOM routing from confirmed delivery. Require a result reference for completion. Preserve explicit cancellation, supersession or failure with the reason. Never close another recipient's work by acknowledging one copy.
4. **Cover direct HCOM traffic.** Import addressed events read-only, including already-read items, using feature, database generation, event number and recipient to prevent duplicates. Commit the import position with the rows. Reconcile events at startup, before READY and after restoration. Background polling alone cannot protect a direct send that arrives between the final check and compaction. Until all assignment paths can be held or safely accounted for, keep automatic starts disabled. On a reset, missing history or uncertain routing, preserve the queue and reconcile from verified evidence or ask the user.
5. **Keep records private.** Apply existing Git exclusion, permission and link checks. Store only project coordination content. Exclude terminal transcripts, raw keystrokes and credentials. Keep unresolved records through restart, monitor disablement and bus cleanup. Retain review evidence under its existing policy. Report disk or write failures to the sender, withhold receipts and block automated handoff. Intentional feature deletion remains destructive and should identify pending work before confirmation.

**Long-message boundary.** HCOM 0.7.32 [checks the encoded length](https://github.com/aannoo/hcom/blob/v0.7.32/src/messages.rs#L129-L149) against a [1,048,576-byte limit](https://github.com/aannoo/hcom/blob/v0.7.32/src/shared/constants.rs#L22). Keep an oversized original in HCO, mark transport blocked and tell the sender why. Do not split a verdict into multiple rounds or mark it delivered. Test the limit with multibyte text and verify the restored original byte for byte.

### Priority and safe recovery

**TL;DR** Draining means finishing the current obligation without taking the next one. Keep saving incoming work throughout the wait. Avoid making the whole team wait for one agent.

1. **Enter draining.** After the existing two fresh high readings, atomically pause new routine assignments for that recipient and record PREPARE. Serialize the pause with work claims. A task already claimed must reach a safe milestone. A later arrival stays queued. Continue accepting cancellations, urgent user instructions and results needed to finish current work. A queued arrival can preserve readiness only if it never reached the live client. New input, uncertain delivery or changed authority invalidates readiness.
2. **Finish owned operations.** A 30-minute continuous integration test tied to the agent's shell blocks planned compaction for its entire run, result analysis and evidence capture. Save a job reference, command, working directory, output location, exit status and interpretation. An unknown job state blocks automatic execution. Treat detached jobs the same initially. An independently managed worker owns its own jobs. Its lead can checkpoint once the assignment and return route are durable. Never wait for another draining agent to process a delivery just to acknowledge storage.
3. **Choose the role boundary.** A lead finishes any integration in progress and queues new worker reports. A reviewer finishes and delivers the current verdict and queues the next review. A worker secures partial edits, records tests and queues new feedback. Keep the original scope and fresh-worker policy. A completed worker exits normally instead of waiting for unnecessary compaction.
4. **Authorize once.** Save a checkpoint and immutable queue position together or reference a verified, already committed checkpoint. Issue a 60-second READY tied to the current session, request, checkpoint and revision. Consume it once under the protected start rules below. If support is absent, stay in assistance mode and release routine work after checkpointing. Never strand an agent waiting for a trigger it cannot receive.
5. **Recover even after unexpected native compaction.** Pause dispatch, reload role guidance and compare the latest checkpoint with the live plan, approvals, review history, worktree and owned jobs. Bind the recovery reply to the exact compaction event and session. Reject a delayed response for an older event, addressing [W5](weaknesses.md#w5-stale-recovery-reply). A summary cannot prove that an operation succeeded.
6. **Resume automatically when safe.** Find all unfinished recipient rows, including acknowledged items before the checkpoint and arrivals during restoration. Reconcile interrupted actions with actual commits, reports and recorded review events before retrying. Hold ambiguous effects for investigation. Resume eligible work in dependency order, oldest first among equals. Open dispatch and check for new arrivals in one transaction. Fetch originals by identifier as needed to avoid immediately refilling the conversation.
7. **Handle failure visibly.** A timeout never implies completion. On an uncertain start, preserve work, show the reason and reconcile the client before any retry. Allow an explicit safe release or manual recovery. A replacement agent needs a verified role and assignment transfer. Never let an old session claim new work or silently reuse a predecessor's authorization.

## Current implementation limits

**TL;DR** Managed holds cover new inbox claims and routine dispatch. Recovery is cooperative. Keep native compaction enabled.

- HCO commits original messages and recipient rows before attempting delivery. Transport status is separate from work status. An HCOM route is evidence of sending. A recipient confirms delivery and acknowledgment together with `ack` or `claim`. A claim additionally starts processing. Reviewers must use actual linked HCOM events. When a review is held, the monitor asks the original author to retry after release. If the author exits, reconcile manually.
- Managed agents see `next_candidate` and `reconcile_processing` through [the inbox commands](../templates/PROTOCOL.md#managed-inbox). They check revisions and real-world results. HCO cannot verify the truth of a recorded outcome or automatically replay an interrupted tool operation. Direct messages are preserved for inspection and excluded from automatic suggestions. Dispatcher reservations made before a hold may still reach HCOM. An idle session awaiting recovery can receive one recovery notice when work is pending.
- The monitor and agent commands import available events. A reset, missing event or unknown routing can require operator reconciliation. If monitoring is off, senders still save and attempt immediate delivery. Use the inbox to check held or uncertain deliveries manually. Pending items survive team exit. Verify the owner and explicitly transfer unfinished work across replacement sessions.
- Checkpoints retain a private copy with the current inbox position and a per-session note. Managed recovery acknowledgments must match the latest event. The operating-system account remains trusted. Keep sensitive transcripts and secrets out of submissions.

## Protect the handoff

**TL;DR** Even after READY, a new keystroke or message can make starting compaction unsafe. Require a protected start for each tool.

- Bind READY to feature, tool session, pane, request, checkpoint and task or review revision. Reject duplicates and stale replies. Recheck for new input, unread messages, tool activity, job changes, pending approvals, session replacement, event gaps and native compaction. Use HCOM events with a saved cursor and invalidate readiness on reset. Require a known empty input box.
- Serialize HCO assignments for the target. A launcher lock cannot protect against a human typing. The tool or input owner must check readiness and start compaction as one protected operation. If it cannot refuse changed input or a busy session, remain in assist mode.
- **Existing limitation** HCOM 0.7.32's `src/commands/term.rs::inject_text_remote_result` writes text and can send Enter after a rendering timeout. A prior screen check cannot close this race. Exclude unattended `hcom term inject` and tmux keystrokes. Never clear input or retry Enter.
- **Planned capability checks** Evaluate [Codex App Server](https://developers.openai.com/codex/app-server/) `thread/compact/start` only if it controls the same live thread, rejects unsafe starts and provides completion events. Do not assume ownership of a running terminal session. Evaluate [Claude Code hooks](https://code.claude.com/docs/en/hooks) for checkpoint and recovery events. Hooks alone do not provide a guarded remote trigger. Discuss any upstream HCOM or tool-launch changes separately.
- Persist the attempt before dispatch. Confirm completion with a matching tool event and fresh usage where available. A submitted command, timeout or usage drop alone proves nothing. If native compaction happens first, retire the pending request. After a crash or ambiguous result, hold and reconcile instead of resending.
- Reload role instructions, checkpoint, relevant PLAN.md and STATUS.md sections, evidence and latest review. Verify the current revision, approvals, jobs, review state and outstanding messages. Resume only the next authorized action. Never replay a completed job or infer approval from a summary.

## Implementation status

**TL;DR** Opening or reconnecting to a team uses assistance by default. Saved modes and thresholds take precedence. Guarded execution remains future work.

| Phase | Implementation | Exit criterion |
| --- | --- | --- |
| 1. Observe | `hco demo --context observe` and `--context off`. Team startup, worker discovery and `-l` status use a per-feature monitor. | Show role, usage, sample age, state and reason for waiting. No messages or input. |
| 2. Assist (default) | `--context assist`. The shared launch instructions cover the lead, reviewer and workers. See the [local guide](../templates/README.md). | Demonstrate one request, deferral, independent checkpoints and recovery with native compaction. |
| 3. Preserve (managed) | Add private storage, save-before-send, read-only import and per-recipient receipts. Compare captured requests against real event numbers in disposable teams. | Recover original messages across crashes and bus resets. Report gaps and prevent false completion. |
| 4. Drain and restore (managed) | Connect assignment dispatch, role checkpoints, job tracking, recovery identifiers and queue status to the launcher and monitor. Exercise manual or native compaction first. | Resume pending work without replaying completed effects. No waiting cycle among roles. |
| 5. Automate (planned) | `--context auto` reports assist only today. Evaluate protected dispatch independently for each client after phases 3 and 4 pass. | Prove the start is safe under concurrent activity. Unsupported targets visibly stay in assist mode. |

Use the existing feature bus and tmux identity. Run the monitor outside the worker pool with a per-feature lock. Survive client detach, avoid duplicates on reattach and stop on disable or team exit. The monitor must never keep a team alive by itself. Use bounded waits and atomic file updates. Never hold the launcher lock while waiting for a reply or job.

**Implementation boundaries.** Keep the inbox independent of the monitor so a 30-second polling interval or disabled monitoring cannot lose a submission.

| Location | Responsibility |
| --- | --- |
| [Inbox](../hco_inbox.py) and [inbox tests](../tests/test_inbox.py) | Store original messages, receipts, dispatch holds, claims and results. Test interrupted writes, duplicate delivery and recovery after restart. |
| [Launcher](../hcom-project), [protocol](../templates/PROTOCOL.md) and [launcher tests](../tests/test_launcher.py) | Route managed sends and work claims through the inbox. Connect lead and worker dispatch, review handoff and session startup. Show pending count, oldest age, blocked reason and recovery action in `-l`. |
| [Monitor](../hco_context.py) and [monitor tests](../tests/test_context.py) | Coordinate `observe()`, `poll()`, `idle_cursor()` and `agent_action()` with the queue. Keep the current conservative event check until a test proves a queued arrival stayed outside the client. |

**Upgrade and rollback.** Select `--coordination managed` or `--coordination legacy` at fresh launch. HCO pins this choice to the live tmux session and preserves customized templates. A switch to legacy requires a reconciled inbox. At adoption, reconcile outstanding assignments and review records with each owner before enabling dispatch holds. Flag uncertain older items for confirmation without replaying the whole conversation. If a client lacks the new protocol, continue assistance only. To roll back, stop new holds, reconcile pending items, release safe work and retain the inbox until every outstanding item has a known owner.

**Local state** under `.hcom-local/<feature>/context/` includes settings, a bounded event history, per-session state and separate checkpoints for each role and task. Keep it private, Git-ignored and outside review evidence. Reject links and tracked paths. The acknowledgment command checks the assigned agent identity and stores its note. The shared operating-system account is a trust boundary. Do not store raw input, transcripts, credentials or large logs.

Each checkpoint covers the objective, current step, exact revision, decisions and reasons, user authorization, active jobs and results, evidence links, unresolved findings, outstanding requests and next action. Refresh at natural milestones even below the threshold. No changes to sizing, simulation, review counts, decision formats or worker limits.

## Verification and remaining gates

**TL;DR** The following matrix includes future safety gates. Require zero monitor-initiated compactions during unsafe periods and exactly one for a valid supported handoff.

[Launcher integration tests](../tests/test_launcher.py) use disposable Git repositories, private tmux sockets and simulated agents. [Monitor tests](../tests/test_context.py) control time, usage, worker identities and delivery failures. The following matrix also covers planned checks for protected execution. No live project is a test fixture.

| Planned cases | Expected result |
| --- | --- |
| `long_review_roundtrip`, `multiple_recipients`, `worker_exits_after_receipt` | Recover original multiline text and evidence exactly. Each recipient can finish independently after sender exit. |
| `crash_before_commit`, `crash_after_send`, `disk_full`, `bus_reset` | No false storage receipt, lost accepted work or blind repeat. Identify any missing original and block automatic execution. |
| `lead_drains_two_deliveries`, `reviewer_defers_next_round`, `worker_queues_feedback`, `all_roles_draining` | Each role finishes current work. New work waits without blocking durable receipts or consuming extra review rounds. |
| `owned_shell_test`, `independent_worker`, `unexpected_native_compact` | A session-bound job defers a planned start through analysis. A separate worker can continue. Recovery reconciles unknown outcomes before resuming. |
| `arrival_during_restore`, `acknowledged_unfinished`, `crash_after_integration`, `duplicate_verdict` | All pending items surface, including old acknowledged requests. No duplicate integration or recorded round. |
| `late_recovery_A_after_B`, `user_cancel`, `superseded_revision`, `unsupported_release` | Reject a stale acknowledgment, respect cancellations and avoid indefinite waits for unavailable controls. |
| `usage_sources`, `stale_samples`, `worker_churn` | Handle missing fields, duplicate samples, new workers and reused names without cross-session actions. |
| `background_analysis`, `failed_job`, `untracked_job` | Wait through process exit, investigation and evidence capture. Unknowns prevent automatic starts. |
| `defer_once`, `approval_pending`, `review_in_flight` | No repeated reminders or interference with pending work. |
| `typing_after_ready`, `new_message`, `expired_ready`, `native_first`, `queued_only` | Invalidate readiness on live input, uncertainty, expiry or native compaction. A proven queue-only arrival stays pending without interrupting the handoff. |
| `unsupported_tool`, `guarded_start`, `ambiguous_completion` | Assist only when unsupported. Hold uncertain attempts. |
| `restart_recovery`, `checkpoint_stale`, `reviewer_independence` | Restore correct role and progress without duplicating work or sharing independent conclusions. |
| `detach_reattach`, `team_exit`, `two_features`, `off_switch` | One monitor per enabled feature, no orphan process or change to worker capacity. |

Planned regression command from the HCO checkout is `python3 -B -m unittest discover -s tests -v` with temporary files under the verified run directory. Before enabling automatic execution, demonstrate that each supported tool rejects input changes at dispatch and confirms completion in a disposable session. Record waiting time, missed checkpoints, duplicate requests, unsafe starts and failed recoveries. If the safety checks cannot be demonstrated, ship observation and assistance only.
