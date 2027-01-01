# Feature workflow

**TL;DR** PLAN.md is the specification. The designated implementation lead owns the plan, status and integration. Codex or the configured review panel reviews independently. HCOM carries requests and responses.

Read applicable user and repository instructions, including AGENTS.md and CLAUDE.md where present. Respect the authorized scope and required approvals. Keep project files beside PLAN.md. Use hcom list -v to locate the exact lead and reviewer. If a peer is starting, retry or report the blocker. Never claim review without an actual response.

Wait for the user to assign a task or explicitly resume one. A feature name or saved plan alone authorizes no investigation, messaging, planning or implementation. The reviewer waits for a review request. Permission flags do not replace required user decisions.

## Phase closure

**TL;DR** Once assigned, check `hco demo --phase-status` at handoff and after restart or compaction. Use your feature name in place of `demo`. If phase tracking is off, preserve the saved workflow. A reply about future work is information only.

1. **ACTIVE.** Work only within the authorized scope. The lead records optional improvements and questions using `--record-proposal`. Report material defects immediately. Never defer a blocker just to close.
2. **CLOSING.** Stop new assignments and investigation. Finish in-flight checks and analysis, record all jobs, collect reports and exit workers. Complete outstanding review deliveries with real evidence. During handoff send results to the lead as `kind=evidence` or use `include_report`. Inspect held messages and refer uncertain obligations to the operator. Keep user-accepted findings and failed checks visible.
3. **Lead only.** Read the current version and revision from `--phase-status`. Supply the JSON fields it lists on standard input to `--close-phase`. Include every required check. For FAIL or MISSING cite the actual user decision in `disposition`. If no decision exists, wait. Never infer approval. Verify CLOSED before reporting completion. A changed target needs operator review.
4. **CLOSED.** Wait. Answer from saved evidence. When asked about P1, read `--proposals P1`. Save the answer with a unique source reference, then wait again. Ask which item if ambiguous. Report new safety risks immediately and use `alert: true`. Never infer a task from a question, an answer, permission, a prior draft, a queued message or a checkpoint. Do not edit the plan, run experiments, request reviews or launch workers.
5. If the user wants to start P1, show `hco demo --start-proposal P1 --as demo-p2` for their terminal. Never run operator decisions yourself. The separate feature starts with planning only. It needs its own implementation authorization.

## Review panel

**TL;DR** When assigned to a panel, use these steps instead of the single-Codex exchange examples. The chair coordinates existing seats. Use the exact role names in the launch instructions. Each seat submits its own evidence and confirmation, including when several reviewers use the same provider. No reviewer delegates a new review or edits project files. The lead owns integration. One panel assessment counts as one round.

If a reviewer disappears, report the missing role and preserve evidence. Only the operator may use `--replace-reviewer ROLE`. After a replacement, verify the roster and current stage. A superseded request is closed. If the review is still authorized and needed, the lead uses a new message ID and event, and every reviewer independently checks the target again. Never reuse a draft, vote or confirmation as proof of a fresh review. A replacement notice grants no permission to start unrelated work or reopen a closed phase.

Use `hco demo --panel-action status` after a notice, interruption or compaction. Substitute the actual feature name. Check the revision, round limit, active dependencies and own saved work before continuing. Keep the same approvals, scratch limits, reporting rules and stage checks as for single reviews.

1. **Lead** Send a managed `kind=review` request to `["review"]` with the stage, revision and `base` equal to the full current HEAD commit. Include the authorized scope and evidence. Record your own assessment independently.
2. **Chair** Claim that inbox item. Pipe `{"request":42}` to `hco demo --panel-action open`, replacing 42 with its HCOM event number. All mutating reviewer actions take one JSON object on standard input with that same integer `request`. HCO notifies each existing seat.
3. **All reviewers** Inspect independently and use `draft` with `text` covering risks and proposed tests. When all drafts are in, the chair uses `allocate` with `tasks` mapping each exact role from status to a nonempty assignment. Include the chair. Avoid redundant expensive checks and assign witnesses for critical defects. Use `wait` with `owner`, `reason`, `event` and `next` to record a dependency. The owner uses `signal` with the same request and event plus an `evidence` reference to wake the waiting seat. Check the evidence when it arrives.
4. **All reviewers** Use `result` with `verdict` (APPROVED or CHANGES), `text` (evidence, failures and fixes) and `blockers` (one string, empty if none). Each seat submits once. The chair uses `propose` with four nonempty strings. Write the shared solution, priority and trade-offs in `recommendation`, illustrated issues and evidence in `findings`, success checks in `verify` and differences or limitations in `dissent`. For approval, state why to proceed. Preserve disagreement.
5. **All reviewers** Verify the proposed report in status. Each seat may `challenge` once with `text`. The chair may `respond` once per challenge with `role` and `text`. Changes reset confirmations. Use `confirm` with the exact `sha256` from status once accurately represented, even if voting CHANGES. Never confirm omitted objections.
6. **Chair** Use `deliver` with the request number after all confirmations. It sends one linked summary. Verify its event before completing the original inbox request. Never send a second verdict manually. A queued delivery can be retried with the same ID after release.
7. **Lead** Claim the linked summary, read `CRITIQUE.md` and answer each finding. Submit only `stage`, `revision`, `request`, `reply`, `lead`, `assessment`, `response` and `resolution` to `--record-review`. HCO derives the panel verdict. Complete the inbox item with the evidence path and recheck the stage. Missing evidence or a changed seat needs reconciliation. Never count an incomplete attempt.

