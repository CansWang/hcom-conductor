# Cooperative context compaction for HCO

**TL;DR** A small background process detects pressure. The agent decides when it has finished its work and saved the result. HCO initiates compaction only if the tool can protect the handoff from new input. Leave native automatic compaction enabled.

**Status** Observation and assistance are implemented in the [launcher](../hcom-project) and [monitor](../hco_context.py). Protected execution remains planned. With HCOM 0.7.32, both interactive clients stay in assist mode even when you select `auto`. See [commands and live threshold changes](../README.md#manage-context-pressure) and the [agent protocol](../templates/PROTOCOL.md#save-and-restore-context).

HCO means HCOM Conductor. HCOM carries messages between agents. A context window is the amount of text the model can use at once. Compaction summarizes older conversation to free space. A checkpoint is a short, durable note about what to resume.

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

1. Start one lightweight process for each enabled feature. It uses no model or worker slot. Observe lead, reviewer and newly launched workers independently. A lead waiting to analyze a worker's output must defer. An unrelated worker need not stall the whole team.
2. Defaults are a 30-second interval, two fresh observations at or above 65% for one preparation request, and an 85% warning. Change the percentage at startup or live with `--prepare-threshold 70`. No threshold overrides a safety check. Native compaction may still occur mid-task.
3. Discover local agents through the feature's `HCOM_DIR` and `hcom list`. Match tool, role, launch identity, pane and session. Read each agent's `hcom list NAME usage`. Use the context fraction or current context tokens divided by a positive window. Never use cumulative tokens. Validate sample freshness against the source update. Two reads of the same old record count once. Unknown or inconsistent readings cannot trigger compaction.
4. Send one addressed HCOM request with `--no-wake` on a separate thread. An active agent may see it during work, so it asks only for a future checkpoint. The monitor has no agent inbox. Use the feature-local `--context-agent` command for acknowledgments. Neither messages nor acknowledgments count as reviews.
5. Keep a single pending request per pressure episode. DEFERRED records the reason. The agent volunteers READY later without further reminders. Readiness expires on detected new work or after 60 seconds. A timeout never counts as consent. Clear the episode after detected compaction or two fresh readings below the lower of 60% and 80% of the configured preparation threshold.

## When is work finished?

**TL;DR** For every owned job, require evidence of completion, analysis and recording. Process exit alone cannot satisfy the rule.

| Activity | Condition before READY |
| --- | --- |
| Editing, running tools or integrating work | The operation ended, its result was recorded and no partial operation or approval prompt remains. |
| Tests, simulations and child agents | Track each job from launch through running, finished, analyzed and recorded. Include detached jobs, failures and cancellations. Record the outcome, interpretation and evidence location. |
| Lead coordinating reviews | Messages and verdicts reconciled, review saved, approvals and next step known. |
| Independent reviewer | Findings sent and receipt confirmed. No unsubmitted verdict or pending analysis. |
| Worker | Verified milestone saved and reported. A finished worker should deliver and exit normally. |

Assistance checks agent-reported job states and looks for a quiet handoff after READY. It cannot independently verify every job, approval or conclusion. Future automatic execution would also require verified job events. Never kill a job, dismiss a prompt or interrupt a turn. Record the checkpoint before READY and wait for the agent's turn to end.

## Protect the handoff

**TL;DR** Even after READY, a new keystroke or message can make starting compaction unsafe. Require a protected start for each tool.

- Bind READY to feature, tool session, pane, request, checkpoint and task or review revision. Reject duplicates and stale replies. Recheck for new input, unread messages, tool activity, job changes, pending approvals, session replacement, event gaps and native compaction. Use HCOM events with a saved cursor and invalidate readiness on reset. Require a known empty input box.
- Serialize HCO assignments for the target. A launcher lock cannot protect against a human typing. The tool or input owner must check readiness and start compaction as one protected operation. If it cannot refuse changed input or a busy session, remain in assist mode.
- **Existing limitation** HCOM 0.7.32's `src/commands/term.rs::inject_text_remote_result` writes text and can send Enter after a rendering timeout. A prior screen check cannot close this race. Exclude unattended `hcom term inject` and tmux keystrokes. Never clear input or retry Enter.
- **Planned capability checks** Evaluate [Codex App Server](https://developers.openai.com/codex/app-server/) `thread/compact/start` only if it controls the same live thread, rejects unsafe starts and provides completion events. Do not assume ownership of a running terminal session. Evaluate [Claude Code hooks](https://code.claude.com/docs/en/hooks) for checkpoint and recovery events. Hooks alone do not provide a guarded remote trigger. Discuss any upstream HCOM or tool-launch changes separately.
- Persist the attempt before dispatch. Confirm completion with a matching tool event and fresh usage where available. A submitted command, timeout or usage drop alone proves nothing. If native compaction happens first, retire the pending request. After a crash or ambiguous result, hold and reconcile instead of resending.
- Reload role instructions, checkpoint, relevant PLAN.md and STATUS.md sections, evidence and latest review. Verify the current revision, approvals, jobs, review state and outstanding messages. Resume only the next authorized action. Never replay a completed job or infer approval from a summary.

## Implementation status

**TL;DR** Roll out observation, then cooperative checkpoints, then guarded execution independently for each tool. Keep existing projects unchanged by default.

| Phase | Implementation | Exit criterion |
| --- | --- | --- |
| 1. Observe | `hco demo --context observe` and `--context off`. Team startup, worker discovery and `-l` status use a per-feature monitor. Default off. | Show role, usage, sample age, state and reason for waiting. No messages or input. |
| 2. Assist | `--context assist`. The shared launch instructions cover the lead, reviewer and workers. See the [local guide](../templates/README.md). | Demonstrate one request, deferral, independent checkpoints and recovery with native compaction. |
| 3. Automate | `--context auto` reports assist only. Protected dispatch and verification are planned for supported tools only. | Prove the start is safe under concurrent activity. Unsupported targets visibly stay in assist mode. |

Use the existing feature bus and tmux identity. Run the monitor outside the worker pool with a per-feature lock. Survive client detach, avoid duplicates on reattach and stop on disable or team exit. The monitor must never keep a team alive by itself. Use bounded waits and atomic file updates. Never hold the launcher lock while waiting for a reply or job.

**Local state** under `.hcom-local/<feature>/context/` includes settings, a bounded event history, per-session state and separate checkpoints for each role and task. Keep it private, Git-ignored and outside review evidence. Reject links and tracked paths. The acknowledgment command checks the assigned agent identity and stores its note. The shared operating-system account is a trust boundary. Do not store raw input, transcripts, credentials or large logs.

Each checkpoint covers the objective, current step, exact revision, decisions and reasons, user authorization, active jobs and results, evidence links, unresolved findings, outstanding requests and next action. Refresh at natural milestones even below the threshold. No changes to sizing, simulation, review counts, decision formats or worker limits.

## Verification and remaining gates

**TL;DR** Require zero monitor-initiated compactions during unsafe periods and exactly one for a valid supported handoff.

[Launcher integration tests](../tests/test_launcher.py) use disposable Git repositories, private tmux sockets and simulated agents. [Monitor tests](../tests/test_context.py) control time, usage, worker identities and delivery failures. The following matrix also covers planned checks for protected execution. No live project is a test fixture.

| Planned cases | Expected result |
| --- | --- |
| `usage_sources`, `stale_samples`, `worker_churn` | Handle missing fields, duplicate samples, new workers and reused names without cross-session actions. |
| `background_analysis`, `failed_job`, `untracked_job` | Wait through process exit, investigation and evidence capture. Unknowns prevent automatic starts. |
| `defer_once`, `approval_pending`, `review_in_flight` | No repeated reminders or interference with pending work. |
| `typing_after_ready`, `new_message`, `expired_ready`, `native_first` | Invalidate readiness without sending keys or starting a duplicate compaction. |
| `unsupported_tool`, `guarded_start`, `ambiguous_completion` | Assist only when unsupported. Hold uncertain attempts. |
| `restart_recovery`, `checkpoint_stale`, `reviewer_independence` | Restore correct role and progress without duplicating work or sharing independent conclusions. |
| `detach_reattach`, `team_exit`, `two_features`, `off_switch` | One monitor per enabled feature, no orphan process or change to worker capacity. |

Planned regression command from the HCO checkout is `python3 -B -m unittest discover -s tests -v` with temporary files under the verified run directory. Before enabling automatic execution, demonstrate that each supported tool rejects input changes at dispatch and confirms completion in a disposable session. Record waiting time, missed checkpoints, duplicate requests, unsafe starts and failed recoveries. If the safety checks cannot be demonstrated, ship observation and assistance only.