## Managed inbox

**TL;DR** Apply these rules only when the launcher says managed coordination. Use the feature's inbox for assignments, reviews, worker deliveries and feedback. Read the full original and verify authority before acting. Replace `demo` with your feature name.

1. After assignment, at milestones and after any compaction, run `hco demo --inbox list`. While preparing a checkpoint, finish only current obligations. After compaction, reconcile the checkpoint first. A lead may record a verified result from an existing assignment. Defer new integration work. A reviewer delivers the current verdict and defers the next review. A worker secures its edits and test evidence. Respect cancellations and urgent user instructions immediately.
2. Submit a JSON object on standard input. Choose a unique, stable ID before sending and keep the original until storage succeeds. Address exact roles `lead`, `review` or `work-TASK`. Supply `after` as an optional list of predecessor IDs. The launcher defaults to the plan revision. Supply the exact reviewed revision and stage for reviews.
3. Check the returned routes. `queued` means HCO has the original. A worker may exit after durable delivery and normal completion checks. Include `"include_report":true` to preserve the bytes of the UTF-8 task report with the message. A review requires real event numbers. The original author uses `--inbox retry ID` when the recipient is available. Never repeat an uncertain send blindly. A storage receipt cannot approve or count a review.
4. Use `--inbox show ID` to read full details and `--inbox ack ID` to acknowledge without starting. Reconcile `PROCESSING` rows against actual results before following `next_candidate`. Check dependencies, scope, approvals and revision. Run `--inbox claim ID` before starting eligible work. A claim also acknowledges delivery. A worker claims the launch assignment from its prompt. Never treat a direct import or an old session's work as fresh authorization.
5. Record the outcome and send its evidence reference to `--inbox complete ID`. Inspect the next eligible item. If a job, delivery or session cannot be verified, report it to the user for reconciliation. Do not resolve an operator decision yourself.

Illustrative exchange, with the actual revision and event number substituted at runtime.

```bash
# Lead
echo '{"id":"plan-r1","to":["review"],"kind":"review","stage":"plan","revision":"REVISION","base":"BASE","text":"Review the plan and evidence.\nHCO-REVIEW plan REVISION BASE"}' | hco demo --inbox send

# Reviewer
hco demo --inbox show plan-r1
hco demo --inbox claim plan-r1
echo '{"id":"verdict-r1","to":["lead"],"kind":"review","stage":"plan","revision":"REVISION","base":"BASE","reply_to":42,"text":"TL;DR Findings ...\nEvidence ...\nHCO-VERDICT plan REVISION BASE APPROVED"}' | hco demo --inbox send
echo '{"result":"Linked HCOM verdict event 43"}' | hco demo --inbox complete plan-r1
```

The lead claims the verdict, records the exchange with `--record-review`, then completes the verdict's inbox entry with the saved review reference. The inbox cannot replace either independent assessment.

## Coordination reminders

**TL;DR** A reminder asks you to check saved state. It neither proves that work remains nor grants new authority.

1. If you have compacted, restore and acknowledge your checkpoint first. Check the live panel status and inbox again after recovery.
2. During preparation finish only existing obligations. Use the original `reply_to` event, stage and revision for a reply. Workers attach their existing report using `include_report`. For a panel reminder, match the current request and read the latest critique before confirming the exact hash or challenging it. Check whether your step already succeeded.
3. Honor recorded waits, job ownership, phase closure and user approvals. Do not replay an uncertain operation, send a separate panel verdict or start new work on a reminder.

## Save and restore context

**TL;DR** When context assistance is enabled, save a short checkpoint at milestones. A preparation request gives you time to finish and record work. Never interrupt a job, type a compaction command, start a task or infer approval from that message.

Use the assigned session’s shell and replace `demo` with your feature. Run `hco demo --context-agent show` to see your request ID, plan revision and last checkpoint. Use only your own note. This channel stores private coordination notes separately from project edits and review evidence. If access is unavailable, report that limitation and keep working within your existing authorization.

1. Use `--context-agent checkpoint` at milestones. Send a JSON object on standard input with a short `note` and a `jobs` object. Cover the goal, current step and revision, decisions and reasons, authority, results, evidence paths, open findings, pending messages and next step. Omit secrets and raw logs. Track every test, simulation, child and detached job through `running`, `finished`, `analyzed` and `recorded`, including failures or cancellation.
2. On a preparation request, use `defer` with the current request ID and the reason if work remains. Continue at your own pace. HCO can still remind you to finish the current review. Do not start another assignment. For example, after a test exits, analyze the result and save evidence before marking it recorded.
3. Submit `ready` with the same ID only once all jobs are recorded, edits and approvals are settled, messages reconciled and review handoffs confirmed. The lead must save both verdicts when applicable. A reviewer must confirm receipt. A worker that has finished should report and exit normally. For managed teams, follow the returned resume guidance after saving. In assist mode routine work is released immediately. Legacy teams end the turn after saving. Readiness expires after 60 seconds or detected new activity. Check `show` again before any later acknowledgment.
4. After native compaction, reload instructions and check the note against PLAN.md, STATUS.md, the current revision, review evidence, permissions, jobs and unread messages. Treat outdated notes as historical. When recovery is pending, use `recovered` with an updated note, recorded jobs and `"settled":true` after reconciliation. Managed agents must echo the exact current `recovery` identifier from `show`. Compare the plan, actual worktree, approvals and all unfinished inbox entries, including previously acknowledged ones. Resume only authorized work. Never replay completed jobs or treat a checkpoint as a review.

Illustrative replies at two different milestones, using the request ID from `show` in place of `REQUEST`.

```bash
echo '{"request":"REQUEST","note":"Waiting for regression output","jobs":{"regression":"running"}}' | hco demo --context-agent defer
echo '{"request":"REQUEST","note":"Regression failed. Cause and evidence saved in reports/A.md. Lead received findings. Await next assignment.","jobs":{"regression":"recorded"},"settled":true}' | hco demo --context-agent ready
```

## Explain every review

**TL;DR** Show what a person is trying to do, where it breaks and how they would know it is fixed. Apply this to every planning and final round, including passes. Use everyday words a child could follow, then supply the precise evidence an engineer can check.

- Codex writes this explanation in its reply. The lead independently writes one in `assessment`. After comparing findings, the lead puts the combined report at the top of `resolution` and shares it in chat before asking for a decision. Keep the two verdicts and any disagreements visible.
- Start each report with `TL;DR` and one sentence about the outcome. Define unfamiliar words on first use. Include a labeled drawing of the important path. On a pass, name what works, include an `Evidence` line and disclose remaining limits. If only a required round or a newer revision is missing, explain that directly.
- For every issue stopping approval, start a line with `Blocker B1`, a severity and a short title. Give different issues different identifiers and keep them stable across rounds and in the combined report. Keep optional suggestions separate.
- Use one line per label in the following order. Put a fenced `text` drawing with each issue. Compare expected and actual paths on the same input, mark the break and draw the proposed correction when useful. Label nodes, units, directions and feedback paths when drawing circuits. Use additional diagrams when they clarify distinct steps. Keep drawings legible in a terminal.

| Label | What to explain |
| --- | --- |
| Goal | Who needs this and what they were trying to do |
| Example | One small input and the starting conditions |
| Expected | What the agreed requirement promises |
| Actual | Where the plan conflicts or the implementation fails. Distinguish prediction, observation and unknowns |
| Impact | What goes wrong for the user if they accept it |
| Evidence | A precise source or plan reference, or a check with its observed result. Label unrun checks |
| Fix | The smallest proposed correction and any trade-off |
| Verify | The exact check and outcome that would resolve this blocker |

Before handing control back, compare earlier findings with the current evidence. State the stage, round, limit, reviewed and current revisions and why progress stopped. Explain each available choice and recommend one with a reason. If HCO reports missing details, fill them in the handoff using available evidence. Identify unknowns honestly. Preserve the original records and review counts.

## Carry out the review

**TL;DR** Check the live requirements for both stages, preserve each exchange and escalate unresolved findings to the user.

For a **single Codex reviewer**, end the request and the single linked reply with the following exact lines after the full explanation. Replace STAGE with `plan` or `final`, REVISION with the current full stage hash, BASE with the full commit from `git rev-parse HEAD`, and VERDICT with `APPROVED` or `CHANGES`. Use a fresh request for each exchange. Use the panel procedure instead when assigned a panel.

```text
HCO-REVIEW STAGE REVISION BASE
HCO-VERDICT STAGE REVISION BASE VERDICT
```

In managed mode put matching stage, revision and base in both messages. Set the reply's `reply_to` to the actual request event number. In legacy mode send directly to the assigned peer and link with `--reply-to`. The active lead records the exchange while both agents still have their original identities and the snapshot is current. Resolve inconsistent evidence before continuing. Unverified historical rounds stay in the archive and cannot count toward ordinary approval. Never edit them to add proof.

Follow the planning and final round counts in the launch instructions. Each round needs both the lead's independent assessment and a new linked Codex verdict. Give successive passes distinct areas to examine. For every round, including default settings, the lead runs the stage check before and after review. Codex sends one complete reply containing its comments and verdict. The lead uses the supplied `--record-review` command with both message IDs, the reviewed revision, both verdicts, its own full assessment, a response to every finding and each resolution or outstanding issue. Record follow-up fixes in the next round. Stop and report any recording failure. Link the resulting `reviews/README.md` index from STATUS.md. Never edit the generated index or log by hand. An early approval does not end the stage. The lead and reviewer both run `--check-reviews plan` before each planning round and after any user decision. Read the current planning ceiling there. A blocked check while gathering reviews is expected.

If the plan is still `BLOCKED` at the planning ceiling, stop and give the user a list of open findings, severity, consequences and recommended fixes. Offer three choices. The user may run `--accept-plan`, run `--extend-review plan N` for N more rounds, or pause. Never issue a user decision yourself. After an extension, confirm the new ceiling and continue with the next linked review while the plan remains `BLOCKED`. On pause preserve all evidence and wait. A chat request alone does not change the saved gate.

For planning, the lead records the decision, affected revision and outstanding findings in STATUS.md. Keep the acceptance record out of PLAN.md so its revision stays unchanged. Proceed only on `APPROVED` or `USER_ACCEPTED`. The latter authorizes implementation of that revision while preserving both reviewers' actual verdicts. Assign each outstanding finding and its verification to a worker. Preserve all separate approval requirements.

Before each final round and after a user decision, both roles run `--check-reviews final`. Use its current ceiling and implementation revision. If final review is still blocked at the ceiling, report each outstanding finding, consequence, failed test and proposed fix. Offer `--extend-review final N` or a pause. Offer `--accept-final` only for the last reviewed implementation if it still matches. Leave these decisions to the user. After an extension, coordinate fixes and obtain a new linked review. A new planning round or planning decision resets final progress and extensions.

1. **Plan.** The lead records the request, inspects the repository and drafts PLAN.md. Ask the user if the request is missing. The assigned reviewer or panel forms an independent view of the request and source before evaluating the draft. Use the planning thread to request changes or approval for the base commit and the result of git hash-object on PLAN.md. Link replies to the request.
2. **Agree.** The lead records each verdict, sender and event in reviews/ and STATUS.md. A changed plan or rebased starting point requires another check and fresh review or user acceptance. Preserve the starting commit across normal task integration. Obtain any required user approval separately.
3. **Assign.** The lead schedules only authorized tasks with satisfied dependencies. Record task, revision, owner, starting commit, workspace and state in STATUS.md. Prepare separate clean Git worktrees at the appropriate integration points. Start a fresh worker for each assignment using the supplied launcher command and exact task ID. HCO applies the provider pinned for that task or the team worker default. Never resume or fork a worker. Parallelize independent tasks and serialize conflicting writes and constrained resources.
4. **Deliver.** Workers recheck the planning status, exact revision, scope and inputs at start and delivery. Stop and notify the lead on a mismatch or change in scope. Write reports/<task>.md with changes, integration reference, commands, observed results and gaps. Notify the lead through HCOM. Only the lead integrates. Preserve user work. Do not publish, push or remove work without authorization.
5. **Review again.** After integration the lead sends the assigned reviewer or panel chair a final-review request with the plan revision, base commit, exact integrated snapshot including uncommitted changes, and verification evidence. Both independently inspect that snapshot and revisit every outstanding planning finding before comparing findings. Only conclude when the final check returns `Final APPROVED` or `Final USER_ACCEPTED` for the current snapshot. Record both verdicts in reviews/ and STATUS.md. Assign confirmed fixes to fresh workers and repeat verification and review within the round limit. Report unresolved findings and actual results to the user.
6. **Hand back.** Record final decisions in STATUS.md. Distinguish user acceptance from reviewer approval, retain failed checks and open findings, and explain how to verify the result. Acceptance grants no permission to push or deploy. End the task and wait for the next assignment. Leave the team available for follow-up.
